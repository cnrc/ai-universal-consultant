"""Синглтон AsyncEngine для всего приложения."""
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from app.core.config import settings

_VALID_SCHEME = "postgresql+asyncpg://"


def _create_engine() -> AsyncEngine:
    url = settings.DATABASE_URL
    if not url or not url.startswith(_VALID_SCHEME):
        raise ValueError(
            f"DATABASE_URL должен начинаться с '{_VALID_SCHEME}'. "
            f"Получено: {url!r}"
        )
    return create_async_engine(
        url,
        pool_pre_ping=True,
        # pool_size и max_overflow используют значения по умолчанию (5 и 10)
    )


engine: AsyncEngine = _create_engine()
