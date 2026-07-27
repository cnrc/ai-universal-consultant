import asyncio
import os
from uuid import UUID, uuid4
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import select
import urllib.request
import json

from app.db.session import SessionLocal
from app.models.phase2 import (
    CustomerAccount,
    Agent,
    ApiKey,
    ApiKeyDomain,
    LlmProviderConfig,
    User,
)
from app.core.security import (
    hash_widget_api_key,
    hash_password,
)
from app.core.crypto import encrypt_value
from app.models.telegram import TelegramBotConfig

TIMEWEB_API_KEY_PLAIN = os.getenv("TIMEWEB_API_KEY_PLAIN", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")  # ОДИН токен
TELEGRAM_WEB_HOOK_URL = os.getenv("TELEGRAM_WEB_HOOK_URL", "")
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")


def setup_telegram_webhook(bot_id: UUID) -> bool:
    """Настроить вебхук для Telegram бота через urllib"""
    try:
        url = f"{BACKEND_URL}/api/v1/telegram/setup-webhook/{bot_id}"
        req = urllib.request.Request(url, method="POST")
        req.add_header("Content-Type", "application/json")

        with urllib.request.urlopen(req, timeout=10) as response:
            if response.status == 200:
                data = json.loads(response.read().decode())
                print(f"   ✅ Вебхук настроен: {data.get('webhook_url')}")
                return True
            else:
                print(f"   ❌ Ошибка: {response.status}")
                return False
    except urllib.error.URLError as e:
        print(f"   ❌ Не удалось подключиться к бекенду: {e}")
        print("   Убедитесь, что бекенд запущен: docker-compose up -d backend")
        return False
    except Exception as e:
        print(f"   ❌ Ошибка: {e}")
        return False


async def run_seed() -> None:
    print("🚀 Старт полной инициализации базы данных...")

    if not TIMEWEB_API_KEY_PLAIN:
        print(
            "❌ КРИТИЧЕСКАЯ ОШИБКА: Переменная TIMEWEB_API_KEY_PLAIN отсутствует или пуста в .env!"
        )
        return

    if not TELEGRAM_BOT_TOKEN:
        print(
            "⚠️ ВНИМАНИЕ: TELEGRAM_BOT_TOKEN не задан в .env. Telegram бот не будет создан."
        )

    CUSTOMER_ID = UUID("11111111-2222-3333-4444-555555555555")
    CUSTOMER_ID2 = UUID("11111111-2222-4444-3333-555555555555")
    LLM_CONFIG_ID = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    AGENT_ID = UUID("00000000-0000-0000-0000-000000000000")
    KEY_ID = UUID("22222222-3333-4444-5555-666666666666")

    ADMIN_USER_ID = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    MANAGER_USER_ID = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")

    TELEGRAM_BOT_ID = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")  # ОДИН бот

    PUBLIC_ID = "a1b2c3d4e5f6g7h8"
    SECRET_PART = "securetokenforwebwidget32bytes"
    RAW_API_KEY = f"wgt_live_{PUBLIC_ID}_{SECRET_PART}"
    ARGON_HASH = hash_widget_api_key(SECRET_PART)

    async with SessionLocal() as session:
        # 1. Организации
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

        customer_result2 = await session.execute(
            select(CustomerAccount).where(CustomerAccount.id == CUSTOMER_ID2)
        )
        customer2: Optional[CustomerAccount] = customer_result2.scalar_one_or_none()
        if not customer2:
            customer2 = CustomerAccount(
                id=CUSTOMER_ID2,
                name="ЕТстостсп",
                description="Организация для проверки сквозной работы виджета и DeepSeek",
                status="active",
                created_at=datetime.now(timezone.utc),
            )
            session.add(customer2)
            print("✓ Организация 2 создана.")

        await session.flush()

        # 2. Пользователи
        admin_result = await session.execute(
            select(User).where(User.id == ADMIN_USER_ID)
        )
        admin: Optional[User] = admin_result.scalar_one_or_none()
        if not admin:
            admin = User(
                id=ADMIN_USER_ID,
                customer_id=CUSTOMER_ID,
                email="admin@ai-consultant.com",
                password_hash=hash_password("admin123"),
                role="admin",
                telegram_user_id=None,  # Заполнится позже
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            session.add(admin)
            print("✓ Администратор создан (admin@ai-consultant.com / admin123)")

        manager_result = await session.execute(
            select(User).where(User.id == MANAGER_USER_ID)
        )
        manager: Optional[User] = manager_result.scalar_one_or_none()
        if not manager:
            manager = User(
                id=MANAGER_USER_ID,
                customer_id=CUSTOMER_ID,  # 👈 Тот же customer что и бот
                email="manager@romashka-retail.ru",
                password_hash=hash_password("manager123"),
                role="manager",
                telegram_user_id=123456789,  # 👈 Реальный chat_id менеджера
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            session.add(manager)
            print("✓ Менеджер создан (manager@romashka-retail.ru / manager123)")
            print("   📱 Telegram user_id: 123456789 (замените на реальный)")

        await session.flush()

        # 3. LLM конфигурация
        llm_result = await session.execute(
            select(LlmProviderConfig).where(LlmProviderConfig.id == LLM_CONFIG_ID)
        )
        llm_config: Optional[LlmProviderConfig] = llm_result.scalar_one_or_none()
        if not llm_config:
            encrypted_key = encrypt_value(TIMEWEB_API_KEY_PLAIN)

            llm_config = LlmProviderConfig(
                id=LLM_CONFIG_ID,
                customer_id=CUSTOMER_ID,
                provider_type="timeweb",
                model_name="deepseek/deepseek-v4-flash",
                api_key_encrypted=encrypted_key,
                settings={"temperature": 0.7, "max_tokens": 1000},
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            session.add(llm_config)
            print("✓ Конфигурация LLM (Timeweb) создана.")

        # 4. Агент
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
            print("✓ ИИ-Агент создан.")

        # 5. API-ключ для виджета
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
            print("✓ API-ключ для виджета создан.")

        # 6. Домен в белый список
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

        await session.flush()

        # 7. ОДИН Telegram бот
        if TELEGRAM_BOT_TOKEN:
            bot_result = await session.execute(
                select(TelegramBotConfig).where(TelegramBotConfig.id == TELEGRAM_BOT_ID)
            )
            bot: Optional[TelegramBotConfig] = bot_result.scalar_one_or_none()
            if not bot:
                bot = TelegramBotConfig(
                    id=TELEGRAM_BOT_ID,
                    customer_id=CUSTOMER_ID,
                    agent_id=AGENT_ID,
                    bot_token_encrypted=encrypt_value(TELEGRAM_BOT_TOKEN),
                    bot_username="@AIConsultantBot",
                    is_active=True,
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
                session.add(bot)
                print("✓ Telegram бот создан (ОДИН бот для двух режимов)")
                print("   🤖 Клиенты → ИИ-агент")
                print("   👤 Менеджеры → ответ на эскалации")
            else:
                print("ℹ️ Telegram бот уже существует.")
        else:
            print("⚠️ Пропуск создания Telegram бота (токен не задан)")

        await session.commit()

        print("\n🔑 ТЕСТОВЫЙ КЛЮЧ ДЛЯ ВИДЖЕТА:")
        print(f"👉 {RAW_API_KEY} 👈")
        print("Скопируйте в .env: NEXT_PUBLIC_WIDGET_API_KEY=...\n")

        print("\n👤 ПОЛЬЗОВАТЕЛИ ДЛЯ ВХОДА В АДМИНКУ:")
        print("  Админ:  admin@ai-consultant.com / admin123")
        print("  Менеджер: manager@romashka-retail.ru / manager123")
        print("  📱 Telegram user_id менеджера: 123456789 (замените на реальный)")

        # Настройка вебхука
        print("\n🔧 НАСТРОЙКА ВЕБХУКА TELEGRAM:")

        if not TELEGRAM_WEB_HOOK_URL:
            print("⚠️ TELEGRAM_WEB_HOOK_URL не задан в .env")
            print("   Добавьте: TELEGRAM_WEB_HOOK_URL=https://ваш-домен.ru")
            if TELEGRAM_BOT_TOKEN:
                print("   Или настройте вручную:")
                print(
                    f"   curl -X POST {BACKEND_URL}/api/v1/telegram/setup-webhook/{TELEGRAM_BOT_ID}"
                )
        elif TELEGRAM_BOT_TOKEN:
            print(f"📡 Webhook URL: {TELEGRAM_WEB_HOOK_URL}")
            print(f"\n🔄 Настройка вебхука для бота ({TELEGRAM_BOT_ID})...")
            success = setup_telegram_webhook(TELEGRAM_BOT_ID)
            if success:
                print("   ✅ Бот готов к работе!")
                print("\n📋 РЕЖИМЫ РАБОТЫ БОТА:")
                print("   👤 Клиент пишет → ИИ-агент отвечает")
                print("   🔄 Эскалация → уведомление менеджеру")
                print("   👔 Менеджер отвечает → ответ клиенту")
            else:
                print("   ❌ Не удалось настроить вебхук")
                print(
                    f"   Попробуйте вручную: curl -X POST {BACKEND_URL}/api/v1/telegram/setup-webhook/{TELEGRAM_BOT_ID}"
                )
        else:
            print("⚠️ Бот не создан (токен не задан)")

        print("\n🎉 База данных успешно настроена!")


if __name__ == "__main__":
    asyncio.run(run_seed())
