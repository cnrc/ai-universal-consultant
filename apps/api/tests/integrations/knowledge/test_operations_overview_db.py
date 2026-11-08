"""История центра задач на реальной БД: окно 7 дней и лимит применяются в SQL."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.core.enums import DocumentStatus
from app.models.phase2 import CustomerAccount, KnowledgeDocument
from app.models.tasks import BackgroundTask
from app.services.operations import HISTORY_DAYS, OperationsService

NOW = datetime.now(timezone.utc)


def _doc(customer_id, name, status, *, age_days, finished=True):
    when = NOW - timedelta(days=age_days)
    return KnowledgeDocument(
        id=uuid4(),
        customer_id=customer_id,
        file_name=name,
        file_path=f"customers/{customer_id}/knowledge/{name}",
        status=status,
        progress=100 if status == DocumentStatus.READY else 50,
        chunk_count=3,
        embedded_chunk_count=3,
        finished_at=when if finished else None,
        updated_at=when,
        error_code="embedding_failed" if status == DocumentStatus.FAILED else None,
    )


def _task(customer_id, status, *, age_days):
    when = NOW - timedelta(days=age_days)
    return BackgroundTask(
        id=str(uuid4()),
        type="price_import",
        customer_id=customer_id,
        resource_id="https://s3.example.com/p.xlsx?X-Amz-Signature=SECRET",
        status=status,
        progress=100 if status == "completed" else 40,
        created_at=when,
        updated_at=when,
        finished_at=when if status in ("completed", "failed") else None,
    )


@pytest.mark.integration
async def test_old_failed_documents_and_tasks_leave_history(session_factory):
    customer_id = uuid4()
    async with session_factory() as s:
        s.add(CustomerAccount(id=customer_id, name=f"org-{customer_id}"))
        await s.flush()
        s.add_all(
            [
                _doc(
                    customer_id, "fresh-failed.pdf", DocumentStatus.FAILED, age_days=1
                ),
                # раньше упавшие документы выбирались без ограничения по времени
                _doc(
                    customer_id,
                    "old-failed.pdf",
                    DocumentStatus.FAILED,
                    age_days=HISTORY_DAYS + 3,
                ),
                # у упавшего finished_at может быть пуст: тогда окно по updated_at
                _doc(
                    customer_id,
                    "old-failed-no-finish.pdf",
                    DocumentStatus.FAILED,
                    age_days=30,
                    finished=False,
                ),
                _doc(
                    customer_id,
                    "in-flight.pdf",
                    DocumentStatus.EMBEDDING,
                    age_days=0,
                    finished=False,
                ),
                _task(customer_id, "completed", age_days=2),
                _task(customer_id, "failed", age_days=HISTORY_DAYS + 5),
                _task(customer_id, "processing", age_days=0),
            ]
        )
        await s.commit()

    async with session_factory() as s:
        out = await OperationsService(s).overview(customer_id)

    assert sorted(o.title for o in out.recent if o.kind == "document_indexing") == [
        "fresh-failed.pdf"
    ]
    assert [o.status for o in out.recent if o.kind == "price_import"] == ["completed"]
    assert {o.title for o in out.active if o.kind == "document_indexing"} == {
        "in-flight.pdf"
    }
    assert len([o for o in out.active if o.kind == "price_import"]) == 1
    assert "SECRET" not in out.model_dump_json()


@pytest.mark.integration
async def test_recent_limit_returns_newest_first(session_factory):
    customer_id = uuid4()
    async with session_factory() as s:
        s.add(CustomerAccount(id=customer_id, name=f"org-{customer_id}"))
        await s.flush()
        # age_days в часах: i-й документ завершён i часов назад
        for i in range(30):
            d = _doc(customer_id, f"d{i:02d}.pdf", DocumentStatus.READY, age_days=0)
            d.finished_at = NOW - timedelta(hours=i)
            d.updated_at = d.finished_at
            s.add(d)
        await s.commit()

    async with session_factory() as s:
        out = await OperationsService(s).overview(customer_id, recent_limit=5)

    assert [o.title for o in out.recent] == [f"d{i:02d}.pdf" for i in range(5)]
