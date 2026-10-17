"""Централизованная модель прав доступа (capabilities).

Заменяет грубую проверку ролей (`admin`/`manager`) на явный список
возможностей. Единственный источник правды для соответствия
`role -> capabilities` — константа `ROLE_CAPABILITIES` в этом модуле.

Важно:
- Это НЕ произвольный редактор ролей: набор ролей и capabilities
  зафиксирован в коде и меняется только через код-ревью, а не
  во время выполнения (env/БД/админка).
- Проверка capabilities выполняется ИСКЛЮЧИТЕЛЬНО на backend
  (см. `app.api.dependencies.require_capability`). Frontend получает
  готовый список через `/auth/me` и использует его только для UI
  (скрытие пунктов меню, disabled-кнопки) — это не механизм защиты.
- Capabilities не заменяют и не ослабляют tenant isolation:
  `customer_id` определяется отдельно, через `get_effective_customer_id`,
  и не входит в эту модель.
- Единственное сознательное исключение из этой модели: чтение/правка
  ПРОФИЛЯ своей же организации (GET/PATCH /customers/{id}) не gate-ится
  отдельной capability — доступно любому аутентифицированному
  пользователю в пределах его собственного tenant. См. комментарии
  в app.api.v1.routers.customer_account.get_customer/update_customer.
"""

from enum import StrEnum


class Capability(StrEnum):
    """Минимальный зафиксированный набор возможностей приложения."""

    CHATS_READ = "chats.read"
    CHATS_REPLY = "chats.reply"

    KNOWLEDGE_READ = "knowledge.read"
    KNOWLEDGE_WRITE = "knowledge.write"

    PRICING_READ = "pricing.read"
    PRICING_WRITE = "pricing.write"

    ANALYTICS_READ = "analytics.read"

    AGENTS_READ = "agents.read"
    AGENTS_MANAGE = "agents.manage"

    PROMPTS_READ = "prompts.read"
    PROMPTS_MANAGE = "prompts.manage"

    INTEGRATIONS_MANAGE = "integrations.manage"

    # Управление сотрудниками (Managers) организации: список, приглашение,
    # повторное приглашение, правка профиля, включение/отключение доступа
    # (см. app.api.v1.routers.managers).
    USERS_MANAGE = "users.manage"

    # Смена роли сотрудника. Вынесена отдельно от USERS_MANAGE, потому что
    # роль определяет набор прав (в том числе admin с доступом ко всем
    # tenant): право приглашать и отключать людей не должно автоматически
    # давать право повышать их до admin.
    ROLES_MANAGE = "roles.manage"


# Роли, известные системе. Ролей ровно две — расширение этого списка
# (добавление новой роли) обязательно должно сопровождаться явным
# добавлением записи в ROLE_CAPABILITIES ниже (см. проверку в тестах).
ADMIN_ROLE = "admin"
MANAGER_ROLE = "manager"

_ALL_CAPABILITIES: frozenset[Capability] = frozenset(Capability)

# Базовые права Manager:
# в своей организации — чтение/ответ в чатах, работа с прайс-листом,
# базой знаний и чтение аналитики.
_MANAGER_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        Capability.CHATS_READ,
        Capability.CHATS_REPLY,
        Capability.KNOWLEDGE_READ,
        Capability.KNOWLEDGE_WRITE,
        Capability.PRICING_READ,
        Capability.PRICING_WRITE,
        Capability.ANALYTICS_READ,
        # Agents, Prompts, Integrations, Users сознательно НЕ включены
    }
)

ROLE_CAPABILITIES: dict[str, frozenset[Capability]] = {
    ADMIN_ROLE: _ALL_CAPABILITIES,
    MANAGER_ROLE: _MANAGER_CAPABILITIES,
}


def get_capabilities_for_role(role: str) -> frozenset[Capability]:
    """Возвращает набор capabilities для роли.

    Неизвестная роль трактуется как отсутствие каких-либо прав
    (fail-closed), а не как ошибка — чтобы дефолтным поведением
    для любой не описанной явно роли было "ничего нельзя".
    """
    return ROLE_CAPABILITIES.get(role, frozenset())


def role_has_capability(role: str, capability: Capability) -> bool:
    return capability in get_capabilities_for_role(role)
