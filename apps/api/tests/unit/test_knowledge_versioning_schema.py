import pytest
from sqlalchemy import Integer, Text

from app.models.phase2 import KnowledgeChunk, KnowledgeDocument

VERSIONING_DOCUMENT_COLUMNS = [
    "content_hash",
    "embedding_provider",
    "embedding_model",
    "embedding_version",
    "chunking_version",
    "document_version",
    "active_document_version",
]

VERSIONING_CHUNK_COLUMNS = [
    "embedding_version",
    "document_version",
    "page",
    "section",
    "heading",
    "source",
    "token_count",
]


@pytest.mark.parametrize("column", VERSIONING_DOCUMENT_COLUMNS)
def test_document_has_versioning_column(column: str):
    assert column in KnowledgeDocument.__table__.columns


@pytest.mark.parametrize("column", VERSIONING_CHUNK_COLUMNS)
def test_chunk_has_versioning_column(column: str):
    assert column in KnowledgeChunk.__table__.columns


def test_document_version_defaults_to_one():
    column = KnowledgeDocument.__table__.columns["document_version"]
    assert column.nullable is False
    assert column.default is not None and column.default.arg == 1


def test_chunk_version_defaults_to_one():
    column = KnowledgeChunk.__table__.columns["document_version"]
    assert column.nullable is False
    assert column.default is not None and column.default.arg == 1


def test_active_document_version_is_nullable():
    column = KnowledgeDocument.__table__.columns["active_document_version"]
    assert column.nullable is True


def test_content_hash_is_indexed():
    assert KnowledgeDocument.__table__.columns["content_hash"].index is True


@pytest.mark.parametrize(
    ("column_name", "expected_type"),
    [
        ("page", Integer),
        ("section", Text),
        ("heading", Text),
        ("source", Text),
        ("token_count", Integer),
    ],
)
def test_chunk_metadata_columns_are_nullable_and_typed(column_name, expected_type):
    column = KnowledgeChunk.__table__.columns[column_name]
    assert isinstance(column.type, expected_type)
    assert column.nullable is True


def test_chunk_source_and_document_source_url_types_match():
    chunk_source = KnowledgeChunk.__table__.columns["source"]
    document_source = KnowledgeDocument.__table__.columns["source_url"]
    assert isinstance(chunk_source.type, Text)
    assert isinstance(document_source.type, Text)
