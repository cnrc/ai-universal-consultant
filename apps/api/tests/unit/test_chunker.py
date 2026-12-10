from unittest.mock import patch

import pytest

from app.tasks.chunker import chunk_text, count_tokens, get_chunking_version


def _texts(chunks):
    return [c.content for c in chunks]


class TestChunkText:
    def test_empty_text_returns_empty_list(self):
        assert chunk_text("") == []

    def test_text_shorter_than_chunk_size(self):
        text = "Hello, world!"
        result = chunk_text(text, chunk_size=100, overlap=0)
        assert _texts(result) == [text]
        assert result[0].token_count == count_tokens(text)

    def test_text_equal_to_chunk_size(self):
        text = "one two three four five"
        size = count_tokens(text)
        result = chunk_text(text, chunk_size=size, overlap=0)
        assert _texts(result) == [text]

    def test_splits_into_multiple_chunks(self):
        text = " ".join(["word"] * 200)
        result = chunk_text(text, chunk_size=50, overlap=0)
        assert len(result) >= 4
        assert all(c.token_count <= 50 for c in result)
        assert " ".join(_texts(result)).replace("\n\n", " ").split() == text.split()

    def test_overlap_between_chunks(self):
        text = " ".join([f"w{i}" for i in range(100)])
        result = chunk_text(text, chunk_size=20, overlap=5)
        assert len(result) > 2
        # overlap means some tail tokens of previous appear in next
        prev_tail = _texts(result)[0].split()[-5:]
        assert prev_tail == _texts(result)[1].split()[:5]

    def test_split_at_paragraph_boundary(self):
        text = "First paragraph.\n\nSecond paragraph.\n\nThird paragraph."
        result = chunk_text(text, chunk_size=4, overlap=0)
        assert len(result) >= 2
        assert any("First paragraph." in c.content for c in result)
        assert any("Second paragraph." in c.content for c in result)

    def test_split_at_sentence_boundary(self):
        text = "First sentence. Second sentence. Third sentence. Fourth sentence."
        result = chunk_text(text, chunk_size=6, overlap=0)
        assert len(result) >= 2
        # no broken mid-word chunks
        assert all(c.content.strip() for c in result)
        combined = " ".join(_texts(result))
        assert "First sentence." in combined
        assert "Fourth sentence." in combined

    def test_does_not_split_inside_sentence_when_possible(self):
        text = "One two three four five six. Seven eight nine ten eleven twelve."
        result = chunk_text(text, chunk_size=8, overlap=0)
        assert _texts(result)[0].strip().endswith("six.")

    def test_chunk_size_must_be_positive(self):
        with pytest.raises(ValueError, match="chunk_size должен быть положительным"):
            chunk_text("text", chunk_size=0)

    def test_overlap_cannot_be_negative(self):
        with pytest.raises(ValueError, match="overlap не может быть отрицательным"):
            chunk_text("text", chunk_size=100, overlap=-1)

    def test_overlap_must_be_less_than_chunk_size(self):
        with pytest.raises(ValueError, match="overlap должен быть меньше chunk_size"):
            chunk_text("text", chunk_size=50, overlap=50)

    def test_large_overlap_still_works(self):
        text = " ".join(["token"] * 200)
        result = chunk_text(text, chunk_size=50, overlap=20)
        assert len(result) > 3
        assert all(c.token_count <= 50 for c in result)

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

        assert result
        assert all(c.token_count <= 15 for c in result)
        assert any(c.section == "Глава" for c in result)
        assert any(
            c.heading == "Раздел" and c.section == "Глава > Раздел" for c in result
        )
        # heading text should not be lost
        combined = "\n".join(_texts(result))
        assert "# Глава" in combined
        assert "## Раздел" in combined

    def test_too_long_heading_does_not_break_chunking(self):
        text = "# " + "H" * 200 + "\n\n" + " ".join(["word"] * 60)
        result = chunk_text(text, chunk_size=20, overlap=5)

        assert result
        assert all(c.token_count <= 20 for c in result)
        assert all(c.content.strip() for c in result)

    def test_list_items_kept_as_block(self):
        text = "# Список\n\n- первый пункт\n- второй пункт\n- третий пункт\n\nПосле списка."
        result = chunk_text(text, chunk_size=200, overlap=0)
        assert len(result) == 1
        assert "- первый пункт" in result[0].content
        assert "- третий пункт" in result[0].content
        assert result[0].section == "Список"

    def test_large_list_splits_between_items_not_mid_item_when_possible(self):
        items = [f"- пункт номер {i} содержит несколько слов" for i in range(20)]
        text = "\n".join(items)
        result = chunk_text(text, chunk_size=25, overlap=0)
        assert len(result) > 1
        # each chunk content should contain complete list markers at line starts
        for chunk in result:
            for line in chunk.content.splitlines():
                if line.startswith("- "):
                    assert "пункт номер" in line

    def test_table_rows_kept_together(self):
        text = "Кол1 | Кол2\nA | B\nC | D\nE | F"
        result = chunk_text(text, chunk_size=200, overlap=0)
        assert len(result) == 1
        assert "A | B" in result[0].content
        assert "E | F" in result[0].content

    def test_pdf_page_marker_sets_page_metadata(self):
        text = "[Страница 1]\n\n# Intro\n\nТекст первой страницы.\n\n[Страница 2]\n\nТекст второй страницы."
        result = chunk_text(text, chunk_size=200, overlap=0)
        assert any(c.page == 1 for c in result)
        assert any(c.page == 2 for c in result)
        assert all("[Страница" not in c.content for c in result)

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


class TestChunkingVersion:
    def test_uses_configured_chunking_version(self):
        with patch("app.tasks.chunker.settings.CHUNKING_VERSION", "v2"), patch(
            "app.tasks.chunker.settings.KNOWLEDGE_CHUNK_SIZE", 400
        ), patch("app.tasks.chunker.settings.KNOWLEDGE_CHUNK_OVERLAP", 40):
            assert get_chunking_version() == "v2-cs400-ov40-tok"

    def test_version_bump_changes_result(self):
        with patch("app.tasks.chunker.settings.CHUNKING_VERSION", "v1"):
            first = get_chunking_version(500, 50)
        with patch("app.tasks.chunker.settings.CHUNKING_VERSION", "v2"):
            second = get_chunking_version(500, 50)
        assert first == "v1-cs500-ov50-tok"
        assert second == "v2-cs500-ov50-tok"
        assert first != second
