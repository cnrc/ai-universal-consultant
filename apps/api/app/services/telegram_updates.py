"""Состояние обработки и доставки входящих Telegram-обновлений.

200 OK Telegram подтверждает успешную обработку update, поэтому отметка о
дедупликации не должна фиксироваться до фактической отправки ответа.

Жизненный цикл строки ``telegram_processed_update``:

* ``processing`` — update захвачен и обрабатывается;
* ``pending_delivery`` — ответ сформирован и сохранён (response_text);
* ``delivering`` — идёт повторная отправка сохранённого ответа;
* ``delivered`` — ответ доставлен, повторные доставки подавляются;
* ``failed`` — обработка/отправка завершилась ошибкой; при наличии
  response_text повторная доставка отправит сохранённый ответ без повторного
  запуска агента (сообщения, заказы и эскалации не дублируются).

Каждый захват получает ``claim_token``: только текущий владелец может
перевести строку в pending_delivery/delivered/failed, поэтому запоздавшая
попытка после перехвата не перезаписывает состояние более новой.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_value, encrypt_value
from app.core.logging import get_logger
from app.models.telegram import TelegramProcessedUpdate

logger = get_logger(__name__)

# Зависшая в processing/delivering строка (например, после падения процесса)
# может быть перехвачена повторной доставкой Telegram спустя это время.
STALE_PROCESSING_AFTER = timedelta(seconds=120)

_RESPONSE_CIPHER_PREFIX = "enc:v1:"


def encode_update_response_text(text: str) -> str:
    """Зашифровать текст ответа для хранения в БД (PII at rest)."""
    encrypted = encrypt_value(text)
    encoded = base64.urlsafe_b64encode(encrypted).decode("ascii")
    return f"{_RESPONSE_CIPHER_PREFIX}{encoded}"


class TelegramUpdateResponseUnreadableError(RuntimeError):
    """Сохранённый ответ есть, но временно не расшифровывается (ключ/шифртекст)."""


def decode_update_response_text(
    value: Optional[str], *, strict: bool = False
) -> Optional[str]:
    """Расшифровать сохранённый ответ; plaintext-строки старых версий тоже читаются.

    При ``strict=True`` ошибка расшифровки не превращается в «ответа нет»:
    иначе вызывающий код мог бы принять сохранённый ответ за отсутствующий и
    повторно запустить бизнес-операции агента.
    """
    if value is None:
        return None
    if not value.startswith(_RESPONSE_CIPHER_PREFIX):
        return value
    try:
        raw = base64.urlsafe_b64decode(
            value[len(_RESPONSE_CIPHER_PREFIX) :].encode("ascii")
        )
        return decrypt_value(raw)
    except Exception as exc:  # noqa: BLE001 - не логируем текст/шифртекст
        logger.error(
            "telegram_update_response_decrypt_failed",
            error_type=type(exc).__name__,
        )
        if strict:
            raise TelegramUpdateResponseUnreadableError() from None
        return None


@dataclass(frozen=True)
class TelegramUpdateClaim:
    action: Literal["process", "duplicate", "redeliver", "busy", "unreadable"]
    row_id: UUID
    claim_token: Optional[str] = None
    response_text: Optional[str] = None
    chat_id: Optional[int] = None
    delivery_kind: str = "client"
    client_chat_id: Optional[int] = None
    manager_escalation_id: Optional[UUID] = None
    manager_dialog_id: Optional[UUID] = None
    manager_user_id: Optional[UUID] = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_claim_token() -> str:
    return uuid4().hex


async def claim_telegram_update(
    session: AsyncSession,
    *,
    bot_config_id: UUID,
    telegram_bot_id: int,
    update_id: int,
    chat_id: Optional[int] = None,
    now: Optional[datetime] = None,
) -> TelegramUpdateClaim:
    """Захватить update для обработки или определить, что с ним делать.

    Возвращает:
    * ``process`` — новый/повторный захват для полной обработки;
    * ``redeliver`` — ответ уже сохранён, нужно только повторно отправить;
    * ``duplicate`` — уже доставлен;
    * ``busy`` — прямо сейчас обрабатывается/доставляется другим запросом;
      webhook должен ответить временной ошибкой (503), чтобы Telegram
      повторил доставку позже, если текущая попытка завершится неуспешно.
    """
    current_time = now or _utcnow()
    last_row_id: UUID = uuid4()
    for _ in range(3):
        candidate_id = uuid4()
        candidate_token = _new_claim_token()
        insert_stmt = (
            pg_insert(TelegramProcessedUpdate)
            .values(
                id=candidate_id,
                bot_id=bot_config_id,
                telegram_bot_id=telegram_bot_id,
                update_id=update_id,
                status="processing",
                response_text=None,
                chat_id=chat_id,
                delivery_kind="client",
                client_chat_id=chat_id,
                claim_token=candidate_token,
                delivery_attempts=0,
                processed_at=current_time,
                updated_at=current_time,
            )
            .on_conflict_do_nothing(index_elements=["telegram_bot_id", "update_id"])
            .returning(TelegramProcessedUpdate.id)
        )
        result = await session.execute(insert_stmt)
        inserted = result.scalar_one_or_none()
        if inserted is not None:
            await session.commit()
            return TelegramUpdateClaim(
                action="process",
                row_id=inserted,
                claim_token=candidate_token,
                chat_id=chat_id,
            )

        await session.rollback()
        locked = await session.execute(
            select(TelegramProcessedUpdate)
            .where(
                TelegramProcessedUpdate.telegram_bot_id == telegram_bot_id,
                TelegramProcessedUpdate.update_id == update_id,
            )
            .with_for_update()
        )
        row = locked.scalar_one_or_none()
        if row is None:
            # Строку удалили между конфликтом и блокировкой — пробуем снова.
            await session.rollback()
            continue

        # Запоминаем значения до rollback/commit: они истекают ORM-атрибуты.
        row_id = row.id
        last_row_id = row_id
        if row.bot_id != bot_config_id:
            # Запись относится к прежнему подключению/владельцу этого же
            # реального бота (например, после замены бота или переноса бота в
            # другую организацию). Её сохранённый ответ/чат нельзя отдавать в
            # redeliver или повторную обработку под новой конфигурацией.
            await session.rollback()
            logger.warning(
                "telegram_update_foreign_config_ignored",
                row_id=str(row_id),
                update_id=update_id,
                telegram_bot_id=telegram_bot_id,
            )
            return TelegramUpdateClaim(action="duplicate", row_id=row_id)
        status = row.status or "delivered"
        processed_at = row.processed_at
        stale = (
            processed_at is None
            or (current_time - processed_at) > STALE_PROCESSING_AFTER
        )
        raw_response_text = row.response_text
        stored_chat_id = row.chat_id if row.chat_id is not None else chat_id
        delivery_kind = row.delivery_kind or "client"
        client_chat_id = row.client_chat_id
        manager_escalation_id = row.manager_escalation_id
        manager_dialog_id = row.manager_dialog_id
        manager_user_id = row.manager_user_id

        if status == "delivered":
            await session.rollback()
            return TelegramUpdateClaim(action="duplicate", row_id=row_id)

        # Сохранённый, но нерасшифровываемый ответ нельзя трактовать как
        # отсутствие ответа: бизнес-операции уже могли быть зафиксированы.
        # Ничего не меняем в строке и просим Telegram повторить позже.
        response_text: Optional[str] = None
        if raw_response_text is not None:
            try:
                response_text = decode_update_response_text(
                    raw_response_text, strict=True
                )
            except TelegramUpdateResponseUnreadableError:
                await session.rollback()
                logger.warning(
                    "telegram_update_response_unreadable",
                    row_id=str(row_id),
                    status=status,
                )
                return TelegramUpdateClaim(action="unreadable", row_id=row_id)

        if response_text is not None and (
            status in ("pending_delivery", "failed")
            or (status in ("processing", "delivering") and stale)
        ):
            claim_token = _new_claim_token()
            row.status = "delivering"
            row.claim_token = claim_token
            row.chat_id = stored_chat_id
            row.processed_at = current_time
            row.updated_at = current_time
            row.delivery_attempts = (row.delivery_attempts or 0) + 1
            await session.commit()
            return TelegramUpdateClaim(
                action="redeliver",
                row_id=row_id,
                claim_token=claim_token,
                response_text=response_text,
                chat_id=stored_chat_id,
                delivery_kind=delivery_kind,
                client_chat_id=client_chat_id,
                manager_escalation_id=manager_escalation_id,
                manager_dialog_id=manager_dialog_id,
                manager_user_id=manager_user_id,
            )

        if status in ("processing", "delivering") and not stale:
            await session.rollback()
            return TelegramUpdateClaim(action="busy", row_id=row_id)

        # Перехват зависшей/неуспешной обработки или повтора без сохранённого
        # ответа: выполняем полную обработку заново.
        claim_token = _new_claim_token()
        row.status = "processing"
        row.claim_token = claim_token
        row.chat_id = stored_chat_id
        row.delivery_kind = "client"
        row.client_chat_id = stored_chat_id if stored_chat_id is not None else chat_id
        row.manager_escalation_id = None
        row.manager_dialog_id = None
        row.manager_user_id = None
        row.processed_at = current_time
        row.updated_at = current_time
        row.response_text = None
        row.delivery_attempts = (row.delivery_attempts or 0) + 1
        await session.commit()
        return TelegramUpdateClaim(
            action="process",
            row_id=row_id,
            claim_token=claim_token,
            chat_id=stored_chat_id,
            delivery_kind="client",
            client_chat_id=stored_chat_id if stored_chat_id is not None else chat_id,
        )

    await session.rollback()
    return TelegramUpdateClaim(action="busy", row_id=last_row_id)


async def stage_update_reply_ready(
    session: AsyncSession,
    row_id: UUID,
    claim_token: str,
    response_text: str,
) -> bool:
    """Записать готовый ответ в текущей транзакции (без commit).

    Вызывается из reply_with_chat перед общим commit: сообщения/заказ/
    эскалация и состояние доставки фиксируются атомарно. При False вызывающий
    обязан откатить транзакцию (захват перехвачен новой попыткой).
    """
    result = await session.execute(
        update(TelegramProcessedUpdate)
        .where(
            TelegramProcessedUpdate.id == row_id,
            TelegramProcessedUpdate.claim_token == claim_token,
        )
        .values(
            status="pending_delivery",
            delivery_kind="client",
            response_text=encode_update_response_text(response_text),
            updated_at=_utcnow(),
        )
    )
    return (result.rowcount or 0) > 0


async def mark_update_reply_ready(
    session: AsyncSession,
    row_id: UUID,
    claim_token: str,
    response_text: str,
) -> bool:
    """Совместимый вариант с немедленным commit (вне reply_with_chat)."""
    ok = await stage_update_reply_ready(session, row_id, claim_token, response_text)
    if not ok:
        await session.rollback()
        return False
    await session.commit()
    return True


async def store_manager_reply_plan(
    session: AsyncSession,
    row_id: UUID,
    claim_token: str,
    *,
    message_text: str,
    client_chat_id: int,
    escalation_id: UUID,
    dialog_id: UUID,
    manager_id: UUID,
) -> bool:
    """Durable-план ответа менеджера до внешней отправки.

    Фиксируется отдельным commit, поэтому после рестарта/повтора update
    доставка идёт по сохранённому плану, без повторного выбора эскалации.
    """
    result = await session.execute(
        update(TelegramProcessedUpdate)
        .where(
            TelegramProcessedUpdate.id == row_id,
            TelegramProcessedUpdate.claim_token == claim_token,
        )
        .values(
            status="pending_delivery",
            delivery_kind="manager",
            response_text=encode_update_response_text(message_text),
            client_chat_id=client_chat_id,
            manager_escalation_id=escalation_id,
            manager_dialog_id=dialog_id,
            manager_user_id=manager_id,
            updated_at=_utcnow(),
        )
    )
    if (result.rowcount or 0) == 0:
        await session.rollback()
        return False
    await session.commit()
    return True


async def store_manager_notice_plan(
    session: AsyncSession,
    row_id: UUID,
    claim_token: str,
    *,
    notice_text: str,
    chat_id: int,
) -> bool:
    """Durable-план служебного ответа менеджеру до внешней отправки.

    Заменяет ранее сохранённый план (например, подтверждение доставки после
    фактической отправки клиенту или «Нет активных эскалаций» после того, как
    эскалацию успел закрыть другой менеджер). При ошибке отправки повторная
    доставка отправит сохранённый текст в чат менеджера, не запуская бизнес-
    логику заново.
    """
    result = await session.execute(
        update(TelegramProcessedUpdate)
        .where(
            TelegramProcessedUpdate.id == row_id,
            TelegramProcessedUpdate.claim_token == claim_token,
        )
        .values(
            status="pending_delivery",
            delivery_kind="manager_notice",
            response_text=encode_update_response_text(notice_text),
            chat_id=chat_id,
            client_chat_id=None,
            manager_escalation_id=None,
            manager_dialog_id=None,
            manager_user_id=None,
            updated_at=_utcnow(),
        )
    )
    if (result.rowcount or 0) == 0:
        await session.rollback()
        return False
    await session.commit()
    return True


async def mark_update_delivered(
    session: AsyncSession, row_id: UUID, claim_token: str
) -> bool:
    """Подтвердить обработку только после успешной доставки ответа.

    Текст ответа очищается после подтверждения доставки: в БД остаётся только
    техническая запись дедупликации без содержимого переписки.
    """
    result = await session.execute(
        update(TelegramProcessedUpdate)
        .where(
            TelegramProcessedUpdate.id == row_id,
            TelegramProcessedUpdate.claim_token == claim_token,
        )
        .values(
            status="delivered",
            response_text=None,
            claim_token=None,
            delivery_kind="client",
            client_chat_id=None,
            manager_escalation_id=None,
            manager_dialog_id=None,
            manager_user_id=None,
            updated_at=_utcnow(),
        )
    )
    if (result.rowcount or 0) == 0:
        await session.rollback()
        logger.warning("telegram_update_delivered_stale_claim")
        return False
    await session.commit()
    return True


async def mark_update_failed(
    session: AsyncSession,
    row_id: UUID,
    claim_token: str,
    *,
    response_text: Optional[str] = None,
) -> bool:
    """Зафиксировать неуспешную обработку/доставку для повтора Telegram.

    Если ответ уже был сохранён (callback/reply_ready), он не затирается;
    если ответ известен только сейчас — сохраняется, чтобы повторная доставка
    не запускала агента заново. Устаревший захват ничего не меняет.
    """
    try:
        await session.rollback()
    except Exception:  # noqa: BLE001
        pass
    values: dict = {"status": "failed", "updated_at": _utcnow()}
    if response_text is not None:
        values["response_text"] = func.coalesce(
            TelegramProcessedUpdate.response_text,
            encode_update_response_text(response_text),
        )
    try:
        result = await session.execute(
            update(TelegramProcessedUpdate)
            .where(
                TelegramProcessedUpdate.id == row_id,
                TelegramProcessedUpdate.claim_token == claim_token,
            )
            .values(**values)
        )
        updated = (result.rowcount or 0) > 0
        await session.commit()
        return updated
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        logger.error(
            "telegram_update_mark_failed_error",
            error_type=type(exc).__name__,
        )
        return False
