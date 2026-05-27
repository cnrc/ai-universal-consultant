"""
Интеграционные тесты загрузки и чтения файлов в MinIO.

Требуется запущенный MinIO:
  docker compose up -d minio

Запуск:
  cd apps/api && pytest -m integration tests/integrations/storage/test_storage_integration.py
"""

from uuid import uuid4

import pytest

from app.integrations.storage import (
    StorageCategory,
    build_object_key,
    create_storage_client,
)
from app.integrations.storage.s3_client import Boto3S3StorageClient

TEST_PAYLOAD = b"storage-mvp-test"


@pytest.fixture
def storage_client() -> Boto3S3StorageClient:
    """Клиент хранилища; пропускает тест, если MinIO недоступен."""
    client = create_storage_client()
    assert isinstance(client, Boto3S3StorageClient)
    if not client.ping():
        pytest.skip("MinIO недоступен; запустите: docker compose up -d minio")
    return client


@pytest.mark.integration
def test_upload_and_read_roundtrip(storage_client: Boto3S3StorageClient) -> None:
    """Загрузка, чтение и проверка метаданных тестового объекта."""
    storage_client.ensure_bucket()

    customer_id = uuid4()
    object_key = build_object_key(
        customer_id,
        StorageCategory.EXPORTS,
        "integration-test.bin",
    )

    try:
        storage_client.put_bytes(
            object_key,
            TEST_PAYLOAD,
            content_type="application/octet-stream",
        )
        downloaded = storage_client.get_bytes(object_key)
        assert downloaded == TEST_PAYLOAD

        metadata = storage_client.head_object(object_key)
        assert metadata["ContentLength"] == len(TEST_PAYLOAD)
    finally:
        storage_client.delete_object(object_key)
