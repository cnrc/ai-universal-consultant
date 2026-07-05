"""
Celery задачи для импорта прайс-листа из Excel/CSV.
"""

import csv
import io
import logging
import ipaddress
from typing import Optional
from urllib.parse import urlparse
from uuid import UUID

import openpyxl  # type: ignore[import-untyped]
import requests  # type: ignore[import-untyped]
from celery import Task
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.repositories.pricing import (
    ProductRepository,
    ServiceRepository,
    PriceItemRepository,
)
from app.tasks.celery_app import app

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
    if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1"):
        raise ValueError("Localhost URLs are not allowed for import")

    allowed_hosts = settings.PRICING_IMPORT_ALLOWED_HOSTS
    if allowed_hosts:
        allowed = [h.strip() for h in allowed_hosts.split(",")]
        if host not in allowed:
            raise ValueError(f"Host '{host}' is not in the allowed hosts list")

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            raise ValueError(f"Private IP address not allowed: {host}")
    except ValueError:
        pass

    max_size = settings.PRICING_IMPORT_MAX_FILE_SIZE
    response = requests.get(url, stream=True, timeout=30)
    response.raise_for_status()

    content_length = response.headers.get("Content-Length")
    if content_length and int(content_length) > max_size:
        raise ValueError(f"File too large: {content_length} bytes (max {max_size})")

    content = response.content
    if len(content) > max_size:
        raise ValueError(f"File too large: {len(content)} bytes (max {max_size})")

    return content  # type: ignore[no-any-return]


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
        return {"status": "error", "message": "Missing name"}

    if not price_value:
        return {"status": "error", "message": "Missing price"}

    try:
        price = float(str(price_value).replace(",", "."))
    except (ValueError, TypeError):
        return {"status": "error", "message": f"Invalid price: {price_value}"}

    try:
        if row_type == "product":
            sku = row.get("sku", "").strip()
            if not sku:
                return {"status": "error", "message": "Missing SKU for product"}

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
                "status": "error",
                "message": f"Unknown type: {row_type}",
            }

    except Exception as e:
        logger.exception(f"Error importing row: {row}")
        return {"status": "error", "message": str(e)}


@app.task(bind=True, base=DatabaseTask, name="app.tasks.prices.import_pricelist")
def import_pricelist(self, customer_id: str, file_url: str) -> dict:
    import asyncio

    async def _import():
        db = await self.get_db()
        try:
            customer_uuid = UUID(customer_id)

            logger.info(f"Downloading file from {file_url}")
            content = download_file(file_url)

            if file_url.lower().endswith(".csv"):
                rows = parse_csv(content)
            elif file_url.lower().endswith((".xlsx", ".xls")):
                rows = parse_excel(content)
            else:
                return {
                    "status": "error",
                    "message": "Unsupported file format. Use CSV or Excel.",
                }

            logger.info(f"Parsed {len(rows)} rows")

            product_repo = ProductRepository(db)
            service_repo = ServiceRepository(db)
            price_repo = PriceItemRepository(db)

            results = []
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

            success_count = sum(1 for r in results if r.get("status") == "success")
            error_count = len(results) - success_count

            return {
                "status": "completed",
                "total": len(results),
                "success": success_count,
                "errors": error_count,
                "details": results,
            }

        except Exception as e:
            logger.exception("Error importing pricelist")
            return {
                "status": "error",
                "message": str(e),
            }
        finally:
            await self.close_db()

    return asyncio.run(_import())
