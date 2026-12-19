"""Миграция метаданных чанков: nullable-поля, без backfill и массового reindex."""

import importlib.util
from pathlib import Path

from sqlalchemy import Integer, Text

MIGRATION_PATH = (
    Path(__file__).resolve().parents[2]
    / "alembic"
    / "versions"
    / "20261028_0024_add_chunk_metadata.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("migration_0024", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeOp:
    def __init__(self) -> None:
        self.added: list[tuple[str, object]] = []
        self.dropped: list[tuple[str, str]] = []
        self.executed: list[object] = []

    def add_column(self, table_name: str, column) -> None:
        self.added.append((table_name, column))

    def drop_column(self, table_name: str, column_name: str) -> None:
        self.dropped.append((table_name, column_name))

    def execute(self, statement) -> None:
        self.executed.append(statement)


def test_migration_0024_adds_nullable_metadata_columns_without_backfill():
    migration = _load_migration()
    assert migration.revision == "0024"
    assert migration.down_revision == "0023"

    fake_op = _FakeOp()
    migration.op = fake_op
    migration.upgrade()

    assert fake_op.executed == []
    assert all(table == "knowledge_chunk" for table, _ in fake_op.added)
    columns = {column.name: column for _, column in fake_op.added}
    assert set(columns) == {"page", "section", "heading", "source", "token_count"}
    assert isinstance(columns["page"].type, Integer)
    assert isinstance(columns["token_count"].type, Integer)
    assert isinstance(columns["section"].type, Text)
    assert isinstance(columns["heading"].type, Text)
    assert isinstance(columns["source"].type, Text)
    assert all(column.nullable is True for column in columns.values())
    assert all(
        getattr(column, "server_default", None) is None for column in columns.values()
    )


def test_migration_0024_downgrade_removes_only_added_columns():
    migration = _load_migration()
    fake_op = _FakeOp()
    migration.op = fake_op
    migration.downgrade()

    assert fake_op.executed == []
    assert fake_op.added == []
    assert {name for table, name in fake_op.dropped} == {
        "page",
        "section",
        "heading",
        "source",
        "token_count",
    }
    assert all(table == "knowledge_chunk" for table, _ in fake_op.dropped)
