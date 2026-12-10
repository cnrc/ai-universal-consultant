"""Общие хелперы тестов импорта прайса: сборка .xlsx и фейковое хранилище."""

import io
from typing import Any, Sequence

import openpyxl  # type: ignore[import-untyped]

from app.integrations.storage.exceptions import ObjectNotFoundError
from app.services.price_import.parser import TEMPLATE_COLUMNS


def make_xlsx(
    rows: Sequence[Sequence[Any]],
    header: Sequence[str] | None = TEMPLATE_COLUMNS,
) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    if header is not None:
        ws.append(list(header))
    for row in rows:
        ws.append(list(row))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def product(sku, name, price, **kw):
    return [
        "product",
        sku,
        name,
        kw.get("description"),
        kw.get("category"),
        kw.get("unit"),
        None,
        price,
        kw.get("currency"),
    ]


def service(name, price, duration=None, **kw):
    return [
        "service",
        None,
        name,
        kw.get("description"),
        kw.get("category"),
        None,
        duration,
        price,
        kw.get("currency"),
    ]


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.put_calls = 0

    def put_bytes(self, key, data, *, content_type=None):
        self.put_calls += 1
        self.objects[key] = data

    def get_bytes(self, key):
        try:
            return self.objects[key]
        except KeyError:
            raise ObjectNotFoundError(key) from None

    def delete_object(self, key):
        self.objects.pop(key, None)
