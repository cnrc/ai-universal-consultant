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


def _safe_count_with(encoding: Any, text: str) -> int:
    """Посчитать токены с тем же безопасным fallback, что и _encode_bounded."""
    try:
        return _count_with(encoding, text)
    except Exception:
        logger.debug(
            "Ошибка токенизатора при подсчёте токенов; используется UTF-8 fallback",
            exc_info=True,
        )
        return len(text.encode("utf-8", errors="replace"))


def _measure_tokens(encoding: Any, text: str, max_tokens: int) -> tuple[bool, int]:
    """Вернуть (помещается_ли_в_лимит, фактическое_число_токенов) один раз."""
    count = _safe_count_with(encoding, text)
    return count <= max_tokens, count


def _encode_bounded(encoding: Any, text: str, max_tokens: int) -> bool:
    return _measure_tokens(encoding, text, max_tokens)[0]


def _slice_measure(
    encoding: Any,
    text: str,
    start: int,
    span: int,
    max_tokens: int,
) -> tuple[bool, int]:
    return _measure_tokens(encoding, text[start : start + span], max_tokens)


def _slice_fits(
    encoding: Any, text: str, start: int, span: int, max_tokens: int
) -> bool:
    return _slice_measure(encoding, text, start, span, max_tokens)[0]


def _binary_fit_length(
    encoding: Any,
    text: str,
    start: int,
    low_fits: int,
    low_count: int,
    high_fails: int,
    max_tokens: int,
) -> tuple[int, int]:
    """Найти максимальную (в пределах окна) длину префикса в токенах.

    ``low_fits`` уже помещается в лимит (с известным ``low_count``),
    ``high_fails`` — нет. Возвращает длину и переиспользуемое число токенов,
    не перекодируя найденный префикс повторно.
    """
    best = low_fits
    best_count = low_count
    low = low_fits + 1
    high = high_fails - 1
    while low <= high:
        mid = (low + high) // 2
        fits, count = _slice_measure(encoding, text, start, mid, max_tokens)
        if fits:
            best = mid
            best_count = count
            low = mid + 1
        else:
            high = mid - 1
    return best, best_count


def _grow_span(
    encoding: Any,
    text: str,
    start: int,
    initial: int,
    initial_count: int,
    remaining: int,
    max_tokens: int,
) -> tuple[int, int]:
    good = initial
    good_count = initial_count
    # Если окно уже упёрлось в токенный лимит, но последний токен может
    # покрывать несколько символов, ищем границу в режиме плато.
    plateau_mode = initial_count >= max_tokens
    plateau_step = max(1, good // 16) if good >= 16 else 1

    while good < remaining:
        if plateau_mode:
            step = plateau_step
        elif good_count < max_tokens:
            missing = max_tokens - good_count
            if good_count > 0:
                step = max(1, int(good * missing / good_count))
            else:
                step = max(1, good)
        else:
            # Токенный лимит уже достигнут — дальше возможны только символы
            # в пределах того же последнего токена.
            step = max(1, good // 16) if good >= 16 else 1

        probe = min(remaining, good + step)
        if probe <= good:
            break
        fits, count = _slice_measure(encoding, text, start, probe, max_tokens)
        if fits:
            good = probe
            good_count = count
            if good >= remaining:
                return good, good_count
            if plateau_mode:
                plateau_step = min(remaining, plateau_step * 2)
                continue
            if good_count >= max_tokens:
                # Чанк заполнен по токенному лимиту; дополнительные символы
                # возможны только в пределах уже учтённого последнего токена.
                return good, good_count
            continue
        return _binary_fit_length(
            encoding,
            text,
            start,
            good,
            good_count,
            probe,
            max_tokens,
        )
    return good, good_count


def split_text_by_tokens(
    text: str, max_tokens: int, model: str | None = None
) -> list[str]:
    """Разбить текст на части не длиннее ``max_tokens`` токенов.

    Поиск границы ведётся в локальном окне: оценка по плотности предыдущего
    фрагмента, экспоненциальное расширение/сужение и бинарный поиск только в
    пределах окна. Текст не перекодируется целиком на каждом шаге, поэтому
    разбиение длинной непрерывной строки линейно по объёму работы. Каждый
    срез измеряется одним безопасным helper'ом, который при ошибке
    токенизатора откатывается на UTF-8 байты. Разбиение идёт по границам
    Unicode-символов, сохраняет текст без потерь и соблюдает лимит.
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
            initial = int(previous_span * max_tokens / previous_tokens * 0.98)
            initial = max(1, min(remaining, initial))
        else:
            initial = max(1, min(remaining, max_tokens))

        fits, initial_tokens = _slice_measure(
            encoding, text, start, initial, max_tokens
        )
        if fits:
            best = initial
            best_count = initial_tokens
            if initial < remaining:
                best, best_count = _grow_span(
                    encoding,
                    text,
                    start,
                    initial,
                    initial_tokens,
                    remaining,
                    max_tokens,
                )
        else:
            if initial <= 1:
                raise ValueError(
                    "chunk_size слишком мал: один символ превышает лимит токенов"
                )
            bad = initial
            good = max(1, initial // 2)
            fits_good, good_count = _slice_measure(
                encoding, text, start, good, max_tokens
            )
            while good > 1 and not fits_good:
                bad = good
                good = max(1, good // 2)
                fits_good, good_count = _slice_measure(
                    encoding, text, start, good, max_tokens
                )
            if not fits_good:
                raise ValueError(
                    "chunk_size слишком мал: один символ превышает лимит токенов"
                )
            best, best_count = _binary_fit_length(
                encoding,
                text,
                start,
                good,
                good_count,
                bad,
                max_tokens,
            )

        if best <= 0:
            best = 1
        piece = text[start : start + best]
        parts.append(piece)
        if start + best < length:
            previous_span = best
            previous_tokens = max(1, best_count)
        start += best
    return parts
