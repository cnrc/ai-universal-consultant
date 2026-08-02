import asyncio
import os
from uuid import UUID
import urllib.request
import json
from typing import Optional, Dict, Any

from app.core.config import settings

TIMEWEB_API_KEY_PLAIN: str = os.getenv("TIMEWEB_API_KEY_PLAIN", "")
TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_WEBHOOK_BASE_URL: str = settings.TELEGRAM_WEBHOOK_BASE_URL

ADMIN_EMAIL: str = os.getenv("ADMIN_EMAIL", "admin@ai-consultant.com")
ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "admin123")


def get_auth_token(email: str, password: str) -> Optional[str]:
    url: str = ""
    try:
        base_url: str = TELEGRAM_WEBHOOK_BASE_URL.rstrip("/")
        if "/api" in base_url:
            url = f"{base_url}/auth/login"
        else:
            url = f"{base_url}/api/v1/auth/login"

        print(f"   📡 Отправка запроса на: {url}")

        data: bytes = f"username={email}&password={password}".encode("utf-8")

        req = urllib.request.Request(
            url,
            data=data,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )

        with urllib.request.urlopen(req, timeout=10) as response:
            if response.status == 200:
                response_data: Dict[str, Any] = json.loads(response.read().decode())
                # ✅ Явно приводим к типу Optional[str]
                token: Optional[str] = response_data.get("access_token")

                # ✅ Проверяем, что token действительно строка
                if token is not None and isinstance(token, str):
                    print(f"   ✅ Токен получен для {email}")
                    return token
                else:
                    print(f"   ❌ Токен не найден в ответе: {response_data}")
                    return None
            else:
                error_text: str = response.read().decode()
                print(f"   ❌ Ошибка авторизации ({response.status}): {error_text}")
                return None

    except urllib.error.URLError as e:
        print(f"   ❌ Не удалось подключиться к бекенду: {e}")
        print(f"   📡 URL: {url}")
        return None
    except Exception as e:
        print(f"   ❌ Ошибка: {e}")
        return None


def setup_telegram_webhook(bot_id: UUID, token: str) -> bool:
    """Настроить вебхук для Telegram бота через urllib"""
    try:
        url: str = f"{TELEGRAM_WEBHOOK_BASE_URL}/api/v1/telegram/setup-webhook/{bot_id}"
        req = urllib.request.Request(url, method="POST")
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("Content-Type", "application/json")

        with urllib.request.urlopen(req, timeout=10) as response:
            if response.status == 200:
                data: Dict[str, Any] = json.loads(response.read().decode())
                webhook_url: Optional[str] = data.get("webhook_url")
                if webhook_url is not None and isinstance(webhook_url, str):
                    print(f"   ✅ Вебхук настроен: {webhook_url}")
                else:
                    print("   ✅ Вебхук настроен (URL не получен)")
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

    if not TELEGRAM_BOT_TOKEN:
        print("⚠️ TELEGRAM_BOT_TOKEN не задан. Бот не будет создан.")
        return

    TELEGRAM_BOT_ID: UUID = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")

    print("\n🔧 НАСТРОЙКА ВЕБХУКА TELEGRAM:")
    token: Optional[str] = get_auth_token(ADMIN_EMAIL, ADMIN_PASSWORD)
    if TELEGRAM_BOT_TOKEN and TELEGRAM_WEBHOOK_BASE_URL and token is not None:
        print(f"📡 Webhook URL: {TELEGRAM_WEBHOOK_BASE_URL}")
        print(f"\n🔄 Настройка вебхука для бота ({TELEGRAM_BOT_ID})...")
        success: bool = setup_telegram_webhook(TELEGRAM_BOT_ID, token)
        if success:
            print("   ✅ Бот готов к работе!")
            print("\n📋 РЕЖИМЫ РАБОТЫ БОТА:")
            print("   👤 Клиент пишет → ИИ-агент отвечает")
            print("   🔄 Эскалация → уведомление менеджеру")
            print("   👔 Менеджер отвечает → ответ клиенту")
        else:
            print("   ❌ Не удалось настроить вебхук")
            print("\n📋 Попробуйте вручную командой:")
            print(
                f'curl -X POST {TELEGRAM_WEBHOOK_BASE_URL}/api/v1/telegram/setup-webhook/{TELEGRAM_BOT_ID} -H "Authorization: Bearer {token}" -H "Content-Type: application/json"'
            )
    else:
        print("⚠️ Бот не создан (токен не задан)")

    print("\n🎉 База данных успешно настроена!")


if __name__ == "__main__":
    asyncio.run(run_seed())
