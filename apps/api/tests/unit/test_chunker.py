import re
from unittest.mock import patch

import pytest
import tiktoken
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.tasks import chunker
from app.tasks.chunker import chunk_text, count_tokens, get_chunking_version
from app.tasks.document_blocks import ExtractedBlock, ExtractedDocument
from app.tasks.tokenizer import reset_tokenizer_cache

_CL100K = tiktoken.get_encoding("cl100k_base")


def _texts(chunks):
    return [c.content for c in chunks]


def _real_tokens(text: str) -> int:
    return len(_CL100K.encode(text))


def _assert_real_limits(chunks, chunk_size: int) -> None:
    assert chunks
    for chunk in chunks:
        assert chunk.content.strip()
        assert chunk.token_count == _real_tokens(chunk.content)
        assert chunk.token_count == count_tokens(chunk.content)
        assert chunk.token_count <= chunk_size


def _assert_unique_word_stream(
    chunks, expected_words, overlap_limit: int | None = None
):
    """Проверить полное покрытие без пропусков/лишних дублей.

    Каждый следующий чанк может начинаться только с суффикса предыдущего
    (overlap), после чего обязан продолжаться новым полезным содержимым.
    """
    assert chunks
    position = 0
    for index, chunk in enumerate(chunks):
        words = chunk.content.split()
        assert words
        if index == 0:
            assert words == expected_words[: len(words)]
            position = len(words)
            continue
        prev_words = chunks[index - 1].content.split()
        overlap = 0
        for matched in range(min(len(prev_words), len(words)), -1, -1):
            if matched == 0 or prev_words[-matched:] == words[:matched]:
                overlap = matched
                break
        assert overlap < len(words), "чанк не содержит нового содержимого"
        if overlap_limit is not None and overlap:
            overlap_text = " ".join(words[:overlap])
            assert _real_tokens(overlap_text) <= overlap_limit
        new_words = words[overlap:]
        assert new_words == expected_words[position : position + len(new_words)]
        position += len(new_words)
    assert position == len(expected_words)


