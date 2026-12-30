"""Подключение Telegram-бота к агенту через админ-панель.

Ключевые свойства реализации:

* Bot Token проверяется локально и через ``getMe`` до сохранения;
* реальный Telegram id бота (``bot_telegram_id``) уникален глобально; legacy-
  строки без заполненного id проверяются по префиксу расшифрованного токена, а
  полное восстановление выполняет ``recover_legacy_telegram_connections``;
* все изменяющие операции сериализуются advisory-lock'ами PostgreSQL по
  организации, агенту и реальному Telegram id бота (см. telegram_locks);
* внешние вызовы Telegram выполняются только после commit намерения
  (durable intent) и вне открытой бизнес-транзакции. Замена бота сохраняет
  старое рабочее подключение до подтверждённого ``setWebhook`` нового;
* webhook считается активным только после подтверждения Telegram; статус
  можно явно перепроверить через ``getWebhookInfo`` (``verify_webhook``);
* отключение/удаление агента/организации не удаляет credentials, пока снятие
  webhook не подтверждено (кроме заведомо отозванного токена);
* секреты (токен, webhook secret) не попадают в ответы, ошибки, логи и audit.
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, cast
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.engine import CursorResult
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
from app.models.telegram import TelegramBotConfig, TelegramWebhookRemoval
from app.repositories.agent import AgentRepository
from app.repositories.telegram import (
    TelegramBotConfigRepository,
    TelegramWebhookRemovalRepository,
    get_bot_config_by_agent_global,
    list_configs_using_bot_id,
)
from app.schemas.telegram_connection import (
    TelegramBotInfoResponse,
    TelegramConnectionState,
    TelegramConnectionStatus,
    TelegramTokenCheckResponse,
    TelegramWebhookState,
    TelegramWebhookStatus,
)
from app.services.audit import AuditAction, AuditEvent, record_audit_event
from app.services.telegram_locks import (
    acquire_telegram_locks,
    bot_lock_name,
    collect_lock_names,
)

logger = get_logger(__name__)

# Формат токена BotFather: «<числовой id>:<35 символов [A-Za-z0-9_-]>».
# Допуск по длине сделан с запасом на случай изменения формата Telegram.
_TOKEN_RE = re.compile(r"^\d{3,20}:[A-Za-z0-9_-]{20,100}$")
_TOKEN_PREFIX_RE = re.compile(r"^(\d{1,20}):")
_MASK = "••••••••••••"
_MAX_ERROR_LEN = 500

MSG_TOKEN_UNREADABLE = "Сохранённый токен не удаётся прочитать. Введите токен заново."
MSG_TOKEN_INVALID = (
    "Telegram не принял токен. Проверьте, что токен скопирован полностью "
    "и бот не был отозван в @BotFather."
)
MSG_NO_PUBLIC_URL = (
    "Не задан публичный адрес приложения (BASE_URL). "
    "Обратитесь к администратору платформы."
)
MSG_NOT_HTTPS = (
    "Telegram принимает webhook только по HTTPS, а публичный адрес приложения "
    "не HTTPS. Webhook можно настроить на публичном домене."
)
MSG_WEBHOOK_MISSING = "Webhook не настроен в Telegram. Настройте его заново."
MSG_WEBHOOK_OTHER_URL = (
    "Webhook в Telegram указывает на другой адрес или был удалён. "
    "Настройте webhook заново."
)
MSG_REPLACE_KEPT_OLD = "Замена не выполнена — прежний бот остался подключён."
MSG_WEBHOOK_RESULT_UNCERTAIN = (
    "Telegram не подтвердил результат настройки webhook (возможен таймаут сети). "
    "Проверьте состояние webhook или повторите настройку."
)
MSG_REPLACE_RESULT_UNCERTAIN = (
    "Результат замены не подтверждён Telegram. Проверьте состояние webhook "
    "или повторите настройку."
)
MSG_RECONCILE_UNCERTAIN = (
    "Не удалось подтвердить незавершённую замену webhook в Telegram. "
    "Проверьте состояние webhook позже."
)
MSG_REMOVAL_TOKEN_UNREADABLE = (
    "Не удалось расшифровать токен задания или определить Telegram id бота. "
    "Проверьте ключи шифрования и повторите попытку."
)
MSG_LEGACY_RECONNECT_REQUIRED = (
    "Это старое подключение Telegram-бота: оно отключено до обновления. "
    "Введите Bot Token заново и подключите бота через админ-панель."
)
MSG_PENDING_CANCELLED_ACTIVE_KEPT = (
    "Незавершённая замена отменена. Прежний бот остался подключён."
)
MSG_PENDING_OLD_TOKEN_REVOKED = (
    "Прежний токен отозван. Введите новый токен и подключите бота заново."
)
MSG_PENDING_CANCEL_RESTORE_FAILED = (
    "Не удалось подтвердить восстановление webhook прежнего бота:"
)
MSG_PENDING_CANCEL_RESTORE_PERMANENT = "Не удалось восстановить webhook прежнего бота:"


def is_legacy_bot_config(config: Optional[TelegramBotConfig]) -> bool:
    """Legacy-подключение, которое игнорируется до переподключения.

    Явный маркер — webhook_status='legacy_unverified' (выставляется миграцией
    0026). Дополнительно legacy-подобной считается строка без реального id
    активного бота, без pending-подключения (например, старые ручные вставки).
    Строка с начатой заменой legacy→новый бот остаётся legacy по активной
    части, но её pending-секрет обслуживает нового бота до завершения замены.
    """
    if config is None:
        return False
    if getattr(config, "webhook_status", None) == (
        TelegramWebhookStatus.LEGACY_UNVERIFIED.value
    ):
        return True
    has_active_id = _int_bot_id(getattr(config, "bot_telegram_id", None)) is not None
    has_pending = bool(
        _int_bot_id(getattr(config, "pending_bot_telegram_id", None))
        or getattr(config, "pending_operation", None)
        or getattr(config, "pending_webhook_secret_token", None)
    )
    return not has_active_id and not has_pending


# Результат setWebhook неопределён: запрос мог дойти до Telegram, а ответ
# потеряться (таймаут/обрыв сети/5xx прокси). Pending intent в этом случае
# сохраняем, пока состояние не будет подтверждено повторным применением.
_UNCERTAIN_WEBHOOK_CODES = frozenset(
    {
        "network_timeout",
        "network_error",
        "telegram_unavailable",
        "webhook_call_uncertain",
    }
)


def _is_uncertain_webhook_error(error: TelegramApiError) -> bool:
    return error.code in _UNCERTAIN_WEBHOOK_CODES


class TelegramConnectionError(Exception):
    """Доменная ошибка; ``message`` безопасен для показа пользователю."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class TelegramWebhookRemovalError(TelegramConnectionError):
    """Не удалось подтвердить снятие webhook (жизненный цикл агента/орг.)."""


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


def derive_bot_id_from_token(token: Optional[str]) -> Optional[int]:
    """Публичный Telegram id бота из префикса токена (если токен читаем)."""
    if not isinstance(token, str):
        return None
    match = _TOKEN_PREFIX_RE.match(token.strip())
    if match is None:
        return None
    try:
        bot_id = int(match.group(1))
    except ValueError:
        return None
    return bot_id if bot_id > 0 else None


def safe_decrypt_token(encrypted: Optional[bytes]) -> Optional[str]:
    """Расшифровать токен, не логируя значение и не пробрасывая исключение."""
    if not isinstance(encrypted, (bytes, bytearray)) or not encrypted:
        return None
    try:
        value = decrypt_value(bytes(encrypted))
    except Exception:  # noqa: BLE001 - повреждённый шифртекст/недоступный ключ
        return None
    return value if isinstance(value, str) and value else None


async def backfill_processed_updates_for_config(
    session: AsyncSession, *, config_id: UUID, bot_telegram_id: int
) -> int:
    """Перенести дедупликацию legacy-обновлений на реальный id бота.

    У legacy-строк bot_telegram_id был NULL, поэтому telegram_processed_update
    получили telegram_bot_id = NULL. После восстановления идентичности
    (recovery, verify, повторное подключение того же бота) старые записи
    привязываются к реальному боту. Дубликаты, конфликтующие с уже
    привязанными записями того же бота, удаляются в пользу привязанных.
    """
    await session.execute(
        text(
            "DELETE FROM telegram_processed_update p "
            "WHERE p.bot_id = :config_id AND p.telegram_bot_id IS NULL "
            "AND EXISTS ("
            "  SELECT 1 FROM telegram_processed_update q "
            "  WHERE q.bot_id = :config_id "
            "    AND q.telegram_bot_id = :bot_id "
            "    AND q.update_id = p.update_id"
            ")"
        ),
        {"config_id": config_id, "bot_id": bot_telegram_id},
    )
    result = cast(
        CursorResult[Any],
        await session.execute(
            text(
                "UPDATE telegram_processed_update "
                "SET telegram_bot_id = :bot_id "
                "WHERE bot_id = :config_id AND telegram_bot_id IS NULL"
            ),
            {"config_id": config_id, "bot_id": bot_telegram_id},
        ),
    )
    return int(result.rowcount or 0)


def encrypt_token_or_error(token: str) -> bytes:
    try:
        return encrypt_value(token)
    except Exception as exc:  # noqa: BLE001 - не раскрываем детали/секрет
        logger.error(
            "telegram_token_encrypt_failed",
            error_type=type(exc).__name__,
        )
        raise TelegramConnectionError(
            500,
            "encryption_failed",
            "Не удалось зашифровать токен. Попробуйте ещё раз или обратитесь "
            "к администратору платформы.",
        ) from None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _truncate_error(message: str) -> str:
    return message[:_MAX_ERROR_LEN]


def _webhook_base() -> tuple[Optional[str], Optional[str]]:
    base = (settings.TELEGRAM_WEBHOOK_BASE_URL or settings.BASE_URL or "").rstrip("/")
    if not base:
        return None, MSG_NO_PUBLIC_URL
    if not base.lower().startswith("https://"):
        return None, MSG_NOT_HTTPS
    return base, None


def build_webhook_url(bot_config_id: UUID) -> Optional[str]:
    """Публичный адрес webhook для бота или None, если база не задана/не HTTPS."""
    base, error = _webhook_base()
    if base is None or error is not None:
        return None
    return f"{base}/api/v1/telegram/webhook/{bot_config_id}"


def _build_webhook_url_with_error(
    bot_config_id: UUID,
) -> tuple[Optional[str], Optional[str]]:
    base, error = _webhook_base()
    if base is None or error is not None:
        return None, error or MSG_NO_PUBLIC_URL
    return f"{base}/api/v1/telegram/webhook/{bot_config_id}", None


