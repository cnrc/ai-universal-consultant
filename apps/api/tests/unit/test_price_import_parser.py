"""Парсер и валидатор .xlsx прайса: формат, ошибки «строка + колонка»."""

import io
import zipfile

import pytest

from app.core.enums import PriceImportErrorCode as Code
from app.services.price_import.parser import (
    PriceImportFileError,
    parse_and_validate,
)
from tests.price_import_helpers import make_xlsx, product, service

KW = dict(max_rows=1000, max_uncompressed_size=10**8, max_reported_errors=50)


def run(content, **over):
    return parse_and_validate(content, **{**KW, **over})


def test_valid_file_parsed_with_defaults_and_normalization():
    res = run(
        make_xlsx(
            [
                product("A1", "Товар", "1 234,5", unit="шт"),
                service("Стрижка", 500, 30, currency="usd"),
                [None] * 9,  # пустая строка пропускается
            ]
        )
    )
    assert res.total_rows == 2 and res.error_rows == 0
    p, s = res.valid_rows
    assert str(p.price) == "1234.50" and p.currency == "RUB" and p.unit == "шт"
    assert s.currency == "USD" and s.duration_minutes == 30 and s.sku is None


def test_numeric_sku_has_no_trailing_zero():
    res = run(make_xlsx([product(12345, "Товар", 1)]))
    assert res.valid_rows[0].sku == "12345"


def test_errors_contain_row_and_column_with_excel_numbering():
    res = run(
        make_xlsx(
            [
                product("A1", "ok", 1),  # строка 2
                ["foo", None, "X", None, None, None, None, "abc", None],  # 3
                product(None, "Без sku", 5),  # 4
                service("Y", 1, "3.5"),  # 5
            ]
        )
    )
    got = {(e.row, e.column, e.code) for e in res.errors}
    assert (3, "type", Code.UNKNOWN_ROW_TYPE) in got
    assert (3, "price", Code.INVALID_PRICE) in got
    assert (4, "sku", Code.MISSING_FIELD) in got
    assert (5, "duration_minutes", Code.INVALID_VALUE) in got
    assert res.error_rows == 3 and len(res.valid_rows) == 1


def test_duplicate_keys_flagged_on_later_row():
    res = run(make_xlsx([product("A", "1", 1), product("A", "2", 2)]))
    (err,) = res.errors
    assert (err.row, err.column, err.code) == (3, "sku", Code.DUPLICATE_KEY)
    assert "2" in err.message


@pytest.mark.parametrize(
    "price,ok",
    [
        (0, True),
        ("10,99", True),
        (19.99, True),
        (-1, False),
        ("1e3x", False),
        (1.005, False),
        (10**11, False),
        (float("inf"), False),
    ],
)
def test_price_rules(price, ok):
    res = run(make_xlsx([product("A", "n", price)]))
    assert (res.error_rows == 0) is ok


def test_missing_required_column_is_file_error_with_column():
    content = make_xlsx([["p", 1]], header=["name", "foo"])
    with pytest.raises(PriceImportFileError) as exc:
        run(content)
    cols = {(e.row, e.column) for e in exc.value.errors}
    assert cols == {(1, "type"), (1, "price")}


def test_extra_columns_ignored_and_reported():
    header = ["type", "name", "price", "Comment"]
    res = run(make_xlsx([["product", "n", 1, "x"]], header=header))
    # sku нужен для product, но колонки нет вовсе -> ошибка строки, не файла
    assert res.ignored_columns == ["comment"]
    assert res.errors[0].column == "sku"


def test_error_report_truncated_but_counted():
    rows = [["foo", None, "n", None, None, None, None, 1, None]] * 30
    res = run(make_xlsx(rows), max_reported_errors=5)
    assert len(res.errors) == 5 and res.errors_truncated and res.error_rows == 30


def test_legacy_xls_rejected_with_hint():
    with pytest.raises(PriceImportFileError) as exc:
        run(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 100)
    assert exc.value.code == Code.UNSUPPORTED_FORMAT and ".xls" in exc.value.message


@pytest.mark.parametrize("blob", [b"hello,world\n1,2", b"PK\x03\x04garbage", b""])
def test_garbage_rejected(blob):
    with pytest.raises(PriceImportFileError):
        run(blob)


def test_zip_without_workbook_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.txt", "x")
    with pytest.raises(PriceImportFileError) as exc:
        run(buf.getvalue())
    assert exc.value.code == Code.INVALID_FILE


def test_uncompressed_size_limit_blocks_zip_bomb():
    with pytest.raises(PriceImportFileError) as exc:
        run(make_xlsx([product("A", "n", 1)]), max_uncompressed_size=100)
    assert exc.value.code == Code.FILE_TOO_LARGE


def test_row_limit():
    rows = [product(f"S{i}", "n", 1) for i in range(5)]
    with pytest.raises(PriceImportFileError) as exc:
        run(make_xlsx(rows), max_rows=3)
    assert exc.value.code == Code.TOO_MANY_ROWS


def test_header_only_is_empty_file():
    with pytest.raises(PriceImportFileError) as exc:
        run(make_xlsx([]))
    assert exc.value.code == Code.EMPTY_FILE