class TestChunkText:
    def test_empty_text_returns_empty_list(self):
        assert chunk_text("") == []
        assert chunk_text("   \n\n  ") == []

    def test_text_shorter_than_chunk_size(self):
        text = "Hello, world!"
        result = chunk_text(text, chunk_size=100, overlap=0)
        assert _texts(result) == [text]
        assert result[0].token_count == count_tokens(text)
        assert result[0].token_count == _real_tokens(text)

    def test_text_equal_to_chunk_size(self):
        text = "one two three four five"
        size = _real_tokens(text)
        result = chunk_text(text, chunk_size=size, overlap=0)
        assert _texts(result) == [text]

    def test_splits_into_multiple_chunks_and_covers_all_words(self):
        text = " ".join(["word"] * 200)
        result = chunk_text(text, chunk_size=50, overlap=0)
        assert len(result) >= 4
        _assert_real_limits(result, 50)
        assert " ".join(_texts(result)).replace("\n\n", " ").split() == text.split()

    def test_overlap_between_chunks_is_bounded_and_keeps_new_content(self):
        text = " ".join([f"w{i}" for i in range(40)])
        result = chunk_text(text, chunk_size=10, overlap=3)
        assert len(result) > 2
        _assert_real_limits(result, 10)
        _assert_unique_word_stream(result, text.split(), overlap_limit=3)

    def test_large_overlap_near_chunk_size_reduces_and_progresses(self):
        text = " ".join([f"w{i}" for i in range(60)])
        result = chunk_text(text, chunk_size=20, overlap=19)
        assert len(result) > 3
        _assert_real_limits(result, 20)
        _assert_unique_word_stream(result, text.split(), overlap_limit=19)

    def test_overlap_does_not_duplicate_tokens_beyond_budget(self):
        text = " ".join([f"t{i}" for i in range(120)])
        result = chunk_text(text, chunk_size=24, overlap=6)
        _assert_real_limits(result, 24)
        _assert_unique_word_stream(result, text.split(), overlap_limit=6)
        # Каждое уникальное слово встречается не более двух раз (в своём
        # чанке и, максимум, в overlap следующего).
        seen: dict[str, int] = {}
        for chunk in result:
            for word in chunk.content.split():
                seen[word] = seen.get(word, 0) + 1
        assert max(seen.values()) <= 2
        assert len(seen) == 120

    def test_split_at_paragraph_boundary(self):
        text = "First paragraph.\n\nSecond paragraph.\n\nThird paragraph."
        result = chunk_text(text, chunk_size=4, overlap=0)
        assert len(result) >= 2
        assert any("First paragraph." in c.content for c in result)
        assert any("Second paragraph." in c.content for c in result)
        _assert_real_limits(result, 4)

    def test_split_at_sentence_boundary(self):
        text = "First sentence. Second sentence. Third sentence. Fourth sentence."
        result = chunk_text(text, chunk_size=6, overlap=0)
        assert len(result) >= 2
        _assert_real_limits(result, 6)
        combined = " ".join(_texts(result))
        assert "First sentence." in combined
        assert "Fourth sentence." in combined

    def test_does_not_split_inside_sentence_when_possible(self):
        text = "One two three four five six. Seven eight nine ten eleven twelve."
        result = chunk_text(text, chunk_size=8, overlap=0)
        assert _texts(result)[0].strip().endswith("six.")
        _assert_real_limits(result, 8)

    def test_chunk_size_must_be_positive(self):
        with pytest.raises(ValueError, match="chunk_size должен быть положительным"):
            chunk_text("text", chunk_size=0)

    def test_overlap_cannot_be_negative(self):
        with pytest.raises(ValueError, match="overlap не может быть отрицательным"):
            chunk_text("text", chunk_size=100, overlap=-1)

    def test_overlap_must_be_less_than_chunk_size(self):
        with pytest.raises(ValueError, match="overlap должен быть меньше chunk_size"):
            chunk_text("text", chunk_size=50, overlap=50)

    def test_chunk_size_must_not_exceed_model_input_limit(self):
        limit = settings.embedding_input_token_limit()
        with pytest.raises(ValueError, match="лимит входа embedding-модели"):
            chunk_text("text", chunk_size=limit + 1, overlap=0)

    def test_cyrillic_cjk_unicode_url_long_word_respect_real_token_limit(self):
        text = (
            "Привет мир это тестовое предложение на кириллице. "
            "你好世界这是一个中文分块测试。 "
            "مرحبا بالعالم " + "😀🚀" * 5 + " "
            "https://example.com/"
            + ("verylongpathsegment" * 20)
            + " "
            + ("supercalifragilisticexpialidocious" * 5)
        )
        result = chunk_text(text, chunk_size=20, overlap=0)
        _assert_real_limits(result, 20)
        joined = " ".join(_texts(result))
        assert "Привет" in joined
        assert "你好世界" in joined
        assert "https://example.com/" in joined
        assert "\ufffd" not in "".join(_texts(result))

    def test_long_word_at_beginning_middle_end_and_min_chunk_size(self):
        long = "x" * 200
        for text in [
            f"{long} start middle {long} end {long}",
            f"{long} {long} start",
            f"start {long} {long}",
        ]:
            result = chunk_text(text, chunk_size=10, overlap=0)
            _assert_real_limits(result, 10)
            joined = "".join(_texts(result))
            assert re.sub(r"\s+", "", joined) == re.sub(r"\s+", "", text)
            assert joined.count("x") == text.count("x")
            assert "start" in joined.replace("\n", " ") or "start" in joined

    def test_split_by_words_contract_with_non_empty_current(self):
        text = "short " + "x" * 100
        pieces = chunker._split_by_words(text, 10)
        assert pieces
        assert all(_real_tokens(piece) <= 10 for piece in pieces)
        joined = "".join(pieces)
        assert joined.count("x") == 100
        assert "short" in joined

    def test_overlap_does_not_split_sentence_or_break_budget(self):
        text = (
            "Первое предложение. Второе предложение. "
            "Третье предложение. Четвертое предложение."
        )
        result = chunk_text(text, chunk_size=12, overlap=3)
        _assert_real_limits(result, 12)
        assert all(c.content.strip() for c in result)
        assert "Первое предложение." in result[0].content

    def test_no_break_spaces_preserved_when_splitting_into_chunks(self):
        word = "a\u00a0b\u202fc\u2007d"
        text = " ".join([word] * 30)
        result = chunk_text(text, chunk_size=12, overlap=0)
        assert result
        _assert_real_limits(result, 12)
        combined = " ".join(_texts(result))
        assert combined.count("\u00a0") == text.count("\u00a0")
        assert combined.count("\u202f") == text.count("\u202f")
        assert combined.count("\u2007") == text.count("\u2007")
        assert word in combined

    def test_overlap_does_not_split_long_word_tokens(self):
        long = "y" * 120
        text = f"alpha beta {long} gamma delta"
        result = chunk_text(text, chunk_size=12, overlap=5)
        _assert_real_limits(result, 12)
        assert sum(c.content.count("y") for c in result) == 120
        assert re.sub(r"\s+", "", "".join(_texts(result))).count("y") == 120

    def test_long_token_overlap_not_carried_into_middle_of_word(self):
        text = "start " + "z" * 80 + " finish"
        result = chunk_text(text, chunk_size=10, overlap=4)
        _assert_real_limits(result, 10)
        # Ни один чанк не должен начинаться/заканчиваться дублем части слова
        # сверх фактического входного текста.
        assert sum(c.content.count("z") for c in result) == 80

    def test_nested_sections_keep_metadata(self):
        text = "# A\n\n## B\n\nТекст B.\n\n### C\n\nТекст C."
        result = chunk_text(text, chunk_size=200, overlap=0)
        b = next(c for c in result if "Текст B" in c.content)
        c = next(c for c in result if "Текст C" in c.content)
        assert b.section == "A > B"
        assert b.heading == "B"
        assert c.section == "A > B > C"
        assert c.heading == "C"

    def test_same_heading_name_in_different_sections_not_mixed(self):
        text = "# A\n\n## Intro\n\nAlpha text.\n\n# B\n\n## Intro\n\nBeta text."
        result = chunk_text(text, chunk_size=200, overlap=0)
        alpha = next(c for c in result if "Alpha text" in c.content)
        beta = next(c for c in result if "Beta text" in c.content)
        assert alpha.section == "A > Intro"
        assert beta.section == "B > Intro"
        assert "Beta" not in alpha.content
        assert "Alpha" not in beta.content

    def test_repeated_heading_is_preserved_and_not_merged_across_occurrences(self):
        text = "# Повтор\n\nТекст один.\n\n# Повтор\n\nТекст два."
        result = chunk_text(text, chunk_size=200, overlap=0)
        combined = "\n".join(_texts(result))
        assert combined.count("# Повтор") == 2
        first = next(c for c in result if "Текст один" in c.content)
        second = next(c for c in result if "Текст два" in c.content)
        assert "Текст два" not in first.content
        assert "Текст один" not in second.content

    def test_multiline_list_preserved(self):
        text = "- item one\n  continuation\n- item two\n- item three"
        result = chunk_text(text, chunk_size=200, overlap=0)
        assert len(result) == 1
        assert "  continuation" in result[0].content
        assert "- item one\n  continuation" in result[0].content

    def test_multiline_list_overlap_preserves_whole_item(self):
        items = [
            "- item one\n  continuation one",
            "- item two\n  continuation two",
            "- item three\n  continuation three",
        ]
        text = "\n".join(items)
        result = chunk_text(text, chunk_size=16, overlap=8)
        _assert_real_limits(result, 16)
        joined_items = [
            item for chunk in result for item in items if item in chunk.content
        ]
        assert joined_items
        for chunk in result:
            for line in chunk.content.splitlines():
                if "continuation" in line:
                    assert line.startswith("  continuation")
                    assert line in " ".join(items)

    def test_large_list_splits_between_items_not_mid_item_when_possible(self):
        items = [f"- пункт номер {i} содержит несколько слов" for i in range(20)]
        text = "\n".join(items)
        result = chunk_text(text, chunk_size=25, overlap=0)
        _assert_real_limits(result, 25)
        assert len(result) > 1
        for chunk in result:
            for line in chunk.content.splitlines():
                if line.startswith("- "):
                    assert "пункт номер" in line

    def test_table_split_repeats_header_and_keeps_rows(self):
        header = "| H1 | H2 |"
        sep = "| --- | --- |"
        rows = [f"| r{i} | v{i} |" for i in range(20)]
        text = "\n".join([header, sep, *rows])
        result = chunk_text(text, chunk_size=40, overlap=0)
        _assert_real_limits(result, 40)
        assert len(result) > 1
        assert all("| H1 | H2 |" in c.content for c in result)
        for chunk in result:
            for line in chunk.content.splitlines():
                if line.startswith("| r"):
                    assert line in rows

    def test_table_row_kept_whole_and_escaped_pipe_preserved(self):
        text = "| A \\| B | C |\n| val1 | val2 |"
        result = chunk_text(text, chunk_size=200, overlap=0)
        assert len(result) == 1
        assert '| "A | B" | C |' in result[0].content
        assert "| val1 | val2 |" in result[0].content
        assert "A | B" in result[0].content
        assert result[0].content.count("\n") == 1

    def test_adjacent_tables_not_mixed(self):
        text = "| T1 | A |\n| T2 | B |\n\n| T3 | C |"
        result = chunk_text(text, chunk_size=200, overlap=0)
        assert len(result) == 2
        assert "T1" in result[0].content and "T3" not in result[0].content
        assert "T3" in result[1].content and "T1" not in result[1].content

    def test_table_single_column_empty_and_multiline_cells_roundtrip(self):
        text = "| Only |\n\n| A | B |\n| | |\n\n| x | y |\n| line1\\nline2 | |"
        result = chunk_text(text, chunk_size=200, overlap=0)
        assert result
        combined = "\n".join(_texts(result))
        assert "| Only |" in combined
        assert "| A | B |" in combined
        assert "line1\\nline2" in combined

    def test_no_duplicate_chunk_indexes(self):
        text = " ".join(["A"] * 100)
        result = chunk_text(text, chunk_size=20, overlap=5)
        assert [c.chunk_index for c in result] == list(range(len(result)))

    def test_section_headings_preserved_in_metadata(self):
        text = (
            "# Глава\n\n"
            + " ".join(["alpha"] * 40)
            + "\n\n## Раздел\n\n"
            + " ".join(["beta"] * 40)
        )
        result = chunk_text(text, chunk_size=15, overlap=0)
        _assert_real_limits(result, 15)
        assert any(c.section == "Глава" for c in result)
        assert any(
            c.heading == "Раздел" and c.section == "Глава > Раздел" for c in result
        )
        combined = "\n".join(_texts(result))
        assert "# Глава" in combined
        assert "## Раздел" in combined

    def test_support_nine_heading_levels(self):
        text = "######### H9\n\nТекст"
        result = chunk_text(text, chunk_size=100, overlap=0)
        chunk = next(c for c in result if "Текст" in c.content)
        assert chunk.section == "H9"
        assert chunk.heading == "H9"
        assert "######### H9" in chunk.content

    def test_too_long_heading_does_not_break_chunking(self):
        text = "# " + "H" * 200 + "\n\n" + " ".join(["word"] * 60)
        result = chunk_text(text, chunk_size=20, overlap=5)
        _assert_real_limits(result, 20)

    def test_list_items_kept_as_block(self):
        text = "# Список\n\n- первый пункт\n- второй пункт\n- третий пункт\n\nПосле списка."
        result = chunk_text(text, chunk_size=200, overlap=0)
        assert len(result) == 1
        assert "- первый пункт" in result[0].content
        assert "- третий пункт" in result[0].content
        assert result[0].section == "Список"

    def test_table_rows_kept_together_without_leading_pipes(self):
        text = "Кол1 | Кол2\nA | B\nC | D\nE | F"
        result = chunk_text(text, chunk_size=200, overlap=0)
        assert len(result) == 1
        assert "A | B" in result[0].content
        assert "E | F" in result[0].content

    def test_pdf_page_marker_sets_page_metadata(self):
        text = (
            "\ue000PAGE:1\ue001\n\n# Intro\n\nТекст первой страницы.\n\n"
            "\ue000PAGE:2\ue001\n\nТекст второй страницы."
        )
        result = chunk_text(text, chunk_size=200, overlap=0)
        page1 = next(c for c in result if "первой" in c.content)
        page2 = next(c for c in result if "второй" in c.content)
        assert page1.page == 1
        assert page1.section == "Intro"
        assert page2.page == 2
        assert page2.section == "Intro"
        assert all("PAGE:" not in c.content for c in result)

    def test_user_text_page_marker_is_not_treated_as_metadata(self):
        text = "Это обычный текст.\n[Страница 42]\nПродолжение."
        result = chunk_text(text, chunk_size=200, overlap=0)
        assert len(result) == 1
        assert result[0].page is None
        assert "[Страница 42]" in result[0].content

    def test_does_not_mix_sections(self):
        text = "# Доставка\n\nУсловия доставки.\n\n# Возврат\n\nУсловия возврата."
        result = chunk_text(text, chunk_size=200, overlap=0)
        assert len(result) == 2
        assert result[0].section == "Доставка"
        assert result[1].section == "Возврат"
        assert "Условия доставки." in result[0].content
        assert "Условия возврата." in result[1].content

    def test_overlap_does_not_cross_sections_or_pages(self):
        doc = ExtractedDocument(
            blocks=(
                ExtractedBlock(kind="heading", text="A", level=1, page=1),
                ExtractedBlock(
                    kind="paragraph",
                    text=" ".join(f"alpha{i}" for i in range(20)),
                    page=1,
                ),
                ExtractedBlock(kind="heading", text="B", level=1, page=1),
                ExtractedBlock(
                    kind="paragraph",
                    text=" ".join(f"beta{i}" for i in range(20)),
                    page=1,
                ),
                ExtractedBlock(kind="paragraph", text="gamma page two", page=2),
            )
        )
        result = chunk_text(doc, chunk_size=15, overlap=5)
        a_chunks = [c for c in result if c.section == "A" and c.page == 1]
        b_chunks = [c for c in result if c.section == "B" and c.page == 1]
        page2 = [c for c in result if c.page == 2]
        assert a_chunks and b_chunks and page2
        assert all("beta" not in c.content for c in a_chunks)
        assert all("alpha" not in c.content for c in b_chunks)
        assert all(c.page == 2 for c in page2)
        assert all("beta" not in c.content and "alpha" not in c.content for c in page2)
        for chunk in result:
            assert chunk.token_count <= 15
            assert chunk.token_count == _real_tokens(chunk.content)

    def test_per_fragment_metadata_matches_content(self):
        text = (
            "# Chapter One\n\n"
            + " ".join(f"one{i}" for i in range(30))
            + "\n\n## Section X\n\n"
            + " ".join(f"x{i}" for i in range(25))
            + "\n\n## Section Y\n\n"
            + " ".join(f"y{i}" for i in range(25))
        )
        result = chunk_text(text, chunk_size=14, overlap=4)
        _assert_real_limits(result, 14)
        for chunk in result:
            if "one" in chunk.content:
                assert chunk.section == "Chapter One"
                assert chunk.heading == "Chapter One"
            if "x0" in chunk.content or any(
                f"x{i}" in chunk.content for i in range(25)
            ):
                assert chunk.section == "Chapter One > Section X"
                assert chunk.heading == "Section X"
            if any(f"y{i}" in chunk.content for i in range(25)):
                assert chunk.section == "Chapter One > Section Y"
                assert chunk.heading == "Section Y"
            assert not (
                any(f"x{i}" in chunk.content for i in range(25))
                and any(f"y{i}" in chunk.content for i in range(25))
            )

    def test_structured_document_overlap_tables_lists_and_pages(self):
        rows = tuple(tuple(f"r{i}c{j}" for j in range(2)) for i in range(12))
        doc = ExtractedDocument(
            blocks=(
                ExtractedBlock(kind="heading", text="Глава", level=1, page=3),
                ExtractedBlock(
                    kind="list",
                    text="- первый пункт\n  продолжение\n- второй пункт",
                    page=3,
                ),
                ExtractedBlock(kind="table", rows=rows, header_rows=1, page=3),
                ExtractedBlock(kind="heading", text="Следующая", level=1, page=4),
                ExtractedBlock(kind="paragraph", text="Текст главы два.", page=4),
            )
        )
        result = chunk_text(doc, chunk_size=30, overlap=5)
        _assert_real_limits(result, 30)
        table_chunks = [c for c in result if "r0c0" in c.content]
        assert table_chunks
        assert all(c.page == 3 for c in table_chunks)
        list_chunk = next(c for c in result if "первый пункт" in c.content)
        assert "  продолжение" in list_chunk.content
        assert list_chunk.section == "Глава"
        last = next(c for c in result if "Текст главы два." in c.content)
        assert last.page == 4
        assert last.section == "Следующая"
        assert last.heading == "Следующая"

    def test_reproducible_for_same_input_and_config(self):
        text = "# Заголовок\n\n" + ("Абзац текста. " * 80)
        a = chunk_text(text, chunk_size=30, overlap=5)
        b = chunk_text(text, chunk_size=30, overlap=5)
        assert [
            (c.chunk_index, c.content, c.page, c.section, c.heading, c.token_count)
            for c in a
        ] == [
            (c.chunk_index, c.content, c.page, c.section, c.heading, c.token_count)
            for c in b
        ]

    def test_extracted_document_reproducible(self):
        doc = ExtractedDocument(
            blocks=(
                ExtractedBlock(kind="heading", text="A", level=1, page=1),
                ExtractedBlock(
                    kind="paragraph",
                    text=" ".join(f"w{i}" for i in range(50)),
                    page=1,
                ),
            )
        )
        first = chunk_text(doc, chunk_size=20, overlap=4)
        second = chunk_text(doc, chunk_size=20, overlap=4)
        assert first == second


