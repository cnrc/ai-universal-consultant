"""Регрессия: chunk_text не должен зацикливаться, если единственная граница
разбиения попадает в зону перекрытия (убивало воркер по памяти)."""

import signal

import pytest

from app.tasks.chunker import chunk_text

needs_alarm = pytest.mark.skipif(
    not hasattr(signal, "SIGALRM"), reason="нужен SIGALRM для защиты от зависания"
)


class _Hang(Exception):
    pass


def _run_with_guard(text, **kwargs):
    def _on_alarm(signum, frame):
        raise _Hang("chunk_text не завершился за 5 секунд")

    old = signal.signal(signal.SIGALRM, _on_alarm)
    signal.alarm(5)
    try:
        return chunk_text(text, **kwargs)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


@needs_alarm
def test_single_boundary_inside_overlap_zone_terminates():
    # Единственный "\n\n" на позиции ~564: окно [364, 1364) снова выбирало
    # границу 564, start откатывался на 364 — бесконечный цикл.
    text = "x" * 562 + "\n\n" + "y" * 1500
    chunks = _run_with_guard(text)
    assert 2 <= len(chunks) <= 5
    assert all(len(c) <= 1000 for c in chunks)


@needs_alarm
def test_chunks_cover_whole_text_without_gaps():
    text = "x" * 562 + "\n\n" + "y" * 1500
    chunks = _run_with_guard(text)
    assert chunks[0].startswith("x")
    assert chunks[-1].endswith("y")
    # перекрытие сохраняется между соседними чанками
    for prev, nxt in zip(chunks, chunks[1:]):
        assert prev[-50:] in text and nxt[:50] in text


@needs_alarm
@pytest.mark.parametrize("sep", ["\n\n", "\n", ". ", " ", ","])
@pytest.mark.parametrize("pos", [1, 150, 199, 200, 201, 500])
def test_boundary_at_any_position_terminates(sep, pos):
    text = "a" * pos + sep + "b" * 3000
    chunks = _run_with_guard(text, chunk_size=1000, overlap=200)
    assert chunks and all(len(c) <= 1000 for c in chunks)
    assert len(chunks) < 20


def test_normal_text_chunking_is_unchanged():
    paragraph = ("слово " * 40).strip() + "\n\n"
    chunks = chunk_text(paragraph * 20)
    assert len(chunks) > 1
    assert all(len(c) <= 1000 for c in chunks)