def _int_bot_id(value: Any) -> Optional[int]:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _str_or_none(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and value else None


def config_known_bot_ids(config: Optional[TelegramBotConfig]) -> list[int]:
    """Все реальные Telegram id, которые могут быть связаны со строкой."""
    if config is None:
        return []
    ids: set[int] = set()
    active_id = _int_bot_id(getattr(config, "bot_telegram_id", None))
    if active_id:
        ids.add(active_id)
    pending_id = _int_bot_id(getattr(config, "pending_bot_telegram_id", None))
    if pending_id:
        ids.add(pending_id)
    active_token = safe_decrypt_token(getattr(config, "bot_token_encrypted", None))
    token_id = derive_bot_id_from_token(active_token)
    if token_id:
        ids.add(token_id)
    pending_token = safe_decrypt_token(
        getattr(config, "pending_bot_token_encrypted", None)
    )
    token_id = derive_bot_id_from_token(pending_token)
    if token_id:
        ids.add(token_id)
    return sorted(ids)


def config_active_bot_id(config: Optional[TelegramBotConfig]) -> Optional[int]:
    if config is None:
        return None
    active_id = _int_bot_id(getattr(config, "bot_telegram_id", None))
    if active_id:
        return active_id
    return derive_bot_id_from_token(
        safe_decrypt_token(getattr(config, "bot_token_encrypted", None))
    )


def _webhook_status_enum(value: Any) -> TelegramWebhookStatus:
    try:
        return TelegramWebhookStatus(str(value))
    except ValueError:
        return TelegramWebhookStatus.ERROR


def to_state(
    agent_id: UUID,
    config: Optional[TelegramBotConfig],
    *,
    cleanup_pending: bool = False,
) -> TelegramConnectionState:
    """Строит masked state. Токен не расшифровывается наружу."""
    if config is None:
        return TelegramConnectionState(agent_id=agent_id)

    bot_id = _int_bot_id(getattr(config, "bot_telegram_id", None))
    username = _str_or_none(getattr(config, "bot_username", None))
    first_name = _str_or_none(getattr(config, "bot_first_name", None))
    bot = None
    if bot_id is not None or username:
        bot = TelegramBotInfoResponse(
            bot_id=bot_id or 0,
            username=username,
            first_name=first_name or "",
        )

    prefix = f"{bot_id}:" if bot_id else ""
    webhook_status = _webhook_status_enum(getattr(config, "webhook_status", None))
    pending_exists = bool(getattr(config, "pending_operation", None))
    verified_at = getattr(config, "webhook_verified_at", None)
    is_active = bool(getattr(config, "is_active", False))

    if webhook_status == TelegramWebhookStatus.LEGACY_UNVERIFIED:
        connection_status = TelegramConnectionStatus.LEGACY_UNVERIFIED
    elif webhook_status == TelegramWebhookStatus.PENDING or pending_exists:
        connection_status = TelegramConnectionStatus.PENDING
    elif webhook_status == TelegramWebhookStatus.CONFIGURED and is_active:
        # «Активно» только если webhook когда-либо был подтверждён внешним
        # ответом Telegram (setWebhook/getWebhookInfo). Сохранённый статус без
        # verified_at — последнее известное, но неподтверждённое состояние.
        connection_status = (
            TelegramConnectionStatus.ACTIVE
            if verified_at is not None
            else TelegramConnectionStatus.LEGACY_UNVERIFIED
        )
    else:
        connection_status = TelegramConnectionStatus.WEBHOOK_ERROR

    configured_at = getattr(config, "webhook_configured_at", None)
    if webhook_status != TelegramWebhookStatus.CONFIGURED:
        configured_at = None
    verified = (
        webhook_status == TelegramWebhookStatus.CONFIGURED and verified_at is not None
    )
    signature_verified_at = getattr(config, "webhook_secret_verified_at", None)
    signature_verified = (
        webhook_status == TelegramWebhookStatus.CONFIGURED
        and signature_verified_at is not None
    )

    return TelegramConnectionState(
        agent_id=agent_id,
        status=connection_status,
        is_active=is_active,
        bot=bot,
        token_masked=f"{prefix}{_MASK}",
        verified_at=getattr(config, "verified_at", None),
        connection_operation_id=_str_or_none(
            getattr(config, "connection_operation_id", None)
        ),
        pending_operation=_str_or_none(getattr(config, "pending_operation", None)),
        last_error=_str_or_none(getattr(config, "last_operation_error", None)),
        webhook=TelegramWebhookState(
            status=webhook_status,
            configured_at=configured_at,
            last_error=_str_or_none(getattr(config, "webhook_last_error", None)),
            verified_at=verified_at,
            verified=verified,
            signature_verified_at=signature_verified_at,
            signature_verified=signature_verified,
            cleanup_pending=cleanup_pending,
        ),
    )


def _telegram_api_error_to_connection_error(
    exc: TelegramApiError,
) -> TelegramConnectionError:
    status = 502 if exc.temporary else 422
    return TelegramConnectionError(status, exc.code, exc.user_message)


def _token_matches_info(token: str, info: TelegramBotInfo) -> bool:
    prefix = derive_bot_id_from_token(token)
    return prefix is None or prefix == info.bot_id


async def _bot_has_other_active_owner(
    session: AsyncSession,
    *,
    config_id: UUID,
    bot_telegram_id: Optional[int],
) -> bool:
    """Занят ли реальный бот другим активным/pending подключением.

    Legacy-строки в список не входят (list_configs_using_bot_id по умолчанию
    их игнорирует), а собственная конфигурация исключается.
    """
    if bot_telegram_id is None:
        return False
    owners = await list_configs_using_bot_id(session, bot_telegram_id)
    return any(owner.id != config_id for owner in owners)


async def webhook_delete_allowed(
    session: AsyncSession,
    config: TelegramBotConfig,
    token: str,
) -> tuple[bool, Optional[TelegramApiError]]:
    """Можно ли снимать webhook этим токеном без вреда другому подключению.

    Возвращает ``(allowed, verification_error)``:
    * ``allowed=True`` — можно вызывать deleteWebhook;
    * ``allowed=False, error=None`` — удаление безопасно пропустить (бот занят
      другим активным/pending подключением, URL webhook чужой/пустой либо токен
      уже отозван);
    * ``allowed=False, error!=None`` — не удалось проверить фактическое
      состояние legacy-webhook в Telegram.
    """
    bot_id = derive_bot_id_from_token(token)
    if await _bot_has_other_active_owner(
        session, config_id=config.id, bot_telegram_id=bot_id
    ):
        return False, None
    if not is_legacy_bot_config(config):
        # Для обычных (не legacy) подключений адрес webhook принадлежит этой же
        # конфигурации; глобальная уникальность bot_telegram_id уже проверена.
        return True, None
    expected_url = build_webhook_url(config.id)
    if not expected_url:
        # Нет публичного URL для сравнения — полагаемся на проверку владельца.
        return True, None
    client = TelegramClient(token)
    try:
        info = await client.get_webhook_info()
    except TelegramApiError as exc:
        if exc.code == "invalid_token":
            return False, None
        return False, exc
    except Exception as exc:  # noqa: BLE001 - безопасная диагностика
        logger.error(
            "telegram_webhook_verify_before_delete_failed",
            bot_config_id=str(config.id),
            error_type=type(exc).__name__,
        )
        return False, TelegramApiError(
            "telegram_error",
            "Не удалось проверить состояние webhook в Telegram. "
            "Повторите попытку позже.",
        )
    finally:
        await client.close()
    actual_url = info.url or ""
    if not actual_url or actual_url != expected_url:
        return False, None
    return True, None


async def webhook_set_allowed(
    session: AsyncSession,
    config: TelegramBotConfig,
    token: str,
) -> tuple[bool, Optional[TelegramApiError]]:
    """Можно ли перезаписывать webhook этим токеном.

    Запрещает setWebhook, если бот уже принадлежит другому активному/pending
    подключению (включая legacy-сценарии) или (для legacy) текущий webhook
    указывает на чужой URL. Для отозванного legacy-токена возвращает
    ``invalid_token`` как ошибку, чтобы вызывающий код зафиксировал состояние.
    """
    bot_id = derive_bot_id_from_token(token)
    if await _bot_has_other_active_owner(
        session, config_id=config.id, bot_telegram_id=bot_id
    ):
        return False, None
    if not is_legacy_bot_config(config):
        return True, None
    expected_url = build_webhook_url(config.id)
    if not expected_url:
        return True, None
    client = TelegramClient(token)
    try:
        info = await client.get_webhook_info()
    except TelegramApiError as exc:
        return False, exc
    except Exception as exc:  # noqa: BLE001 - безопасная диагностика
        logger.error(
            "telegram_webhook_verify_before_set_failed",
            bot_config_id=str(config.id),
            error_type=type(exc).__name__,
        )
        return False, TelegramApiError(
            "telegram_error",
            "Не удалось проверить состояние webhook в Telegram. "
            "Повторите попытку позже.",
        )
    finally:
        await client.close()
    actual_url = info.url or ""
    if actual_url and actual_url != expected_url:
        return False, None
    return True, None


class TelegramConnectionService:
    def __init__(
        self, session: AsyncSession, customer_id: UUID, actor: Optional[User] = None
    ) -> None:
        self._session = session
        self._customer_id = customer_id
        self._actor = actor
        self._actor_id = actor.id if actor is not None else None
        self._agents = AgentRepository(session, customer_id)
        self._bots = TelegramBotConfigRepository(session, customer_id)
        self._removals = TelegramWebhookRemovalRepository(session)

    # ------------------------------------------------------------------
    # Вспомогательное
    # ------------------------------------------------------------------

    async def _require_agent(self, agent_id: UUID) -> None:
        if await self._agents.get(agent_id) is None:
            raise TelegramConnectionError(404, "agent_not_found", "Агент не найден")

    async def _commit(self, operation: str) -> None:
        """Commit с безопасной обработкой ошибок БД (без SQL/параметров)."""
        try:
            await self._session.commit()
        except IntegrityError as exc:
            try:
                await self._session.rollback()
            except Exception:  # noqa: BLE001
                pass
            logger.warning(
                "telegram_connection_commit_conflict",
                operation=operation,
                error_type=type(exc).__name__,
            )
            raise TelegramConnectionError(
                409,
                "bot_already_connected",
                "Этот бот уже подключён к другому агенту.",
            ) from None
        except Exception as exc:  # noqa: BLE001 - не раскрываем текст ошибки БД
            try:
                await self._session.rollback()
            except Exception:  # noqa: BLE001
                pass
            logger.error(
                "telegram_connection_commit_failed",
                operation=operation,
                error_type=type(exc).__name__,
            )
            raise TelegramConnectionError(
                503,
                "storage_error",
                "Не удалось сохранить настройки подключения. Попробуйте ещё раз.",
            ) from None

    @staticmethod
    async def _fetch_bot_info(token: str) -> TelegramBotInfo:
        client = TelegramClient(token)
        try:
            return await client.get_me()
        except TelegramApiError as exc:
            raise _telegram_api_error_to_connection_error(exc) from None
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "telegram_get_me_unexpected_error",
                error_type=type(exc).__name__,
            )
            raise TelegramConnectionError(
                502,
                "telegram_error",
                "Не удалось проверить токен в Telegram. Повторите попытку позже.",
            ) from None
        finally:
            await client.close()

    async def _ensure_bot_free(self, bot_id: int, agent_id: UUID) -> None:
        """Бот не должен быть подключён к другому агенту (любой организации).

        Учитываются активные, pending-замены и legacy-строки без заполненного
        bot_telegram_id (их реальный id извлекается из расшифрованного токена).
        Ответ не раскрывает, кому принадлежит занятый бот.
        """
        owners = await list_configs_using_bot_id(self._session, bot_id)
        if any(owner.agent_id != agent_id for owner in owners):
            raise TelegramConnectionError(
                409,
                "bot_already_connected",
                "Этот бот уже подключён к другому агенту. Отключите его там "
                "или используйте другого бота.",
            )
        # Legacy-подключения игнорируются до переподключения через админку и
        # не участвуют в глобальной уникальности.

    def _audit(
        self, action: AuditAction, config: TelegramBotConfig, extra: dict | None = None
    ) -> None:
        # Ключи payload проходят проверку AuditEvent: без token/url/name/secret.
        record_audit_event(
            AuditEvent(
                action=action,
                customer_id=self._customer_id,
                actor_user_id=self._actor_id,
                entity_type="telegram_bot",
                entity_id=config.id,
                payload={
                    "agent_id": str(config.agent_id),
                    "webhook_status": config.webhook_status,
                    **(extra or {}),
                },
            )
        )

    async def _cleanup_pending_for_configs(
        self, configs: list[TelegramBotConfig]
    ) -> bool:
        for config in configs:
            if await self._removals.has_pending_for_config(config.id):
                return True
            ids = config_known_bot_ids(config)
            for bot_id in ids:
                if await self._removals.has_pending(bot_id):
                    return True
        return False

    # ------------------------------------------------------------------
    # Чтение
    # ------------------------------------------------------------------

    async def get_state(self, agent_id: UUID) -> TelegramConnectionState:
        await self._require_agent(agent_id)
        config = await get_bot_config_by_agent_global(self._session, agent_id)
        if config is not None and config.customer_id != self._customer_id:
            config = None
        cleanup_pending = (
            await self._cleanup_pending_for_configs([config]) if config else False
        )
        return to_state(agent_id, config, cleanup_pending=cleanup_pending)

    # ------------------------------------------------------------------
    # Проверка токена (без сохранения)
    # ------------------------------------------------------------------

    async def check_token(
        self, agent_id: UUID, raw_token: str
    ) -> TelegramTokenCheckResponse:
        await self._require_agent(agent_id)
        token = _normalize_token(raw_token)
        info = await self._fetch_bot_info(token)
        if not _token_matches_info(token, info):
            raise TelegramConnectionError(422, "invalid_token", MSG_TOKEN_INVALID)
        await self._ensure_bot_free(info.bot_id, agent_id)

        current = await self._bots.get_by_agent_id(agent_id)
        current_matches = False
        if current is not None:
            current_matches = current.bot_telegram_id == info.bot_id
            if current.bot_telegram_id is None:
                current_token = safe_decrypt_token(current.bot_token_encrypted)
                current_matches = derive_bot_id_from_token(current_token) == info.bot_id
            if current_matches is False:
                pending_id = _int_bot_id(
                    getattr(current, "pending_bot_telegram_id", None)
                )
                current_matches = pending_id == info.bot_id
        return TelegramTokenCheckResponse(
            bot=TelegramBotInfoResponse(
                bot_id=info.bot_id, username=info.username, first_name=info.first_name
            ),
            already_connected_to_this_agent=current_matches,
        )

    # ------------------------------------------------------------------
    # Подключение / замена
    # ------------------------------------------------------------------

    async def connect(
        self,
        agent_id: UUID,
        raw_token: str,
        *,
        operation_id: Optional[str] = None,
    ) -> TelegramConnectionState:
        await self._require_agent(agent_id)
        token = _normalize_token(raw_token)
        info = await self._fetch_bot_info(token)
        if not _token_matches_info(token, info):
            raise TelegramConnectionError(422, "invalid_token", MSG_TOKEN_INVALID)

        for _ in range(4):
            await self._session.rollback()
            pre = await get_bot_config_by_agent_global(self._session, agent_id)
            if pre is not None and pre.customer_id != self._customer_id:
                raise TelegramConnectionError(404, "agent_not_found", "Агент не найден")
            old_ids = config_known_bot_ids(pre)
            lock_names = collect_lock_names(
                customer_id=self._customer_id,
                agent_id=agent_id,
                bot_ids=[*old_ids, info.bot_id],
            )
            restart = False
            # Освобождаем соединение бизнес-сессии до ожидания advisory lock:
            # иначе при маленьком пуле ждущие lock операции займут весь пул.
            await self._session.rollback()
            async with acquire_telegram_locks(
                self._session,
                *lock_names,
                timeout_error=lambda: TelegramConnectionError(
                    503,
                    "lock_timeout",
                    "Другая операция с подключением ещё выполняется. "
                    "Повторите попытку.",
                ),
            ):
                await self._session.rollback()
                await self._require_agent(agent_id)
                config = await get_bot_config_by_agent_global(self._session, agent_id)
                if config is not None and config.customer_id != self._customer_id:
                    raise TelegramConnectionError(
                        404, "agent_not_found", "Агент не найден"
                    )
                if config_known_bot_ids(config) != old_ids:
                    restart = True
                else:
                    if config is not None and config.pending_operation:
                        try:
                            config, _promoted = await self._reconcile_pending_locked(
                                config
                            )
                        except TelegramConnectionError as exc:
                            # Подтверждённый отказ/нечитаемый pending не должен
                            # навсегда блокировать подключение другого бота:
                            # безопасно отменяем зависший pending, сохраняя
                            # прежнее рабочее подключение до подтверждения
                            # новой операции.
                            if (
                                exc.status_code != 422
                                and exc.code != "token_unreadable"
                            ):
                                raise
                            await self._discard_pending_locked(
                                config,
                                reason="connect_supersede",
                                for_connect=True,
                            )
                            config = await get_bot_config_by_agent_global(
                                self._session, agent_id
                            )
                            if (
                                config is not None
                                and config.customer_id != self._customer_id
                            ):
                                raise TelegramConnectionError(
                                    404, "agent_not_found", "Агент не найден"
                                )
                    await self._ensure_bot_free(info.bot_id, agent_id)
                    state = await self._connect_locked(
                        agent_id,
                        token,
                        info,
                        config,
                        operation_id=operation_id,
                    )
                    if not state.webhook.cleanup_pending:
                        cleanup_pending = await self._cleanup_pending_for_configs(
                            [config] if config is not None else []
                        )
                        if cleanup_pending:
                            state.webhook.cleanup_pending = True
                    return state
            if not restart:
                break
        raise TelegramConnectionError(
            409,
            "connection_changed",
            "Состояние подключения изменилось во время операции. Повторите попытку.",
        )

    async def _connect_locked(
        self,
        agent_id: UUID,
        token: str,
        info: TelegramBotInfo,
        config: Optional[TelegramBotConfig],
        *,
        operation_id: Optional[str] = None,
    ) -> TelegramConnectionState:
        now = _utcnow()
        secret = secrets.token_hex(32)
        # Клиент обычно присылает свой operation_id; если его нет (старые
        # клиенты/прямые вызовы сервиса), генерируем серверный идентификатор,
        # чтобы каждая операция подключения была различима.
        operation_id = operation_id or secrets.token_hex(16)
        encrypted = encrypt_token_or_error(token)

        if config is None:
            _, base_error = _webhook_base()
            status = (
                TelegramWebhookStatus.ERROR.value
                if base_error
                else TelegramWebhookStatus.PENDING.value
            )
            fields = {
                "agent_id": agent_id,
                "bot_token_encrypted": encrypted,
                "bot_telegram_id": info.bot_id,
                "bot_username": info.username,
                "bot_first_name": info.first_name,
                "verified_at": now,
                "webhook_secret_token": secret,
                "webhook_status": status,
                "webhook_configured_at": None,
                "webhook_verified_at": None,
                "webhook_secret_verified_at": None,
                "webhook_last_error": base_error,
                "last_operation_error": None,
                "is_active": False,
                "connection_operation_id": operation_id,
                "pending_connection_operation_id": None,
            }
            try:
                config = await self._bots.create(fields)
            except IntegrityError:
                await self._session.rollback()
                raise TelegramConnectionError(
                    409,
                    "bot_already_connected",
                    "Этот бот уже подключён к другому агенту.",
                ) from None
            await self._commit("connect_intent")
            if base_error is not None:
                self._audit(AuditAction.TELEGRAM_BOT_CONNECTED, config)
                return to_state(agent_id, config)

            url, url_error = _build_webhook_url_with_error(config.id)
            assert url is not None and url_error is None
            error = await self._call_set_webhook(token, secret, url)
            if error is None:
                done_at = _utcnow()
                config.webhook_status = TelegramWebhookStatus.CONFIGURED.value
                config.webhook_configured_at = done_at
                config.webhook_verified_at = done_at
                config.webhook_secret_verified_at = done_at
                config.webhook_last_error = None
                config.last_operation_error = None
                config.is_active = True
                await self._commit("connect_result")
                self._audit(AuditAction.TELEGRAM_BOT_CONNECTED, config)
                return to_state(agent_id, config)
            if _is_uncertain_webhook_error(error):
                # Ответ потерян: Telegram мог применить setWebhook. Не
                # переводим в error/disabled (иначе обновления получат 200
                # ignored и потеряются), сохраняем pending intent.
                config.webhook_status = TelegramWebhookStatus.PENDING.value
                config.webhook_configured_at = None
                config.webhook_verified_at = None
                config.webhook_secret_verified_at = None
                config.webhook_last_error = _truncate_error(
                    MSG_WEBHOOK_RESULT_UNCERTAIN
                )
                config.last_operation_error = None
                config.is_active = False
                await self._commit("connect_pending_uncertain")
                self._audit(AuditAction.TELEGRAM_BOT_CONNECTED, config)
                logger.info(
                    "telegram_connect_uncertain_pending",
                    bot_config_id=str(config.id),
                    code=error.code,
                )
                return to_state(agent_id, config)
            config.webhook_status = TelegramWebhookStatus.ERROR.value
            config.webhook_configured_at = None
            config.webhook_verified_at = None
            config.webhook_secret_verified_at = None
            config.webhook_last_error = _truncate_error(error.user_message)
            config.last_operation_error = None
            config.is_active = False
            await self._commit("connect_error")
            self._audit(AuditAction.TELEGRAM_BOT_CONNECTED, config)
            return to_state(agent_id, config)

        # --- Замена/переподключение существующего агента ------------------
        old_encrypted = bytes(config.bot_token_encrypted or b"")
        old_token = safe_decrypt_token(old_encrypted)
        old_bot_id = config_active_bot_id(config)
        same_bot = old_bot_id is not None and old_bot_id == info.bot_id
        pending_operation = "reconnect" if same_bot else "replace"

        config.pending_bot_token_encrypted = encrypted
        config.pending_bot_telegram_id = info.bot_id
        config.pending_bot_username = info.username
        config.pending_bot_first_name = info.first_name
        config.pending_webhook_secret_token = secret
        config.pending_operation = pending_operation
        config.pending_started_at = now
        config.pending_connection_operation_id = operation_id
        config.last_operation_error = None
        await self._commit("replace_intent")

        url, url_error = _build_webhook_url_with_error(config.id)
        if url is None:
            error = TelegramApiError(
                "webhook_url_invalid", url_error or MSG_NO_PUBLIC_URL
            )
        else:
            error = await self._call_set_webhook(token, secret, url)

        if error is not None:
            if _is_uncertain_webhook_error(error):
                # Ответ потерян: новый webhook мог быть применён, а старый
                # секрет — заменён. Сохраняем pending intent; webhook-handler
                # принимает и старый, и pending-секрет, поэтому обновления не
                # теряются и не получают 403.
                config.last_operation_error = _truncate_error(
                    f"{MSG_REPLACE_RESULT_UNCERTAIN} {error.user_message}"
                )
                await self._commit("replace_uncertain")
                logger.info(
                    "telegram_replacement_uncertain_pending",
                    bot_config_id=str(config.id),
                    code=error.code,
                )
                return to_state(agent_id, config)
            # Подтверждённый отказ Telegram: старое подключение остаётся
            # активным и рабочим, pending очищается.
            self._clear_pending_fields(config)
            config.last_operation_error = _truncate_error(
                f"{MSG_REPLACE_KEPT_OLD} {error.user_message}"
            )
            await self._commit("replace_failed")
            logger.info(
                "telegram_replacement_failed_old_kept",
                bot_config_id=str(config.id),
                code=error.code,
            )
            http_status = 502 if error.temporary else 422
            raise TelegramConnectionError(
                http_status,
                error.code,
                _truncate_error(f"{MSG_REPLACE_KEPT_OLD} {error.user_message}"),
            )

        # Новый бот (или тот же бот с перевыпущенным токеном) подтверждён.
        # Для другого бота снимаем старый webhook ДО фиксации результата и
        # сохраняем durable-задачу на повтор, если Telegram временно недоступен.
        # Если задачу сохранить не удалось, замена не фиксируется: pending
        # остаётся (оба секрета принимаются), старые credentials не теряются.
        cleanup_pending = False
        if not same_bot and old_bot_id != info.bot_id:
            cleanup_pending = await self._remove_old_webhook_for_promotion(
                config,
                old_token=old_token,
                old_encrypted=old_encrypted,
                old_bot_id=old_bot_id,
                new_bot_id=info.bot_id,
            )

        await self._promote_pending_fields(config, now)
        await self._commit("replace_result")
        self._audit(
            AuditAction.TELEGRAM_BOT_REPLACED,
            config,
            {"cleanup_pending": cleanup_pending},
        )
        if cleanup_pending:
            record_audit_event(
                AuditEvent(
                    action=AuditAction.TELEGRAM_WEBHOOK_CLEANUP_PENDING,
                    customer_id=self._customer_id,
                    actor_user_id=self._actor_id,
                    entity_type="telegram_bot",
                    entity_id=config.id,
                    payload={"agent_id": str(config.agent_id)},
                )
            )
        return to_state(agent_id, config, cleanup_pending=cleanup_pending)

    async def _create_removal_job_locked(
        self,
        encrypted: bytes,
        bot_id: Optional[int],
        reason: str,
        source_config_id: Optional[UUID] = None,
    ) -> TelegramWebhookRemoval:
        """Сохранить durable-задачу снятия webhook с готовым шифртекстом."""
        try:
            return await self._removals.create(
                customer_id=self._customer_id,
                bot_telegram_id=bot_id,
                bot_token_encrypted=bytes(encrypted),
                reason=reason,
                source_config_id=source_config_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "telegram_removal_job_create_failed",
                error_type=type(exc).__name__,
            )
            try:
                await self._session.rollback()
            except Exception:  # noqa: BLE001
                pass
            raise TelegramConnectionError(
                503,
                "storage_error",
                "Не удалось сохранить задачу снятия webhook прежнего бота. "
                "Замена не завершена, повторите попытку.",
            ) from None

    async def _add_removal_job_locked(
        self,
        token: str,
        bot_id: Optional[int],
        reason: str,
        source_config_id: Optional[UUID] = None,
    ) -> TelegramWebhookRemoval:
        """Сохранить durable-задачу снятия webhook.

        Ошибка сохранения не подавляется: вызывающий код не должен объявлять
        замену завершённой, если intent очистки старого бота не зафиксирован.
        """
        encrypted = encrypt_token_or_error(token)
        return await self._create_removal_job_locked(
            encrypted, bot_id, reason=reason, source_config_id=source_config_id
        )

    async def _remove_old_webhook_for_promotion(
        self,
        config: TelegramBotConfig,
        *,
        old_token: Optional[str],
        old_encrypted: bytes,
        old_bot_id: Optional[int],
        new_bot_id: Optional[int],
    ) -> bool:
        """Снять webhook прежнего бота после подтверждения нового подключения.

        Возвращает True, если снятие отложено durable-задачей cleanup.
        Webhook бота, который уже принадлежит другому активному подключению,
        не удаляется (защита межтенантного legacy).
        """
        if old_bot_id == new_bot_id:
            return False
        if old_token is not None:
            allowed, verify_error = await webhook_delete_allowed(
                self._session, config, old_token
            )
            if allowed:
                removal_error = await self._call_delete_webhook(old_token)
                if removal_error is None or removal_error.code == "invalid_token":
                    return False
                cleanup_pending = True
                job = await self._add_removal_job_locked(
                    old_token,
                    old_bot_id,
                    reason="replace",
                    source_config_id=config.id,
                )
                job.last_error = _truncate_error(removal_error.user_message)
                return cleanup_pending
            if verify_error is not None:
                cleanup_pending = True
                job = await self._add_removal_job_locked(
                    old_token,
                    old_bot_id,
                    reason="replace",
                    source_config_id=config.id,
                )
                job.last_error = _truncate_error(verify_error.user_message)
                return cleanup_pending
            # Бот занят другим активным/pending подключением либо webhook
            # указывает на чужой URL — не трогаем.
            return False
        if old_encrypted:
            # Старый токен не расшифровывается: снять его webhook сейчас
            # нельзя, но и терять credentials нельзя. Сохраняем durable
            # задание с исходным шифртекстом — после восстановления ключа
            # cleanup попробует снять webhook старого бота.
            cleanup_pending = True
            job = await self._create_removal_job_locked(
                old_encrypted,
                old_bot_id,
                reason="replace",
                source_config_id=config.id,
            )
            job.last_error = _truncate_error(MSG_TOKEN_UNREADABLE)
            return cleanup_pending
        return False

    async def _queue_pending_removal_locked(
        self,
        config: TelegramBotConfig,
        *,
        pending_token: Optional[str],
        pending_encrypted: bytes,
        pending_bot_id: Optional[int],
        reason: str,
    ) -> bool:
        if pending_token is not None:
            await self._add_removal_job_locked(
                pending_token,
                pending_bot_id,
                reason=reason,
                source_config_id=config.id,
            )
            return True
        if pending_encrypted:
            job = await self._create_removal_job_locked(
                pending_encrypted,
                pending_bot_id,
                reason=reason,
                source_config_id=config.id,
            )
            job.last_error = _truncate_error(MSG_TOKEN_UNREADABLE)
            return True
        return False

    async def _discard_pending_locked(
        self,
        config: TelegramBotConfig,
        *,
        reason: str,
        for_connect: bool = False,
    ) -> bool:
        """Безопасно отменить зависшее pending-намерение.

        Возвращает True, если создана durable-задача снятия webhook
        отменённого pending-бота.
        """
        pending_operation = config.pending_operation
        pending_token = safe_decrypt_token(config.pending_bot_token_encrypted)
        pending_encrypted = bytes(config.pending_bot_token_encrypted or b"")
        pending_bot_id = _int_bot_id(config.pending_bot_telegram_id) or (
            derive_bot_id_from_token(pending_token) if pending_token else None
        )
        active_encrypted = bytes(config.bot_token_encrypted or b"")
        active_token = safe_decrypt_token(active_encrypted)
        active_secret = config.webhook_secret_token
        active_bot_id = config_active_bot_id(config)
        url, url_error = _build_webhook_url_with_error(config.id)
        legacy = is_legacy_bot_config(config)
        same_bot_pending = pending_operation == "reconnect" or (
            pending_bot_id is not None
            and active_bot_id is not None
            and pending_bot_id == active_bot_id
        )
        cleanup_pending = False
        error_message: Optional[str] = None

        if same_bot_pending:
            # Перевыпуск токена того же бота: Telegram webhook общий на bot_id,
            # поэтому сначала возвращаем прежний подтверждённый секрет.
            restored = False
            if active_token is not None and active_secret and url is not None:
                allowed, access_error = await webhook_set_allowed(
                    self._session, config, active_token
                )
                if allowed:
                    restore_error = await self._call_set_webhook(
                        active_token, active_secret, url
                    )
                else:
                    restore_error = access_error
                if allowed and restore_error is None:
                    restored = True
                elif restore_error is None:
                    if not legacy:
                        msg = _truncate_error(
                            f"{MSG_PENDING_CANCEL_RESTORE_PERMANENT} "
                            "webhook этого бота уже принадлежит другому подключению."
                        )
                        self._mark_webhook_error(config, msg)
                        error_message = msg
                elif restore_error.code == "invalid_token":
                    if not legacy:
                        self._mark_webhook_error(config, MSG_PENDING_OLD_TOKEN_REVOKED)
                        error_message = MSG_PENDING_OLD_TOKEN_REVOKED
                    if (
                        pending_token is not None
                        and pending_token != active_token
                        and (pending_bot_id is None or pending_bot_id == active_bot_id)
                    ):
                        del_allowed, _del_verify = await webhook_delete_allowed(
                            self._session, config, pending_token
                        )
                        if del_allowed:
                            pending_delete = await self._call_delete_webhook(
                                pending_token
                            )
                            if (
                                pending_delete is not None
                                and pending_delete.code != "invalid_token"
                            ):
                                logger.warning(
                                    "telegram_cancel_pending_webhook_delete_failed",
                                    bot_config_id=str(config.id),
                                    code=pending_delete.code,
                                )
                elif restore_error.temporary or _is_uncertain_webhook_error(
                    restore_error
                ):
                    config.last_operation_error = _truncate_error(
                        f"{MSG_PENDING_CANCEL_RESTORE_FAILED} "
                        f"{restore_error.user_message}"
                    )
                    await self._commit("cancel_pending_restore_uncertain")
                    raise TelegramConnectionError(
                        502,
                        restore_error.code,
                        _truncate_error(
                            f"{MSG_PENDING_CANCEL_RESTORE_FAILED} "
                            f"{restore_error.user_message}"
                        ),
                    ) from None
                else:
                    if not legacy:
                        msg = _truncate_error(
                            f"{MSG_PENDING_CANCEL_RESTORE_PERMANENT} "
                            f"{restore_error.user_message}"
                        )
                        self._mark_webhook_error(config, msg)
                        error_message = msg
            elif not legacy:
                if active_token is None and active_encrypted:
                    self._mark_token_error(config, MSG_TOKEN_UNREADABLE)
                    error_message = MSG_TOKEN_UNREADABLE
                elif url is None and url_error:
                    msg = _truncate_error(
                        f"{MSG_PENDING_CANCEL_RESTORE_PERMANENT} {url_error}"
                    )
                    self._mark_webhook_error(config, msg)
                    error_message = msg
                elif not active_secret:
                    msg = _truncate_error(
                        f"{MSG_PENDING_CANCEL_RESTORE_PERMANENT} "
                        "отсутствует секрет webhook."
                    )
                    self._mark_webhook_error(config, msg)
                    error_message = msg
            if restored and not legacy:
                done_at = _utcnow()
                config.webhook_status = TelegramWebhookStatus.CONFIGURED.value
                config.webhook_configured_at = config.webhook_configured_at or done_at
                config.webhook_verified_at = done_at
                config.webhook_secret_verified_at = done_at
                config.webhook_last_error = None
                config.is_active = True
        else:
            # Замена на другого бота: webhook прежнего активного бота не
            # затрагивался setWebhook нового, поэтому сохраняем его; при
            # необходимости подтверждаем его заново. Webhook отменяемого
            # pending-бота ставим в durable-очередь снятия.
            cleanup_pending = await self._queue_pending_removal_locked(
                config,
                pending_token=pending_token,
                pending_encrypted=pending_encrypted,
                pending_bot_id=pending_bot_id,
                reason=reason,
            )
            if (
                not legacy
                and active_token is not None
                and active_secret
                and url is not None
            ):
                needs_restore = (
                    not config.is_active
                    or config.webhook_status != TelegramWebhookStatus.CONFIGURED.value
                    or config.webhook_verified_at is None
                )
                if needs_restore:
                    allowed, access_error = await webhook_set_allowed(
                        self._session, config, active_token
                    )
                    if allowed:
                        restore_error = await self._call_set_webhook(
                            active_token, active_secret, url
                        )
                    else:
                        restore_error = access_error
                    if allowed and restore_error is None:
                        done_at = _utcnow()
                        config.webhook_status = TelegramWebhookStatus.CONFIGURED.value
                        config.webhook_configured_at = (
                            config.webhook_configured_at or done_at
                        )
                        config.webhook_verified_at = done_at
                        config.webhook_secret_verified_at = done_at
                        config.webhook_last_error = None
                        config.is_active = True
                    elif restore_error is None:
                        error_message = _truncate_error(
                            f"{MSG_PENDING_CANCEL_RESTORE_FAILED} "
                            "webhook этого бота уже принадлежит другому подключению."
                        )
                    elif restore_error.code == "invalid_token":
                        self._mark_webhook_error(config, MSG_PENDING_OLD_TOKEN_REVOKED)
                        error_message = MSG_PENDING_OLD_TOKEN_REVOKED
                    elif restore_error.temporary or _is_uncertain_webhook_error(
                        restore_error
                    ):
                        error_message = _truncate_error(
                            f"{MSG_PENDING_CANCEL_RESTORE_FAILED} "
                            f"{restore_error.user_message}"
                        )
                    else:
                        msg = _truncate_error(
                            f"{MSG_PENDING_CANCEL_RESTORE_PERMANENT} "
                            f"{restore_error.user_message}"
                        )
                        self._mark_webhook_error(config, msg)
                        error_message = msg

        self._clear_pending_fields(config)
        if error_message is not None:
            config.last_operation_error = _truncate_error(error_message)
        else:
            config.last_operation_error = None
        await self._commit("cancel_pending")
        return cleanup_pending

    @staticmethod
    def _clear_pending_fields(config: TelegramBotConfig) -> None:
        config.pending_bot_token_encrypted = None
        config.pending_bot_telegram_id = None
        config.pending_bot_username = None
        config.pending_bot_first_name = None
        config.pending_webhook_secret_token = None
        config.pending_operation = None
        config.pending_started_at = None
        config.pending_connection_operation_id = None

    async def _promote_pending_fields(
        self, config: TelegramBotConfig, now: datetime
    ) -> None:
        # Legacy-строка того же бота: старые processed updates имеют
        # telegram_bot_id = NULL, их нужно привязать к восстановленному id,
        # иначе повторно доставленные обновления не дедуплицируются.
        previous_identity = config_active_bot_id(config)
        pending_identity = _int_bot_id(config.pending_bot_telegram_id) or (
            derive_bot_id_from_token(
                safe_decrypt_token(config.pending_bot_token_encrypted)
            )
        )
        if (
            config.bot_telegram_id is None
            and previous_identity is not None
            and pending_identity is not None
            and previous_identity == pending_identity
        ):
            await backfill_processed_updates_for_config(
                self._session,
                config_id=config.id,
                bot_telegram_id=pending_identity,
            )
        config.bot_token_encrypted = bytes(config.pending_bot_token_encrypted or b"")
        config.bot_telegram_id = config.pending_bot_telegram_id
        config.bot_username = config.pending_bot_username
        config.bot_first_name = config.pending_bot_first_name
        config.webhook_secret_token = config.pending_webhook_secret_token
        config.connection_operation_id = config.pending_connection_operation_id
        config.verified_at = now
        config.webhook_status = TelegramWebhookStatus.CONFIGURED.value
        config.webhook_configured_at = now
        config.webhook_verified_at = now
        config.webhook_secret_verified_at = now
        config.webhook_last_error = None
        config.last_operation_error = None
        config.is_active = True
        TelegramConnectionService._clear_pending_fields(config)

    async def _reconcile_pending_locked(
        self, config: TelegramBotConfig
    ) -> tuple[TelegramBotConfig, bool]:
        """Завершить/отменить pending-замену после сбоя/рестарта.

        Проверять только URL через getWebhookInfo недостаточно: при
        переподключении того же бота URL совпадает у старого и нового webhook,
        а секреты разные. Поэтому pending-операция безопасно применяется
        повторно через setWebhook с сохранённым pending-секретом:
        - успех -> pending становится активным (для другого бота снимается
          старый webhook);
        - неопределённый результат (таймаут/сеть/5xx) -> pending сохраняется,
          старое подключение не трогаем, можно повторить;
        - подтверждённый отказ повторной попытки -> pending сохраняется:
          предыдущая попытка с потерянным ответом могла уже применить
          pending-секрет, поэтому принимаются оба варианта.

        Возвращает (config, promoted): promoted=True только если pending
        реально подтверждён и активирован.
        """
        if not config.pending_operation:
            return config, False
        pending_token = safe_decrypt_token(config.pending_bot_token_encrypted)
        pending_bot_id = _int_bot_id(config.pending_bot_telegram_id)
        if pending_token is None:
            msg = (
                "Не удалось прочитать токен незавершённой замены. "
                "Проверьте ключи шифрования и повторите попытку."
            )
            config.last_operation_error = msg
            await self._commit("reconcile_pending_unreadable")
            raise TelegramConnectionError(409, "token_unreadable", msg)

        url, url_error = _build_webhook_url_with_error(config.id)
        if url is None:
            self._clear_pending_fields(config)
            config.last_operation_error = _truncate_error(
                f"Незавершённая замена отменена: {url_error or MSG_NO_PUBLIC_URL}"
            )
            await self._commit("reconcile_pending_url")
            return config, False

        if not config.pending_webhook_secret_token:
            config.pending_webhook_secret_token = secrets.token_hex(32)
            await self._commit("reconcile_pending_secret")

        allowed, access_error = await webhook_set_allowed(
            self._session, config, pending_token
        )
        if allowed:
            error = await self._call_set_webhook(
                pending_token, config.pending_webhook_secret_token, url
            )
        else:
            error = access_error or TelegramApiError(
                "webhook_conflict",
                "Webhook этого бота уже принадлежит другому подключению.",
            )
        if error is not None:
            if _is_uncertain_webhook_error(error):
                config.last_operation_error = _truncate_error(
                    f"{MSG_RECONCILE_UNCERTAIN} {error.user_message}"
                )
                await self._commit("reconcile_pending_uncertain")
                logger.info(
                    "telegram_pending_reconcile_uncertain",
                    bot_config_id=str(config.id),
                    code=error.code,
                )
                raise TelegramConnectionError(
                    502,
                    error.code,
                    _truncate_error(f"{MSG_RECONCILE_UNCERTAIN} {error.user_message}"),
                ) from None
            # Подтверждённый отказ повторной попытки НЕ доказывает, что
            # предыдущая попытка (ответ на которую был потерян) не применила
            # pending-секрет в Telegram. Поэтому pending не очищается: backend
            # продолжает принимать и старый, и pending-секрет, а замена может
            # быть завершена повтором/отключением.
            config.last_operation_error = _truncate_error(
                f"{MSG_RECONCILE_UNCERTAIN} {error.user_message}"
            )
            await self._commit("reconcile_pending_rejected_unresolved")
            logger.info(
                "telegram_pending_reconcile_rejected_unresolved",
                bot_config_id=str(config.id),
                code=error.code,
            )
            http_status = 502 if error.temporary else 422
            raise TelegramConnectionError(
                http_status,
                error.code,
                _truncate_error(
                    f"Незавершённая замена webhook не подтверждена Telegram. "
                    f"Оба варианта webhook остаются активными: {error.user_message}"
                ),
            ) from None

        # setWebhook с pending-секретом подтверждён — завершаем замену.
        old_encrypted = bytes(config.bot_token_encrypted or b"")
        old_token = safe_decrypt_token(old_encrypted)
        old_bot_id = config_active_bot_id(config)
        pending_operation = config.pending_operation
        cleanup_pending = False
        if pending_operation == "replace" and old_bot_id != pending_bot_id:
            cleanup_pending = await self._remove_old_webhook_for_promotion(
                config,
                old_token=old_token,
                old_encrypted=old_encrypted,
                old_bot_id=old_bot_id,
                new_bot_id=pending_bot_id,
            )
        now = _utcnow()
        await self._promote_pending_fields(config, now)
        await self._commit("reconcile_pending_promoted")
        self._audit(
            AuditAction.TELEGRAM_BOT_REPLACED,
            config,
            {"cleanup_pending": cleanup_pending, "recovered": True},
        )
        return config, True

    # ------------------------------------------------------------------
    # Отмена зависшего pending-намерения
    # ------------------------------------------------------------------

    async def cancel_pending(self, agent_id: UUID) -> TelegramConnectionState:
        """Безопасно отменить зависшую замену/переподключение.

        Прежнее рабочее подключение сохраняется (при необходимости webhook
        восстанавливается его токеном/секретом); webhook отменяемого pending-
        бота другого id ставится в durable-очередь снятия.
        """
        await self._require_agent(agent_id)
        for _ in range(4):
            await self._session.rollback()
            pre = await get_bot_config_by_agent_global(self._session, agent_id)
            if pre is not None and pre.customer_id != self._customer_id:
                raise TelegramConnectionError(404, "agent_not_found", "Агент не найден")
            if pre is None:
                raise TelegramConnectionError(
                    404, "not_connected", "Telegram-бот не подключён к этому агенту"
                )
            old_ids = config_known_bot_ids(pre)
            lock_names = collect_lock_names(
                customer_id=self._customer_id,
                agent_id=agent_id,
                bot_ids=old_ids,
            )
            restart = False
            await self._session.rollback()
            async with acquire_telegram_locks(
                self._session,
                *lock_names,
                timeout_error=lambda: TelegramConnectionError(
                    503,
                    "lock_timeout",
                    "Другая операция с подключением ещё выполняется. "
                    "Повторите попытку.",
                ),
            ):
                await self._session.rollback()
                await self._require_agent(agent_id)
                config = await get_bot_config_by_agent_global(self._session, agent_id)
                if config is None or config.customer_id != self._customer_id:
                    raise TelegramConnectionError(
                        404, "not_connected", "Telegram-бот не подключён к этому агенту"
                    )
                if config_known_bot_ids(config) != old_ids:
                    restart = True
                else:
                    has_pending = bool(
                        config.pending_operation
                        or config.pending_bot_token_encrypted
                        or _int_bot_id(config.pending_bot_telegram_id)
                        or config.pending_webhook_secret_token
                    )
                    if not has_pending:
                        cleanup_pending = await self._cleanup_pending_for_configs(
                            [config]
                        )
                        return to_state(
                            agent_id, config, cleanup_pending=cleanup_pending
                        )
                    cleanup_pending = await self._discard_pending_locked(
                        config, reason="cancel"
                    )
                    if not cleanup_pending:
                        cleanup_pending = await self._cleanup_pending_for_configs(
                            [config]
                        )
                    return to_state(agent_id, config, cleanup_pending=cleanup_pending)
            if not restart:
                break
        raise TelegramConnectionError(
            409,
            "connection_changed",
            "Состояние подключения изменилось во время операции. Повторите попытку.",
        )

    # ------------------------------------------------------------------
    # Повторная настройка webhook
    # ------------------------------------------------------------------

    async def configure_webhook(self, agent_id: UUID) -> TelegramConnectionState:
        """Повторно настраивает webhook по уже сохранённому токену."""
        await self._require_agent(agent_id)

        for _ in range(4):
            await self._session.rollback()
            pre = await get_bot_config_by_agent_global(self._session, agent_id)
            if pre is not None and pre.customer_id != self._customer_id:
                raise TelegramConnectionError(404, "agent_not_found", "Агент не найден")
            old_ids = config_known_bot_ids(pre)
            lock_names = collect_lock_names(
                customer_id=self._customer_id,
                agent_id=agent_id,
                bot_ids=old_ids,
            )
            restart = False
            await self._session.rollback()
            async with acquire_telegram_locks(
                self._session,
                *lock_names,
                timeout_error=lambda: TelegramConnectionError(
                    503,
                    "lock_timeout",
                    "Другая операция с подключением ещё выполняется. "
                    "Повторите попытку.",
                ),
            ):
                await self._session.rollback()
                await self._require_agent(agent_id)
                config = await get_bot_config_by_agent_global(self._session, agent_id)
                if config is not None and config.customer_id != self._customer_id:
                    raise TelegramConnectionError(
                        404, "agent_not_found", "Агент не найден"
                    )
                if config_known_bot_ids(config) != old_ids:
                    restart = True
                else:
                    if config is None:
                        raise TelegramConnectionError(
                            404,
                            "not_connected",
                            "Telegram-бот не подключён к этому агенту",
                        )
                    config, promoted = await self._reconcile_pending_locked(config)
                    if promoted:
                        cleanup_pending = await self._cleanup_pending_for_configs(
                            [config]
                        )
                        return to_state(
                            agent_id, config, cleanup_pending=cleanup_pending
                        )
                    state = await self._configure_locked(agent_id, config)
                    return state
            if not restart:
                break
        raise TelegramConnectionError(
            409,
            "connection_changed",
            "Состояние подключения изменилось во время операции. Повторите попытку.",
        )

    async def _configure_locked(
        self, agent_id: UUID, config: TelegramBotConfig
    ) -> TelegramConnectionState:
        if is_legacy_bot_config(config):
            raise TelegramConnectionError(
                409, "legacy_reconnect_required", MSG_LEGACY_RECONNECT_REQUIRED
            )
        token = safe_decrypt_token(config.bot_token_encrypted)
        if token is None:
            logger.error("telegram_token_decrypt_failed", bot_config_id=str(config.id))
            self._mark_token_error(config, MSG_TOKEN_UNREADABLE)
            await self._commit("configure_token_unreadable")
            raise TelegramConnectionError(409, "token_unreadable", MSG_TOKEN_UNREADABLE)

        url, url_error = _build_webhook_url_with_error(config.id)
        if url is None:
            self._mark_webhook_error(config, url_error or MSG_NO_PUBLIC_URL)
            await self._commit("configure_invalid_url")
            return to_state(agent_id, config)

        if not config.webhook_secret_token:
            config.webhook_secret_token = secrets.token_hex(32)
        config.webhook_status = TelegramWebhookStatus.PENDING.value
        config.webhook_configured_at = None
        config.webhook_verified_at = None
        config.webhook_secret_verified_at = None
        config.webhook_last_error = None
        config.last_operation_error = None
        config.is_active = False
        await self._commit("configure_intent")

        error = await self._call_set_webhook(token, config.webhook_secret_token, url)
        if error is None:
            done_at = _utcnow()
            config.webhook_status = TelegramWebhookStatus.CONFIGURED.value
            config.webhook_configured_at = done_at
            config.webhook_verified_at = done_at
            config.webhook_secret_verified_at = done_at
            config.webhook_last_error = None
            config.last_operation_error = None
            config.is_active = True
            await self._commit("configure_result")
            self._audit(AuditAction.TELEGRAM_WEBHOOK_CONFIGURED, config)
            return to_state(agent_id, config)

        if _is_uncertain_webhook_error(error):
            # Не переводим в error/disabled: Telegram мог применить webhook с
            # уже сохранённым секретом. Pending-статус позволяет обрабатывать
            # входящие обновления до подтверждения/повтора.
            config.webhook_status = TelegramWebhookStatus.PENDING.value
            config.webhook_configured_at = None
            config.webhook_verified_at = None
            config.webhook_secret_verified_at = None
            config.webhook_last_error = _truncate_error(MSG_WEBHOOK_RESULT_UNCERTAIN)
            config.last_operation_error = None
            config.is_active = False
            await self._commit("configure_pending_uncertain")
            logger.info(
                "telegram_configure_uncertain_pending",
                bot_config_id=str(config.id),
                code=error.code,
            )
            return to_state(agent_id, config)

        self._mark_webhook_error(config, error.user_message)
        await self._commit("configure_error")
        return to_state(agent_id, config)

    @staticmethod
    def _mark_webhook_error(config: TelegramBotConfig, message: str) -> None:
        config.webhook_status = TelegramWebhookStatus.ERROR.value
        config.webhook_configured_at = None
        config.webhook_verified_at = None
        config.webhook_secret_verified_at = None
        config.webhook_last_error = _truncate_error(message)
        config.is_active = False

    @staticmethod
    def _mark_token_error(config: TelegramBotConfig, message: str) -> None:
        config.webhook_status = TelegramWebhookStatus.ERROR.value
        config.webhook_configured_at = None
        config.webhook_verified_at = None
        config.webhook_secret_verified_at = None
        config.webhook_last_error = _truncate_error(message)
        config.last_operation_error = _truncate_error(message)
        config.is_active = False

    # ------------------------------------------------------------------
    # Явная проверка фактического webhook в Telegram (getWebhookInfo)
    # ------------------------------------------------------------------

    async def verify_webhook(self, agent_id: UUID) -> TelegramConnectionState:
        await self._require_agent(agent_id)

        for _ in range(4):
            await self._session.rollback()
            pre = await get_bot_config_by_agent_global(self._session, agent_id)
            if pre is not None and pre.customer_id != self._customer_id:
                raise TelegramConnectionError(404, "agent_not_found", "Агент не найден")
            old_ids = config_known_bot_ids(pre)
            lock_names = collect_lock_names(
                customer_id=self._customer_id,
                agent_id=agent_id,
                bot_ids=old_ids,
            )
            restart = False
            await self._session.rollback()
            async with acquire_telegram_locks(
                self._session,
                *lock_names,
                timeout_error=lambda: TelegramConnectionError(
                    503,
                    "lock_timeout",
                    "Другая операция с подключением ещё выполняется. "
                    "Повторите попытку.",
                ),
            ):
                await self._session.rollback()
                await self._require_agent(agent_id)
                config = await get_bot_config_by_agent_global(self._session, agent_id)
                if config is not None and config.customer_id != self._customer_id:
                    raise TelegramConnectionError(
                        404, "agent_not_found", "Агент не найден"
                    )
                if config_known_bot_ids(config) != old_ids:
                    restart = True
                else:
                    if config is None:
                        raise TelegramConnectionError(
                            404,
                            "not_connected",
                            "Telegram-бот не подключён к этому агенту",
                        )
                    config, promoted = await self._reconcile_pending_locked(config)
                    if promoted:
                        cleanup_pending = await self._cleanup_pending_for_configs(
                            [config]
                        )
                        return to_state(
                            agent_id, config, cleanup_pending=cleanup_pending
                        )
                    state = await self._verify_locked(agent_id, config)
                    return state
            if not restart:
                break
        raise TelegramConnectionError(
            409,
            "connection_changed",
            "Состояние подключения изменилось во время операции. Повторите попытку.",
        )

    async def _verify_locked(
        self, agent_id: UUID, config: TelegramBotConfig
    ) -> TelegramConnectionState:
        if is_legacy_bot_config(config):
            raise TelegramConnectionError(
                409, "legacy_reconnect_required", MSG_LEGACY_RECONNECT_REQUIRED
            )
        token = safe_decrypt_token(config.bot_token_encrypted)
        if token is None:
            logger.error("telegram_token_decrypt_failed", bot_config_id=str(config.id))
            self._mark_token_error(config, MSG_TOKEN_UNREADABLE)
            await self._commit("verify_token_unreadable")
            return to_state(agent_id, config)

        url, url_error = _build_webhook_url_with_error(config.id)
        if url is None:
            self._mark_webhook_error(config, url_error or MSG_NO_PUBLIC_URL)
            config.last_operation_error = _truncate_error(
                url_error or MSG_NO_PUBLIC_URL
            )
            await self._commit("verify_invalid_url")
            return to_state(agent_id, config)

        client = TelegramClient(token)
        try:
            info = await client.get_webhook_info()
        except TelegramApiError as exc:
            if exc.temporary:
                logger.warning(
                    "telegram_verify_webhook_transient_failed",
                    bot_config_id=str(config.id),
                    code=exc.code,
                )
                raise TelegramConnectionError(502, exc.code, exc.user_message) from None
            self._mark_webhook_error(config, exc.user_message)
            config.last_operation_error = _truncate_error(exc.user_message)
            await self._commit("verify_telegram_error")
            return to_state(agent_id, config)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "telegram_verify_webhook_unexpected_error",
                bot_config_id=str(config.id),
                error_type=type(exc).__name__,
            )
            raise TelegramConnectionError(
                502,
                "telegram_error",
                "Не удалось проверить состояние webhook в Telegram.",
            ) from None
        finally:
            await client.close()

        actual_url = info.url or ""
        if actual_url != url:
            message = MSG_WEBHOOK_MISSING if not actual_url else MSG_WEBHOOK_OTHER_URL
            config.webhook_status = (
                TelegramWebhookStatus.NOT_CONFIGURED.value
                if not actual_url
                else TelegramWebhookStatus.ERROR.value
            )
            config.webhook_configured_at = None
            config.webhook_verified_at = None
            config.webhook_secret_verified_at = None
            config.webhook_last_error = message
            config.last_operation_error = None
            config.is_active = False
            await self._commit("verify_webhook_absent")
            return to_state(agent_id, config)

        # URL совпадает. Сначала валидируем/разрешаем идентичность бота, и
        # только потом (при необходимости) меняем секрет/webhook.
        token_bot_id = derive_bot_id_from_token(token)
        if token_bot_id is not None:
            if (
                config.bot_telegram_id is not None
                and config.bot_telegram_id != token_bot_id
            ):
                # Реальный id токена не совпал с сохранённым — не доверяем.
                self._mark_webhook_error(config, MSG_TOKEN_INVALID)
                config.last_operation_error = MSG_TOKEN_INVALID
                await self._commit("verify_bot_id_mismatch")
                return to_state(agent_id, config)
            if config.bot_telegram_id is None:
                try:
                    await self._ensure_bot_free(token_bot_id, agent_id)
                except TelegramConnectionError:
                    config.last_operation_error = (
                        "Обнаружен конфликт: этот бот уже привязан к другому "
                        "подключению либо есть непроверенное legacy-подключение. "
                        "Освободите бота или замените токен."
                    )
                    await self._commit("verify_legacy_conflict")
                    return to_state(agent_id, config)
                config.bot_telegram_id = token_bot_id
                await backfill_processed_updates_for_config(
                    self._session,
                    config_id=config.id,
                    bot_telegram_id=token_bot_id,
                )

        # URL совпадает, но секрета нет (legacy): переустанавливаем webhook.
        # Действуем через durable configure — секрет и pending-состояние
        # коммитятся в БД ДО внешнего setWebhook, поэтому потерянный ответ или
        # сбой commit не оставляют Telegram с неизвестным БД секретом.
        if not config.webhook_secret_token:
            state = await self._configure_locked(agent_id, config)
            return state

        # URL подтверждён getWebhookInfo. Секрет этот метод не возвращает,
        # поэтому webhook_secret_verified_at не обновляется: UI различает
        # подтверждение URL и подтверждение конкретного секрета setWebhook.
        done_at = _utcnow()
        config.webhook_status = TelegramWebhookStatus.CONFIGURED.value
        config.webhook_configured_at = config.webhook_configured_at or done_at
        config.webhook_verified_at = done_at
        # getWebhookInfo подтвердил только URL. Секрет этим вызовом не
        # проверялся, поэтому снимаем подтверждение секрета: UI предложит
        # повторно применить webhook при подозрении на расхождение.
        config.webhook_secret_verified_at = None
        config.webhook_last_error = None
        config.last_operation_error = None
        config.is_active = True
        await self._commit("verify_webhook_configured")
        self._audit(AuditAction.TELEGRAM_WEBHOOK_VERIFIED, config)
        return to_state(agent_id, config)

    # ------------------------------------------------------------------
    # Отключение
    # ------------------------------------------------------------------

    async def disconnect(self, agent_id: UUID) -> TelegramConnectionState:
        """Отключает бота: снимает webhook в Telegram и удаляет токен из БД."""
        await self._require_agent(agent_id)

        for _ in range(4):
            await self._session.rollback()
            pre = await get_bot_config_by_agent_global(self._session, agent_id)
            if pre is None:
                return to_state(agent_id, None)
            if pre.customer_id != self._customer_id:
                raise TelegramConnectionError(404, "agent_not_found", "Агент не найден")
            old_ids = config_known_bot_ids(pre)
            lock_names = collect_lock_names(
                customer_id=self._customer_id,
                agent_id=agent_id,
                bot_ids=old_ids,
            )
            restart = False
            await self._session.rollback()
            async with acquire_telegram_locks(
                self._session,
                *lock_names,
                timeout_error=lambda: TelegramConnectionError(
                    503,
                    "lock_timeout",
                    "Другая операция с подключением ещё выполняется. "
                    "Повторите попытку.",
                ),
            ):
                await self._session.rollback()
                await self._require_agent(agent_id)
                config = await get_bot_config_by_agent_global(self._session, agent_id)
                if config is None or config.customer_id != self._customer_id:
                    return to_state(agent_id, None)
                if config_known_bot_ids(config) != old_ids:
                    restart = True
                else:
                    return await self._disconnect_locked(agent_id, config)
            if not restart:
                break
        raise TelegramConnectionError(
            409,
            "connection_changed",
            "Состояние подключения изменилось во время операции. Повторите попытку.",
        )

    async def _disconnect_locked(
        self, agent_id: UUID, config: TelegramBotConfig
    ) -> TelegramConnectionState:
        active_token = safe_decrypt_token(config.bot_token_encrypted)
        pending_token = safe_decrypt_token(config.pending_bot_token_encrypted)
        legacy = is_legacy_bot_config(config)
        if legacy:
            return await self._disconnect_legacy_locked(
                agent_id, config, active_token, pending_token
            )
        if active_token is None and pending_token is None:
            logger.error("telegram_token_decrypt_failed", bot_config_id=str(config.id))
            msg = (
                "Не удалось прочитать сохранённый токен, поэтому снятие webhook "
                "не подтверждено. Замените токен или обратитесь к администратору."
            )
            self._mark_token_error(config, msg)
            config.last_operation_error = msg
            await self._commit("disconnect_unreadable")
            raise TelegramConnectionError(409, "token_unreadable", msg)

        has_pending = bool(
            config.pending_bot_token_encrypted
            or config.pending_operation
            or _int_bot_id(config.pending_bot_telegram_id)
        )
        if has_pending and pending_token is None:
            # Активный токен читается, но незавершённая замена могла уже
            # установить webhook другого бота: удалять конфигурацию нельзя,
            # пока состояние всех связанных ботов не разрешено.
            msg = (
                "Не удалось прочитать токен незавершённой замены, поэтому снятие "
                "webhook не подтверждено. Восстановите ключ шифрования или "
                "обратитесь к администратору."
            )
            config.last_operation_error = msg
            await self._commit("disconnect_pending_unreadable")
            raise TelegramConnectionError(409, "token_unreadable", msg)

        pending_bot = _int_bot_id(config.pending_bot_telegram_id) or (
            derive_bot_id_from_token(pending_token) if pending_token else None
        )
        # Уникальные токены: у старого и pending-бота (или у одного бота с
        # перевыпущенным токеном) снимаем webhook каждым доступным токеном.
        tokens: list[str] = []
        if active_token is not None:
            tokens.append(active_token)
        if pending_token is not None and pending_token not in tokens:
            tokens.append(pending_token)

        active_covered = active_token is not None
        if active_token is None and pending_token is not None:
            stored_active_id = _int_bot_id(config.bot_telegram_id)
            active_covered = (
                stored_active_id is not None
                and pending_bot is not None
                and stored_active_id == pending_bot
            )
        if not active_covered:
            msg = (
                "Не удалось прочитать сохранённый токен, поэтому снятие webhook "
                "не подтверждено. Замените токен или обратитесь к администратору."
            )
            self._mark_token_error(config, msg)
            config.last_operation_error = msg
            await self._commit("disconnect_active_unreadable")
            raise TelegramConnectionError(409, "token_unreadable", msg)

        failed: Optional[TelegramApiError] = None
        for token in tokens:
            allowed, verify_error = await webhook_delete_allowed(
                self._session, config, token
            )
            if verify_error is not None:
                failed = verify_error
                break
            if not allowed:
                logger.info(
                    "telegram_delete_webhook_skipped_foreign",
                    bot_config_id=str(config.id),
                )
                continue
            error = await self._call_delete_webhook(token)
            if error is not None and error.code != "invalid_token":
                failed = error
                break
            if error is not None and error.code == "invalid_token":
                logger.info(
                    "telegram_delete_webhook_token_revoked",
                    bot_config_id=str(config.id),
                )

        if failed is not None:
            config.last_operation_error = _truncate_error(
                f"Не удалось снять webhook: {failed.user_message}"
            )
            await self._commit("disconnect_failed")
            raise _telegram_api_error_to_connection_error(failed)

        audit_snapshot = (config.id, config.agent_id)
        await self._session.delete(config)
        await self._commit("disconnect_delete")
        record_audit_event(
            AuditEvent(
                action=AuditAction.TELEGRAM_BOT_DISCONNECTED,
                customer_id=self._customer_id,
                actor_user_id=self._actor_id,
                entity_type="telegram_bot",
                entity_id=audit_snapshot[0],
                payload={"agent_id": str(audit_snapshot[1])},
            )
        )
        return to_state(agent_id, None)

    async def _disconnect_legacy_locked(
        self,
        agent_id: UUID,
        config: TelegramBotConfig,
        active_token: Optional[str],
        pending_token: Optional[str],
    ) -> TelegramConnectionState:
        """Legacy-бот игнорируется; при отключении снимаем webhook best-effort.

        Для pending-подключения нового бота ошибка снятия остаётся значимой
        (чтобы не потерять credentials и возможность повтора).
        """
        has_pending = bool(
            config.pending_bot_token_encrypted
            or config.pending_operation
            or _int_bot_id(config.pending_bot_telegram_id)
        )
        if has_pending and pending_token is None:
            msg = (
                "Не удалось прочитать токен незавершённой замены, поэтому снятие "
                "webhook не подтверждено. Восстановите ключ шифрования или "
                "обратитесь к администратору."
            )
            config.last_operation_error = msg
            await self._commit("disconnect_pending_unreadable")
            raise TelegramConnectionError(409, "token_unreadable", msg)

        if pending_token is not None:
            allowed, verify_error = await webhook_delete_allowed(
                self._session, config, pending_token
            )
            if verify_error is not None:
                config.last_operation_error = _truncate_error(
                    f"Не удалось проверить webhook: {verify_error.user_message}"
                )
                await self._commit("disconnect_failed")
                raise _telegram_api_error_to_connection_error(verify_error)
            if allowed:
                error = await self._call_delete_webhook(pending_token)
                if error is not None and error.code != "invalid_token":
                    config.last_operation_error = _truncate_error(
                        f"Не удалось снять webhook: {error.user_message}"
                    )
                    await self._commit("disconnect_failed")
                    raise _telegram_api_error_to_connection_error(error)

        # Активный legacy-токен/подключение игнорируется: снимаем webhook
        # best-effort, не считая его рабочей связью. Не трогаем webhook, если
        # этот бот уже принадлежит другому активному подключению (например,
        # organization B подключила того же бота через админку) или URL чужой.
        if active_token is not None and active_token != pending_token:
            allowed, verify_error = await webhook_delete_allowed(
                self._session, config, active_token
            )
            if verify_error is not None:
                logger.warning(
                    "telegram_legacy_delete_webhook_verify_failed",
                    bot_config_id=str(config.id),
                    code=verify_error.code,
                )
            elif not allowed:
                logger.info(
                    "telegram_legacy_delete_webhook_skipped_foreign",
                    bot_config_id=str(config.id),
                )
            else:
                error = await self._call_delete_webhook(active_token)
                if error is not None and error.code != "invalid_token":
                    logger.warning(
                        "telegram_legacy_delete_webhook_best_effort_failed",
                        bot_config_id=str(config.id),
                        code=error.code,
                    )

        audit_snapshot = (config.id, config.agent_id)
        await self._session.delete(config)
        await self._commit("disconnect_delete")
        record_audit_event(
            AuditEvent(
                action=AuditAction.TELEGRAM_BOT_DISCONNECTED,
                customer_id=self._customer_id,
                actor_user_id=self._actor_id,
                entity_type="telegram_bot",
                entity_id=audit_snapshot[0],
                payload={"agent_id": str(audit_snapshot[1])},
            )
        )
        return to_state(agent_id, None)

    # ------------------------------------------------------------------
    # Внешние вызовы Telegram
    # ------------------------------------------------------------------

    @staticmethod
    async def _call_set_webhook(
        token: str, secret: str, url: str
    ) -> Optional[TelegramApiError]:
        client = TelegramClient(token)
        try:
            await client.set_webhook_checked(url=url, secret_token=secret)
            return None
        except TelegramApiError as exc:
            return exc
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "telegram_set_webhook_unexpected_error",
                error_type=type(exc).__name__,
            )
            return TelegramApiError(
                "webhook_call_uncertain",
                "Не удалось получить подтверждение от Telegram. "
                "Проверьте состояние webhook или повторите попытку позже.",
            )
        finally:
            await client.close()

    @staticmethod
    async def _call_delete_webhook(token: str) -> Optional[TelegramApiError]:
        client = TelegramClient(token)
        try:
            await client.delete_webhook()
            return None
        except TelegramApiError as exc:
            return exc
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "telegram_delete_webhook_unexpected_error",
                error_type=type(exc).__name__,
            )
            return TelegramApiError(
                "telegram_error",
                "Не удалось снять webhook в Telegram. Повторите попытку позже.",
            )
        finally:
            await client.close()


