"""Централизованное построение ключей объектов с изоляцией по тенанту."""

from enum import Enum
from uuid import UUID

from app.integrations.storage.exceptions import InvalidObjectKeyError

# Префикс корневого каталога всех файлов клиентов
_CUSTOMERS_PREFIX = "customers"
# Запрещённые последовательности в имени файла
_INVALID_FILE_NAME_CHARS = ("/", "\\", "..")

PARSED_ARTIFACT_SUFFIX = ".parsed.txt"


class StorageCategory(str, Enum):
    """Категории файлов внутри префикса тенанта."""

    PRICES = "prices"
    KNOWLEDGE = "knowledge"
    EXPORTS = "exports"


def _validate_file_name(file_name: str) -> str:
    """Проверяет и нормализует имя файла."""
    normalized = file_name.strip()
    if not normalized:
        raise InvalidObjectKeyError("Имя файла не может быть пустым")

    for invalid in _INVALID_FILE_NAME_CHARS:
        if invalid in normalized:
            raise InvalidObjectKeyError(
                f"Имя файла содержит недопустимую последовательность: {invalid!r}"
            )

    if any(ord(ch) < 32 for ch in normalized):
        raise InvalidObjectKeyError("Имя файла не должно содержать управляющие символы")

    return normalized


def build_object_key(
    customer_id: UUID,
    category: StorageCategory,
    file_name: str,
    *,
    document_id: UUID | None = None,
) -> str:
    """
    Формирует ключ объекта S3 с привязкой к тенанту.

    Схемы путей:
    - customers/{customer_id}/prices/{file_name}
    - customers/{customer_id}/knowledge/{document_id}/{file_name}
    - customers/{customer_id}/exports/{file_name}
    """
    safe_name = _validate_file_name(file_name)
    customer_segment = str(customer_id)

    if category == StorageCategory.KNOWLEDGE:
        if document_id is None:
            raise InvalidObjectKeyError(
                "Для категории knowledge обязателен document_id"
            )
        return (
            f"{_CUSTOMERS_PREFIX}/{customer_segment}/"
            f"{category.value}/{document_id}/{safe_name}"
        )

    if document_id is not None:
        raise InvalidObjectKeyError(
            f"Для категории {category.value} нельзя указывать document_id"
        )

    return f"{_CUSTOMERS_PREFIX}/{customer_segment}/{category.value}/{safe_name}"


def customer_prefix(customer_id: UUID) -> str:
    """Возвращает префикс ключей для всех файлов тенанта."""
    return f"{_CUSTOMERS_PREFIX}/{customer_id}/"
