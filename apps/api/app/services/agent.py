from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Dialog
from app.models.orders import EscalationEvent, PreliminaryOrder
from app.models.phase2 import ApiKey
from app.repositories.agent import AgentRepository
from app.repositories.prompt_template import PromptTemplateRepository
from app.repositories.llm_provider_config import LlmProviderConfigRepository
from app.repositories.telegram import get_bot_config_by_agent_global
from app.schemas.agent import (
    AgentCreate,
    AgentUpdate,
    AgentReplyResponse,
    DialogMessage,
)
from app.schemas.orders import OrderItemCreate, PreliminaryOrderCreate
from app.models.phase2 import Agent
from app.core.config import settings
from app.core.crypto import decrypt_value
from app.core.provider_errors import ProviderError
from app.core.request_context import TimeBudget
from app.core.timing import timed
from app.integrations.llm import LLMConfig, LLMMessage, create_llm_provider
from app.services.knowledge.rag import RagService
from app.services.pricing import PriceLookupService
from app.services.chat import ChatService
from app.services.orders import OrderService
from app.services.escalation import EscalationService
from app.services.telegram_connection import (
    TelegramWebhookRemovalError,
    config_known_bot_ids,
)
from app.services.telegram_lifecycle import (
    collect_webhook_restore_targets,
    remove_webhooks_for_agent,
    restore_webhooks_after_failed_delete,
)
from app.services.telegram_locks import acquire_telegram_locks, collect_lock_names

logger = logging.getLogger(__name__)

_MAX_HISTORY_MESSAGES = 20
_MAX_PRICE_ITEMS = 15

_REPLY_SYSTEM_PROMPT_SUFFIX = """
Ты — ИИ-консультант. Отвечай полезно, точно и по делу.

Ниже приведён контекст из базы знаний и прайс-лист.
Используй их для ответа. Если информации недостаточно — не выдумывай.

Верни ТОЛЬКО JSON-объект (без markdown-обёртки) с полями:
  "answer": str — твой ответ пользователю,
  "intent": str — классификация запроса (greeting, product_inquiry, pricing, order, support, escalation, other),
  "need_escalation": bool — true если запрос требует подключения менеджера,
  "confidence": float — уверенность в ответе от 0.0 до 1.0,
  "suggested_order_items": list[{"sku_or_name": str, "quantity": int}] — что пользователь хочет заказать (пустой список если ничего).
""".strip()


def _extract_relevant_prices(
    message: str,
    pricelist: dict,
    max_items: int = _MAX_PRICE_ITEMS,
) -> dict:
    keywords = message.lower().split()
    matches: List[dict] = []

    for item in pricelist.get("products", []):
        text = f"{item.get('name', '')} {item.get('sku', '')} {item.get('category', '')}".lower()
        if any(kw in text for kw in keywords):
            matches.append({"type": "product", **item})

    for item in pricelist.get("services", []):
        text = f"{item.get('name', '')} {item.get('category', '')}".lower()
        if any(kw in text for kw in keywords):
            matches.append({"type": "service", **item})

    if not matches:
        matches = [
            {"type": "product", **p} for p in (pricelist.get("products") or [])[:3]
        ] + [{"type": "service", **s} for s in (pricelist.get("services") or [])[:2]]

    return {"items": matches[:max_items]}


