"""Сетевые сбои S3 должны превращаться в StorageError, а не вылетать наружу.

Раньше методы ловили только ClientError. Ошибка соединения приходит как
botocore.exceptions.EndpointConnectionError (ветка BotoCoreError), поэтому она
проходила сквозь обработчики и маскировала исходную ошибку вызывающего кода —
например, компенсирующую очистку S3 при ошибке коммита БД.
"""

from unittest.mock import patch

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from app.integrations.storage.exceptions import ObjectNotFoundError, StorageError
from app.integrations.storage.s3_client import Boto3S3StorageClient

KEY = "customers/abc/knowledge/def/manual.pdf"


@pytest.fixture
def client() -> Boto3S3StorageClient:
    return Boto3S3StorageClient(
        endpoint="http://storage.invalid:9000",
        access_key="access",
        secret_key="secret",
        bucket="ai-platform",
        region="us-east-1",
        use_ssl=False,
        force_path_style=True,
    )


def _unreachable() -> EndpointConnectionError:
    return EndpointConnectionError(endpoint_url="http://storage.invalid:9000")


def _client_error(code: str, op: str) -> ClientError:
    return ClientError({"Error": {"Code": code}}, op)


def test_put_bytes_wraps_connection_error(client: Boto3S3StorageClient):
    with patch.object(client._client, "put_object", side_effect=_unreachable()):
        with pytest.raises(StorageError, match="Не удалось загрузить объект"):
            client.put_bytes(key=KEY, data=b"payload")


def test_delete_object_wraps_connection_error(client: Boto3S3StorageClient):
    with patch.object(client._client, "delete_object", side_effect=_unreachable()):
        with pytest.raises(StorageError, match="Не удалось удалить объект"):
            client.delete_object(key=KEY)


def test_get_bytes_wraps_connection_error(client: Boto3S3StorageClient):
    with patch.object(client._client, "get_object", side_effect=_unreachable()):
        with pytest.raises(StorageError, match="Не удалось скачать объект"):
            client.get_bytes(key=KEY)


def test_head_object_wraps_connection_error(client: Boto3S3StorageClient):
    with patch.object(client._client, "head_object", side_effect=_unreachable()):
        with pytest.raises(StorageError, match="Не удалось получить метаданные"):
            client.head_object(key=KEY)


def test_ensure_bucket_wraps_connection_error(client: Boto3S3StorageClient):
    with patch.object(client._client, "head_bucket", side_effect=_unreachable()):
        with pytest.raises(StorageError, match="Не удалось проверить bucket"):
            client.ensure_bucket()


def test_delete_prefix_wraps_connection_error(client: Boto3S3StorageClient):
    with patch.object(client._client, "delete_objects", side_effect=_unreachable()):
        with pytest.raises(StorageError, match="Не удалось удалить объекты"):
            client.delete_prefix(prefix="customers/abc/")


def test_ping_returns_false_instead_of_raising(client: Boto3S3StorageClient):
    with patch.object(client._client, "head_bucket", side_effect=_unreachable()):
        assert client.ping() is False


def test_get_bytes_still_reports_missing_object(client: Boto3S3StorageClient):
    with patch.object(
        client._client,
        "get_object",
        side_effect=_client_error("NoSuchKey", "GetObject"),
    ):
        with pytest.raises(ObjectNotFoundError):
            client.get_bytes(key=KEY)


def test_head_object_still_reports_missing_object(client: Boto3S3StorageClient):
    with patch.object(
        client._client, "head_object", side_effect=_client_error("404", "HeadObject")
    ):
        with pytest.raises(ObjectNotFoundError):
            client.head_object(key=KEY)
