"""Подключение Telegram-бота к агенту через админ-панель.

Поток подключения (connect):
1. агент ищется в организации (tenant isolation, чужой агент -> 404);
2. формат токена проверяется локально, затем токен проверяется в Telegram
   методом getMe — невалидный токен отсекается ДО сохранения;
3. бот не должен быть подключён к другому агенту (у бота один webhook);
4. токен шифруется (AES-GCM, app.core.crypto) и сохраняется, генерируется новый
   webhook secret;
5. webhook настраивается через setWebhook. Ошибка настройки не откатывает
   сохранение: состояние ``error`` и безопасный текст ошибки сохраняются, а
   настройку можно повторить (``configure_webhook``) без повторного ввода токена.

Секреты (токен, webhook secret) наружу не возвращаются и в логи/audit не пишутся.
"""

import re
import secrets
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import decrypt_value, encrypt_value
from app.core.logging import get_logger
from app.integrations.telegram.client import (
    TelegramApiError,
    TelegramBotInfo,
    TelegramClient,
)
from app.models.phase2 import User
from app.models.telegram import TelegramBotConfig
from app.repositories.agent import AgentRepository
from app.repositories.telegram import TelegramBotConfigRepository
from app.schemas.telegram_connection import (
    TelegramBotInfoResponse,
    TelegramConnectionState,
    TelegramConnectionStatus,
    TelegramTokenCheckResponse,
    TelegramWebhookState,
    TelegramWebhookStatus,
)
from app.services.audit import AuditAction, AuditEvent, record_audit_event

logger = get_logger(__name__)

# Формат токена BotFather: «<числовой id>:<35 символов [A-Za-z0-9_-]>».
# Допуск по длине сделан с запасом на случай изменения формата Telegram.
_TOKEN_RE = re.compile(r"^\d{3,20}:[A-Za-z0-9_-]{20,100}$")
_MASK = "••••••••••••"
_MAX_ERROR_LEN = 500


