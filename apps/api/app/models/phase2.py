"""
Модели фазы 2: организации, пользователи, агенты,
промпты, LLM-конфиги, API-ключи и домены.
"""

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
    ForeignKeyConstraint,
    Integer,
    BigInteger,
    CheckConstraint,
)
from sqlalchemy.dialects.postgresql import BYTEA, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from pgvector.sqlalchemy import Vector

from app.db.base import BaseModel, BaseModelNoUpdate


class CustomerAccount(BaseModelNoUpdate):
    """Организация-заказчик (тенант)."""

    __tablename__ = "customer_account"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="active", server_default=text("'active'")
    )

    __table_args__ = (UniqueConstraint("name", name="uq_customer_account_name"),)

    users: Mapped[list["User"]] = relationship(
        back_populates="customer_account",
    )
    agents: Mapped[list["Agent"]] = relationship(
        back_populates="customer_account",
    )
    prompt_templates: Mapped[list["PromptTemplate"]] = relationship(
        back_populates="customer_account",
    )
    llm_provider_configs: Mapped[list["LlmProviderConfig"]] = relationship(
        back_populates="customer_account",
    )
    api_keys: Mapped[list["ApiKey"]] = relationship(
        back_populates="customer_account",
    )
    api_key_domains: Mapped[list["ApiKeyDomain"]] = relationship(
        back_populates="customer_account",
    )
    allowed_import_urls: Mapped[Optional[list[str]]] = mapped_column(
        JSONB, nullable=True, default=list
    )


class User(BaseModel):
    """Учётная запись сотрудника заказчика для входа в админ-панель."""

    __tablename__ = "user"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    last_login: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    telegram_user_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, index=True
    )

    __table_args__ = (UniqueConstraint("email", name="uq_user_email"),)

    customer_account: Mapped["CustomerAccount"] = relationship(
        back_populates="users",
    )


class LlmProviderConfig(BaseModel):
    """Настройки подключения к LLM-провайдеру (OpenAI, GigaChat и т.д.)."""

    __tablename__ = "llm_provider_config"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id"), nullable=False, index=True
    )
    provider_type: Mapped[str] = mapped_column(String(50), nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    api_key_encrypted: Mapped[bytes] = mapped_column(BYTEA, nullable=False)
    settings: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "provider_type",
            "model_name",
            name="uq_llm_provider_config_customer_provider_model",
        ),
    )

    customer_account: Mapped["CustomerAccount"] = relationship(
        back_populates="llm_provider_configs",
    )
    agents: Mapped[list["Agent"]] = relationship(
        back_populates="provider_config",
    )


class PromptTemplate(BaseModel):
    """Шаблон системной инструкции для агента."""

    __tablename__ = "prompt_template"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    template_text: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "name",
            name="uq_prompt_template_customer_name",
        ),
    )

    customer_account: Mapped["CustomerAccount"] = relationship(
        back_populates="prompt_templates",
    )
    agents: Mapped[list["Agent"]] = relationship(
        back_populates="prompt_template",
    )


class Agent(BaseModel):
    """Основная конфигурация ИИ-агента-консультанта."""

    __tablename__ = "agent"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id"), nullable=False, index=True
    )
    provider_config_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("llm_provider_config.id"), nullable=True
    )
    prompt_template_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("prompt_template.id"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    tone_of_voice: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    __table_args__ = (
        UniqueConstraint("customer_id", "name", name="uq_agent_customer_name"),
        Index("ix_agent_customer_provider_config", "customer_id", "provider_config_id"),
        Index("ix_agent_customer_prompt_template", "customer_id", "prompt_template_id"),
    )

    customer_account: Mapped["CustomerAccount"] = relationship(
        back_populates="agents",
    )
    provider_config: Mapped[Optional["LlmProviderConfig"]] = relationship(
        back_populates="agents",
    )
    prompt_template: Mapped[Optional["PromptTemplate"]] = relationship(
        back_populates="agents",
    )
    api_keys: Mapped[list["ApiKey"]] = relationship(
        back_populates="agent",
    )


class ApiKey(BaseModelNoUpdate):
    """API-ключ для доступа к виджету на сайте."""

    __tablename__ = "api_key"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id"), nullable=False, index=True
    )
    agent_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent.id"), nullable=False, index=True
    )
    public_id: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True, index=True
    )
    key_hash: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)

    customer_account: Mapped["CustomerAccount"] = relationship(
        back_populates="api_keys",
    )
    agent: Mapped["Agent"] = relationship(
        back_populates="api_keys",
    )
    domains: Mapped[list["ApiKeyDomain"]] = relationship(
        back_populates="api_key",
    )


