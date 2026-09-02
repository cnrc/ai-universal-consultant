"""Типизированные ошибки внешних провайдеров."""


class ProviderError(Exception):
    """Базовая ошибка любого внешнего провайдера."""

    def __init__(
        self,
        message: str,
        *,
        provider: str = "",
        status_code: int | None = None,
        is_retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.status_code = status_code
        self.is_retryable = is_retryable


class ProviderTimeoutError(ProviderError):
    """Провайдер не ответил вовремя."""

    def __init__(self, provider: str, timeout: float) -> None:
        super().__init__(
            f"{provider}: ответ не получен за {timeout}с",
            provider=provider,
            is_retryable=True,
        )
        self.timeout = timeout


class ProviderRateLimitError(ProviderError):
    """Провайдер вернул 429."""

    def __init__(self, provider: str, retry_after: float | None = None) -> None:
        msg = f"{provider}: превышен лимит запросов (429)"
        if retry_after:
            msg += f", повторить через {retry_after}с"
        super().__init__(msg, provider=provider, status_code=429, is_retryable=True)
        self.retry_after = retry_after


class ProviderServerError(ProviderError):
    """Провайдер вернул 5xx."""

    def __init__(self, provider: str, status_code: int) -> None:
        super().__init__(
            f"{provider}: серверная ошибка {status_code}",
            provider=provider,
            status_code=status_code,
            is_retryable=True,
        )


class ProviderClientError(ProviderError):
    """Провайдер вернул 4xx (кроме 408,429)."""

    def __init__(self, provider: str, status_code: int, detail: str = "") -> None:
        super().__init__(
            f"{provider}: ошибка клиента {status_code} {detail}",
            provider=provider,
            status_code=status_code,
            is_retryable=False,
        )


class ProviderNetworkError(ProviderError):
    """Сетевая ошибка."""

    def __init__(self, provider: str, error_type: str, detail: str = "") -> None:
        super().__init__(
            f"{provider}: сетевая ошибка ({error_type}) {detail}".rstrip(),
            provider=provider,
            is_retryable=True,
        )
        self.error_type = error_type


class ProviderBudgetExhaustedError(ProviderError):
    """Бюджет времени исчерпан."""

    def __init__(self, provider: str, elapsed: float) -> None:
        super().__init__(
            f"{provider}: бюджет времени исчерпан после {elapsed:.1f}с",
            provider=provider,
            is_retryable=False,
        )
