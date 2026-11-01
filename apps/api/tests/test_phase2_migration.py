"""
Интеграционные тесты для миграции фазы 2.

Требует запущенный PostgreSQL с pgvector.
Запуск: pytest -m integration tests/test_phase2_migration.py
"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings

engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)

TENANT_TABLES = [
    "user",
    "agent",
    "prompt_template",
    "llm_provider_config",
    "api_key",
    "api_key_domain",
]

ALL_TABLES = ["customer_account", *TENANT_TABLES]


@pytest.mark.integration
@pytest.mark.anyio
async def test_all_phase2_tables_exist():
    """Проверяет, что все 7 таблиц фазы 2 созданы."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = ANY(:tables)"
            ),
            {"tables": ALL_TABLES},
        )
        existing = {row[0] for row in result.fetchall()}
        missing = set(ALL_TABLES) - existing
        assert (
            not missing
        ), f"Таблицы не созданы: {missing}. Примените миграцию: alembic upgrade head"


@pytest.mark.integration
@pytest.mark.anyio
async def test_tenant_tables_have_customer_id():
    """Проверяет, что все tenant-aware таблицы имеют колонку customer_id."""
    async with engine.connect() as conn:
        for table in TENANT_TABLES:
            result = await conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = :table AND column_name = 'customer_id'"
                ),
                {"table": table},
            )
            assert (
                result.fetchone() is not None
            ), f"Таблица {table} не содержит колонку customer_id"


@pytest.mark.integration
@pytest.mark.anyio
async def test_unique_constraints_exist():
    """Проверяет уникальные ограничения на tenant-aware таблицах."""
    expected_constraints = {
        "uq_agent_customer_name": ("agent", ["customer_id", "name"]),
        "uq_prompt_template_customer_name": (
            "prompt_template",
            ["customer_id", "name"],
        ),
        "uq_llm_provider_config_customer_provider_model": (
            "llm_provider_config",
            ["customer_id", "provider_type", "model_name"],
        ),
        "uq_api_key_domain_customer_key_domain": (
            "api_key_domain",
            ["customer_id", "api_key_id", "domain_name"],
        ),
    }

    async with engine.connect() as conn:
        for constraint_name, (table, columns) in expected_constraints.items():
            result = await conn.execute(
                text("""
                    SELECT array_agg(att.attname ORDER BY ck.ord) AS cols
                    FROM pg_constraint con
                    JOIN pg_namespace ns ON con.connamespace = ns.oid
                    JOIN pg_class cls ON con.conrelid = cls.oid
                    JOIN unnest(con.conkey) WITH ORDINALITY AS ck(attnum, ord) ON TRUE
                    JOIN pg_attribute att ON att.attrelid = cls.oid AND att.attnum = ck.attnum
                    WHERE ns.nspname = 'public'
                      AND cls.relname = :table
                      AND con.conname = :name
                      AND con.contype = 'u'
                    GROUP BY con.conname
                    """),
                {"table": table, "name": constraint_name},
            )
            actual_columns = result.scalar_one_or_none()
            assert actual_columns == columns, (
                f"Уникальное ограничение {constraint_name} найдено, но колонки отличаются: "
                f"ожидалось {columns}, фактически {actual_columns}"
            )


@pytest.mark.integration
@pytest.mark.anyio
async def test_customer_account_columns():
    """Проверяет структуру таблицы customer_account."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT column_name, data_type, is_nullable "
                "FROM information_schema.columns "
                "WHERE table_name = 'customer_account'"
            )
        )
        columns = {
            row[0]: {"type": row[1], "nullable": row[2]} for row in result.fetchall()
        }

        assert columns["id"]["type"] == "uuid"
        assert columns["name"]["type"] == "character varying"
        assert columns["description"]["type"] == "text"
        assert columns["status"]["type"] == "character varying"
        assert columns["created_at"]["type"] == "timestamp with time zone"


@pytest.mark.integration
@pytest.mark.anyio
async def test_user_columns():
    """Проверяет структуру таблицы user."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT column_name, data_type, is_nullable "
                "FROM information_schema.columns "
                "WHERE table_name = 'user'"
            )
        )
        columns = {
            row[0]: {"type": row[1], "nullable": row[2]} for row in result.fetchall()
        }

        assert columns["customer_id"]["type"] == "uuid"
        assert columns["email"]["type"] == "character varying"
        assert columns["password_hash"]["type"] == "text"
        assert columns["role"]["type"] == "character varying"
        assert columns["last_login"]["type"] == "timestamp with time zone"


