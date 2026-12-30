"""Восстановление legacy-подключений Telegram после перехода на админ-панель.

SQL-миграция не может расшифровать Bot Token (ключ шифрования находится
только в env приложения), поэтому legacy-строки получают
``webhook_status = 'legacy_unverified'`` и ``bot_telegram_id IS NULL``.
Этот процесс:

* расшифровывает токен и проверяет его через ``getMe``;
* заполняет реальный ``bot_telegram_id``/username/имя и ``verified_at``;
* не удаляет и не деактивирует рабочие legacy-подключения и не меняет их
  webhook — только фиксирует идентичность (статус webhook остаётся
  непроверенным до явной проверки getWebhookInfo в админке);
* при дубликате бота помечает конфликт (обе credentials сохраняются, ничего
  не удаляется автоматически);
* при невалидном/нечитаемом токене сохраняет credentials, но переводит
  состояние в error с безопасным текстом;
* при временной недоступности Telegram ничего не меняет (можно повторить).

Запуск: ``python -m app.scripts.recover_telegram_connections``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.telegram import TelegramBotConfig
from app.repositories.telegram import (
    get_bot_config_global,
    list_configs_using_bot_id,
    list_legacy_bot_configs_global,
    list_unresolved_legacy_bot_configs_global,
)
from app.schemas.telegram_connection import TelegramWebhookStatus
from app.services.telegram_connection import (
    MSG_TOKEN_INVALID,
    MSG_TOKEN_UNREADABLE,
    TelegramConnectionError,
    TelegramConnectionService,
    _token_matches_info,
    backfill_processed_updates_for_config,
    derive_bot_id_from_token,
    safe_decrypt_token,
)
from app.services.telegram_locks import (
    acquire_telegram_locks,
    collect_lock_names,
)

logger = get_logger(__name__)

CONFLICT_MESSAGE = (
    "Конфликт идентичности: этот бот уже привязан к другому подключению. "
    "Освободите бота или замените токен."
)


def _mark_invalid(config: TelegramBotConfig, message: str) -> None:
    config.webhook_status = TelegramWebhookStatus.ERROR.value
    config.webhook_configured_at = None
    config.webhook_verified_at = None
    config.webhook_last_error = message[:500]
    config.last_operation_error = message[:500]
    config.is_active = False


async def _other_legacy_uses_bot(
    session: AsyncSession, *, config: TelegramBotConfig, bot_id: int
) -> bool:
    """Есть ли более ранняя legacy-строка с тем же ботом.

    Дубликаты не удаляем и не деактивируем: самая ранняя строка получает
    bot_telegram_id, остальные помечаются конфликтом (last_operation_error),
    их credentials/webhook остаются нетронутыми.
    """
    current_key = (config.created_at, str(config.id))
    rows = await list_unresolved_legacy_bot_configs_global(session)
    for row in rows:
        if row.id == config.id:
            continue
        other_key = (row.created_at, str(row.id))
        if other_key >= current_key:
            continue
        token = safe_decrypt_token(row.bot_token_encrypted)
        derived = derive_bot_id_from_token(token)
        if derived == bot_id:
            return True
        if derived is None:
            # Неизвестная идентичность более раннего legacy-подключения:
            # консервативно считаем возможный конфликт, чтобы не выдать
            # дубликат бота за свободный. Уже помеченные ошибкой неактивные
            # строки (например, нечитаемый токен) не блокируют восстановление
            # остальных.
            if (
                row.webhook_status == TelegramWebhookStatus.ERROR.value
                and not row.is_active
            ):
                continue
            return True
    return False


async def _recover_one(
    session: AsyncSession,
    *,
    row_id: UUID,
    pre_customer_id: UUID,
    pre_agent_id: UUID,
    pre_bot_ids: list[int],
    verify_credentials: bool,
    report: dict[str, int],
) -> None:
    lock_names = collect_lock_names(
        customer_id=pre_customer_id,
        agent_id=pre_agent_id,
        bot_ids=pre_bot_ids,
    )
    await session.rollback()
    async with acquire_telegram_locks(session, *lock_names):
        await session.rollback()
        config = await get_bot_config_global(session, row_id)
        if config is None or config.bot_telegram_id is not None:
            report["skipped"] += 1
            return

        token = safe_decrypt_token(config.bot_token_encrypted)
        if token is None:
            _mark_invalid(config, MSG_TOKEN_UNREADABLE)
            try:
                await session.commit()
            except Exception:  # noqa: BLE001
                await session.rollback()
            report["invalid"] += 1
            return
        bot_id = derive_bot_id_from_token(token)
        if bot_id is None:
            _mark_invalid(config, MSG_TOKEN_INVALID)
            try:
                await session.commit()
            except Exception:  # noqa: BLE001
                await session.rollback()
            report["invalid"] += 1
            return

        # Проверяем занятость бота другими строками (включая unresolved legacy).
        owners = await list_configs_using_bot_id(session, bot_id, include_legacy=True)
        if any(owner.id != config.id for owner in owners) or (
            await _other_legacy_uses_bot(session, config=config, bot_id=bot_id)
        ):
            config.last_operation_error = CONFLICT_MESSAGE
            try:
                await session.commit()
            except Exception:  # noqa: BLE001
                await session.rollback()
            report["conflicts"] += 1
            return

        username = config.bot_username
        first_name = config.bot_first_name
        if verify_credentials:
            try:
                info = await TelegramConnectionService._fetch_bot_info(token)
            except TelegramConnectionError as exc:
                if exc.status_code == 502:
                    logger.warning(
                        "telegram_legacy_recovery_transient",
                        bot_config_id=str(config.id),
                        code=exc.code,
                    )
                    await session.rollback()
                    report["transient"] += 1
                    return
                _mark_invalid(config, exc.message)
                try:
                    await session.commit()
                except Exception:  # noqa: BLE001
                    await session.rollback()
                report["invalid"] += 1
                return
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "telegram_legacy_recovery_unexpected_error",
                    bot_config_id=str(config.id),
                    error_type=type(exc).__name__,
                )
                await session.rollback()
                report["transient"] += 1
                return
            if not _token_matches_info(token, info) or info.bot_id != bot_id:
                _mark_invalid(config, MSG_TOKEN_INVALID)
                try:
                    await session.commit()
                except Exception:  # noqa: BLE001
                    await session.rollback()
                report["invalid"] += 1
                return
            username = info.username
            first_name = info.first_name

        config.bot_telegram_id = bot_id
        config.bot_username = username
        config.bot_first_name = first_name
        config.verified_at = datetime.now(timezone.utc)
        # Статус webhook остаётся legacy_unverified: явная проверка
        # getWebhookInfo выполняется в админке.
        if config.webhook_status != TelegramWebhookStatus.ERROR.value:
            config.webhook_status = TelegramWebhookStatus.LEGACY_UNVERIFIED.value
        # Дедупликация старых обновлений: переносим telegram_bot_id = NULL на
        # восстановленный реальный id бота в той же транзакции.
        await backfill_processed_updates_for_config(
            session, config_id=config.id, bot_telegram_id=bot_id
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            current = await get_bot_config_global(session, row_id)
            if current is not None:
                current.last_operation_error = CONFLICT_MESSAGE
                try:
                    await session.commit()
                except Exception:  # noqa: BLE001
                    await session.rollback()
            report["conflicts"] += 1
            return
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            logger.error(
                "telegram_legacy_recovery_commit_failed",
                bot_config_id=str(row_id),
                error_type=type(exc).__name__,
            )
            report["transient"] += 1
            return
        report["resolved"] += 1


async def recover_legacy_telegram_connections(
    session: AsyncSession,
    *,
    verify_credentials: bool = True,
) -> dict[str, int]:
    """Обработать все legacy-строки без bot_telegram_id. Идемпотентно."""
    report: dict[str, Any] = {
        "resolved": 0,
        "conflicts": 0,
        "invalid": 0,
        "transient": 0,
        "skipped": 0,
    }
    await session.rollback()
    rows = await list_legacy_bot_configs_global(session)
    work: list[tuple[UUID, UUID, UUID, list[int]]] = []
    for row in rows:
        token = safe_decrypt_token(row.bot_token_encrypted)
        bot_id = derive_bot_id_from_token(token)
        work.append(
            (
                row.id,
                row.customer_id,
                row.agent_id,
                [bot_id] if bot_id is not None else [],
            )
        )
    await session.rollback()

    for row_id, customer_id, agent_id, pre_bot_ids in work:
        try:
            await _recover_one(
                session,
                row_id=row_id,
                pre_customer_id=customer_id,
                pre_agent_id=agent_id,
                pre_bot_ids=pre_bot_ids,
                verify_credentials=verify_credentials,
                report=report,
            )
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            logger.error(
                "telegram_legacy_recovery_row_failed",
                bot_config_id=str(row_id),
                error_type=type(exc).__name__,
            )
            report["transient"] += 1
    return report
