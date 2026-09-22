"""
Celery задачи для импорта прайс-листа из Excel/CSV.
"""

import asyncio
import csv
import io
import logging
import ipaddress
import socket
from typing import Optional
from urllib.parse import urlparse
from uuid import UUID

import openpyxl  # type: ignore[import-untyped]
import requests  # type: ignore[import-untyped]
from celery import Task
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.enums import TaskErrorCode, TaskStage, TaskType
from app.repositories.pricing import (
    ProductRepository,
    ServiceRepository,
    PriceItemRepository,
)
from app.tasks.celery_app import app
from app.tasks.tenant_limit import TenantSlotUnavailableError, tenant_slot
from app.tasks.tracker import TaskTracker

logger = logging.getLogger(__name__)


engine = create_async_engine(settings.DATABASE_URL, echo=False)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class DatabaseTask(Task):
    _db: Optional[AsyncSession] = None

    async def get_db(self) -> AsyncSession:
        if self._db is None:
            self._db = AsyncSessionLocal()
        return self._db

    async def close_db(self):
        if self._db is not None:
            await self._db.close()
            self._db = None


def parse_csv(content: bytes) -> list[dict]:
    text_content = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text_content))
    return list(reader)


def parse_excel(content: bytes) -> list[dict]:
    workbook = openpyxl.load_workbook(io.BytesIO(content))
    sheet = workbook.active

    headers = [cell.value for cell in sheet[1]]

    rows = []
    for row in sheet.iter_rows(min_row=2, values_only=True):
        row_dict = {}
        for header, value in zip(headers, row):
            if header:
                row_dict[header] = value
        if any(row_dict.values()):
            rows.append(row_dict)

    return rows


def download_file(url: str) -> bytes:
    parsed = urlparse(url)
    if parsed.scheme not in ("https",):
        raise ValueError("Only HTTPS URLs are allowed for import")

    host = parsed.hostname or ""
    if not host:
        raise ValueError("Invalid URL: no hostname")

    if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1"):
        raise ValueError("Localhost URLs are not allowed for import")

    allowed_hosts = settings.PRICING_IMPORT_ALLOWED_HOSTS
    if not allowed_hosts:
        raise ValueError(
            "Import is disabled: PRICING_IMPORT_ALLOWED_HOSTS is not configured"
        )
    allowed = [h.strip() for h in allowed_hosts.split(",")]
    if host not in allowed:
        raise ValueError(f"Host '{host}' is not in the allowed hosts list")

    try:
        addrinfo = socket.getaddrinfo(host, 80)
    except socket.gaierror:
        raise ValueError(f"Could not resolve host: {host}")

    for entry in addrinfo:
        ip_str = entry[4][0]
        ip = ipaddress.ip_address(ip_str)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            raise ValueError(
                f"Host {host} resolves to private/reserved address: {ip_str}"
            )

    max_size = settings.PRICING_IMPORT_MAX_FILE_SIZE
    response = requests.get(url, stream=True, timeout=30)
    response.raise_for_status()

    chunks = []
    total = 0
    for chunk in response.iter_content(chunk_size=65536):
        total += len(chunk)
        if total > max_size:
            raise ValueError(
                f"File too large: exceeded {max_size} bytes during streaming"
            )
        chunks.append(chunk)

    return b"".join(chunks)


async def import_price_row(
    customer_id: UUID,
    row: dict,
    product_repo: ProductRepository,
    service_repo: ServiceRepository,
    price_repo: PriceItemRepository,
) -> dict:
    row_type = row.get("type", "").lower()
    name = row.get("name", "").strip()
    price_value = row.get("price")
    currency = row.get("currency", "RUB").strip()

    if not name:
        return {"status": "failed", "message": "Missing name"}

    if not price_value:
        return {"status": "failed", "message": "Missing price"}

    try:
        price = float(str(price_value).replace(",", "."))
    except (ValueError, TypeError):
        return {"status": "failed", "message": f"Invalid price: {price_value}"}

    try:
        if row_type == "product":
            sku = row.get("sku", "").strip()
            if not sku:
                return {"status": "failed", "message": "Missing SKU for product"}

            product = await product_repo.upsert(
                customer_id=customer_id,
                sku=sku,
                name=name,
                description=row.get("description"),
                category=row.get("category"),
                unit=row.get("unit"),
            )

            existing_price = await price_repo.get_by_product(product.id, customer_id)
            if existing_price:
                await price_repo.update(
                    existing_price.id,
                    customer_id,
                    price=price,
                    currency=currency,
                )
            else:
                await price_repo.create(
                    customer_id=customer_id,
                    product_id=product.id,
                    price=price,
                    currency=currency,
                )

            return {
                "status": "success",
                "type": "product",
                "sku": sku,
                "name": name,
            }

        elif row_type == "service":
            duration_minutes = row.get("duration_minutes")
            if duration_minutes:
                try:
                    duration_minutes = int(duration_minutes)
                except (ValueError, TypeError):
                    duration_minutes = None

            service = await service_repo.upsert(
                customer_id=customer_id,
                name=name,
                description=row.get("description"),
                category=row.get("category"),
                duration_minutes=duration_minutes,
            )

            existing_price = await price_repo.get_by_service(service.id, customer_id)
            if existing_price:
                await price_repo.update(
                    existing_price.id,
                    customer_id,
                    price=price,
                    currency=currency,
                )
            else:
                await price_repo.create(
                    customer_id=customer_id,
                    service_id=service.id,
                    price=price,
                    currency=currency,
                )

            return {
                "status": "success",
                "type": "service",
                "name": name,
            }

        else:
            return {
                "status": "failed",
                "message": f"Unknown type: {row_type}",
            }

    except Exception as e:
        logger.exception(f"Error importing row: {row}")
        return {"status": "failed", "message": str(e)}


