import asyncio

from celery import shared_task
from sqlalchemy import delete, func, select, text

from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.models.telegram import TelegramProcessedUpdate
from app.services.telegram_connection import retry_pending_webhook_removals

logger = get_logger(__name__)

_BATCH_SIZE = 10_000


async def _cleanup_old_records() -> int:
    ttl_days = settings.TELEGRAM_PROCESSED_UPDATE_TTL_DAYS
    total = 0

    async with SessionLocal() as session:
        while True:
            ids = (
                (
                    await session.execute(
                        select(TelegramProcessedUpdate.id)
                        .where(
                            TelegramProcessedUpdate.processed_at
                            < func.now() - text(f"interval '{ttl_days} days'")
                        )
                        .limit(_BATCH_SIZE)
                    )
                )
                .scalars()
                .all()
            )

            if not ids:
                break

            stmt = delete(TelegramProcessedUpdate).where(
                TelegramProcessedUpdate.id.in_(ids)
            )
            result = await session.execute(stmt)
            await session.commit()

            total += result.rowcount
            logger.info(
                "telegram_processed_update_cleanup_batch",
                deleted=result.rowcount,
                total_so_far=total,
            )

    return total


@shared_task(
    bind=True,
    name="tasks.cleanup_telegram_processed_updates",
    max_retries=3,
    default_retry_delay=600,
    autoretry_for=(Exception,),
)
def cleanup_telegram_processed_updates(self) -> str:
    count = asyncio.run(_cleanup_old_records())
    logger.info(
        "telegram_processed_update_cleanup_done",
        deleted_count=count,
        ttl_days=settings.TELEGRAM_PROCESSED_UPDATE_TTL_DAYS,
    )
    return f"Deleted {count} old telegram_processed_update records"


async def _retry_removals() -> int:
    async with SessionLocal() as session:
        return await retry_pending_webhook_removals(session)


@shared_task(
    bind=True,
    name="tasks.retry_telegram_webhook_removals",
    max_retries=3,
    default_retry_delay=60,
    autoretry_for=(Exception,),
)
def retry_telegram_webhook_removals(self) -> int:
    """Повторно снимает webhook старых ботов по durable-заданиям."""
    processed = asyncio.run(_retry_removals())
    logger.info("telegram_webhook_removals_retry_done", processed=processed)
    return processed
