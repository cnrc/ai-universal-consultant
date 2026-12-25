"""Миграция метаданных чанков: nullable-поля, без backfill и массового reindex."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Integer, String, Text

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
        self.added: list[tuple[str, Any]] = []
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
    columns: dict[str, Any] = {column.name: column for _, column in fake_op.added}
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


MIGRATION_0025_PATH = (
    Path(__file__).resolve().parents[2]
    / "alembic"
    / "versions"
    / "20261223_0025_expand_chunk_source_text.py"
)


def _load_migration_0025():
    spec = importlib.util.spec_from_file_location("migration_0025", MIGRATION_0025_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeScalarResult:
    def __init__(self, value: int) -> None:
        self._value = value

    def scalar(self) -> int:
        return self._value


class _FakeBind:
    def __init__(self, long_count: int) -> None:
        self.long_count = long_count
        self.statements: list[Any] = []
        self.params: list[dict[str, Any]] = []

    def execute(self, statement, params=None) -> _FakeScalarResult:
        self.statements.append(statement)
        self.params.append(dict(params or {}))
        return _FakeScalarResult(self.long_count)


class _FakeAlterOp:
    def __init__(self, long_count: int = 0) -> None:
        self.alters: list[tuple[tuple, dict]] = []
        self.bind = _FakeBind(long_count)

    def get_bind(self) -> _FakeBind:
        return self.bind

    def alter_column(self, *args, **kwargs) -> None:
        self.alters.append((args, kwargs))


def test_migration_0025_alters_source_to_text_for_already_migrated_databases():
    migration = _load_migration_0025()
    assert migration.revision == "0025"
    assert migration.down_revision == "0024"
    fake_op = _FakeAlterOp()
    migration.op = fake_op
    migration.upgrade()

    assert len(fake_op.alters) == 1
    args, kwargs = fake_op.alters[0]
    assert args == ("knowledge_chunk", "source")
    assert isinstance(kwargs["existing_type"], String)
    assert kwargs["existing_type"].length == 500
    assert isinstance(kwargs["type_"], Text)
    assert kwargs["nullable"] is True


def test_migration_0025_downgrade_restores_column_type_definition():
    migration = _load_migration_0025()
    fake_op = _FakeAlterOp(long_count=0)
    migration.op = fake_op
    migration.downgrade()
    assert len(fake_op.bind.statements) == 1
    assert "length(source) > :limit" in str(fake_op.bind.statements[0])
    assert "LIMIT 1" in str(fake_op.bind.statements[0])
    assert fake_op.bind.params == [{"limit": 500}]
    assert len(fake_op.alters) == 1
    _, kwargs = fake_op.alters[0]
    assert isinstance(kwargs["existing_type"], Text)
    assert isinstance(kwargs["type_"], String)
    assert kwargs["type_"].length == 500


def test_migration_0025_downgrade_refuses_long_source_values():
    migration = _load_migration_0025()
    fake_op = _FakeAlterOp(long_count=1)
    migration.op = fake_op

    with pytest.raises(RuntimeError, match="longer than 500"):
        migration.downgrade()

    assert len(fake_op.bind.statements) == 1
    assert fake_op.bind.params == [{"limit": 500}]
    assert fake_op.alters == []
