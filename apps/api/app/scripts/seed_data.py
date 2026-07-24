import asyncio
import os
from uuid import UUID, uuid4
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.phase2 import (
    CustomerAccount,
    Agent,
    ApiKey,
    ApiKeyDomain,
    LlmProviderConfig,
    User,  # 👈 добавляем импорт User
)
from app.core.security import (
    hash_widget_api_key,
    hash_password,
)  # 👈 добавляем hash_password
from app.core.crypto import encrypt_value

TIMEWEB_API_KEY_PLAIN = os.getenv("TIMEWEB_API_KEY_PLAIN", "")


async def run_seed() -> None:
    print("🚀 Старт полной инициализации базы данных строго по логике тестов...")

    if not TIMEWEB_API_KEY_PLAIN:
        print(
            "❌ КРИТИЧЕСКАЯ ОШИБКА: Переменная TIMEWEB_API_KEY_PLAIN отсутствует или пуста в .env!"
        )
        print("Пожалуйста, добавьте её в ваш корневой .env и перезапустите контейнеры.")
        return

    CUSTOMER_ID = UUID("11111111-2222-3333-4444-555555555555")
    CUSTOMER_ID2 = UUID("11111111-2222-4444-3333-555555555555")
    LLM_CONFIG_ID = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    AGENT_ID = UUID("00000000-0000-0000-0000-000000000000")
    KEY_ID = UUID("22222222-3333-4444-5555-666666666666")

    # 👈 Добавляем ID для пользователей
    ADMIN_USER_ID = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    MANAGER_USER_ID = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")

    PUBLIC_ID = "a1b2c3d4e5f6g7h8"
    SECRET_PART = "securetokenforwebwidget32bytes"
    RAW_API_KEY = f"wgt_live_{PUBLIC_ID}_{SECRET_PART}"
    ARGON_HASH = hash_widget_api_key(SECRET_PART)

    async with SessionLocal() as session:
        # 1. Организация (CustomerAccount)
        customer_result = await session.execute(
            select(CustomerAccount).where(CustomerAccount.id == CUSTOMER_ID)
        )
        customer: Optional[CustomerAccount] = customer_result.scalar_one_or_none()
        if not customer:
            customer = CustomerAccount(
                id=CUSTOMER_ID,
                name="Локальный Тенант Разработки",
                description="Организация для проверки сквозной работы виджета и DeepSeek",
                status="active",
                created_at=datetime.now(timezone.utc),
            )
            session.add(customer)
            print("✓ Организация создана.")

            # 1. Организация (CustomerAccount)
            customer_result = await session.execute(
                select(CustomerAccount).where(CustomerAccount.id == CUSTOMER_ID2)
            )
            customer: Optional[CustomerAccount] = customer_result.scalar_one_or_none()
            if not customer:
                customer = CustomerAccount(
                    id=CUSTOMER_ID2,
                    name="ЕТстостсп",
                    description="Организация для проверки сквозной работы виджета и DeepSeek",
                    status="active",
                    created_at=datetime.now(timezone.utc),
                )
                session.add(customer)
                print("✓ Организация создана.")

        # 👈 2. Администратор
        admin_result = await session.execute(
            select(User).where(User.id == ADMIN_USER_ID)
        )
        admin: Optional[User] = admin_result.scalar_one_or_none()
        if not admin:
            admin = User(
                id=ADMIN_USER_ID,
                customer_id=CUSTOMER_ID,
                email="admin@ai-consultant.com",
                password_hash=hash_password("admin123"),  # 👈 хешируем пароль
                role="admin",
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            session.add(admin)
            print("✓ Администратор создан (admin@ai-consultant.com / admin123)")

        # 👈 3. Менеджер
        manager_result = await session.execute(
            select(User).where(User.id == MANAGER_USER_ID)
        )
        manager: Optional[User] = manager_result.scalar_one_or_none()
        if not manager:
            manager = User(
                id=MANAGER_USER_ID,
                customer_id=CUSTOMER_ID2,
                email="manager@romashka-retail.ru",
                password_hash=hash_password("manager123"),  # 👈 хешируем пароль
                role="manager",
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            session.add(manager)
            print("✓ Менеджер создан (manager@romashka-retail.ru / manager123)")

        # 4. Провайдер LLM (LlmProviderConfig)
        llm_result = await session.execute(
            select(LlmProviderConfig).where(LlmProviderConfig.id == LLM_CONFIG_ID)
        )
        llm_config: Optional[LlmProviderConfig] = llm_result.scalar_one_or_none()
        if not llm_config:
            encrypted_key = encrypt_value(TIMEWEB_API_KEY_PLAIN)

            session.add(
                LlmProviderConfig(
                    id=LLM_CONFIG_ID,
                    customer_id=CUSTOMER_ID,
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_encrypted=encrypted_key,
                    settings={"temperature": 0.7, "max_tokens": 1000},
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
            )
            print("✓ Конфигурация LLM (Timeweb) успешно зашифрована и создана из .env.")

        # 5. ИИ-Агент (Agent)
        agent_result = await session.execute(select(Agent).where(Agent.id == AGENT_ID))
        agent: Optional[Agent] = agent_result.scalar_one_or_none()
        if not agent:
            agent = Agent(
                id=AGENT_ID,
                customer_id=CUSTOMER_ID,
                provider_config_id=LLM_CONFIG_ID,
                prompt_template_id=None,
                name="Основной ИИ-консультант",
                is_active=True,
                tone_of_voice="professional",
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            session.add(agent)
            print("✓ ИИ-Агент успешно создан.")

        # 6. API-ключ для виджета (ApiKey)
        api_key_result = await session.execute(
            select(ApiKey).where(ApiKey.public_id == PUBLIC_ID)
        )
        api_key_record: Optional[ApiKey] = api_key_result.scalar_one_or_none()
        if not api_key_record:
            api_key_record = ApiKey(
                id=KEY_ID,
                customer_id=CUSTOMER_ID,
                agent_id=AGENT_ID,
                public_id=PUBLIC_ID,
                key_hash=ARGON_HASH,
                name="Основной сайт разработки",
                created_at=datetime.now(timezone.utc),
            )
            session.add(api_key_record)
            print("✓ API-ключ для виджета успешно зарегистрирован напрямую.")

        # 7. Добавляем localhost в белый список (ApiKeyDomain)
        domain_result = await session.execute(
            select(ApiKeyDomain).where(
                ApiKeyDomain.api_key_id == KEY_ID,
                ApiKeyDomain.domain_name == "localhost",
            )
        )
        domain_record: Optional[ApiKeyDomain] = domain_result.scalar_one_or_none()
        if not domain_record:
            domain_record = ApiKeyDomain(
                id=uuid4(),
                customer_id=CUSTOMER_ID,
                api_key_id=KEY_ID,
                domain_name="localhost",
                created_at=datetime.now(timezone.utc),
            )
            session.add(domain_record)
            print("✓ Домен 'localhost' добавлен в белый список.")

        await session.commit()

        print("\n🔑 ТЕСТОВЫЙ КЛЮЧ УСПЕШНО ЗАПИСАН В БАЗУ:")
        print(f"👉 {RAW_API_KEY} 👈")
        print(
            "Скопируйте строку выше целиком в ваш корневой .env в переменную NEXT_PUBLIC_WIDGET_API_KEY!\n"
        )
        print("\n👤 ПОЛЬЗОВАТЕЛИ ДЛЯ ВХОДА В АДМИНКУ:")
        print("  Админ:  admin@ai-consultant.com / admin123")
        print("  Менеджер: manager@romashka-retail.ru / manager123")
        print("🎉 База данных успешно настроена!")


if __name__ == "__main__":
    asyncio.run(run_seed())