class TestChunkingVersion:
    def test_uses_configured_chunking_version(self):
        with patch("app.tasks.chunker.settings.CHUNKING_VERSION", "v3"), patch(
            "app.tasks.chunker.settings.KNOWLEDGE_CHUNK_SIZE", 400
        ), patch("app.tasks.chunker.settings.KNOWLEDGE_CHUNK_OVERLAP", 40), patch(
            "app.tasks.chunker.settings.EMBEDDING_MODEL", "text-embedding-3-small"
        ):
            reset_tokenizer_cache()
            assert get_chunking_version() == "v3-cs400-ov40-tok-cl100k_base"

    def test_version_bump_changes_result(self):
        with patch("app.tasks.chunker.settings.CHUNKING_VERSION", "v1"):
            first = get_chunking_version(500, 50)
        with patch("app.tasks.chunker.settings.CHUNKING_VERSION", "v2"):
            second = get_chunking_version(500, 50)
        assert first != second
        assert "cs500-ov50" in first
        assert "cs500-ov50" in second

    def test_zero_overlap_is_not_confused_with_default(self):
        with patch("app.tasks.chunker.settings.KNOWLEDGE_CHUNK_OVERLAP", 40):
            zero = get_chunking_version(400, 0)
            defaulted = get_chunking_version(400, None)
        assert zero.endswith("ov0-tok-cl100k_base") or "-ov0-tok-" in zero
        assert "-ov40-tok-" in defaulted
        assert zero != defaulted

    def test_explicit_chunk_size_override_reflected(self):
        with patch("app.tasks.chunker.settings.KNOWLEDGE_CHUNK_SIZE", 400):
            explicit = get_chunking_version(120, None)
            defaulted = get_chunking_version(None, None)
        assert "-cs120-" in explicit
        assert "-cs400-" in defaulted
        assert explicit != defaulted

    def test_chunk_text_resolves_zero_overlap_explicitly(self):
        text = " ".join([f"w{i}" for i in range(30)])
        with patch("app.tasks.chunker.settings.KNOWLEDGE_CHUNK_OVERLAP", 5):
            zero = chunk_text(text, chunk_size=10, overlap=0)
            defaulted = chunk_text(text, chunk_size=10, overlap=None)
        _assert_real_limits(zero, 10)
        _assert_real_limits(defaulted, 10)
        zero_words = [w for c in zero for w in c.content.split()]
        default_words = [w for c in defaulted for w in c.content.split()]
        assert len(default_words) > len(zero_words)
        _assert_unique_word_stream(zero, text.split(), overlap_limit=0)


