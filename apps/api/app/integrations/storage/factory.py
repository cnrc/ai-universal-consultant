"""Фабрика экземпляров клиента object storage."""

from functools import lru_cache

from app.core.config import settings
from app.integrations.storage.protocol import StorageClient
from app.integrations.storage.s3_client import Boto3S3StorageClient


def create_storage_client() -> StorageClient:
    """Создаёт клиент хранилища из настроек приложения."""
    if not settings.storage_enabled:
        raise RuntimeError("Object storage не настроен")

    return Boto3S3StorageClient(
        endpoint=settings.STORAGE_ENDPOINT,
        access_key=settings.STORAGE_ACCESS_KEY,
        secret_key=settings.STORAGE_SECRET_KEY,
        bucket=settings.STORAGE_BUCKET,
        region=settings.STORAGE_REGION,
        use_ssl=settings.STORAGE_USE_SSL,
        force_path_style=settings.STORAGE_FORCE_PATH_STYLE,
    )


@lru_cache
def get_storage_client() -> StorageClient:
    """Возвращает singleton клиента хранилища (кэшируется)."""
    return create_storage_client()