class ApiKeyDomain(BaseModelNoUpdate):
    """Белый список разрешённых доменов для API-ключа."""

    __tablename__ = "api_key_domain"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id"), nullable=False, index=True
    )
    api_key_id: Mapped[UUID] = mapped_column(
        ForeignKey("api_key.id"), nullable=False, index=True
    )
    domain_name: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "api_key_id",
            "domain_name",
            name="uq_api_key_domain_customer_key_domain",
        ),
    )

    customer_account: Mapped["CustomerAccount"] = relationship(
        back_populates="api_key_domains",
    )
    api_key: Mapped["ApiKey"] = relationship(
        back_populates="domains",
    )


class KnowledgeDocument(BaseModel):
    """Реестр загруженных файлов и веб-ссылок базы знаний (Tenant-Aware)."""

    __tablename__ = "knowledge_document"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id"),
        nullable=False,
        index=True,
    )
    file_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    file_path: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    source_url: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="uploaded",
        server_default=text("'uploaded'"),
    )
    progress: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    chunk_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    embedded_chunk_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    parsed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    error_code: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )
    error_message: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )

    parsed_artifact_path: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
    parser_version: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )
    content_hash: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )
    embedding_provider: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
    embedding_model: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    embedding_version: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
    chunking_version: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
    document_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    active_document_version: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "customer_id", "file_name", name="uk_knowledge_document_customer_file_name"
        ),
        UniqueConstraint(
            "customer_id", "file_path", name="uk_knowledge_document_customer_file_path"
        ),
        UniqueConstraint(
            "customer_id", "id", name="uk_knowledge_document_customer_identity"
        ),
        CheckConstraint(
            "status IN ('uploaded', 'parsing', 'parsed', 'chunking', 'chunked', 'embedding', 'embedded', 'indexing', 'ready', 'failed')",
            name="ck_knowledge_document_status",
        ),
        CheckConstraint(
            "progress BETWEEN 0 AND 100",
            name="ck_knowledge_document_progress",
        ),
    )

    chunks: Mapped[list["KnowledgeChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        primaryjoin="and_(KnowledgeDocument.customer_id == KnowledgeChunk.customer_id, "
        "KnowledgeDocument.id == KnowledgeChunk.document_id)",
        foreign_keys="[KnowledgeChunk.customer_id, KnowledgeChunk.document_id]",
    )


class KnowledgeChunk(BaseModel):
    """Хранение нарезанных фрагментов текста и векторных эмбеддингов для RAG."""

    __tablename__ = "knowledge_chunk"

    customer_id: Mapped[UUID] = mapped_column(nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(nullable=False)

    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[Optional[Vector]] = mapped_column(Vector(1536), nullable=True)
    embedding_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    document_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["customer_id", "document_id"],
            ["knowledge_document.customer_id", "knowledge_document.id"],
            name="fk_knowledge_chunk_customer_document",
            ondelete="CASCADE",
        ),
        # chunk_index уникален в пределах версии документа: активная и
        # переиндексируемая версии сосуществуют до атомарного переключения
        # (app/tasks/indexer.py::_run_chunking / ::_run_indexing).
        Index(
            "uq_knowledge_chunk_customer_doc_version_chunk",
            "customer_id",
            "document_id",
            "document_version",
            "chunk_index",
            unique=True,
        ),
        Index("ix_knowledge_chunk_customer_document_id", "customer_id", "document_id"),
        Index(
            "idx_knowledge_chunk_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    document: Mapped["KnowledgeDocument"] = relationship(
        back_populates="chunks",
        foreign_keys="[KnowledgeChunk.customer_id, KnowledgeChunk.document_id]",
    )


class PipelineOutbox(BaseModel):
    """Transactional outbox пайплайна индексации: гарантированный запуск следующей стадии.

    Строка создаётся в той же транзакции, что и смена ``status`` документа.
    Поэтому факт «стадия завершена» и обязательство «следующая задача должна быть
    опубликована» фиксируются атомарно, и окна «commit прошёл, publish упал» не
    существует. Dispatcher публикует задачу и удаляет строку; при недоступном
    брокере строка остаётся и будет доставлена следующим тиком beat.

    Доставка at-least-once: падение между ``send_task`` и commit приводит к
    повторной публикации, что безопасно — каждая стадия идемпотентна
    (guard по статусу документа в ``app/tasks/indexer.py``).
    """

    __tablename__ = "pipeline_outbox"

    customer_id: Mapped[UUID] = mapped_column(nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(nullable=False, index=True)

    task_name: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    dedup_key: Mapped[str] = mapped_column(String(200), nullable=False)
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["customer_id", "document_id"],
            ["knowledge_document.customer_id", "knowledge_document.id"],
            name="fk_pipeline_outbox_customer_document",
            ondelete="CASCADE",
        ),
        UniqueConstraint("dedup_key", name="uq_pipeline_outbox_dedup_key"),
    )
