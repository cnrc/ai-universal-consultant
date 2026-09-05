from __future__ import annotations

import time
import uuid
from contextvars import ContextVar

import httpx

import structlog

_request_id_var: ContextVar[str] = ContextVar("request_id", default="")


def set_request_id(request_id: str | None = None) -> str:
    """Установить request_id для текущего запроса."""
    rid = request_id or uuid.uuid4().hex[:12]
    _request_id_var.set(rid)
    structlog.contextvars.bind_contextvars(request_id=rid)
    return rid


def get_request_id() -> str:
    """Получить request_id текущего запроса."""
    return _request_id_var.get()


class TimeBudget:
    """Бюджет времени для одного запроса."""

    def __init__(self, budget_seconds: float) -> None:
        self._budget = budget_seconds
        self._start = time.monotonic()

    @property
    def elapsed(self) -> float:
        """Сколько секунд прошло с начала."""
        return time.monotonic() - self._start

    def remaining(self) -> float:
        """Сколько секунд осталось."""
        return max(0.0, self._budget - self.elapsed)

    @property
    def expired(self) -> bool:
        """Исчерпан ли бюжет."""
        return self.remaining() <= 0

    def has_time_for(self, seconds: float) -> bool:
        """Хватит ли времени на операцию длительностью seconds."""
        return self.remaining() >= seconds

    def clamp_timeout(self, timeout: httpx.Timeout) -> httpx.Timeout:
        """Вернуть таймаут, ограниченный оставшимся бюджетом."""
        rem = self.remaining()
        return httpx.Timeout(
            connect=min(timeout.connect or rem, rem),
            read=min(timeout.read or rem, rem),
            write=min(timeout.write or rem, rem),
            pool=min(timeout.pool or rem, rem),
        )

    def check_budget(self, stage: str) -> None:
        """Проверить остаток бюджета."""
        from app.core.config import settings

        if self.remaining() < settings.MIN_RETRY_BUDGET_SECONDS:
            from app.core.provider_errors import ProviderBudgetExhaustedError

            raise ProviderBudgetExhaustedError(provider=stage, elapsed=self.elapsed)
