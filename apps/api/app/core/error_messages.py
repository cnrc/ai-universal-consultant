"""Безопасные для пользователя тексты ошибок фоновых операций.

В БД (``knowledge_document.error_message``, ``background_task.error_message``)
попадает сырой текст исключений: он может содержать ссылки с подписью
(presigned URL), DSN, токены API и внутренние пути. В админ-панель такой текст
отдавать нельзя, поэтому API показывает человекочитаемое описание по коду
ошибки, а сырой текст остаётся только в БД и логах.

Для узкого набора кодов, где текст формирует сам код приложения
(валидация строк прайса и т. п.), к описанию добавляется деталь —
после маскирования секретов и обрезки.
"""

import re

_MAX_DETAIL_LEN = 160
_REDACTED = "[скрыто]"

# Порядок важен: сначала целые URL/DSN, затем пары «ключ=значение», затем
# длинные непрозрачные строки.
_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b[a-z][a-z0-9+.\-]*://\S+", re.IGNORECASE), "[ссылка скрыта]"),
    (
        re.compile(r"\bbearer\s+[A-Za-z0-9._~+/=\-]+", re.IGNORECASE),
        f"Bearer {_REDACTED}",
    ),
    (
        re.compile(
            r"\b(api[_\-]?key|access[_\-]?key|secret[_\-]?key|secret|token|password|"
            r"passwd|authorization|signature|x-amz-[a-z\-]+)\b\s*[=:]\s*\S+",
            re.IGNORECASE,
        ),
        rf"\1={_REDACTED}",
    ),
    (re.compile(r"\b(?:sk|pk|rk|ghp|xox[a-z])[_\-][A-Za-z0-9_\-]{8,}"), _REDACTED),
    # Длинные base64/hex-подобные строки (ключи, подписи). Дефис не входит
    # в класс, чтобы не маскировать обычные UUID.
    (re.compile(r"[A-Za-z0-9+/_]{32,}={0,2}"), _REDACTED),
)

_FRIENDLY: dict[str, str] = {
    "download_failed": "Не удалось получить файл из хранилища.",
    "parse_error": (
        "Не удалось извлечь текст из файла. Возможно, файл повреждён "
        "или имеет неподдерживаемую структуру."
    ),
    "chunk_error": "Не удалось разбить извлечённый текст на фрагменты.",
    "embedding_failed": (
        "Не удалось получить векторные представления фрагментов. "
        "Сервис эмбеддингов недоступен или вернул ошибку."
    ),
    "index_error": "Не удалось завершить индексацию: не все фрагменты получили векторы.",
    "unsupported_format": "Формат файла не поддерживается.",
    "file_too_large": "Файл превышает допустимый размер.",
    "document_not_found": "Документ не найден.",
    "unknown_row_type": "В файле есть строки неизвестного типа.",
    "missing_field": "В файле не хватает обязательных полей.",
    "invalid_price": "В файле есть некорректные значения цены.",
    "validation_failed": (
        "Файл не прошёл проверку при импорте. Загрузите исправленный файл заново."
    ),
    "import_not_found": "Сессия импорта не найдена.",
    "import_file_missing": "Загруженный файл импорта не найден. Загрузите его заново.",
    "notification_send_failed": "Не удалось отправить уведомление.",
    "task_stuck": "Обработка зависла и была остановлена по таймауту.",
    "tenant_slot_unavailable": (
        "Для организации нет свободных слотов обработки. Повторите попытку позже."
    ),
    "unexpected_error": "Непредвиденная ошибка обработки.",
}

_GENERIC = "Операция завершилась с ошибкой."

# Коды, у которых текст формирует наше приложение и он помогает исправить
# входные данные. Для остальных деталь не показывается вообще.
_DETAIL_ALLOWED = frozenset(
    {
        "unknown_row_type",
        "missing_field",
        "invalid_price",
        "unsupported_format",
        "file_too_large",
        "validation_failed",
    }
)


def redact_secrets(text: str) -> str:
    """Замаскировать ссылки, токены и ключи в произвольной строке."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def public_error_message(code: str | None, raw: str | None) -> str | None:
    """Текст ошибки для API: описание по коду (+ безопасная деталь).

    Возвращает ``None``, если ошибки нет (нет ни кода, ни сырого текста).
    """
    if not code and not raw:
        return None

    message = _FRIENDLY.get(code or "", _GENERIC)

    if code in _DETAIL_ALLOWED and raw:
        detail = redact_secrets(" ".join(raw.split()))
        if len(detail) > _MAX_DETAIL_LEN:
            detail = detail[: _MAX_DETAIL_LEN - 1].rstrip() + "…"
        if detail:
            return f"{message} Детали: {detail}"

    return message
