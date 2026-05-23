"""Юнит-тесты построителя ключей объектов с изоляцией по тенанту."""

from uuid import UUID

import pytest

from app.integrations.storage.exceptions import InvalidObjectKeyError
from app.integrations.storage.paths import StorageCategory, build_object_key, customer_prefix

CUSTOMER_ID = UUID("11111111-1111-1111-1111-111111111111")
DOCUMENT_ID = UUID("22222222-2222-2222-2222-222222222222")


def test_build_prices_key() -> None:
    """Ключ для прайс-листа."""
    key = build_object_key(
        CUSTOMER_ID,
        StorageCategory.PRICES,
        "price-list.xlsx",
    )
    assert key == (
        f"customers/{CUSTOMER_ID}/prices/price-list.xlsx"
    )


def test_build_knowledge_key() -> None:
    """Ключ для документа базы знаний."""
    key = build_object_key(
        CUSTOMER_ID,
        StorageCategory.KNOWLEDGE,
        "manual.pdf",
        document_id=DOCUMENT_ID,
    )
    assert key == (
        f"customers/{CUSTOMER_ID}/knowledge/{DOCUMENT_ID}/manual.pdf"
    )


def test_build_exports_key() -> None:
    """Ключ для экспорта."""
    key = build_object_key(
        CUSTOMER_ID,
        StorageCategory.EXPORTS,
        "report.csv",
    )
    assert key == (
        f"customers/{CUSTOMER_ID}/exports/report.csv"
    )


def test_customer_prefix() -> None:
    """Префикс всех объектов тенанта."""
    assert customer_prefix(CUSTOMER_ID) == f"customers/{CUSTOMER_ID}/"


@pytest.mark.parametrize(
    "file_name",
    ["", "  ", "../secret.txt", "bad/name.txt", "bad\\name.txt", "a\x00b"],
)
def test_invalid_file_name_raises(file_name: str) -> None:
    """Недопустимые имена файлов отклоняются."""
    with pytest.raises(InvalidObjectKeyError):
        build_object_key(CUSTOMER_ID, StorageCategory.PRICES, file_name)


def test_knowledge_requires_document_id() -> None:
    """Для knowledge обязателен document_id."""
    with pytest.raises(InvalidObjectKeyError):
        build_object_key(
            CUSTOMER_ID,
            StorageCategory.KNOWLEDGE,
            "doc.pdf",
        )


def test_prices_rejects_document_id() -> None:
    """Для prices document_id не допускается."""
    with pytest.raises(InvalidObjectKeyError):
        build_object_key(
            CUSTOMER_ID,
            StorageCategory.PRICES,
            "price-list.xlsx",
            document_id=DOCUMENT_ID,
        )
