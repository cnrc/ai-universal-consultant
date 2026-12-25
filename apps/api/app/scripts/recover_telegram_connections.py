"""CLI восстановления legacy Telegram-подключений.

Запуск из apps/api:
    python -m app.scripts.recover_telegram_connections
"""

import asyncio
import json

from app.db.session import SessionLocal
from app.services.telegram_recovery import recover_legacy_telegram_connections


async def run() -> dict[str, int]:
    async with SessionLocal() as session:
        report = await recover_legacy_telegram_connections(session)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return report


if __name__ == "__main__":
    asyncio.run(run())
