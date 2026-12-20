"""События аудита действий в админ-панели.

Пока это структурированные записи в лог (событие ``audit_event``), но их
форма повторяет таблицу ``audit_log`` из docs/architecture/domain-model.md
(user_action / entity_type / entity_id / payload), так что позже запись
можно перенести в БД заменой одной функции — record_audit_event.

Правила содержимого (см. также docs/observability/logging-strategy.md):
- никаких секретов: токенов, паролей, хэшей, ссылок-приглашений;
- никаких персональных данных: ни email, ни имён, ни Telegram username —
  вместо значений указываются только имена изменённых полей и служебные
  идентификаторы;
- событие фиксируется ПОСЛЕ успешного commit, чтобы откатившаяся
  операция не попала в журнал.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Optional
from uuid import UUID

from app.core.logging import get_logger

logger = get_logger("app.audit")

# Ключи payload, которых там быть не должно ни при каких условиях.
_FORBIDDEN_PAYLOAD_KEY_PARTS = (
    "token",
    "password",
    "secret",
    "hash",
    "url",
    "email",
    "username",
    "name",
)


class AuditAction(StrEnum):
    ORGANIZATION_CREATED = "organization.created"
    MANAGER_CREATED = "manager.created"
    MANAGER_INVITE_ISSUED = "manager.invite_issued"
    MANAGER_INVITE_RESENT = "manager.invite_resent"
    MANAGER_INVITE_ACCEPTED = "manager.invite_accepted"
    MANAGER_PROFILE_UPDATED = "manager.profile_updated"
    MANAGER_DISABLED = "manager.disabled"
    MANAGER_ENABLED = "manager.enabled"
    TELEGRAM_BOT_CONNECTED = "telegram_bot.connected"
    TELEGRAM_BOT_REPLACED = "telegram_bot.replaced"
    TELEGRAM_BOT_DISCONNECTED = "telegram_bot.disconnected"
    TELEGRAM_WEBHOOK_CONFIGURED = "telegram_bot.webhook_configured"
    TELEGRAM_WEBHOOK_VERIFIED = "telegram_bot.webhook_verified"
    TELEGRAM_WEBHOOK_CLEANUP_PENDING = "telegram_bot.webhook_cleanup_pending"


@dataclass(frozen=True)
class AuditEvent:
    """Неизменяемое событие аудита.

    actor_user_id — кто совершил действие; у принятия приглашения это сам
    приглашённый, у системных действий — None. customer_id — организация,
    ЧЕЙ объект изменён (у admin платформы она может отличаться от его
    собственной).
    """

    action: AuditAction
    customer_id: UUID
    actor_user_id: Optional[UUID]
    entity_type: str
    entity_id: Optional[UUID]
    payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for key in self.payload:
            lowered = key.lower()
            if any(part in lowered for part in _FORBIDDEN_PAYLOAD_KEY_PARTS):
                raise ValueError(
                    f"Ключ '{key}' нельзя писать в audit payload "
                    "(секреты и персональные данные запрещены)"
                )


def record_audit_event(event: AuditEvent) -> None:
    """Фиксирует событие аудита. Единая точка записи."""
    logger.info(
        "audit_event",
        user_action=event.action.value,
        customer_id=str(event.customer_id),
        actor_user_id=str(event.actor_user_id) if event.actor_user_id else None,
        entity_type=event.entity_type,
        entity_id=str(event.entity_id) if event.entity_id else None,
        payload=event.payload,
    )


def record_audit_events(events: list[AuditEvent]) -> None:
    for event in events:
        record_audit_event(event)
