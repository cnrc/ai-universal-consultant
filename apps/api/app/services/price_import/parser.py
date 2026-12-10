"""Разбор и валидация .xlsx прайс-листа.

Модуль не знает ни про БД, ни про HTTP: на входе байты файла, на выходе
типизированные строки и список ошибок «строка + колонка». Это позволяет
вызывать его и из API (preview), и из Celery-задачи (повторная валидация
перед записью), получая одинаковый результат.

Формат шаблона (первая строка — заголовки, регистр не важен)::

    type | sku | name | description | category | unit | duration_minutes | price | currency

Обязательные колонки: ``type``, ``name``, ``price``. ``sku`` обязателен для
строк ``type=product``; ``currency`` по умолчанию RUB. Лишние колонки
игнорируются. Номера строк в ошибках совпадают с номерами строк в Excel.
"""

from __future__ import annotations

import io
import math
import re
import zipfile
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Iterable, Optional

import openpyxl  # type: ignore[import-untyped]

from app.core.enums import PriceImportErrorCode as Code

TEMPLATE_COLUMNS: tuple[str, ...] = (
    "type",
    "sku",
    "name",
    "description",
    "category",
    "unit",
    "duration_minutes",
    "price",
    "currency",
)
REQUIRED_COLUMNS: tuple[str, ...] = ("type", "name", "price")

ROW_TYPE_PRODUCT = "product"
ROW_TYPE_SERVICE = "service"

DEFAULT_CURRENCY = "RUB"

# Совпадает с Numeric(12, 2) в price_item.price.
_MAX_PRICE = Decimal("9999999999.99")
_CENT = Decimal("0.01")
_PRICE_ROUNDING_TOLERANCE = Decimal("0.000001")

_MAX_LEN = {"sku": 100, "name": 255, "category": 100, "unit": 50}
_MAX_DURATION_MINUTES = 2_147_483_647  # Integer в PostgreSQL

_ZIP_MAGIC = b"PK\x03\x04"
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # legacy .xls
_CURRENCY_RE = re.compile(r"^[A-Za-z]{3}$")


@dataclass(frozen=True)
class RowError:
    """Ошибка конкретной ячейки. ``row`` — номер строки в Excel (1 = заголовок)."""

    row: int
    column: Optional[str]
    code: Code
    message: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "row": self.row,
            "column": self.column,
            "code": self.code.value,
            "message": self.message,
        }