async def _mark_price_import_terminal_failure(
    task_id: str,
    customer_id: str,
    resource_id: str,
) -> None:
    cust_uuid = UUID(customer_id)
    async with AsyncSessionLocal() as session:
        tracker = TaskTracker(
            session=session,
            task_id=task_id,
            type=TaskType.PRICE_IMPORT,
            customer_id=cust_uuid,
            resource_id=resource_id,
        )
        await tracker.ensure_created()
        await tracker.fail(
            code=TaskErrorCode.TENANT_SLOT_UNAVAILABLE,
            message="Превышено число попыток получить слот организации; импорт отменён",
            stage=TaskStage.DOWNLOAD,
        )
        await session.commit()


@app.task(
    bind=True,
    base=DatabaseTask,
    name="app.tasks.prices.import_pricelist",
    time_limit=1200,
    soft_time_limit=1140,
)
def import_pricelist(self, customer_id: str, file_url: str) -> dict:
    async def _process():
        async with tenant_slot(customer_id=customer_id, task=self):
            return await _import()

    async def _import():
        db = await self.get_db()
        customer_uuid = UUID(customer_id)
        tracker = TaskTracker(
            db,
            self.request.id,
            TaskType.PRICE_IMPORT,
            customer_uuid,
            resource_id=file_url,
        )
        await tracker.ensure_created()

        try:
            await tracker.start(TaskStage.DOWNLOAD)

            logger.info(f"Downloading file from {file_url}")
            content = download_file(file_url)
            await tracker.progress(10, TaskStage.PARSE)

            if file_url.lower().endswith(".csv"):
                rows = parse_csv(content)
            elif file_url.lower().endswith((".xlsx", ".xls")):
                rows = parse_excel(content)
            else:
                await tracker.fail(
                    TaskErrorCode.UNSUPPORTED_FORMAT,
                    "Unsupported file format. Use CSV or Excel.",
                )
                await db.commit()
                return {
                    "status": "failed",
                    "message": "Unsupported file format. Use CSV or Excel.",
                }

            product_repo = ProductRepository(db)
            service_repo = ServiceRepository(db)
            price_repo = PriceItemRepository(db)

            results = []
            total = len(rows)
            for idx, row in enumerate(rows, start=1):
                result = await import_price_row(
                    customer_uuid,
                    row,
                    product_repo,
                    service_repo,
                    price_repo,
                )
                result["row"] = idx
                results.append(result)
                if idx % 10 == 0 or idx == total:
                    await tracker.progress(
                        round(idx / total * 100), TaskStage.IMPORT_ROWS
                    )

            success_count = sum(1 for r in results if r.get("status") == "success")
            error_count = len(results) - success_count

            await tracker.complete(TaskStage.IMPORT_ROWS)
            await db.commit()
            return {
                "status": "completed",
                "total": len(results),
                "success": success_count,
                "errors": error_count,
                "details": results,
            }

        except ValueError as ve:
            code = (
                TaskErrorCode.FILE_TOO_LARGE
                if "too large" in str(ve).lower()
                else TaskErrorCode.DOWNLOAD_FAILED
            )
            await tracker.fail(code, str(ve))
            await db.commit()
            return {
                "status": "failed",
                "message": str(ve),
            }

        except Exception as e:
            logger.exception("Error importing pricelist")
            await tracker.fail(TaskErrorCode.UNEXPECTED_ERROR, str(e))
            await db.commit()
            return {
                "status": "failed",
                "message": str(e),
            }

        finally:
            await self.close_db()

    try:
        return asyncio.run(_process())
    except TenantSlotUnavailableError:
        asyncio.run(
            _mark_price_import_terminal_failure(
                task_id=self.request.id,
                customer_id=customer_id,
                resource_id=file_url,
            )
        )
        raise
    except self.MaxRetriesExceededError:
        try:
            asyncio.run(
                _mark_price_import_terminal_failure(
                    task_id=self.request.id,
                    customer_id=customer_id,
                    resource_id=file_url,
                )
            )
        except Exception:
            logger.exception("Не удалось пометить import_pricelist как failed")
        raise
