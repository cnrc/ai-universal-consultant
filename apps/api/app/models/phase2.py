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

from app.core.enums import TelegramLinkStatus, UserStatus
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

    # Сотрудники принадлежат организации: при её удалении удаляются и они
    # (иначе ORM пытался бы обнулить NOT NULL customer_id). Их приглашения
    # уходят каскадом на уровне БД (fk_user_invite_customer_user).
    # passive_deletes=True: фактическое удаление строк user выполняет БД
    # (user_customer_id_fkey теперь ON DELETE CASCADE), поэтому ORM не
    # подгружает и не удаляет их построчно сама — только отслеживает
    # orphan-семантику на стороне Python.
    users: Mapped[list["User"]] = relationship(
        back_populates="customer_account",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    # passive_deletes=True здесь и ниже: без него SQLAlchemy при удалении
    # организации сама пытается обнулить customer_id у ЭТИХ детей (даже
    # без cascade="delete") — и падает, потому что колонка NOT NULL.
    # С passive_deletes=True ORM эти связи не трогает вообще и полностью
    # доверяет удаление строк БД (customer_id у каждой из них —
    # ON DELETE CASCADE, см. миграцию 0020).
    agents: Mapped[list["Agent"]] = relationship(
        back_populates="customer_account",
        passive_deletes=True,
    )
    prompt_templates: Mapped[list["PromptTemplate"]] = relationship(
        back_populates="customer_account",
        passive_deletes=True,
    )
    llm_provider_configs: Mapped[list["LlmProviderConfig"]] = relationship(
        back_populates="customer_account",
        passive_deletes=True,
    )
    api_keys: Mapped[list["ApiKey"]] = relationship(
        back_populates="customer_account",
        passive_deletes=True,
    )
    api_key_domains: Mapped[list["ApiKeyDomain"]] = relationship(
        back_populates="customer_account",
        passive_deletes=True,
    )
    allowed_import_urls: Mapped[Optional[list[str]]] = mapped_column(
        JSONB, nullable=True, default=list
    )


class User(BaseModel):
    """Учётная запись сотрудника заказчика для входа в админ-панель."""

    __tablename__ = "user"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    # NULL, пока приглашённый сотрудник не принял приглашение и не задал
    # пароль. Постоянный сгенерированный пароль не выдаётся никогда.
    password_hash: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    full_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=UserStatus.ACTIVE.value,
        server_default=text("'active'"),
    )
    last_login: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    telegram_user_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, index=True
    )
    # Подготовка к Telegram linking: контакт, состояние привязки и момент
    # подтверждения. Сама привязка через бота реализуется отдельной задачей.
    telegram_username: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    telegram_link_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=TelegramLinkStatus.UNLINKED.value,
        server_default=text("'unlinked'"),
    )
    telegram_linked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        # Email — логин, глобально уникальный БЕЗ учёта регистра: вход
        # ищет пользователя по lower(email), поэтому «User@x.io» и
        # «user@x.io» не могут быть двумя разными записями.
        Index("uq_user_email_lower", text("lower(email)"), unique=True),
        # Нужен как цель составного FK (customer_id, user_id) из user_invite:
        # приглашение физически не может ссылаться на пользователя другого
        # tenant (см. docs/architecture/tenant-isolation.md).
        UniqueConstraint("customer_id", "id", name="uq_user_customer_id_id"),
        CheckConstraint(
            "status IN ('invited', 'active', 'disabled')",
            name="ck_user_status",
        ),
        CheckConstraint(
            "telegram_link_status IN ('unlinked', 'pending', 'linked')",
            name="ck_user_telegram_link_status",
        ),
        # Активный пользователь без пароля невозможен.
        CheckConstraint(
            "status <> 'active' OR password_hash IS NOT NULL",
            name="ck_user_active_has_password",
        ),
    )

    customer_account: Mapped["CustomerAccount"] = relationship(
        back_populates="users",
    )

    @property
    def can_authenticate(self) -> bool:
        """Можно ли выдавать этому пользователю JWT и принимать его токены.

        Единственная точка решения для login и get_current_user.
        Значение None возможно только у несохранённого в БД объекта
        (колонка NOT NULL, так что из БД оно не приходит); для него
        действует значение по умолчанию — active. Любой другой статус,
        кроме active, — отказ (fail-closed).
        """
        return self.status is None or self.status == UserStatus.ACTIVE


class UserInvite(BaseModel):
    """Одноразовое приглашение сотрудника: срок жизни и установка пароля.

    Открытый токен нигде не хранится — только SHA-256 хэш (token_hash).
    Приглашение считается живым, пока не использовано (used_at), не
    отозвано (revoked_at) и не истёк expires_at. У пользователя может быть
    не более одного живого приглашения (частичный уникальный индекс).
    """

    __tablename__ = "user_invite"

    customer_id: Mapped[UUID] = mapped_column(nullable=False)
    user_id: Mapped[UUID] = mapped_column(nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    used_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Кто выдал приглашение. Обычный FK (без customer_id): admin платформы
    # может работать с чужим tenant через X-Tenant-ID, поэтому его user
    # принадлежит другому customer_id.
    created_by_user_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_user_invite_token_hash"),
        ForeignKeyConstraint(
            ["customer_id", "user_id"],
            ["user.customer_id", "user.id"],
            name="fk_user_invite_customer_user",
            ondelete="CASCADE",
        ),
        Index("ix_user_invite_customer_user", "customer_id", "user_id"),
        Index(
            "uq_user_invite_one_live_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("used_at IS NULL AND revoked_at IS NULL"),
        ),
    )


class LlmProviderConfig(BaseModel):
    """Настройки подключения к LLM-провайдеру (OpenAI, GigaChat и т.д.)."""

    __tablename__ = "llm_provider_config"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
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
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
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
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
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
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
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
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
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
        ForeignKey("customer_account.id", ondelete="CASCADE"),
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
    page: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    section: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    heading: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    token_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["customer_id", "document_id"],
            ["knowledge_document.customer_id", "knowledge_document.id"],
            name="fk_knowledge_chunk_customer_document",
            ondelete="CASCADE",
        ),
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
