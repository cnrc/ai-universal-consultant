from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

from app.core.request_context import TimeBudget


@dataclass
class LLMMessage:
    role: str
    content: str


@dataclass
class LLMConfig:
    api_key: str
    model: str
    base_url: str | None = None
    temperature: float = 0.7
    max_tokens: int = 2000


class LLMProvider(ABC):
    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    @abstractmethod
    async def generate(
        self,
        messages: list[LLMMessage],
        budget: TimeBudget | None = None,
    ) -> str: ...


# Чтобы добавить новый адаптер:
#   1. Реализуйте класс-наследник LLMProvider в отдельном файле.
#   2. Зарегистрируйте здесь: ключ — provider_type, значение — (label, factory).
def _register() -> dict[str, tuple[str, Callable[["LLMConfig"], "LLMProvider"]]]:
    from app.integrations.llm.timeweb import TimewebLLMProvider

    return {
        "timeweb": ("Timeweb AI", TimewebLLMProvider),
    }


def get_supported_provider_types() -> dict[str, str]:
    """Возвращает реально реализованные адаптеры: {provider_type: label}.

    Если задана env SUPPORTED_LLM_PROVIDERS — сужает список (например, чтобы
    показать в конкретном деплое только часть адаптеров), но никогда не может
    добавить тип сверх того, что реально реализовано в _register().
    """
    from app.core.config import settings

    registry = {key: label for key, (label, _factory) in _register().items()}

    allowed = getattr(settings, "SUPPORTED_LLM_PROVIDERS", None)
    if allowed:
        keys = {k.strip() for k in allowed.split(",") if k.strip()}
        return {k: v for k, v in registry.items() if k in keys}
    return registry


def create_llm_provider(provider_type: str, config: "LLMConfig") -> "LLMProvider":
    """Создаёт клиент LLM по provider_type. Бросает ValueError для неизвестного типа.

    Используется в services/agent.py. Так как реестр общий с
    get_supported_provider_types(), тип, прошедший валидацию при сохранении
    конфигурации, гарантированно создастся здесь без ValueError.
    """
    registry = _register()
    entry = registry.get(provider_type)
    if entry is None:
        raise ValueError(f"Unsupported LLM provider type: {provider_type}")
    _label, factory = entry
    return factory(config)


__all__ = [
    "LLMProvider",
    "LLMConfig",
    "LLMMessage",
    "get_supported_provider_types",
    "create_llm_provider",
]