class TestChunkingConfigValidation:
    def test_rejects_overlap_equal_to_size(self):
        with pytest.raises(ValidationError):
            Settings(KNOWLEDGE_CHUNK_SIZE=40, KNOWLEDGE_CHUNK_OVERLAP=40)

    def test_rejects_overlap_greater_than_size(self):
        with pytest.raises(ValidationError):
            Settings(KNOWLEDGE_CHUNK_SIZE=40, KNOWLEDGE_CHUNK_OVERLAP=41)

    def test_rejects_negative_overlap(self):
        with pytest.raises(ValidationError):
            Settings(KNOWLEDGE_CHUNK_SIZE=40, KNOWLEDGE_CHUNK_OVERLAP=-1)

    def test_rejects_non_positive_size(self):
        with pytest.raises(ValidationError):
            Settings(KNOWLEDGE_CHUNK_SIZE=0)
        with pytest.raises(ValidationError):
            Settings(KNOWLEDGE_CHUNK_SIZE=-10)

    def test_rejects_chunk_size_over_model_limit(self):
        with pytest.raises(ValidationError):
            Settings(KNOWLEDGE_CHUNK_SIZE=9000, EMBEDDING_MAX_INPUT_TOKENS=8191)

    def test_rejects_chunk_size_over_configured_limit(self):
        with pytest.raises(ValidationError):
            Settings(KNOWLEDGE_CHUNK_SIZE=300, EMBEDDING_MAX_INPUT_TOKENS=100)

    def test_accepts_boundary_values(self):
        cfg = Settings(
            KNOWLEDGE_CHUNK_SIZE=100,
            KNOWLEDGE_CHUNK_OVERLAP=0,
            EMBEDDING_MAX_INPUT_TOKENS=100,
        )
        assert cfg.KNOWLEDGE_CHUNK_SIZE == 100
        assert cfg.KNOWLEDGE_CHUNK_OVERLAP == 0
        assert cfg.embedding_input_token_limit() == 100

    def test_accepts_zero_overlap_less_than_size(self):
        cfg = Settings(KNOWLEDGE_CHUNK_SIZE=1, KNOWLEDGE_CHUNK_OVERLAP=0)
        assert cfg.KNOWLEDGE_CHUNK_OVERLAP == 0

    def test_known_model_limit_is_respected(self):
        cfg = Settings(
            EMBEDDING_MODEL="text-embedding-3-small",
            EMBEDDING_MAX_INPUT_TOKENS=9000,
            KNOWLEDGE_CHUNK_SIZE=8191,
            KNOWLEDGE_CHUNK_OVERLAP=40,
        )
        assert cfg.embedding_input_token_limit() == 8191
        with pytest.raises(ValidationError):
            Settings(
                EMBEDDING_MODEL="text-embedding-3-small",
                EMBEDDING_MAX_INPUT_TOKENS=9000,
                KNOWLEDGE_CHUNK_SIZE=8192,
                KNOWLEDGE_CHUNK_OVERLAP=40,
            )
