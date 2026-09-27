"""Интеграция с object storage (S3-совместимое хранилище)."""

from app.integrations.storage.exceptions import (
    InvalidObjectKeyError,
    ObjectNotFoundError,
    StorageError,
)
from app.integrations.storage.factory import create_storage_client, get_storage_client
from app.integrations.storage.paths import (
    StorageCategory,
    build_object_key,
    customer_prefix,
)
from app.integrations.storage.protocol import StorageClient

__all__ = [
    "StorageCategory",
    "StorageClient",
    "StorageError",
    "ObjectNotFoundError",
    "InvalidObjectKeyError",
    "build_object_key",
    "customer_prefix",
    "create_storage_client",
    "get_storage_client",
]