@pytest.mark.integration
@pytest.mark.anyio
async def test_llm_provider_config_columns():
    """Проверяет структуру таблицы llm_provider_config."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT column_name, data_type, is_nullable "
                "FROM information_schema.columns "
                "WHERE table_name = 'llm_provider_config'"
            )
        )
        columns = {
            row[0]: {"type": row[1], "nullable": row[2]} for row in result.fetchall()
        }

        assert columns["customer_id"]["type"] == "uuid"
        assert columns["provider_type"]["type"] == "character varying"
        assert columns["model_name"]["type"] == "character varying"
        assert (
            columns["settings"]["type"] == "jsonb"
            or columns["settings"]["type"] == "json"
        )


@pytest.mark.integration
@pytest.mark.anyio
async def test_agent_columns():
    """Проверяет структуру таблицы agent."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT column_name, data_type, is_nullable "
                "FROM information_schema.columns "
                "WHERE table_name = 'agent'"
            )
        )
        columns = {
            row[0]: {"type": row[1], "nullable": row[2]} for row in result.fetchall()
        }

        assert columns["customer_id"]["type"] == "uuid"
        assert columns["provider_config_id"]["nullable"] == "YES"
        assert columns["prompt_template_id"]["nullable"] == "YES"
        assert columns["name"]["type"] == "character varying"
        assert columns["is_active"]["type"] == "boolean"
        assert columns["tone_of_voice"]["nullable"] == "YES"


@pytest.mark.integration
@pytest.mark.anyio
async def test_api_key_columns():
    """Проверяет структуру таблицы api_key."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT column_name, data_type, is_nullable "
                "FROM information_schema.columns "
                "WHERE table_name = 'api_key'"
            )
        )
        columns = {
            row[0]: {"type": row[1], "nullable": row[2]} for row in result.fetchall()
        }

        assert columns["customer_id"]["type"] == "uuid"
        assert columns["agent_id"]["type"] == "uuid"
        assert columns["key_hash"]["type"] == "text"
        assert columns["name"]["type"] == "character varying"


@pytest.mark.integration
@pytest.mark.anyio
async def test_api_key_domain_columns():
    """Проверяет структуру таблицы api_key_domain."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT column_name, data_type, is_nullable "
                "FROM information_schema.columns "
                "WHERE table_name = 'api_key_domain'"
            )
        )
        columns = {
            row[0]: {"type": row[1], "nullable": row[2]} for row in result.fetchall()
        }

        assert columns["customer_id"]["type"] == "uuid"
        assert columns["api_key_id"]["type"] == "uuid"
        assert columns["domain_name"]["type"] == "character varying"


@pytest.mark.integration
@pytest.mark.anyio
async def test_tables_without_updated_at():
    """Проверяет, что customer_account, api_key, api_key_domain
    не имеют колонки updated_at (по доменной модели)."""
    tables_without = ["customer_account", "api_key", "api_key_domain"]
    async with engine.connect() as conn:
        for table in tables_without:
            result = await conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = :table AND column_name = 'updated_at'"
                ),
                {"table": table},
            )
            assert (
                result.fetchone() is None
            ), f"Таблица {table} не должна содержать колонку updated_at"


@pytest.mark.integration
@pytest.mark.anyio
async def test_agent_composite_indexes():
    """Проверяет составные индексы на таблице agent."""
    expected_indexes = [
        "ix_agent_customer_provider_config",
        "ix_agent_customer_prompt_template",
    ]
    async with engine.connect() as conn:
        for index_name in expected_indexes:
            result = await conn.execute(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE tablename = 'agent' AND indexname = :name"
                ),
                {"name": index_name},
            )
            assert (
                result.fetchone() is not None
            ), f"Составной индекс {index_name} не найден на таблице agent"


@pytest.mark.integration
@pytest.mark.anyio
async def test_user_email_unique_index_is_case_insensitive():
    """Email — логин: уникальность по lower(email), а не по сырому значению."""
    async with engine.connect() as conn:
        indexdef = (
            await conn.execute(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' "
                    "AND tablename = 'user' AND indexname = 'uq_user_email_lower'"
                )
            )
        ).scalar_one_or_none()
        assert indexdef is not None, "Нет уникального индекса uq_user_email_lower"
        assert "UNIQUE" in indexdef
        assert "lower((email)::text)" in indexdef

        legacy = (
            await conn.execute(
                text(
                    "SELECT 1 FROM pg_constraint WHERE conname = 'uq_user_email' "
                    "AND conrelid = '\"user\"'::regclass"
                )
            )
        ).first()
        assert legacy is None, "Регистрозависимый uq_user_email должен быть удалён"
