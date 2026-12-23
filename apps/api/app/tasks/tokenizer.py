from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

# Версия консервативного fallback-токенизатора, который считает UTF-8 байты:
# один байт >= один токен для любого byte-level BPE, поэтому оценка не занижает
# размер и безопасна для неизвестной модели/отсутствующего tiktoken.
FALLBACK_TOKENIZER_VERSION = "utf8-bytes-v1"


class _FallbackEncoding:
    name = FALLBACK_TOKENIZER_VERSION

    def encode(self, text: str) -> list[int]:
        return [int(b) for b in text.encode("utf-8")]


_FALLBACK = _FallbackEncoding()


@dataclass(frozen=True, slots=True)
class TokenizerInfo:
    name: str
    version: str


def _load_tiktoken_module() -> Any | None:
    try:
        import tiktoken
    except Exception:  # noqa: BLE001 - любой сбой загрузки не должен ломать чанкинг
        logger.warning("Не удалось загрузить tiktoken; используется fallback")
        return None
    return tiktoken


@lru_cache(maxsize=32)
def _resolve_encoding(model: str | None, configured_encoding: str | None) -> Any:
    tiktoken = _load_tiktoken_module()
    if tiktoken is None:
        logger.warning(
            "tiktoken недоступен; используется консервативный fallback-токенизатор"
        )
        return _FALLBACK

    model_name = (model or "").strip()
    if model_name:
        try:
            return tiktoken.encoding_for_model(model_name)
        except KeyError:
            logger.debug(
                "Для модели %s нет маппинга tiktoken; проверяем явную кодировку",
                model_name,
            )
        except Exception:
            logger.warning(
                "Ошибка подбора tiktoken-кодировки для модели %s; используется fallback",
                model_name,
                exc_info=True,
            )
            return _FALLBACK

    encoding_name = (configured_encoding or "").strip()
    if encoding_name:
        try:
            return tiktoken.get_encoding(encoding_name)
        except Exception:
            logger.warning(
                "Не удалось загрузить EMBEDDING_TOKENIZER_ENCODING=%s; используется fallback",
                encoding_name,
                exc_info=True,
            )

    if not model_name and not encoding_name:
        return _FALLBACK
    return _FALLBACK


def reset_tokenizer_cache() -> None:
    """Сбросить кэш выбора кодировки (используется в тестах/смене настроек)."""
    _resolve_encoding.cache_clear()


def _encoding_for(model: str | None) -> Any:
    resolved_model = settings.EMBEDDING_MODEL if model is None else model
    return _resolve_encoding(
        resolved_model, getattr(settings, "EMBEDDING_TOKENIZER_ENCODING", None)
    )


def get_tokenizer_info(model: str | None = None) -> TokenizerInfo:
    encoding = _encoding_for(model)
    if isinstance(encoding, _FallbackEncoding):
        return TokenizerInfo(name="fallback", version=FALLBACK_TOKENIZER_VERSION)
    name = getattr(encoding, "name", None) or "unknown"
    return TokenizerInfo(name="tiktoken", version=str(name))


def _encode_ordinary(encoding: Any, text: str) -> list[int]:
    """Кодировать текст как обычные символы, не распознавая special tokens.

    Строки вида ``<|endoftext|>`` являются обычным пользовательским текстом
    документа. ``tiktoken.encode`` по умолчанию пытается трактовать их как
    управляющие токены и бросает ValueError; ``encode_ordinary`` (или
    ``disallowed_special=()``) отключает это поведение.
    """
    encode_ordinary = getattr(encoding, "encode_ordinary", None)
    if callable(encode_ordinary):
        return [int(token) for token in encode_ordinary(text)]
    try:
        return [int(token) for token in encoding.encode(text, disallowed_special=())]
    except TypeError:
        return [int(token) for token in encoding.encode(text)]


def _count_with(encoding: Any, text: str) -> int:
    if not text:
        return 0
    if isinstance(encoding, _FallbackEncoding):
        return len(text.encode("utf-8"))
    return len(_encode_ordinary(encoding, text))


def count_tokens(text: str, model: str | None = None) -> int:
    """Число токенов текста в токенизаторе embedding-модели.

    Для известной модели используется соответствующий tiktoken-encoding.
    Если модель неизвестна и явная кодировка не задана (или tiktoken
    недоступен), применяется консервативная оценка по UTF-8 байтам, которая
    не занижает размер относительно byte-level BPE.
    """
    if not text:
        return 0
    encoding = _encoding_for(model)
    try:
        return _count_with(encoding, text)
    except Exception:  # noqa: BLE001 - безопасный fallback при сбое токенизатора
        logger.warning(
            "Токенизатор не смог закодировать текст; используется UTF-8 fallback"
        )
        return len(text.encode("utf-8", errors="replace"))


