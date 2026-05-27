"""Протокол клиента объектного хранилища (S3-совместимые бэкенды)."""

from typing import Any, Protocol


class StorageClient(Protocol):
    """Абстракция операций с object storage для сервисов и Celery-задач."""

    @property
    def bucket(self) -> str:
        """Имя bucket, используемого во всех операциях."""

    def ensure_bucket(self) -> None:
        """Создаёт bucket, если его ещё нет. Использовать только при разработке и в тестах."""

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str | None = None,
    ) -> None:
        """Загружает байты по указанному ключу объекта."""

    def get_bytes(self, key: str) -> bytes:
        """Скачивает содержимое объекта."""

    def head_object(self, key: str) -> dict[str, Any]:
        """Возвращает метаданные объекта."""

    def delete_object(self, key: str) -> None:
        """Удаляет один объект."""

    def delete_prefix(self, prefix: str) -> int:
        """Удаляет все объекты с указанным префиксом. Возвращает число удалённых."""
