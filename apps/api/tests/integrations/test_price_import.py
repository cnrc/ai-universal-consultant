"""Интеграционные тесты импорта прайса на реальном PostgreSQL."""

import io
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import event, func, select
from starlette.datastructures import Headers

from app.core.enums import PriceImportState, TaskStatus
from app.models.phase2 import CustomerAccount
from app.models.pricing import PriceImport, PriceItem, Product, Service
from app.models.tasks import BackgroundTask
from app.services.price_import import bulk
from app.services.price_import.parser import parse_and_validate
from app.services.price_import.service import PriceImportService
from app.tasks import prices as prices_task
from tests.price_import_helpers import FakeStorage, make_xlsx, product, service

pytestmark = pytest.mark.integration

PARSE_KW = dict(max_rows=100_000, max_uncompressed_size=10**9, max_reported_errors=50)


async def _customer(session):
    c = CustomerAccount(name=f"c-{uuid4().hex[:8]}")
    session.add(c)
    await session.commit()
    return c.id


async def _count(session, model, cid):
    return await session.scalar(
        select(func.count()).select_from(model).where(model.customer_id == cid)
    )


def _upload(content: bytes, name="price.xlsx", ctype: str | None = None):
    return UploadFile(
        file=io.BytesIO(content),
        filename=name,
        headers=Headers({"content-type": ctype}) if ctype else None,
    )


class TestBulk:
    async def test_bulk_uses_few_statements_and_is_idempotent(self, session_factory):
        rows = [product(f"S{i}", f"P{i}", i) for i in range(1500)] + [
            service(f"Svc{i}", i, 10) for i in range(700)
        ]
        valid = parse_and_validate(make_xlsx(rows), **PARSE_KW).valid_rows
        async with session_factory() as s:
            cid = await _customer(s)

        stmts: list[str] = []

        def spy(conn, cursor, statement, *a):
            if statement.lstrip().upper().startswith("INSERT"):
                stmts.append(statement)

        async with session_factory() as s:
            event.listen(s.bind.sync_engine, "before_cursor_execute", spy)
            try:
                async with s.begin():
                    await bulk.bulk_import(s, cid, valid, chunk_size=1000)
            finally:
                event.remove(s.bind.sync_engine, "before_cursor_execute", spy)
        # 2200 строк: пачки по 1000 -> единицы statement'ов, а не 2200+ вставок
        assert 0 < len(stmts) <= 10, len(stmts)
        assert all("ON CONFLICT" in q for q in stmts)

        async with session_factory() as s:
            assert await _count(s, Product, cid) == 1500
            assert await _count(s, Service, cid) == 700
            assert await _count(s, PriceItem, cid) == 2200
            ids_before = set(
                (
                    await s.scalars(
                        select(Product.id).where(Product.customer_id == cid)
                    )
                ).all()
            )

        # повтор с изменённой ценой: те же записи, цена обновилась
        rows[0] = product("S0", "P0 renamed", 999)
        valid2 = parse_and_validate(make_xlsx(rows), **PARSE_KW).valid_rows
        async with session_factory() as s:
            async with s.begin():
                await bulk.bulk_import(s, cid, valid2, chunk_size=1000)
        async with session_factory() as s:
            assert await _count(s, Product, cid) == 1500
            assert await _count(s, PriceItem, cid) == 2200
            ids_after = set(
                (
                    await s.scalars(
                        select(Product.id).where(Product.customer_id == cid)
                    )
                ).all()
            )
            assert ids_before == ids_after
            p = (
                await s.scalars(
                    select(Product).where(
                        Product.customer_id == cid, Product.sku == "S0"
                    )
                )
            ).one()
            assert p.name == "P0 renamed"
            price = (
                await s.scalars(select(PriceItem).where(PriceItem.product_id == p.id))
            ).one()
            assert float(price.price) == 999

    async def test_upsert_is_tenant_aware(self, session_factory):
        async with session_factory() as s:
            a, b = await _customer(s), await _customer(s)
        va = parse_and_validate(
            make_xlsx([product("SAME", "A", 1)]), **PARSE_KW
        ).valid_rows
        vb = parse_and_validate(
            make_xlsx([product("SAME", "B", 2)]), **PARSE_KW
        ).valid_rows
        async with session_factory() as s:
            async with s.begin():
                await bulk.bulk_import(s, a, va, chunk_size=10)
                await bulk.bulk_import(s, b, vb, chunk_size=10)
        async with session_factory() as s:
            pa = (
                await s.scalars(select(Product).where(Product.customer_id == a))
            ).one()
            pb = (
                await s.scalars(select(Product).where(Product.customer_id == b))
            ).one()
            assert pa.id != pb.id and (pa.name, pb.name) == ("A", "B")
            assert await bulk.count_existing(s, a, vb) == (0, 1)
            assert await bulk.count_existing(
                s,
                b,
                parse_and_validate(
                    make_xlsx([product("NEW", "x", 1)]), **PARSE_KW
                ).valid_rows,
            ) == (1, 0)


