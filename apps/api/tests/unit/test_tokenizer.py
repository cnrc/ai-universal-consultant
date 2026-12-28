from typing import Any

import pytest

from app.core.config import settings
from app.tasks import tokenizer
from app.tasks.chunker import chunk_text, get_chunking_version
from app.tasks.tokenizer import (
    FALLBACK_TOKENIZER_VERSION,
    count_tokens,
    get_tokenizer_info,
    reset_tokenizer_cache,
    split_text_by_tokens,
)

_TIKTOKEN_MODULE = tokenizer._load_tiktoken_module()
if _TIKTOKEN_MODULE is None:
    raise RuntimeError("tiktoken is required for tokenizer tests")
_CL100K: Any = _TIKTOKEN_MODULE.get_encoding("cl100k_base")


@pytest.fixture(autouse=True)
def _clear_cache():
    reset_tokenizer_cache()
    yield
    reset_tokenizer_cache()


def _real_cl100k_tokens(text: str) -> int:
    return len(_CL100K.encode(text))


class TestRealTokenizer:
    def test_known_model_uses_model_compatible_tiktoken_encoding(self):
        info = get_tokenizer_info("text-embedding-3-small")
        assert info.name == "tiktoken"
        assert info.version == "cl100k_base"

    @pytest.mark.parametrize(
        "text",
        [
            "Привет мир — тест токенизации на кириллице.",
            "你好世界这是一个中文分块测试。",
            "مرحبا بالعالم هذا اختبار عربي",
            "https://example.com/" + "verylongpathsegment" * 20,
            "supercalifragilisticexpialidocious" * 5,
            "😀🚀🧪" * 10,
            "Комбинированный: " + "a\u0301" * 20 + " ZWJ:\u200d ZWNJ:\u200c",
            "".join(chr(0x4E00 + i) for i in range(80)),
        ],
    )
    def test_count_tokens_matches_tiktoken_exactly(self, text: str):
        assert count_tokens(text, model="text-embedding-ada-002") == (
            _real_cl100k_tokens(text)
        )

    def test_cjk_and_cyrillic_are_not_counted_by_char_heuristic(self):
        cjk = "你好世界这是一个中文分块测试"
        cyrillic = "Приветмирэтодлинноесловобезпробелов"
        assert count_tokens(cjk) == _real_cl100k_tokens(cjk)
        assert count_tokens(cyrillic) == _real_cl100k_tokens(cyrillic)
        # Старая эвристика (max(1, len//4)) систематически занижала такие
        # последовательности; реальный токенизатор даёт больше токенов.
        assert count_tokens(cjk) > max(1, len(cjk) // 4)

    def test_unknown_model_falls_back_to_conservative_utf8_bytes(self, monkeypatch):
        monkeypatch.setattr(settings, "EMBEDDING_MODEL", "unknown-model-xyz")
        monkeypatch.setattr(settings, "EMBEDDING_TOKENIZER_ENCODING", None)
        reset_tokenizer_cache()

        info = get_tokenizer_info()
        assert info.name == "fallback"
        assert info.version == FALLBACK_TOKENIZER_VERSION

        text = "Привет 你好😀 abc"
        assert count_tokens(text) == len(text.encode("utf-8"))
        assert count_tokens(text) >= _real_cl100k_tokens(text)

    def test_explicit_encoding_for_unknown_model(self, monkeypatch):
        monkeypatch.setattr(settings, "EMBEDDING_MODEL", "unknown-model-xyz")
        monkeypatch.setattr(settings, "EMBEDDING_TOKENIZER_ENCODING", "cl100k_base")
        reset_tokenizer_cache()

        info = get_tokenizer_info()
        assert info.name == "tiktoken"
        assert info.version == "cl100k_base"
        text = "Привет 你好"
        assert count_tokens(text) == _real_cl100k_tokens(text)

    def test_missing_tiktoken_uses_safe_fallback(self, monkeypatch):
        monkeypatch.setattr(tokenizer, "_load_tiktoken_module", lambda: None)
        reset_tokenizer_cache()

        info = get_tokenizer_info("text-embedding-ada-002")
        assert info.name == "fallback"
        assert info.version == FALLBACK_TOKENIZER_VERSION
        text = "données 中文 😀"
        assert count_tokens(text) == len(text.encode("utf-8"))
        assert count_tokens(text) >= _real_cl100k_tokens(text)

    def test_broken_tiktoken_mapping_falls_back_safely(self, monkeypatch):
        class _BrokenTiktoken:
            @staticmethod
            def encoding_for_model(_model):
                raise RuntimeError("broken")

            @staticmethod
            def get_encoding(_name):
                raise RuntimeError("broken")

        monkeypatch.setattr(
            tokenizer, "_load_tiktoken_module", lambda: _BrokenTiktoken()
        )
        reset_tokenizer_cache()

        info = get_tokenizer_info("text-embedding-ada-002")
        assert info.name == "fallback"
        assert count_tokens("abc") == 3

    def test_unknown_model_chunks_respect_fallback_limit(self, monkeypatch):
        monkeypatch.setattr(settings, "EMBEDDING_MODEL", "unknown-model-xyz")
        monkeypatch.setattr(settings, "EMBEDDING_TOKENIZER_ENCODING", None)
        reset_tokenizer_cache()
        text = "Привет мир! " * 30
        chunks = chunk_text(text, chunk_size=20, overlap=0)
        assert chunks
        for chunk in chunks:
            assert chunk.token_count == len(chunk.content.encode("utf-8"))
            assert chunk.token_count <= 20

    def test_special_token_strings_are_treated_as_ordinary_text(self):
        reset_tokenizer_cache()
        text = "prefix " + "<|endoftext|>" * 10
        expected_tokens = len(_CL100K.encode_ordinary(text))
        assert count_tokens(text) == expected_tokens
        assert get_tokenizer_info().version == "cl100k_base"

        pieces = split_text_by_tokens(text, 7)
        assert pieces and "".join(pieces) == text
        assert all(len(_CL100K.encode_ordinary(piece)) <= 7 for piece in pieces)

        chunks = chunk_text(text, chunk_size=20, overlap=0)
        assert chunks
        assert all(
            chunk.token_count == len(_CL100K.encode_ordinary(chunk.content))
            for chunk in chunks
        )
        assert all(chunk.token_count <= 20 for chunk in chunks)
        combined = "".join(chunk.content for chunk in chunks)
        assert combined.count("<|endoftext|>") == 10
        assert "prefix" in combined


class TestTokenSplitting:
    @pytest.mark.parametrize(
        "text",
        [
            "x" * 200,
            "Привет" * 40,
            "你好世界" * 30,
            "😀" * 50,
            "a\u0301" * 60,
            "https://example.com/" + "segment" * 80,
        ],
    )
    @pytest.mark.parametrize("limit", [1, 3, 10])
    def test_split_preserves_text_and_respects_limit(self, text: str, limit: int):
        max_char_cost = max(count_tokens(ch) for ch in set(text))
        if max_char_cost > limit:
            with pytest.raises(ValueError, match="один символ превышает"):
                split_text_by_tokens(text, limit)
            return

        pieces = split_text_by_tokens(text, limit)
        assert pieces
        assert "".join(pieces) == text
        assert all(0 < count_tokens(piece) <= limit for piece in pieces)
        assert all(piece for piece in pieces)

    def test_split_long_continuous_string_work_is_linear(self, monkeypatch):
        original_encode_bounded = tokenizer._encode_bounded
        original_count_with = tokenizer._count_with
        processed_chars = 0

        def counting_bounded(encoding, text, max_tokens):
            nonlocal processed_chars
            processed_chars += len(text)
            return original_encode_bounded(encoding, text, max_tokens)

        def counting_count(encoding, text):
            nonlocal processed_chars
            processed_chars += len(text)
            return original_count_with(encoding, text)

        monkeypatch.setattr(tokenizer, "_encode_bounded", counting_bounded)
        monkeypatch.setattr(tokenizer, "_count_with", counting_count)

        for text in (
            "a" * 100_000,
            ("abcdefgh " + "Привет мир! ") * 4000,
        ):
            processed_chars = 0
            pieces = split_text_by_tokens(text, 100)
            assert pieces
            assert "".join(pieces) == text
            assert all(0 < count_tokens(piece) <= 100 for piece in pieces)
            # Окно локальное: объём перекодированного текста должен быть
            # пропорционален длине входа, а не квадрату (старый поиск с
            # high=end), в том числе при смене плотности ASCII/кириллицы.
            assert processed_chars < len(text) * 12

    def test_split_falls_back_safely_when_encoding_raises_midway(self, monkeypatch):
        class FlakyEncoding:
            name = "flaky"

            def __init__(self) -> None:
                self.calls = 0

            def encode_ordinary(self, text: str) -> list[int]:
                self.calls += 1
                if self.calls == 1:
                    return list(_CL100K.encode_ordinary(text))
                raise RuntimeError("tokenizer failed on slice")

        flaky = FlakyEncoding()
        monkeypatch.setattr(tokenizer, "_encoding_for", lambda model=None: flaky)
        text = "alpha beta gamma delta " * 30
        pieces = split_text_by_tokens(text, 8)
        assert pieces
        assert "".join(pieces) == text
        assert all(len(piece.encode("utf-8")) <= 8 for piece in pieces)
        assert flaky.calls > 1

    def test_split_fills_token_plateau_instead_of_single_char_chunks(self):
        text = "a" * 100
        pieces = split_text_by_tokens(text, 1)
        assert pieces
        assert "".join(pieces) == text
        assert all(count_tokens(piece) <= 1 for piece in pieces)
        assert len(pieces) < len(text)
        assert max(len(piece) for piece in pieces) > 1

    def test_split_progress_is_bounded(self, monkeypatch):
        calls = 0
        original = tokenizer._count_with

        def counting(encoding, text):
            nonlocal calls
            calls += 1
            if calls > 5000:
                raise AssertionError("split_text_by_tokens не завершился")
            return original(encoding, text)

        monkeypatch.setattr(tokenizer, "_count_with", counting)
        pieces = split_text_by_tokens("x" * 500, 3)
        assert pieces and all(count_tokens(piece) <= 3 for piece in pieces)
        assert calls <= 5000

    def test_split_empty_and_invalid_limit(self):
        assert split_text_by_tokens("", 10) == []
        with pytest.raises(ValueError, match="положительным"):
            split_text_by_tokens("abc", 0)


class TestTokenizerVersioning:
    def test_chunking_version_includes_tokenizer_encoding(self, monkeypatch):
        monkeypatch.setattr(settings, "CHUNKING_VERSION", "test")
        monkeypatch.setattr(settings, "KNOWLEDGE_CHUNK_SIZE", 400)
        monkeypatch.setattr(settings, "KNOWLEDGE_CHUNK_OVERLAP", 40)
        monkeypatch.setattr(settings, "EMBEDDING_MODEL", "text-embedding-3-small")
        monkeypatch.setattr(settings, "EMBEDDING_TOKENIZER_ENCODING", None)
        reset_tokenizer_cache()

        version = get_chunking_version()
        assert version == "test-cs400-ov40-tok-cl100k_base"
        assert len(version) <= 50

    def test_unknown_model_version_differs_from_known(self, monkeypatch):
        monkeypatch.setattr(settings, "CHUNKING_VERSION", "test")
        monkeypatch.setattr(settings, "EMBEDDING_MODEL", "text-embedding-3-small")
        monkeypatch.setattr(settings, "EMBEDDING_TOKENIZER_ENCODING", None)
        reset_tokenizer_cache()
        known_version = get_chunking_version()

        monkeypatch.setattr(settings, "EMBEDDING_MODEL", "unknown-model-xyz")
        reset_tokenizer_cache()
        fallback_version = get_chunking_version()

        assert known_version != fallback_version
        assert fallback_version.endswith(FALLBACK_TOKENIZER_VERSION)

    def test_chunks_respect_real_token_limit_for_unicode(self, monkeypatch):
        monkeypatch.setattr(settings, "EMBEDDING_MODEL", "text-embedding-ada-002")
        reset_tokenizer_cache()
        text = (
            "Привет мир! 你好世界，这是一个测试。 "
            "https://example.com/" + "оченьдлинныйсегмент" * 15 + " "
            "😀🚀 " + ("supercalifragilistic" * 5)
        )
        chunks = chunk_text(text, chunk_size=12, overlap=0)
        assert chunks
        for chunk in chunks:
            assert chunk.token_count == _real_cl100k_tokens(chunk.content)
            assert chunk.token_count <= 12