class TelegramConnectionError(Exception):
    """Доменная ошибка; ``message`` безопасен для показа пользователю."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _normalize_token(raw: str) -> str:
    token = raw.strip()
    if not _TOKEN_RE.match(token):
        raise TelegramConnectionError(
            422,
            "invalid_token_format",
            "Токен выглядит некорректно. Он должен быть вида "
            "«123456789:AA…» — скопируйте его целиком из @BotFather.",
        )
    return token


def build_webhook_url(bot_config_id: UUID) -> Optional[str]:
    """Публичный адрес webhook для бота или None, если база не задана."""
    base = (settings.TELEGRAM_WEBHOOK_BASE_URL or settings.BASE_URL or "").rstrip("/")
    if not base:
        return None
    return f"{base}/api/v1/telegram/webhook/{bot_config_id}"


def to_state(
    agent_id: UUID, config: Optional[TelegramBotConfig]
) -> TelegramConnectionState:
    """Строит masked state. Токен не расшифровывается."""
    if config is None:
        return TelegramConnectionState(agent_id=agent_id)

    bot = None
    if config.bot_telegram_id is not None or config.bot_username:
        bot = TelegramBotInfoResponse(
            bot_id=config.bot_telegram_id or 0,
            username=config.bot_username,
            first_name=config.bot_first_name or "",
        )

    prefix = f"{config.bot_telegram_id}:" if config.bot_telegram_id else ""
    ok = config.webhook_status == TelegramWebhookStatus.CONFIGURED.value
    return TelegramConnectionState(
        agent_id=agent_id,
        status=(
            TelegramConnectionStatus.ACTIVE
            if ok and config.is_active
            else TelegramConnectionStatus.WEBHOOK_ERROR
        ),
        is_active=config.is_active,
        bot=bot,
        token_masked=f"{prefix}{_MASK}",
        verified_at=config.verified_at,
        webhook=TelegramWebhookState(
            status=TelegramWebhookStatus(config.webhook_status),
            configured_at=config.webhook_configured_at,
            last_error=config.webhook_last_error,
        ),
    )


class TelegramConnectionService:
    def __init__(
        self, session: AsyncSession, customer_id: UUID, actor: Optional[User] = None
    ) -> None:
        self._session = session
        self._customer_id = customer_id
        self._actor = actor
        self._agents = AgentRepository(session, customer_id)
        self._bots = TelegramBotConfigRepository(session, customer_id)

    # ------------------------------------------------------------------
    # Вспомогательное
    # ------------------------------------------------------------------

    async def _require_agent(self, agent_id: UUID) -> None:
        if await self._agents.get(agent_id) is None:
            raise TelegramConnectionError(404, "agent_not_found", "Агент не найден")

    @staticmethod
    async def _fetch_bot_info(token: str) -> TelegramBotInfo:
        client = TelegramClient(token)
        try:
            return await client.get_me()
        except TelegramApiError as exc:
            status = 502 if exc.code in _UPSTREAM_CODES else 422
            raise TelegramConnectionError(status, exc.code, exc.user_message) from None
        finally:
            await client.close()

    async def _ensure_bot_free(self, bot_id: int, agent_id: UUID) -> None:
        """Бот не должен быть подключён к другому агенту (любой организации).

        Поиск намеренно глобальный (иначе уникальный индекс всё равно упадёт),
        но ответ не раскрывает, кому принадлежит занятый бот.
        """
        existing = await self._bots.get_by_telegram_bot_id(bot_id)
        if existing is not None and existing.agent_id != agent_id:
            raise TelegramConnectionError(
                409,
                "bot_already_connected",
                "Этот бот уже подключён к другому агенту. Отключите его там "
                "или используйте другого бота.",
            )

    def _audit(
        self, action: AuditAction, config: TelegramBotConfig, extra: dict | None = None
    ) -> None:
        # Ключи payload проходят проверку AuditEvent: без token/url/name/secret.
        record_audit_event(
            AuditEvent(
                action=action,
                customer_id=self._customer_id,
                actor_user_id=self._actor.id if self._actor else None,
                entity_type="telegram_bot",
                entity_id=config.id,
                payload={
                    "agent_id": str(config.agent_id),
                    "webhook_status": config.webhook_status,
                    **(extra or {}),
                },
            )
        )

    # ------------------------------------------------------------------
    # Чтение
    # ------------------------------------------------------------------

    async def get_state(self, agent_id: UUID) -> TelegramConnectionState:
        await self._require_agent(agent_id)
        config = await self._bots.get_by_agent_id(agent_id)
        return to_state(agent_id, config)

    # ------------------------------------------------------------------
    # Проверка токена (без сохранения)
    # ------------------------------------------------------------------

    async def check_token(
        self, agent_id: UUID, raw_token: str
    ) -> TelegramTokenCheckResponse:
        await self._require_agent(agent_id)
        token = _normalize_token(raw_token)
        info = await self._fetch_bot_info(token)
        await self._ensure_bot_free(info.bot_id, agent_id)

        current = await self._bots.get_by_agent_id(agent_id)
        return TelegramTokenCheckResponse(
            bot=TelegramBotInfoResponse(
                bot_id=info.bot_id, username=info.username, first_name=info.first_name
            ),
            already_connected_to_this_agent=(
                current is not None and current.bot_telegram_id == info.bot_id
            ),
        )

    # ------------------------------------------------------------------
    # Подключение / замена
    # ------------------------------------------------------------------

    async def connect(self, agent_id: UUID, raw_token: str) -> TelegramConnectionState:
        await self._require_agent(agent_id)
        token = _normalize_token(raw_token)
        info = await self._fetch_bot_info(token)
        await self._ensure_bot_free(info.bot_id, agent_id)

        config = await self._bots.get_by_agent_id(agent_id)
        is_replace = config is not None
        old_token: Optional[str] = None
        old_bot_id: Optional[int] = None

        now = datetime.now(timezone.utc)
        fields = {
            "bot_token_encrypted": encrypt_value(token),
            "bot_telegram_id": info.bot_id,
            "bot_username": info.username,
            "bot_first_name": info.first_name,
            "verified_at": now,
            # Новый секрет на каждое подключение: старый webhook перестаёт
            # проходить проверку, даже если Telegram ещё присылает обновления.
            "webhook_secret_token": secrets.token_hex(32),
            "webhook_status": TelegramWebhookStatus.NOT_CONFIGURED.value,
            "webhook_configured_at": None,
            "webhook_last_error": None,
            "is_active": False,
        }

        try:
            if config is None:
                config = await self._bots.create({"agent_id": agent_id, **fields})
            else:
                old_bot_id = config.bot_telegram_id
                if old_bot_id != info.bot_id:
                    old_token = self._safe_decrypt(config)
                for key, value in fields.items():
                    setattr(config, key, value)
                await self._session.flush()
        except IntegrityError:
            await self._session.rollback()
            # Гонка: бот занят между проверкой и записью, либо параллельное создание.
            raise TelegramConnectionError(
                409,
                "bot_already_connected",
                "Этот бот уже подключён к другому агенту.",
            ) from None

        await self._apply_webhook(config, token)
        await self._session.commit()

        self._audit(
            (
                AuditAction.TELEGRAM_BOT_REPLACED
                if is_replace
                else AuditAction.TELEGRAM_BOT_CONNECTED
            ),
            config,
        )

        # Другой бот на этом агенте: снимаем webhook у прежнего, чтобы он не
        # слал обновления в приложение. Ошибка здесь не критична.
        if old_token is not None:
            await self._best_effort_delete_webhook(old_token)

        return to_state(agent_id, config)

    # ------------------------------------------------------------------
    # Повторная настройка webhook
    # ------------------------------------------------------------------

    async def configure_webhook(self, agent_id: UUID) -> TelegramConnectionState:
        """Повторно настраивает webhook по уже сохранённому токену."""
        await self._require_agent(agent_id)
        config = await self._bots.get_by_agent_id(agent_id)
        if config is None:
            raise TelegramConnectionError(
                404, "not_connected", "Telegram-бот не подключён к этому агенту"
            )
        try:
            token = decrypt_value(config.bot_token_encrypted)
        except ValueError:
            logger.error("telegram_token_decrypt_failed", bot_config_id=str(config.id))
            raise TelegramConnectionError(
                409,
                "token_unreadable",
                "Сохранённый токен не удаётся прочитать. Введите токен заново.",
            ) from None

        if not config.webhook_secret_token:
            config.webhook_secret_token = secrets.token_hex(32)
        await self._apply_webhook(config, token)
        await self._session.commit()
        self._audit(AuditAction.TELEGRAM_WEBHOOK_CONFIGURED, config)
        return to_state(agent_id, config)

    # ------------------------------------------------------------------
    # Отключение
    # ------------------------------------------------------------------

    async def disconnect(self, agent_id: UUID) -> TelegramConnectionState:
        """Отключает бота: снимает webhook в Telegram и удаляет токен из БД."""
        await self._require_agent(agent_id)
        config = await self._bots.get_by_agent_id(agent_id)
        if config is None:
            return to_state(agent_id, None)

        token = self._safe_decrypt(config)
        audit_snapshot = (config.id, config.agent_id)
        await self._session.delete(config)
        await self._session.commit()

        # Удаление в БД — главное; снятие webhook best-effort (токен мог быть
        # уже отозван в BotFather, тогда Telegram ответит 401 — это нормально).
        if token is not None:
            await self._best_effort_delete_webhook(token)

        record_audit_event(
            AuditEvent(
                action=AuditAction.TELEGRAM_BOT_DISCONNECTED,
                customer_id=self._customer_id,
                actor_user_id=self._actor.id if self._actor else None,
                entity_type="telegram_bot",
                entity_id=audit_snapshot[0],
                payload={"agent_id": str(audit_snapshot[1])},
            )
        )
        return to_state(agent_id, None)

    # ------------------------------------------------------------------
    # Внутреннее
    # ------------------------------------------------------------------

    async def _apply_webhook(self, config: TelegramBotConfig, token: str) -> None:
        """Вызывает setWebhook и записывает результат в config (без commit)."""
        url = build_webhook_url(config.id)
        error: Optional[str] = None

        if url is None:
            error = (
                "Не задан публичный адрес приложения (BASE_URL). "
                "Обратитесь к администратору платформы."
            )
        elif not url.lower().startswith("https://"):
            error = (
                "Telegram принимает webhook только по HTTPS, а публичный адрес "
                "приложения не HTTPS. Webhook можно настроить на публичном домене."
            )
        else:
            client = TelegramClient(token)
            try:
                await client.set_webhook_checked(
                    url=url, secret_token=config.webhook_secret_token or ""
                )
            except TelegramApiError as exc:
                error = exc.user_message
            finally:
                await client.close()

        if error is None:
            config.webhook_status = TelegramWebhookStatus.CONFIGURED.value
            config.webhook_configured_at = datetime.now(timezone.utc)
            config.webhook_last_error = None
            config.is_active = True
        else:
            config.webhook_status = TelegramWebhookStatus.ERROR.value
            config.webhook_last_error = error[:_MAX_ERROR_LEN]
            config.is_active = False
        await self._session.flush()

    @staticmethod
    def _safe_decrypt(config: TelegramBotConfig) -> Optional[str]:
        try:
            return decrypt_value(config.bot_token_encrypted)
        except ValueError:
            return None

    @staticmethod
    async def _best_effort_delete_webhook(token: str) -> None:
        client = TelegramClient(token)
        try:
            await client.delete_webhook()
        except TelegramApiError as exc:
            logger.info("telegram_delete_webhook_skipped", code=exc.code)
        finally:
            await client.close()


# Коды ошибок, при которых проблема на стороне Telegram/сети, а не в токене.
_UPSTREAM_CODES = {
    "network_timeout",
    "network_error",
    "telegram_unavailable",
    "rate_limited",
}
