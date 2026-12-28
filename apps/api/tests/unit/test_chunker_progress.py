"""Регрессия: chunk_text не должен зацикливаться/терять текст/превышать лимит.

Защита покрывает не только _split_large_block(), но и циклы упаковки
чанков (_pack_units через _same_context/_take_overlap_units) и разбиения
длинных токенов (том числе _encode_bounded в tokenizer).
"""

import pytest
import tiktoken

from app.tasks import chunker, tokenizer
from app.tasks.chunker import chunk_text, count_tokens
from app.tasks.document_blocks import ExtractedBlock, ExtractedDocument

MAX_PACK_STEPS = 20000
MAX_TOKEN_SPLIT_CALLS = 20000
_CL100K = tiktoken.get_encoding("cl100k_base")


class _Hang(Exception):
    pass


def _real_tokens(text: str) -> int:
    return len(_CL100K.encode(text))


@pytest.fixture
def guarded_chunk_text(monkeypatch):
    """chunk_text с защитой от бесконечного цикла в _pack_units и split."""
    pack_steps = 0
    token_splits = 0
    original_same_context = chunker._same_context
    original_overlap = chunker._take_overlap_units
    original_split = chunker._split_long_token

    def wrapped_same_context(a, b):
        nonlocal pack_steps
        pack_steps += 1
        if pack_steps > MAX_PACK_STEPS:
            raise _Hang("цикл _pack_units не завершился")
        return original_same_context(a, b)

    def wrapped_overlap(*args, **kwargs):
        nonlocal pack_steps
        pack_steps += 1
        if pack_steps > MAX_PACK_STEPS:
            raise _Hang("цикл _pack_units (overlap) не завершился")
        return original_overlap(*args, **kwargs)

    def wrapped_split(token, chunk_size):
        nonlocal token_splits
        token_splits += 1
        if token_splits > MAX_TOKEN_SPLIT_CALLS:
            raise _Hang("разбиение длинных токенов не завершилось")
        return original_split(token, chunk_size)

    monkeypatch.setattr(chunker, "_same_context", wrapped_same_context)
    monkeypatch.setattr(chunker, "_take_overlap_units", wrapped_overlap)
    monkeypatch.setattr(chunker, "_split_long_token", wrapped_split)
    return chunk_text


def test_single_boundary_inside_overlap_zone_terminates(guarded_chunk_text):
    text = "x" * 562 + "\n\n" + "y" * 1500
    chunks = guarded_chunk_text(text, chunk_size=120, overlap=20)
    assert len(chunks) >= 2
    assert all(c.token_count <= 120 for c in chunks)


def test_chunks_cover_whole_text_without_gaps(guarded_chunk_text):
    text = "x" * 562 + "\n\n" + "y" * 1500
    chunks = guarded_chunk_text(text, chunk_size=120, overlap=20)
    assert chunks[0].content.startswith("x")
    assert chunks[-1].content.endswith("y")


@pytest.mark.parametrize("sep", ["\n\n", "\n", ". ", " ", ","])
@pytest.mark.parametrize("pos", [1, 150, 199, 200, 201, 500])
def test_boundary_at_any_position_terminates(guarded_chunk_text, sep, pos):
    text = "a" * pos + sep + "b" * 3000
    chunks = guarded_chunk_text(text, chunk_size=120, overlap=20)
    assert chunks and all(c.token_count <= 120 for c in chunks)
    assert len(chunks) < 400


def test_normal_text_chunking_is_unchanged_in_spirit():
    paragraph = ("слово " * 40).strip() + "\n\n"
    chunks = chunk_text(paragraph * 20, chunk_size=120, overlap=20)
    assert len(chunks) > 1
    assert all(c.token_count <= 120 for c in chunks)
    assert all(c.token_count == _real_tokens(c.content) for c in chunks)


class TestLongTokenProgress:
    def test_split_text_by_tokens_progress_is_bounded(self, monkeypatch):
        calls = 0
        original = tokenizer._encode_bounded

        def counting(encoding, text, max_tokens):
            nonlocal calls
            calls += 1
            if calls > MAX_TOKEN_SPLIT_CALLS:
                raise _Hang("split_text_by_tokens не завершился")
            return original(encoding, text, max_tokens)

        monkeypatch.setattr(tokenizer, "_encode_bounded", counting)
        pieces = tokenizer.split_text_by_tokens("x" * 700, 3)
        assert pieces
        assert "".join(pieces) == "x" * 700
        assert all(_real_tokens(piece) <= 3 for piece in pieces)

    def test_split_long_token_loop_bounded(self, monkeypatch):
        calls = 0
        original = chunker._split_long_token

        def counting(token, chunk_size):
            nonlocal calls
            calls += 1
            if calls > MAX_TOKEN_SPLIT_CALLS:
                raise _Hang("_split_long_token не завершился")
            return original(token, chunk_size)

        monkeypatch.setattr(chunker, "_split_long_token", counting)
        chunks = chunk_text("short " + "q" * 300, chunk_size=7, overlap=0)
        assert chunks
        assert all(_real_tokens(c.content) <= 7 for c in chunks)
        assert "".join(c.content for c in chunks).count("q") == 300