def _extract_json_payload(raw: str) -> str:
    """Достаёт JSON-объект из ответа модели.

    LLM нередко игнорирует инструкцию "без markdown-обёртки" и всё равно
    оборачивает ответ в ```json ... ``` (или просто ``` ... ```), либо
    добавляет текст до/после JSON. Без этой очистки json.loads падает,
    и сырой текст (вместе с обёрткой) уходит клиенту как есть.
    """
    text = raw.strip()

    if text.startswith("```"):
        text = text[3:]
        if text.lower().startswith("json"):
            text = text[4:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()

    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        text = text[first_brace : last_brace + 1]

    return text


def _safe_parse_llm_response(raw: str) -> dict:
    try:
        parsed = json.loads(_extract_json_payload(raw))
    except (json.JSONDecodeError, TypeError):
        return {
            "answer": raw,
            "intent": "other",
            "need_escalation": False,
            "confidence": 0.5,
            "suggested_order_items": [],
        }

    if not isinstance(parsed, dict):
        return {
            "answer": raw,
            "intent": "other",
            "need_escalation": False,
            "confidence": 0.5,
            "suggested_order_items": [],
        }

    return {
        "answer": (
            str(parsed.get("answer", raw))
            if isinstance(parsed.get("answer"), (str, int, float))
            else raw
        ),
        "intent": (
            str(parsed["intent"]) if isinstance(parsed.get("intent"), str) else "other"
        ),
        "need_escalation": (
            parsed["need_escalation"]
            if isinstance(parsed.get("need_escalation"), bool)
            else False
        ),
        "confidence": (
            max(0.0, min(1.0, float(parsed["confidence"])))
            if isinstance(parsed.get("confidence"), (int, float))
            else 0.5
        ),
        "suggested_order_items": (
            list(parsed["suggested_order_items"])
            if isinstance(parsed.get("suggested_order_items"), list)
            else []
        ),
    }


class AgentService:
    def __init__(
        self,
        session: AsyncSession,
        customer_id: UUID,
        chat_service: ChatService | None = None,
        before_commit_answer: Optional[
            Callable[[AgentReplyResponse], Awaitable[None]]
        ] = None,
    ) -> None:
        self._repo = AgentRepository(session, customer_id)
        self._prompt_repo = PromptTemplateRepository(session, customer_id)
        self._provider_repo = LlmProviderConfigRepository(session, customer_id)
        self._session = session
        self._customer_id = customer_id
        self._chat = chat_service
        self._before_commit_answer = before_commit_answer

    async def _validate_references(
        self,
        prompt_template_id: Optional[UUID],
        provider_config_id: Optional[UUID],
    ) -> None:
        if prompt_template_id is not None:
            pt = await self._prompt_repo.get(prompt_template_id)
            if pt is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Prompt template not found",
                )
        if provider_config_id is not None:
            pc = await self._provider_repo.get(provider_config_id)
            if pc is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="LLM provider config not found",
                )

    async def create(self, data: AgentCreate) -> Agent:
        await self._validate_references(
            data.prompt_template_id, data.provider_config_id
        )
        instance = await self._repo.create(data.model_dump())
        await self._session.commit()
        return instance

    async def get(self, id: UUID) -> Optional[Agent]:
        return await self._repo.get(id)

    async def list(self) -> list[Agent]:
        return await self._repo.list()

    async def update(self, id: UUID, data: AgentUpdate) -> Optional[Agent]:
        dump = data.model_dump(exclude_unset=True)
        if not dump:
            return await self._repo.get(id)
        await self._validate_references(
            data.prompt_template_id, data.provider_config_id
        )
        instance = await self._repo.update(id, dump)
        if instance:
            await self._session.commit()
        return instance

    async def _agent_has_delete_blockers(self, agent_id: UUID) -> bool:
        """Есть ли строки с FK на агента без ON DELETE CASCADE.

        Проверка tenant-scoped: чужие агенты не должны влиять на результат
        (и не должны раскрывать наличие своих зависимостей через 409).
        """
        for model in (Dialog, PreliminaryOrder, EscalationEvent, ApiKey):
            result = await self._session.execute(
                select(model.id)
                .where(
                    model.agent_id == agent_id,
                    model.customer_id == self._customer_id,
                )
                .limit(1)
            )
            if result.first() is not None:
                return True
        return False

    async def delete(self, id: UUID) -> bool:
        # Сначала убеждаемся, что агента вообще можно удалить (иначе внешний
        # webhook был бы снят, а агент остался). Затем подтверждаем снятие
        # webhook, и только затем удаляем агента. Locks удерживаются на всю
        # операцию, чтобы параллельный connect не мог создать webhook после
        # снятия.
        for _ in range(4):
            await self._session.rollback()
            pre = await get_bot_config_by_agent_global(self._session, id)
            if pre is not None and pre.customer_id != self._customer_id:
                pre = None
            old_ids = config_known_bot_ids(pre)
            lock_names = collect_lock_names(
                customer_id=self._customer_id, agent_id=id, bot_ids=old_ids
            )
            restart = False
            await self._session.rollback()
            async with acquire_telegram_locks(
                self._session,
                *lock_names,
                timeout_error=lambda: TelegramWebhookRemovalError(
                    503,
                    "lock_timeout",
                    "Другая операция с подключением ещё выполняется. "
                    "Повторите попытку.",
                ),
            ):
                await self._session.rollback()
                config = await get_bot_config_by_agent_global(self._session, id)
                if config is not None and config.customer_id != self._customer_id:
                    config = None
                if config_known_bot_ids(config) != old_ids:
                    restart = True
                else:
                    if await self._repo.get(id) is None:
                        # Агент не существует или принадлежит другому tenant:
                        # не трогаем Telegram и не раскрываем чужие данные.
                        await self._session.rollback()
                        return False
                    if await self._agent_has_delete_blockers(id):
                        await self._session.rollback()
                        raise TelegramWebhookRemovalError(
                            409,
                            "agent_has_dependents",
                            "Нельзя удалить агента: есть связанные диалоги, "
                            "заказы, эскалации или API-ключи. Удаление отменено, "
                            "Telegram-подключение не изменено.",
                        )
                    restore_targets = collect_webhook_restore_targets(
                        [config] if config is not None else []
                    )
                    await remove_webhooks_for_agent(
                        self._session, self._customer_id, id, config
                    )
                    result = await self._repo.delete(id)
                    if result:
                        try:
                            await self._session.commit()
                        except Exception as exc:  # noqa: BLE001
                            await self._session.rollback()
                            logger.error(
                                "agent_delete_commit_failed agent_id=%s error_type=%s",
                                id,
                                type(exc).__name__,
                            )
                            if restore_targets:
                                await restore_webhooks_after_failed_delete(
                                    self._session, restore_targets
                                )
                            raise TelegramWebhookRemovalError(
                                503,
                                "storage_error",
                                "Не удалось удалить агента. Повторите попытку.",
                            ) from None
                    return result
            if not restart:
                break
        raise TelegramWebhookRemovalError(
            409,
            "connection_changed",
            "Состояние подключения изменилось во время удаления. Повторите попытку.",
        )

    async def reply(
        self,
        agent_id: UUID,
        message: str,
        dialog_history: Optional[List[Dict]] = None,
    ) -> AgentReplyResponse:
        budget = TimeBudget(settings.INTERACTIVE_REQUEST_BUDGET)

        async with timed("db_get_agent"):
            async with budget.enforce("db_get_agent"):
                agent = await self._repo.get(agent_id)

        if agent is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Agent not found",
            )

        if not agent.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Agent is disabled",
            )

        if agent.provider_config_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Agent has no LLM provider configured",
            )

        async with timed("db_get_provider_config"):
            async with budget.enforce("db_get_provider_config"):
                provider_config = await self._provider_repo.get(
                    agent.provider_config_id
                )

        if provider_config is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="LLM provider config not found",
            )

        prompt_template = None
        if agent.prompt_template_id is not None:
            async with timed("db_get_prompt_template"):
                async with budget.enforce("db_get_prompt_template"):
                    prompt_template = await self._prompt_repo.get(
                        agent.prompt_template_id
                    )

        api_key = decrypt_value(provider_config.api_key_encrypted)

        rag_service = RagService(self._session, self._customer_id)
        pricing_service = PriceLookupService(self._session)

        budget.check_budget("rag_search")
        chunks = await rag_service.similarity_search(message, budget=budget)

        async with timed("pricing_lookup"):
            async with budget.enforce("pricing_lookup"):
                pricelist = await pricing_service.get_full_pricelist(self._customer_id)

        relevant_prices = _extract_relevant_prices(message, pricelist)

        system_parts = []
        if prompt_template is not None:
            system_parts.append(prompt_template.template_text)
        if agent.tone_of_voice:
            system_parts.append(f"Тон общения: {agent.tone_of_voice}.")

        if chunks:
            context_lines = []
            for i, c in enumerate(chunks, 1):
                context_lines.append(f"[Чанк {i}] {c.content}")
            system_parts.append(
                "Контекст из базы знаний:\n" + "\n\n".join(context_lines)
            )

        if relevant_prices.get("items"):
            system_parts.append(
                "Прайс-лист (релевантные позиции):\n"
                + json.dumps(relevant_prices, ensure_ascii=False, indent=2)
            )

        system_parts.append(_REPLY_SYSTEM_PROMPT_SUFFIX)

        system_prompt = "\n\n".join(system_parts)

        llm_config = LLMConfig(
            api_key=api_key,
            model=provider_config.model_name,
            base_url=(
                provider_config.settings.get("base_url")
                if provider_config.settings
                else None
            ),
        )
        provider = create_llm_provider(provider_config.provider_type, llm_config)

        messages = [LLMMessage(role="system", content=system_prompt)]
        if dialog_history:
            for entry in dialog_history[: _MAX_HISTORY_MESSAGES - 1]:
                try:
                    dm = DialogMessage(**entry)
                    messages.append(LLMMessage(role=dm.role, content=dm.content))
                except Exception:
                    pass
        messages.append(LLMMessage(role="user", content=message))

        try:
            async with budget.enforce("llm_generate"):
                raw_response = await provider.generate(messages, budget=budget)
        except ProviderError:
            raise
        except Exception as exc:
            logger.exception("llm_generate_unexpected_error")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Ошибка при обращении к LLM-сервису",
            ) from exc

        parsed = _safe_parse_llm_response(raw_response)

        used_chunks = [
            {
                "id": str(c.id),
                "content": c.content,
                "chunk_index": c.chunk_index,
            }
            for c in chunks
        ]

        return AgentReplyResponse(
            answer=parsed["answer"],
            used_chunks=used_chunks,
            confidence=parsed["confidence"],
            intent=parsed["intent"],
            need_escalation=parsed["need_escalation"],
            suggested_order_items=parsed["suggested_order_items"],
        )

    async def reply_with_chat(
        self,
        agent_id: UUID,
        message: str,
        lead_external_id: str,
        platform: str,
        lead_name: str | None = None,
    ) -> AgentReplyResponse:
        if self._chat is None:
            raise RuntimeError("ChatService not provided to AgentService")

        lead = await self._chat.get_or_create_lead(
            external_id=lead_external_id,
            platform=platform,
            name=lead_name,
        )
        dialog = await self._chat.get_or_create_active_dialog(
            agent_id=agent_id,
            lead_id=lead.id,
            platform=platform,
        )

        dialog_history = await self._chat.get_dialog_history_dicts(dialog.id)

        await self._chat.append_message(
            dialog_id=dialog.id,
            role="user",
            content=message,
        )

        response = await self.reply(
            agent_id=agent_id,
            message=message,
            dialog_history=dialog_history,
        )

        # Финальный текст ответа (включая замену при эскалации) должен быть
        # определён ДО записи в историю, чтобы история, сохранённый для retry
        # ответ и реально отправленное сообщение совпадали.
        if self._before_commit_answer is not None:
            await self._before_commit_answer(response)

        assistant_metadata = {
            "confidence": response.confidence,
            "intent": response.intent,
            "need_escalation": response.need_escalation,
            "suggested_order_items": response.suggested_order_items,
            "used_chunks": response.used_chunks,
        }
        await self._chat.append_message(
            dialog_id=dialog.id,
            role="assistant",
            content=response.answer,
            message_metadata=assistant_metadata,
        )

        escalation_id: Optional[UUID] = None
        order_id: Optional[UUID] = None

        try:
            if response.intent == "order" and response.suggested_order_items:
                order_id = await self._create_preliminary_order(
                    dialog=dialog,
                    lead=lead,
                    agent_id=agent_id,
                    suggested_items=response.suggested_order_items,
                )

            if response.need_escalation:
                await self._chat.escalate_dialog(dialog.id)
                escalation_service = EscalationService(self._session, self._customer_id)
                escalation = await escalation_service.create_escalation(
                    dialog_id=dialog.id,
                    lead_id=lead.id,
                    agent_id=agent_id,
                    reason=f"Client requested manager assistance. Intent: {response.intent}",
                )
                escalation_id = escalation.id

            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        if escalation_id:
            await EscalationService(
                self._session, self._customer_id
            ).schedule_notifications(escalation_id)

        if order_id:
            await OrderService(
                self._session, self._customer_id
            ).schedule_order_notification(order_id)

        return response

    async def _create_preliminary_order(
        self,
        dialog,
        lead,
        agent_id: UUID,
        suggested_items: List[dict],
    ) -> Optional[UUID]:
        order_service = OrderService(self._session, self._customer_id)

        items = []
        for item_dict in suggested_items:
            sku_or_name = item_dict.get("sku_or_name", "")
            quantity = item_dict.get("quantity", 1)
            from app.repositories.pricing import (
                ProductRepository,
                ServiceRepository,
            )

            product_repo = ProductRepository(self._session)
            service_repo = ServiceRepository(self._session)

            product = await product_repo.get_by_sku(sku_or_name, self._customer_id)

            if product:
                items.append(
                    OrderItemCreate(
                        item_type="product",
                        product_id=product.id,
                        item_name=product.name,
                        sku=product.sku,
                        quantity=quantity,
                        unit_price=Decimal(0),
                        total_price=Decimal(0),
                    )
                )
            else:
                service = await service_repo.get_by_name(sku_or_name, self._customer_id)
                if service:
                    items.append(
                        OrderItemCreate(
                            item_type="service",
                            service_id=service.id,
                            item_name=service.name,
                            sku=None,
                            quantity=quantity,
                            unit_price=Decimal(0),
                            total_price=Decimal(0),
                        )
                    )

        if items:
            order_data = PreliminaryOrderCreate(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent_id,
                items=items,
                total_amount=Decimal(0),
                notes=f"Auto-created from dialog {dialog.id}",
            )
            order = await order_service.create_preliminary_order(order_data)
            return order.id

        return None

    async def _escalate_to_manager(
        self,
        dialog_id: UUID,
        lead_id: UUID,
        agent_id: UUID,
        reason: str,
    ) -> None:
        escalation_service = EscalationService(self._session, self._customer_id)
        await escalation_service.create_escalation(
            dialog_id=dialog_id,
            lead_id=lead_id,
            agent_id=agent_id,
            reason=reason,
        )
