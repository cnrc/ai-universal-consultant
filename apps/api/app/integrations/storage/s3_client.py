"""S3-совместимый клиент на boto3."""

from __future__ import annotations

from typing import Any

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.integrations.storage.exceptions import ObjectNotFoundError, StorageError


class Boto3S3StorageClient:
    """Клиент object storage на базе boto3."""

    def __init__(
        self,
        *,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        region: str,
        use_ssl: bool,
        force_path_style: bool,
    ) -> None:
        addressing_style = "path" if force_path_style else "auto"
        self._bucket = bucket
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            use_ssl=use_ssl,
            config=Config(
                signature_version="s3v4",
                connect_timeout=3,
                read_timeout=10,
                retries={"max_attempts": 2},
                s3={"addressing_style": addressing_style},
            ),
        )

    @property
    def bucket(self) -> str:
        return self._bucket

    def ensure_bucket(self) -> None:
        """Создаёт bucket при отсутствии (для локальной разработки и тестов)."""
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            if error_code not in ("404", "NoSuchBucket", "NotFound"):
                raise StorageError(f"Не удалось проверить bucket: {exc}") from exc
            try:
                self._client.create_bucket(Bucket=self._bucket)
            except (ClientError, BotoCoreError) as create_exc:
                raise StorageError(
                    f"Не удалось создать bucket {self._bucket!r}: {create_exc}"
                ) from create_exc
        except BotoCoreError as exc:
            raise StorageError(f"Не удалось проверить bucket: {exc}") from exc

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str | None = None,
    ) -> None:
        params: dict = {
            "Bucket": self._bucket,
            "Key": key,
            "Body": data,
        }
        if content_type is not None:
            params["ContentType"] = content_type
        try:
            self._client.put_object(**params)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"Не удалось загрузить объект {key!r}: {exc}") from exc

    def get_bytes(self, key: str) -> bytes:
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            body: bytes = response["Body"].read()
            return body
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            if error_code in ("NoSuchKey", "404"):
                raise ObjectNotFoundError(f"Объект не найден: {key!r}") from exc
            raise StorageError(f"Не удалось скачать объект {key!r}: {exc}") from exc
        except BotoCoreError as exc:
            raise StorageError(f"Не удалось скачать объект {key!r}: {exc}") from exc

    def head_object(self, key: str) -> dict[str, Any]:
        try:
            result: dict[str, Any] = self._client.head_object(
                Bucket=self._bucket, Key=key
            )
            return result
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            if error_code in ("NoSuchKey", "404", "NotFound"):
                raise ObjectNotFoundError(f"Объект не найден: {key!r}") from exc
            raise StorageError(
                f"Не удалось получить метаданные объекта {key!r}: {exc}"
            ) from exc
        except BotoCoreError as exc:
            raise StorageError(
                f"Не удалось получить метаданные объекта {key!r}: {exc}"
            ) from exc

    def delete_object(self, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self._bucket, Key=key)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"Не удалось удалить объект {key!r}: {exc}") from exc

    def delete_prefix(self, prefix: str) -> int:
        """Удаляет все объекты под префиксом (например, при offboarding тенанта)."""
        deleted = 0
        paginator = self._client.get_paginator("list_objects_v2")
        try:
            for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
                contents = page.get("Contents", [])
                if not contents:
                    continue
                objects = [{"Key": item["Key"]} for item in contents]
                self._client.delete_objects(
                    Bucket=self._bucket,
                    Delete={"Objects": objects},
                )
                deleted += len(objects)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(
                f"Не удалось удалить объекты с префиксом {prefix!r}: {exc}"
            ) from exc
        return deleted

    def ping(self) -> bool:
        """Возвращает True, если endpoint хранилища доступен."""
        try:
            self._client.head_bucket(Bucket=self._bucket)
            return True
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            # Bucket может отсутствовать — хранилище доступно, создадим в ensure_bucket
            if error_code in ("404", "NoSuchBucket", "NotFound"):
                return True
            return False
        except (OSError, BotoCoreError):
            return False
