import asyncio

from celery import Celery
from celery.signals import worker_process_init, worker_process_shutdown

from app.core.config import settings

app = Celery("app_worker")

app.config_from_object(settings.celery_config)


@worker_process_init.connect
def _init_http_clients(**kwargs):
    """Инициализировать HTTP connection pools при старте worker-процесса."""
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
