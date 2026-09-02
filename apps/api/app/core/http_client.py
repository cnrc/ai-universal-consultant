"""Менеджер HTTP-клиентов с connection pooling."""

import logging

import httpx
from app.core.config import settings

logger = logging.getLogger(__name__)


class HttpClientManager:
    """Управляет пулами HTTP-соединений."""

    def __init__(self) -> None:
        self._llm_client: httpx.AsyncClient | None = None
        self._embedding_client: httpx.AsyncClient | None = None
        self._telegram_client: httpx.AsyncClient | None = None
        self._started: bool = False

    def start(self) -> None:
        """Создать клиенты. Вызывать при старте приложения."""
        if self._started:
            return

        pool_limits = httpx.Limits(
            max_connections=settings.HTTP_POOL_MAX_CONNECTIONS,
            max_keepalive_connections=settings.HTTP_POOL_MAX_KEEPALIVE,
        )

        self._llm_client = httpx.AsyncClient(
            timeout=httpx.Timeout(
                connect=settings.LLM_TIMEOUT_CONNECT,
                read=settings.LLM_TIMEOUT_READ,
                write=settings.LLM_TIMEOUT_WRITE,
                pool=settings.LLM_TIMEOUT_POOL,
            ),
            limits=pool_limits,
            follow_redirects=False,
        )

        self._embedding_client = httpx.AsyncClient(
            timeout=httpx.Timeout(
                connect=settings.EMBEDDING_TIMEOUT_CONNECT,
                read=settings.EMBEDDING_TIMEOUT_READ,
                write=settings.EMBEDDING_TIMEOUT_WRITE,
                pool=settings.EMBEDDING_TIMEOUT_POOL,
            ),
            limits=pool_limits,
            follow_redirects=False,
        )

        self._telegram_client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0),
            limits=pool_limits,
            follow_redirects=False,
        )

        self._started = True

    def _ensure_started(self) -> None:
        if not self._started:
            logger.warning(
                "HttpClientManager: вызовите start() "
                "явно в lifespan или worker signal."
            )
            self.start()

    @property
    def llm_client(self) -> httpx.AsyncClient:
        """HTTP-клиент для LLM провайдеров."""
        self._ensure_started()
        assert self._llm_client is not None  # noqa: S101
        return self._llm_client

    @property
    def embedding_client(self) -> httpx.AsyncClient:
        """HTTP-клиент для embedding провайдеров."""
        self._ensure_started()
        assert self._embedding_client is not None  # noqa: S101
        return self._embedding_client

    @property
    def telegram_client(self) -> httpx.AsyncClient:
        """HTTP-клиент для Telegram API."""
        self._ensure_started()
        assert self._telegram_client is not None  # noqa: S101
        return self._telegram_client

    async def close(self) -> None:
        """Закрыть все клиенты. Вызывать при остановке приложения."""
        for client in (self._llm_client, self._embedding_client, self._telegram_client):
            if client is not None:
                await client.aclose()
        self._llm_client = None
        self._embedding_client = None
        self._telegram_client = None
        self._started = False


http_clients = HttpClientManager()