# ----------------------------------------------------------------------
# Повторное снятие webhook старого/заменённого бота
# ----------------------------------------------------------------------


async def _bot_in_use_globally(session: AsyncSession, bot_telegram_id: int) -> bool:
    owners = await list_configs_using_bot_id(session, bot_telegram_id)
    return any(owner.id is not None for owner in owners)


def _removal_backoff(attempts: int, now: datetime) -> datetime:
    """Экспоненциальный backoff для повторной попытки cleanup (до 1 часа)."""
    delay_seconds = min(60 * (2 ** max(attempts - 1, 0)), 3600)
    return now + timedelta(seconds=delay_seconds)


async def retry_pending_webhook_removals(
    session: AsyncSession,
    *,
    bot_telegram_id: Optional[int] = None,
    limit: int = 50,
    now: Optional[datetime] = None,
) -> int:
    """Повторить снятие webhook по durable-заданиям.

    Никогда не удаляет webhook бота, который уже используется активным/pending
    подключением (защита от удаления нового webhook после переподключения).

    Задания выбираются только готовые к попытке (next_attempt_at) и
    обрабатываются по идентификаторам-снимкам: rollback внутри цикла
    истекает ORM-объекты, поэтому к ним обращаться нельзя.
    """
    repo = TelegramWebhookRemovalRepository(session)
    current_time = now or _utcnow()
    await session.rollback()
    jobs = await repo.list_pending(
        bot_telegram_id=bot_telegram_id, limit=limit, now=current_time
    )
    job_ids = [job.id for job in jobs]
    await session.rollback()
    processed = 0
    for job_id in job_ids:
        await session.rollback()
        job = await repo.get(job_id)
        if job is None:
            continue
        token = safe_decrypt_token(job.bot_token_encrypted)
        # Реальный id берём из токена (именно им вызывается deleteWebhook);
        # сохранённое поле — только резерв, если префикс токена не разобран.
        resolved_bot_id = derive_bot_id_from_token(token) or _int_bot_id(
            job.bot_telegram_id
        )
        if token is None or resolved_bot_id is None:
            # Не удаляем задание: ключ шифрования может быть временно
            # недоступен, а снятие webhook не подтверждено. Сохраняем задание
            # и безопасную диагностику для повтора/ручного разбора.
            logger.warning(
                "telegram_removal_job_unreadable_kept",
                job_id=str(job_id),
                reason=job.reason,
            )
            job.attempts = (job.attempts or 0) + 1
            job.last_error = _truncate_error(MSG_REMOVAL_TOKEN_UNREADABLE)
            job.next_attempt_at = _removal_backoff(job.attempts, current_time)
            try:
                await session.commit()
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                logger.error(
                    "telegram_removal_job_commit_failed",
                    job_id=str(job_id),
                    error_type=type(exc).__name__,
                )
            processed += 1
            continue

        await session.rollback()
        async with acquire_telegram_locks(session, bot_lock_name(resolved_bot_id)):
            await session.rollback()
            current = await repo.get(job_id)
            if current is None:
                continue
            if await _bot_in_use_globally(session, resolved_bot_id):
                logger.info(
                    "telegram_removal_job_superseded_by_active_bot",
                    job_id=str(job_id),
                )
                await session.delete(current)
                try:
                    await session.commit()
                except Exception:  # noqa: BLE001
                    await session.rollback()
                processed += 1
                continue
            # Если исходная конфигурация ещё существует, сверяем фактический
            # URL webhook: чужой/подменённый URL не удаляем. Если конфигурации
            # уже нет (удаление организации), полагаемся на проверку владельца.
            expected_url: Optional[str] = None
            if current.source_config_id is not None:
                existing_config_id = (
                    await session.execute(
                        select(TelegramBotConfig.id).where(
                            TelegramBotConfig.id == current.source_config_id
                        )
                    )
                ).scalar_one_or_none()
                if existing_config_id is not None:
                    expected_url = build_webhook_url(existing_config_id)

            should_delete = True
            succeeded = False
            error: Optional[TelegramApiError] = None
            if expected_url is not None:
                inspect_client = TelegramClient(token)
                try:
                    info = await inspect_client.get_webhook_info()
                    actual_url = info.url or ""
                except TelegramApiError as exc:
                    should_delete = False
                    if exc.code == "invalid_token":
                        succeeded = True
                    else:
                        succeeded = False
                        error = exc
                except Exception as exc:  # noqa: BLE001
                    logger.error(
                        "telegram_removal_job_verify_error",
                        job_id=str(job_id),
                        error_type=type(exc).__name__,
                    )
                    should_delete = False
                    succeeded = False
                    error = TelegramApiError(
                        "telegram_error",
                        "Не удалось проверить webhook в Telegram. "
                        "Повторите попытку позже.",
                    )
                else:
                    if not actual_url:
                        should_delete = False
                        succeeded = True
                    elif actual_url != expected_url:
                        should_delete = False
                        succeeded = True
                        logger.info(
                            "telegram_removal_job_foreign_url_skipped",
                            job_id=str(job_id),
                        )
                finally:
                    await inspect_client.close()

            if should_delete:
                client = TelegramClient(token)
                try:
                    await client.delete_webhook()
                    succeeded = True
                    error = None
                except TelegramApiError as exc:
                    succeeded = exc.code == "invalid_token"
                    error = None if succeeded else exc
                except Exception as exc:  # noqa: BLE001
                    logger.error(
                        "telegram_removal_job_unexpected_error",
                        job_id=str(job_id),
                        error_type=type(exc).__name__,
                    )
                    succeeded = False
                    error = TelegramApiError(
                        "telegram_error",
                        "Не удалось снять webhook в Telegram. Повторите попытку позже.",
                    )
                finally:
                    await client.close()

            if succeeded:
                await session.delete(current)
            else:
                current.attempts = (current.attempts or 0) + 1
                current.last_error = _truncate_error(
                    error.user_message
                    if error is not None
                    else "Не удалось снять webhook в Telegram."
                )
                current.next_attempt_at = _removal_backoff(
                    current.attempts, current_time
                )
            try:
                await session.commit()
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                logger.error(
                    "telegram_removal_job_commit_failed",
                    job_id=str(job_id),
                    error_type=type(exc).__name__,
                )
            processed += 1
    return processed
