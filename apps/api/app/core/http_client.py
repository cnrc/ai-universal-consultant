"""Менеджер HTTP-клиентов с connection pooling."""

import httpx
from app.core.config import settings


class HttpClientManager:
    """Управляет пулами HTTP-соединений."""

    def __init__(self) -> None:
        self._llm_client: httpx.AsyncClient | None = None
        self._embedding_client: httpx.AsyncClient | None = None
        self._telegram_client: httpx.AsyncClient | None = None

    def start(self) -> None:
        """Создать клиенты. Вызывать при старте приложения."""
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

    @property
    def llm_client(self) -> httpx.AsyncClient:
        """HTTP-клиент для LLM провайдеров."""
        if self._llm_client is None:
            raise RuntimeError(
                "HttpClientManager не запущен. Вызовите http_clients.start() в lifespan."
            )
        return self._llm_client

    @property
    def embedding_client(self) -> httpx.AsyncClient:
        """HTTP-клиент для embedding провайдеров."""
        if self._embedding_client is None:
            raise RuntimeError("HttpClientManager не запущен.")
        return self._embedding_client

    @property
    def telegram_client(self) -> httpx.AsyncClient:
        """HTTP-клиент для Telegram API."""
        if self._telegram_client is None:
            raise RuntimeError("HttpClientManager не запущен.")
        return self._telegram_client

    async def close(self) -> None:
        """Закрыть все клиенты. Вызывать при остановке приложения."""
        for client in (self._llm_client, self._embedding_client, self._telegram_client):
            if client is not None:
                await client.aclose()
        self._llm_client = None
        self._embedding_client = None
        self._telegram_client = None


http_clients = HttpClientManager()