class TestFlow:
    async def _service(self, session):
        storage = FakeStorage()
        return PriceImportService(session, storage), storage

    async def test_preview_does_not_touch_production_data(self, session_factory):
        async with session_factory() as s:
            cid = await _customer(s)
            svc, storage = await self._service(s)
            # существующий товар -> попадёт в update_rows
            await bulk.bulk_import(
                s,
                cid,
                parse_and_validate(
                    make_xlsx([product("OLD", "old", 1)]), **PARSE_KW
                ).valid_rows,
                chunk_size=10,
            )
            await s.commit()
            rec = await svc.upload(
                customer_id=cid,
                user_id=None,
                file=_upload(
                    make_xlsx(
                        [
                            product("OLD", "old2", 5),
                            product("NEW", "n", 6),
                            service("S", 7),
                        ]
                    )
                ),
            )
            assert (rec.total_rows, rec.new_rows, rec.update_rows, rec.error_rows) == (
                3,
                2,
                1,
                0,
            )
            assert rec.state == PriceImportState.PREVIEWED.value
            # прод-данные не изменены
            assert await _count(s, Product, cid) == 1
            assert await _count(s, Service, cid) == 0
            old = (await s.scalars(select(Product).where(Product.sku == "OLD"))).one()
            assert old.name == "old"
            assert storage.put_calls == 1

    async def test_invalid_file_creates_nothing(self, session_factory):
        async with session_factory() as s:
            cid = await _customer(s)
            svc, storage = await self._service(s)
            for name, blob, status in [
                ("x.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 50, 415),
                ("x.xlsx", b"not a zip", 422),
                ("x.csv", b"a,b", 415),
                ("x.xlsx", make_xlsx([], header=["foo"]), 422),
            ]:
                with pytest.raises(HTTPException) as exc:
                    await svc.upload(
                        customer_id=cid, user_id=None, file=_upload(blob, name)
                    )
                assert exc.value.status_code == status, name
            with pytest.raises(HTTPException) as exc:  # неверный content-type
                await svc.upload(
                    customer_id=cid,
                    user_id=None,
                    file=_upload(make_xlsx([product("A", "n", 1)]), ctype="text/csv"),
                )
            assert exc.value.status_code == 415
            with patch(
                "app.services.price_import.service.settings.PRICING_IMPORT_MAX_FILE_SIZE",
                10,
            ):
                with pytest.raises(HTTPException) as exc:
                    await svc.upload(
                        customer_id=cid,
                        user_id=None,
                        file=_upload(make_xlsx([product("A", "n", 1)])),
                    )
                assert exc.value.status_code == 413
            assert storage.put_calls == 0
            assert await _count(s, PriceImport, cid) == 0

    async def test_file_with_row_errors_cannot_be_confirmed(self, session_factory):
        async with session_factory() as s:
            cid = await _customer(s)
            svc, storage = await self._service(s)
            rec = await svc.upload(
                customer_id=cid,
                user_id=None,
                file=_upload(
                    make_xlsx([product("A", "ok", 1), product("B", "bad", "abc")])
                ),
            )
            assert rec.error_rows == 1
            # невалидный файл в хранилище не попадает
            assert storage.put_calls == 0 and not storage.objects
            assert rec.file_path is None
            assert rec.errors[0]["row"] == 3 and rec.errors[0]["column"] == "price"
            # файл с ошибками не попадает в хранилище
            assert rec.file_path is None and storage.put_calls == 0
            with patch("app.services.price_import.service.import_price_file") as task:
                with pytest.raises(HTTPException) as exc:
                    await svc.confirm(customer_id=cid, import_id=rec.id)
                task.apply_async.assert_not_called()
            assert exc.value.status_code == 409
            assert await _count(s, Product, cid) == 0

    async def test_confirm_enqueues_to_imports_queue_idempotently_and_isolated(
        self, session_factory
    ):
        async with session_factory() as s:
            a, b = await _customer(s), await _customer(s)
            svc, _ = await self._service(s)
            rec = await svc.upload(
                customer_id=a,
                user_id=None,
                file=_upload(make_xlsx([product("A", "n", 1)])),
            )
            with pytest.raises(HTTPException) as exc:  # чужой tenant
                await svc.confirm(customer_id=b, import_id=rec.id)
            assert exc.value.status_code == 404
            with patch("app.services.price_import.service.import_price_file") as task:
                _, t1 = await svc.confirm(customer_id=a, import_id=rec.id)
                _, t2 = await svc.confirm(customer_id=a, import_id=rec.id)
            assert t1 == t2 and task.apply_async.call_count == 1
            assert task.apply_async.call_args.kwargs["queue"] == "imports"
            row = await s.get(BackgroundTask, t1)
            assert row.status == TaskStatus.PENDING.value
            assert await _count(s, Product, a) == 0  # данные ещё не записаны

    async def test_enqueue_failure_reverts_confirmation(self, session_factory):
        async with session_factory() as s:
            cid = await _customer(s)
            svc, _ = await self._service(s)
            rec = await svc.upload(
                customer_id=cid,
                user_id=None,
                file=_upload(make_xlsx([product("A", "n", 1)])),
            )
            with patch("app.services.price_import.service.import_price_file") as task:
                task.apply_async.side_effect = RuntimeError("broker down")
                with pytest.raises(HTTPException) as exc:
                    await svc.confirm(customer_id=cid, import_id=rec.id)
            assert exc.value.status_code == 503
            await s.refresh(rec)
            assert rec.state == PriceImportState.PREVIEWED.value and rec.task_id is None

    async def _confirmed(self, session_factory, rows):
        async with session_factory() as s:
            cid = await _customer(s)
            svc, storage = await self._service(s)
            rec = await svc.upload(
                customer_id=cid, user_id=None, file=_upload(make_xlsx(rows))
            )
            with patch("app.services.price_import.service.import_price_file"):
                _, task_id = await svc.confirm(customer_id=cid, import_id=rec.id)
            return cid, rec.id, task_id, storage

    def _worker_patches(self, session_factory, storage):
        client = MagicMock()
        client.get_bytes = storage.get_bytes
        return (
            patch.object(prices_task, "SessionLocal", session_factory),
            patch.object(prices_task, "get_storage_client", return_value=client),
        )

    async def test_worker_completes_and_redelivery_is_noop(self, session_factory):
        cid, imp, task_id, storage = await self._confirmed(
            session_factory,
            [product("A", "n", 1), product("B", "m", 2), service("S", 3, 15)],
        )
        p1, p2 = self._worker_patches(session_factory, storage)
        with p1, p2:
            res = await prices_task._run_import(
                task_id=task_id, customer_id=str(cid), import_id=str(imp)
            )
            again = await prices_task._run_import(
                task_id=task_id, customer_id=str(cid), import_id=str(imp)
            )
        assert (
            res["status"] == "completed" and res["created"] == 3 and res["updated"] == 0
        )
        assert again["status"] == "completed" and again["already_imported"] is True
        async with session_factory() as s:
            assert await _count(s, Product, cid) == 2
            assert await _count(s, Service, cid) == 1
            assert await _count(s, PriceItem, cid) == 3
            assert (
                await s.get(PriceImport, imp)
            ).state == PriceImportState.COMPLETED.value
            task = await s.get(BackgroundTask, task_id)
            assert task.status == TaskStatus.COMPLETED.value and task.progress == 100

    async def test_worker_failure_rolls_back_everything(self, session_factory):
        cid, imp, task_id, storage = await self._confirmed(
            session_factory, [product("A", "n", 1), service("S", 3)]
        )
        p1, p2 = self._worker_patches(session_factory, storage)

        async def boom(*a, **k):
            raise ValueError("price write failed")

        with p1, p2, patch.object(prices_task, "bulk_import", wraps=bulk.bulk_import):
            # падаем уже ПОСЛЕ upsert товаров и услуг, на записи цен
            with patch.object(bulk, "upsert_prices", boom):
                res = await prices_task._run_import(
                    task_id=task_id, customer_id=str(cid), import_id=str(imp)
                )
        assert res["status"] == "failed"
        async with session_factory() as s:
            assert await _count(s, Product, cid) == 0  # частичного импорта нет
            assert await _count(s, Service, cid) == 0
            assert await _count(s, PriceItem, cid) == 0
            assert (
                await s.get(PriceImport, imp)
            ).state == PriceImportState.FAILED.value
            task = await s.get(BackgroundTask, task_id)
            assert task.status == TaskStatus.FAILED.value and task.error_message

    async def test_worker_fails_when_file_missing_and_retry_confirm_works(
        self, session_factory
    ):
        cid, imp, task_id, storage = await self._confirmed(
            session_factory, [product("A", "n", 1)]
        )
        saved = dict(storage.objects)
        storage.objects.clear()
        p1, p2 = self._worker_patches(session_factory, storage)
        with p1, p2:
            res = await prices_task._run_import(
                task_id=task_id, customer_id=str(cid), import_id=str(imp)
            )
        assert res["status"] == "failed"
        storage.objects.update(saved)
        # повторное подтверждение из failed -> новая задача -> успех
        async with session_factory() as s:
            svc = PriceImportService(s, storage)
            with patch("app.services.price_import.service.import_price_file"):
                _, new_task = await svc.confirm(customer_id=cid, import_id=imp)
        assert new_task != task_id
        with p1, p2:
            res = await prices_task._run_import(
                task_id=new_task, customer_id=str(cid), import_id=str(imp)
            )
            stale = await prices_task._run_import(
                task_id=task_id, customer_id=str(cid), import_id=str(imp)
            )
        assert res["status"] == "completed"
        assert stale["status"] in (
            "cancelled",
            "completed",
        )  # старая доставка не пишет повторно
        async with session_factory() as s:
            assert await _count(s, Product, cid) == 1
