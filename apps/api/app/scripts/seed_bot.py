import asyncio
import os
from uuid import UUID
import urllib.request
import json

from app.core.config import (
    settings
)

TIMEWEB_API_KEY_PLAIN = os.getenv("TIMEWEB_API_KEY_PLAIN", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_WEBHOOK_BASE_URL = settings.TELEGRAM_WEBHOOK_BASE_URL
token = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJhYWFhYWFhYS1hYWFhLWFhYWEtYWFhYS1hYWFhYWFhYWFhYWEiLCJjdXN0b21lcl9pZCI6IjExMTExMTExLTIyMjItMzMzMy00NDQ0LTU1NTU1NTU1NTU1NSIsInJvbGUiOiJhZG1pbiIsImV4cCI6MTc4NTE3MTE4M30.ti_Ue1XZDG_Y_ZSEluzvjxmVDvisU46F_sD74KcOp-Q"


def setup_telegram_webhook(bot_id: UUID) -> bool:
    """Настроить вебхук для Telegram бота через urllib"""
    try:
        url = f"{TELEGRAM_WEBHOOK_BASE_URL}/api/v1/telegram/setup-webhook/{bot_id}"
        req = urllib.request.Request(url, method="POST")
        req.add_header("Authorization", f"Bearer {token}")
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
        return False
    except Exception as e:
        print(f"   ❌ Ошибка: {e}")
        return False


async def run_seed() -> None:
    print("🚀 Старт полной инициализации базы данных...")

    if not TIMEWEB_API_KEY_PLAIN:
        print("❌ TIMEWEB_API_KEY_PLAIN отсутствует в .env!")
        return

    if not TELEGRAM_BOT_TOKEN:
        print("⚠️ TELEGRAM_BOT_TOKEN не задан. Бот не будет создан.")
        return

    TELEGRAM_BOT_ID = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")

    PUBLIC_ID = "a1b2c3d4e5f6g7h8"
    SECRET_PART = "securetokenforwebwidget32bytes"
    RAW_API_KEY = f"wgt_live_{PUBLIC_ID}_{SECRET_PART}"

    print("\n🔑 ТЕСТОВЫЙ КЛЮЧ ДЛЯ ВИДЖЕТА:")
    print(f"👉 {RAW_API_KEY} 👈")
    print("Скопируйте в .env: NEXT_PUBLIC_WIDGET_API_KEY=...\n")

    print("\n👤 ПОЛЬЗОВАТЕЛИ ДЛЯ ВХОДА В АДМИНКУ:")
    print("  Админ:  admin@ai-consultant.com / admin123")
    print("  Менеджер: manager@romashka-retail.ru / manager123")
    print("  📱 Telegram user_id менеджера: 123456789 (замените на реальный)")

    print("\n🔧 НАСТРОЙКА ВЕБХУКА TELEGRAM:")
 
    if TELEGRAM_BOT_TOKEN and TELEGRAM_WEBHOOK_BASE_URL:
        print(f"📡 Webhook URL: {TELEGRAM_WEBHOOK_BASE_URL}")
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
            print(f"\n📋 Попробуйте вручную командой:")
            print(f"curl -X POST {TELEGRAM_WEBHOOK_BASE_URL}/api/v1/telegram/setup-webhook/{TELEGRAM_BOT_ID} -H \"Authorization: Bearer {token}\" -H \"Content-Type: application/json\"")
    else:
        print("⚠️ Бот не создан (токен не задан)")

    print("\n🎉 База данных успешно настроена!")


if __name__ == "__main__":
    asyncio.run(run_seed())