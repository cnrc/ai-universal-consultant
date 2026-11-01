from unittest.mock import patch

import pytest

from app.tasks.chunker import chunk_text, get_chunking_version


class TestChunkText:
    def test_empty_text_returns_empty_list(self):
        assert chunk_text("") == []

    def test_text_shorter_than_chunk_size(self):
        text = "Hello, world!"
        result = chunk_text(text, chunk_size=100, overlap=0)
        assert result == [text]

    def test_text_equal_to_chunk_size(self):
        text = "A" * 50
        result = chunk_text(text, chunk_size=50, overlap=0)
        assert result == [text]

    def test_splits_into_multiple_chunks(self):
        text = "A" * 200
        result = chunk_text(text, chunk_size=50, overlap=0)
        assert len(result) == 4
        assert all(len(c) <= 50 for c in result)

    def test_overlap_between_chunks(self):
        text = "A" * 100
        result = chunk_text(text, chunk_size=50, overlap=10)
        assert len(result) == 3
        assert result[0] == "A" * 50
        assert result[1] == "A" * 50
        assert result[2] == "A" * 20

    def test_split_at_paragraph_boundary(self):
        text = "First paragraph.\n\nSecond paragraph.\n\nThird paragraph."
        result = chunk_text(text, chunk_size=30, overlap=0)
        assert len(result) >= 2
        assert all(
            c in result
            for c in [
                "First paragraph.\n\n",
                "Second paragraph.\n\n",
                "Third paragraph.",
            ]
        )

    def test_split_at_newline(self):
        text = "First line.\nSecond line.\nThird line."
        result = chunk_text(text, chunk_size=20, overlap=0)
        assert len(result) >= 2

    def test_split_at_sentence_boundary(self):
        text = "First sentence. Second sentence. Third sentence."
        result = chunk_text(text, chunk_size=20, overlap=0)
        assert len(result) >= 2
        assert all(
            c in result
            for c in ["First sentence. ", "Second sentence. ", "Third sentence."]
        )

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
        text = "A" * 200
        result = chunk_text(text, chunk_size=100, overlap=50)
        assert len(result) == 3
        assert result[0] == "A" * 100
        assert result[1] == "A" * 100
        assert result[2] == "A" * 100

    def test_no_duplicate_content(self):
        text = "A" * 100
        result = chunk_text(text, chunk_size=50, overlap=25)
        total_content = "".join(result)
        assert total_content.count("A") == 100 + 2 * 25


class TestChunkingVersion:
    def test_uses_configured_chunking_version(self):
        with patch("app.tasks.chunker.settings.CHUNKING_VERSION", "v2"), patch(
            "app.tasks.chunker.settings.KNOWLEDGE_CHUNK_SIZE", 1000
        ), patch("app.tasks.chunker.settings.KNOWLEDGE_CHUNK_OVERLAP", 200):
            assert get_chunking_version() == "v2-cs1000-ov200"

    def test_version_bump_changes_result(self):
        with patch("app.tasks.chunker.settings.CHUNKING_VERSION", "v1"):
            first = get_chunking_version(500, 50)
        with patch("app.tasks.chunker.settings.CHUNKING_VERSION", "v2"):
            second = get_chunking_version(500, 50)
        assert first == "v1-cs500-ov50"
        assert second == "v2-cs500-ov50"
        assert first != second
