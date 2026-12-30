import asyncio
import logging

from celery import Celery
from celery.signals import worker_process_init, worker_process_shutdown
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.logging import setup_logging

logger = logging.getLogger(__name__)

app = Celery("app_worker")

app.config_from_object(settings.celery_config)


@worker_process_init.connect
def _configure_worker_logging(**kwargs):
    """Настроить логирование и в worker-процессах (httpx не должен писать URL
    Telegram с Bot Token в INFO-логи Celery)."""
    setup_logging()


@worker_process_init.connect
def _check_db_pool(**kwargs):
    """Предупредить, если в воркере оставлен пул соединений.

    Каждая задача выполняется в своём event loop, который закрывается по
    завершении, поэтому соединение из пула нельзя переиспользовать в следующей
    задаче — asyncpg привязывает его к исходному loop.
    """
    from app.db.engine import engine

    if not isinstance(engine.pool, NullPool):
        logger.warning(
            "DB_USE_POOL не выключен в Celery-воркере: соединения переживают "
            "event loop и задачи будут падать с 'attached to a different loop'. "
            "Установите DB_USE_POOL=false для celery-сервисов."
        )


@worker_process_init.connect
def _init_http_clients(**kwargs):
    """Инициализировать HTTP connection pools при старте worker-процесса."""
    setup_logging()
    from app.core.http_client import http_clients

    http_clients.start()


@worker_process_shutdown.connect
def _close_http_clients(**kwargs):
    """Закрыть HTTP connection pools при остановке worker-процесса."""
    from app.core.http_client import http_clients

    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            loop.create_task(http_clients.close())
        else:
            loop.run_until_complete(http_clients.close())
    except RuntimeError:
        asyncio.run(http_clients.close())
