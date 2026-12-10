"""Регрессия: chunk_text не должен зацикливаться, если единственная граница
разбиения попадает в зону перекрытия (убивало воркер по памяти)."""

import pytest

from app.tasks import chunker
from app.tasks.chunker import chunk_text

# Законный проход по тексту в несколько тысяч символов делает единицы
# итераций; на зацикленном коде счётчик быстро превышает лимит.
MAX_ITERATIONS = 400


class _Hang(Exception):
    pass


@pytest.fixture
def guarded_chunk_text(monkeypatch):
    """chunk_text с защитой от бесконечного цикла без сигналов (работает и на Windows)."""
    calls = 0
    original = chunker._split_large_block

    def counting(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls > MAX_ITERATIONS:
            raise _Hang(f"chunk_text не завершился за {MAX_ITERATIONS} итераций")
        return original(*args, **kwargs)

    monkeypatch.setattr(chunker, "_split_large_block", counting)
    return chunk_text


def test_single_boundary_inside_overlap_zone_terminates(guarded_chunk_text):
    # Единственный "\n\n" на позиции ~564: окно [364, 1364) снова выбирало
    # границу 564, start откатывался на 364 — бесконечный цикл.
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
    assert len(chunks) < 200


def test_normal_text_chunking_is_unchanged_in_spirit():
    paragraph = ("слово " * 40).strip() + "\n\n"
    chunks = chunk_text(paragraph * 20, chunk_size=120, overlap=20)
    assert len(chunks) > 1
    assert all(c.token_count <= 120 for c in chunks)
