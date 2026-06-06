"""Фаза 2: организации, пользователи, агенты, промпты,
LLM-конфиги, API-ключи.

Revision ID: 0002
Revises: 0001
Create Date: 2026-06-06
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import BYTEA, JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _create_customer_account()
    _create_llm_provider_config()
    _create_prompt_template()
    _create_agent()
    _create_api_key()
    _create_api_key_domain()
    _create_user()


def _uuid_pk() -> sa.Column:
    return sa.Column(
        "id",
        sa.UUID(),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )


def _ts(col: str) -> sa.Column:
    return sa.Column(
        col,
        sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )


def _fk(col: str, target: str) -> sa.Column:
    return sa.Column(
        col,
        sa.UUID(),
        sa.ForeignKey(target),
        nullable=False,
    )


def _create_customer_account() -> None:
    op.create_table(
        "customer_account",
        _uuid_pk(),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.String(50),
            nullable=False,
            server_default=sa.text("'active'"),
        ),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_customer_account_name"),
    )


def _create_llm_provider_config() -> None:
    op.create_table(
        "llm_provider_config",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        sa.Column("provider_type", sa.String(50), nullable=False),
        sa.Column("model_name", sa.String(100), nullable=False),
        sa.Column("api_key_encrypted", BYTEA, nullable=False),
        sa.Column("settings", JSONB, nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "customer_id",
            "provider_type",
            "model_name",
            name="uq_llm_provider_config_customer_provider_model",
        ),
    )
    op.create_index(
        "ix_llm_provider_config_customer_id",
        "llm_provider_config",
        ["customer_id"],
    )


def _create_prompt_template() -> None:
    op.create_table(
        "prompt_template",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("template_text", sa.Text(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "customer_id",
            "name",
            name="uq_prompt_template_customer_name",
        ),
    )
    op.create_index(
        "ix_prompt_template_customer_id",
        "prompt_template",
        ["customer_id"],
    )


def _create_agent() -> None:
    op.create_table(
        "agent",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        sa.Column(
            "provider_config_id",
            sa.UUID(),
            sa.ForeignKey("llm_provider_config.id"),
            nullable=True,
        ),
        sa.Column(
            "prompt_template_id",
            sa.UUID(),
            sa.ForeignKey("prompt_template.id"),
            nullable=True,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("tone_of_voice", sa.String(100), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "customer_id",
            "name",
            name="uq_agent_customer_name",
        ),
    )
    op.create_index(
        "ix_agent_customer_id",
        "agent",
        ["customer_id"],
    )
    op.create_index(
        "ix_agent_customer_provider_config",
        "agent",
        ["customer_id", "provider_config_id"],
    )
    op.create_index(
        "ix_agent_customer_prompt_template",
        "agent",
        ["customer_id", "prompt_template_id"],
    )


def _create_api_key() -> None:
    op.create_table(
        "api_key",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        sa.Column(
            "agent_id",
            sa.UUID(),
            sa.ForeignKey("agent.id"),
            nullable=False,
        ),
        sa.Column("key_hash", sa.Text(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_api_key_customer_id",
        "api_key",
        ["customer_id"],
    )
    op.create_index(
        "ix_api_key_agent_id",
        "api_key",
        ["agent_id"],
    )


def _create_api_key_domain() -> None:
    op.create_table(
        "api_key_domain",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        sa.Column(
            "api_key_id",
            sa.UUID(),
            sa.ForeignKey("api_key.id"),
            nullable=False,
        ),
        sa.Column("domain_name", sa.String(255), nullable=False),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "customer_id",
            "api_key_id",
            "domain_name",
            name="uq_api_key_domain_customer_key_domain",
        ),
    )
    op.create_index(
        "ix_api_key_domain_customer_id",
        "api_key_domain",
        ["customer_id"],
    )
    op.create_index(
        "ix_api_key_domain_api_key_id",
        "api_key_domain",
        ["api_key_id"],
    )


def _create_user() -> None:
    op.create_table(
        "user",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.String(50), nullable=False),
        sa.Column(
            "last_login",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "customer_id",
            "email",
            name="uq_user_customer_email",
        ),
    )
    op.create_index(
        "ix_user_customer_id",
        "user",
        ["customer_id"],
    )


def downgrade() -> None:
    op.drop_table("user")
    op.drop_table("api_key_domain")
    op.drop_table("api_key")
    op.drop_table("agent")
    op.drop_table("prompt_template")
    op.drop_table("llm_provider_config")
    op.drop_table("customer_account")