def test_adversarial_tiny_chunks_and_large_overlap_terminate(guarded_chunk_text):
    cases = [
        " ".join(f"w{i}" for i in range(80)),
        "x" * 50 + " word " + "y" * 70,
        "a b c d e f g h i j k l m n o p",
        "Первое. Второе. Третье. Четвёртое.",
    ]
    for text in cases:
        for chunk_size, overlap in [(6, 5), (8, 7), (10, 9)]:
            chunks = guarded_chunk_text(text, chunk_size=chunk_size, overlap=overlap)
            assert chunks
            for chunk in chunks:
                assert chunk.content.strip()
                assert _real_tokens(chunk.content) <= chunk_size
                assert chunk.token_count == _real_tokens(chunk.content)


def test_full_coverage_no_middle_loss_and_no_uncontrolled_duplication():
    words = [f"m{i}" for i in range(600)]
    text = " ".join(["START", *words, "END"])
    chunks = chunk_text(text, chunk_size=40, overlap=0)
    assert chunks
    assert all(_real_tokens(c.content) <= 40 for c in chunks)
    assert all(c.token_count == _real_tokens(c.content) for c in chunks)
    got = [word for chunk in chunks for word in chunk.content.split()]
    assert got == ["START", *words, "END"]
    assert got.count("START") == 1
    assert got.count("END") == 1
    assert all(got.count(f"m{i}") == 1 for i in range(600))


def test_overlap_coverage_has_no_loss_and_no_extra_duplication():
    words = [f"u{i}" for i in range(300)]
    text = " ".join(words)
    chunks = chunk_text(text, chunk_size=36, overlap=8)
    assert chunks
    assert all(_real_tokens(c.content) <= 36 for c in chunks)
    position = 0
    for index, chunk in enumerate(chunks):
        chunk_words = chunk.content.split()
        if index == 0:
            assert chunk_words == words[: len(chunk_words)]
            position = len(chunk_words)
            continue
        prev_words = chunks[index - 1].content.split()
        overlap = 0
        for matched in range(min(len(prev_words), len(chunk_words)), -1, -1):
            if matched == 0 or prev_words[-matched:] == chunk_words[:matched]:
                overlap = matched
                break
        assert overlap < len(chunk_words)
        new_words = chunk_words[overlap:]
        assert new_words == words[position : position + len(new_words)]
        position += len(new_words)
    assert position == len(words)


def test_real_token_limit_with_unicode_and_long_tokens():
    text = (
        "Привет мир. 你好世界这是一个中文分块测试。 "
        "https://example.com/" + "segment" * 40 + " "
        "😀🚀🧪" * 20 + " " + "z" * 200
    )
    chunks = chunk_text(text, chunk_size=15, overlap=4)
    assert chunks
    for chunk in chunks:
        assert chunk.token_count == _real_tokens(chunk.content)
        assert chunk.token_count <= 15
        assert chunk.token_count == count_tokens(chunk.content)


def test_per_fragment_metadata_is_correct_with_overlap():
    doc = ExtractedDocument(
        blocks=(
            ExtractedBlock(kind="heading", text="Раздел A", level=1, page=1),
            ExtractedBlock(
                kind="paragraph",
                text=" ".join(f"a{i}" for i in range(30)),
                page=1,
            ),
            ExtractedBlock(kind="heading", text="Раздел B", level=1, page=2),
            ExtractedBlock(
                kind="paragraph",
                text=" ".join(f"b{i}" for i in range(30)),
                page=2,
            ),
        )
    )
    chunks = chunk_text(doc, chunk_size=14, overlap=4)
    assert chunks
    for chunk in chunks:
        assert chunk.token_count == _real_tokens(chunk.content)
        assert chunk.token_count <= 14
        if any(f"a{i}" in chunk.content for i in range(30)):
            assert chunk.section == "Раздел A"
            assert chunk.heading == "Раздел A"
            assert chunk.page == 1
            assert not any(f"b{i}" in chunk.content for i in range(30))
        if any(f"b{i}" in chunk.content for i in range(30)):
            assert chunk.section == "Раздел B"
            assert chunk.heading == "Раздел B"
            assert chunk.page == 2
            assert not any(f"a{i}" in chunk.content for i in range(30))