class PriceImportFileError(Exception):
    """Файл непригоден целиком (не .xlsx, повреждён, нет нужных колонок...)."""

    def __init__(
        self,
        code: Code,
        message: str,
        *,
        errors: Optional[list[RowError]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.errors = errors or []


@dataclass(frozen=True)
class RawRow:
    row_number: int
    values: dict[str, Any]


@dataclass(frozen=True)
class ParsedSheet:
    rows: list[RawRow]
    ignored_columns: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ValidRow:
    row_number: int
    type: str
    sku: Optional[str]
    name: str
    description: Optional[str]
    category: Optional[str]
    unit: Optional[str]
    duration_minutes: Optional[int]
    price: Decimal
    currency: str

    @property
    def key(self) -> str:
        """Бизнес-ключ записи внутри тенанта: sku для товара, name для услуги."""
        if self.type == ROW_TYPE_PRODUCT:
            assert self.sku is not None
            return self.sku
        return self.name


@dataclass(frozen=True)
class ValidationResult:
    """Итог валидации.

    ``errors`` обрезан до ``max_reported_errors``; ``error_rows`` — реальное
    число строк с ошибками по всему файлу, ``errors_truncated`` — были ли
    отброшены ошибки сверх лимита.
    """

    total_rows: int
    valid_rows: list[ValidRow]
    errors: list[RowError]
    error_rows: int
    errors_truncated: bool
    ignored_columns: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Проверка контейнера файла
# ---------------------------------------------------------------------------


def check_xlsx_container(content: bytes, *, max_uncompressed_size: int) -> None:
    """Проверить, что байты — действительно .xlsx (zip c OOXML-частями).

    Расширению и Content-Type из запроса доверять нельзя, поэтому смотрим на
    сигнатуру и структуру архива. Суммарный распакованный размер ограничен —
    иначе маленький zip может раздуться в гигабайты (zip-бомба).
    """
    if content.startswith(_OLE2_MAGIC):
        raise PriceImportFileError(
            Code.UNSUPPORTED_FORMAT,
            "Формат .xls (Excel 97–2003) не поддерживается. "
            "Сохраните файл как .xlsx и загрузите снова.",
        )
    if not content.startswith(_ZIP_MAGIC):
        raise PriceImportFileError(
            Code.INVALID_FILE,
            "Файл повреждён или не является книгой Excel (.xlsx).",
        )
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            infos = archive.infolist()
            names = {info.filename for info in infos}
            if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                raise PriceImportFileError(
                    Code.INVALID_FILE,
                    "Файл не похож на книгу Excel (.xlsx): нет обязательных частей.",
                )
            if sum(info.file_size for info in infos) > max_uncompressed_size:
                raise PriceImportFileError(
                    Code.FILE_TOO_LARGE,
                    "Распакованное содержимое файла слишком велико.",
                )
            content_types = archive.read("[Content_Types].xml")
    except zipfile.BadZipFile as exc:
        raise PriceImportFileError(
            Code.INVALID_FILE, "Файл повреждён: архив .xlsx не читается."
        ) from exc

    if b"macroEnabled" in content_types or "xl/vbaProject.bin" in names:
        raise PriceImportFileError(
            Code.UNSUPPORTED_FORMAT,
            "Файлы с макросами (.xlsm) не поддерживаются. Загрузите обычный .xlsx.",
        )


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def parse_xlsx(
    content: bytes,
    *,
    max_rows: int,
    max_uncompressed_size: int,
) -> ParsedSheet:
    """Прочитать активный лист: заголовки + непустые строки данных.

    Пустые строки пропускаются, но номера строк остаются «экселевскими».
    """
    check_xlsx_container(content, max_uncompressed_size=max_uncompressed_size)

    try:
        workbook = openpyxl.load_workbook(
            io.BytesIO(content), read_only=True, data_only=True
        )
    except Exception as exc:  # openpyxl бросает много разных типов
        raise PriceImportFileError(
            Code.INVALID_FILE,
            "Не удалось прочитать файл как книгу Excel (.xlsx).",
        ) from exc

    try:
        sheet = workbook.active
        if sheet is None:
            raise PriceImportFileError(Code.EMPTY_FILE, "В книге нет листов.")

        rows_iter = sheet.iter_rows(values_only=True)
        try:
            header_cells = next(rows_iter)
        except StopIteration:
            raise PriceImportFileError(Code.EMPTY_FILE, "Файл пуст.") from None

        columns = _read_header(header_cells)

        rows: list[RawRow] = []
        for row_number, cells in enumerate(rows_iter, start=2):
            values = {
                name: cells[idx] if idx < len(cells) else None
                for idx, name in columns.items()
            }
            if all(_is_blank(v) for v in values.values()):
                continue
            if len(rows) >= max_rows:
                raise PriceImportFileError(
                    Code.TOO_MANY_ROWS,
                    f"В файле больше {max_rows} строк данных — разбейте его на части.",
                )
            rows.append(RawRow(row_number=row_number, values=values))
    except PriceImportFileError:
        raise
    except Exception as exc:
        raise PriceImportFileError(
            Code.INVALID_FILE, "Не удалось прочитать содержимое листа."
        ) from exc
    finally:
        workbook.close()

    if not rows:
        raise PriceImportFileError(Code.EMPTY_FILE, "В файле нет строк с данными.")

    ignored = sorted(
        {
            str(cell).strip().lower()
            for cell in header_cells
            if not _is_blank(cell) and str(cell).strip().lower() not in TEMPLATE_COLUMNS
        }
    )
    return ParsedSheet(rows=rows, ignored_columns=ignored)


def _read_header(header_cells: Iterable[Any]) -> dict[int, str]:
    """Индекс колонки -> имя из шаблона. Бросает файловую ошибку при проблемах."""
    columns: dict[int, str] = {}
    seen: dict[str, int] = {}
    errors: list[RowError] = []

    for idx, cell in enumerate(header_cells):
        if _is_blank(cell):
            continue
        name = str(cell).strip().lower()
        if name not in TEMPLATE_COLUMNS:
            continue  # лишняя колонка — игнорируем
        if name in seen:
            errors.append(
                RowError(
                    1,
                    name,
                    Code.DUPLICATE_COLUMN,
                    f"Колонка «{name}» указана в заголовке дважды.",
                )
            )
            continue
        seen[name] = idx
        columns[idx] = name

    for required in REQUIRED_COLUMNS:
        if required not in seen:
            errors.append(
                RowError(
                    1,
                    required,
                    Code.MISSING_COLUMN,
                    f"В заголовке нет обязательной колонки «{required}».",
                )
            )

    if errors:
        code = errors[0].code
        raise PriceImportFileError(
            code,
            "Заголовок файла не соответствует шаблону.",
            errors=errors,
        )
    return columns


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _as_text(value: Any) -> Optional[str]:
    """Ячейка -> строка без пробелов по краям; пустое -> None."""
    if value is None:
        return None
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        value = int(value)  # артикул 12345 не должен превращаться в «12345.0»
    text = str(value).strip()
    return text or None


def _parse_price(value: Any) -> Decimal:
    """Ячейка -> Decimal с 2 знаками. ValueError с текстом для пользователя."""
    if isinstance(value, bool):
        raise ValueError("Цена должна быть числом.")
    if isinstance(value, (int, float, Decimal)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Цена должна быть конечным числом.")
        number = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    else:
        text = str(value).strip().replace("\u00a0", "").replace(" ", "")
        text = text.replace(",", ".")
        try:
            number = Decimal(text)
        except InvalidOperation:
            raise ValueError(f"Цена «{value}» не является числом.") from None
    if not number.is_finite():
        raise ValueError("Цена должна быть конечным числом.")
    if number < 0:
        raise ValueError("Цена не может быть отрицательной.")

    rounded = number.quantize(_CENT, rounding=ROUND_HALF_UP)
    if abs(number - rounded) > _PRICE_ROUNDING_TOLERANCE:
        raise ValueError("Цена должна иметь не более двух знаков после запятой.")
    if rounded > _MAX_PRICE:
        raise ValueError("Цена слишком велика.")
    return rounded


def _parse_duration(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("Длительность должна быть целым числом минут.")
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError("Длительность должна быть целым числом минут.")
        number = int(value)
    elif isinstance(value, int):
        number = value
    else:
        text = str(value).strip()
        if not re.fullmatch(r"-?\d+", text):
            raise ValueError("Длительность должна быть целым числом минут.")
        number = int(text)
    if number < 0:
        raise ValueError("Длительность не может быть отрицательной.")
    if number > _MAX_DURATION_MINUTES:
        raise ValueError("Длительность слишком велика.")
    return number


def validate_rows(sheet: ParsedSheet, *, max_reported_errors: int) -> ValidationResult:
    """Проверить все строки. Все найденные ошибки считаются, хранится не более
    ``max_reported_errors`` (чтобы ответ и JSONB не раздувались на мусорном файле)."""
    valid: list[ValidRow] = []
    errors: list[RowError] = []
    reported = 0
    error_rows = 0
    first_seen: dict[tuple[str, str], int] = {}

    def add(errs: list[RowError]) -> None:
        nonlocal reported
        for err in errs:
            if reported < max_reported_errors:
                errors.append(err)
            reported += 1

    for raw in sheet.rows:
        row_errors, row = _validate_row(raw)
        if row is not None:
            dup_key = (row.type, row.key)
            first_row = first_seen.get(dup_key)
            if first_row is not None:
                column = "sku" if row.type == ROW_TYPE_PRODUCT else "name"
                row_errors.append(
                    RowError(
                        raw.row_number,
                        column,
                        Code.DUPLICATE_KEY,
                        f"Значение «{row.key}» уже встречалось в строке {first_row}.",
                    )
                )
                row = None
            else:
                first_seen[dup_key] = raw.row_number
        if row_errors:
            error_rows += 1
            add(row_errors)
        elif row is not None:
            valid.append(row)

    return ValidationResult(
        total_rows=len(sheet.rows),
        valid_rows=valid,
        errors=errors,
        error_rows=error_rows,
        errors_truncated=reported > len(errors),
        ignored_columns=sheet.ignored_columns,
    )


def _validate_row(raw: RawRow) -> tuple[list[RowError], Optional[ValidRow]]:
    n = raw.row_number
    v = raw.values
    errs: list[RowError] = []

    def err(column: str, code: Code, message: str) -> None:
        errs.append(RowError(n, column, code, message))

    # type
    row_type = (_as_text(v.get("type")) or "").lower()
    if not row_type:
        err("type", Code.MISSING_FIELD, "Не указан тип (product или service).")
    elif row_type not in (ROW_TYPE_PRODUCT, ROW_TYPE_SERVICE):
        err(
            "type",
            Code.UNKNOWN_ROW_TYPE,
            f"Неизвестный тип «{row_type}»: допустимо product или service.",
        )

    # name
    name = _as_text(v.get("name"))
    if name is None:
        err("name", Code.MISSING_FIELD, "Не указано название.")

    # sku
    sku = _as_text(v.get("sku"))
    if row_type == ROW_TYPE_PRODUCT and sku is None:
        err("sku", Code.MISSING_FIELD, "Для товара обязателен артикул (sku).")

    # длины текстовых полей
    texts: dict[str, Optional[str]] = {
        "sku": sku,
        "name": name,
        "category": _as_text(v.get("category")),
        "unit": _as_text(v.get("unit")),
    }
    for column, value in texts.items():
        limit = _MAX_LEN[column]
        if value is not None and len(value) > limit:
            err(
                column,
                Code.VALUE_TOO_LONG,
                f"Значение длиннее {limit} символов.",
            )
    description = _as_text(v.get("description"))

    # duration_minutes — только у услуг
    duration: Optional[int] = None
    if row_type == ROW_TYPE_SERVICE and not _is_blank(v.get("duration_minutes")):
        try:
            duration = _parse_duration(v["duration_minutes"])
        except ValueError as exc:
            err("duration_minutes", Code.INVALID_VALUE, str(exc))

    # price
    price: Optional[Decimal] = None
    if _is_blank(v.get("price")):
        err("price", Code.MISSING_FIELD, "Не указана цена.")
    else:
        try:
            price = _parse_price(v["price"])
        except ValueError as exc:
            err("price", Code.INVALID_PRICE, str(exc))

    # currency
    currency_raw = _as_text(v.get("currency"))
    currency = DEFAULT_CURRENCY
    if currency_raw is not None:
        if _CURRENCY_RE.match(currency_raw):
            currency = currency_raw.upper()
        else:
            err(
                "currency",
                Code.INVALID_VALUE,
                "Валюта — трёхбуквенный код (например RUB, USD, EUR).",
            )

    if errs:
        return errs, None

    assert name is not None and price is not None
    is_product = row_type == ROW_TYPE_PRODUCT
    return [], ValidRow(
        row_number=n,
        type=row_type,
        sku=sku if is_product else None,
        name=name,
        description=description,
        category=texts["category"],
        unit=texts["unit"] if is_product else None,
        duration_minutes=None if is_product else duration,
        price=price,
        currency=currency,
    )


def parse_and_validate(
    content: bytes,
    *,
    max_rows: int,
    max_uncompressed_size: int,
    max_reported_errors: int,
) -> ValidationResult:
    sheet = parse_xlsx(
        content, max_rows=max_rows, max_uncompressed_size=max_uncompressed_size
    )
    return validate_rows(sheet, max_reported_errors=max_reported_errors)