def _encode_bounded(encoding: Any, text: str, max_tokens: int) -> bool:
    try:
        return _count_with(encoding, text) <= max_tokens
    except Exception:  # noqa: BLE001 - согласованный безопасный fallback
        return len(text.encode("utf-8", errors="replace")) <= max_tokens


def _slice_fits(
    encoding: Any, text: str, start: int, span: int, max_tokens: int
) -> bool:
    return _encode_bounded(encoding, text[start : start + span], max_tokens)


def _binary_fit_length(
    encoding: Any,
    text: str,
    start: int,
    low_fits: int,
    high_fails: int,
    max_tokens: int,
) -> int:
    """Найти максимальную (в пределах окна) длину префикса в токенах.

    ``low_fits`` уже помещается в лимит, ``high_fails`` — нет. Для BPE счётчик
    практически монотонен по префиксу; при редкой немонотонности результат всё
    равно валиден, не превышает лимит и прогрессирует.
    """
    best = low_fits
    low = low_fits + 1
    high = high_fails - 1
    while low <= high:
        mid = (low + high) // 2
        if _slice_fits(encoding, text, start, mid, max_tokens):
            best = mid
            low = mid + 1
        else:
            high = mid - 1
    return best


def _grow_span(
    encoding: Any,
    text: str,
    start: int,
    initial: int,
    remaining: int,
    max_tokens: int,
) -> int:
    good = initial
    step = max(1, initial)
    while good < remaining:
        probe = min(remaining, good + step)
        if probe <= good:
            break
        if _slice_fits(encoding, text, start, probe, max_tokens):
            good = probe
            if good >= remaining:
                return remaining
            step = min(remaining, step * 2)
            continue
        return _binary_fit_length(encoding, text, start, good, probe, max_tokens)
    return good


def split_text_by_tokens(
    text: str, max_tokens: int, model: str | None = None
) -> list[str]:
    """Разбить текст на части не длиннее ``max_tokens`` токенов.

    Поиск границы ведётся в локальном окне: экспоненциальное расширение с
    последующим бинарным поиском. Это не перекодирует почти весь остаток
    строки на каждом шаге (иначе разбиение длинной непрерывной строки было бы
    квадратичным). Разбиение идёт по границам Unicode-символов и сохраняет
    исходный текст без потерь; части прогрессируют и не превышают лимит.
    """
    if not text:
        return []
    if max_tokens <= 0:
        raise ValueError("max_tokens должен быть положительным")
    encoding = _encoding_for(model)

    parts: list[str] = []
    start = 0
    length = len(text)
    previous_span = 0
    previous_tokens = 0
    max_iterations = length + 1
    iterations = 0
    while start < length:
        iterations += 1
        if iterations > max_iterations:
            raise RuntimeError(
                "Разбиение по токенам не завершилось за ожидаемое число шагов"
            )
        remaining = length - start
        if previous_span > 0 and previous_tokens > 0:
            # Оценка локального окна по фактической плотности предыдущего
            # фрагмента с небольшим запасом, чтобы не перебирать границу.
            initial = int(previous_span * max_tokens / previous_tokens * 0.98)
            initial = max(1, min(remaining, initial))
        else:
            initial = max(1, min(remaining, max_tokens))

        initial_tokens = 0
        if _slice_fits(encoding, text, start, initial, max_tokens):
            best = initial
            if initial < remaining:
                initial_tokens = _count_with(encoding, text[start : start + initial])
                if initial_tokens * 100 < max_tokens * 75:
                    # Окно оказалось существенно меньше ёмкости лимита —
                    # расширяем его локально, не перекодируя весь остаток.
                    best = _grow_span(
                        encoding,
                        text,
                        start,
                        initial,
                        remaining,
                        max_tokens,
                    )
        else:
            if initial <= 1:
                raise ValueError(
                    "chunk_size слишком мал: один символ превышает лимит токенов"
                )
            # Окно не поместилось: уменьшаем его экспоненциально, затем
            # уточняем границу бинарным поиском в локальном диапазоне.
            bad = initial
            good = max(1, initial // 2)
            while good > 1 and not _slice_fits(encoding, text, start, good, max_tokens):
                bad = good
                good = max(1, good // 2)
            if not _slice_fits(encoding, text, start, good, max_tokens):
                raise ValueError(
                    "chunk_size слишком мал: один символ превышает лимит токенов"
                )
            best = _binary_fit_length(encoding, text, start, good, bad, max_tokens)

        if best <= 0:
            best = 1
        piece = text[start : start + best]
        parts.append(piece)
        if start + best < length:
            tokens = (
                initial_tokens
                if best == initial and initial_tokens
                else _count_with(encoding, piece)
            )
            previous_span = best
            previous_tokens = max(1, tokens)
        start += best
    return parts
