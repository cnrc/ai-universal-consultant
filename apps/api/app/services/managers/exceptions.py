"""Доменные ошибки управления Managers.

Сервисы бросают их, роутеры переводят в HTTP-статусы.
"""


class ManagerError(Exception):
    """Базовая ошибка управления Managers."""


class ManagerNotFoundError(ManagerError):
    """Manager не найден в организации.

    Используется и для пользователя ДРУГОЙ организации: снаружи это
    неотличимо от несуществующего (не раскрываем факт существования).
    """


class EmailAlreadyRegisteredError(ManagerError):
    """Пользователь с таким email уже есть (email уникален глобально)."""


class InvalidManagerStateError(ManagerError):
    """Операция недопустима в текущем состоянии пользователя."""


class SelfActionForbiddenError(ManagerError):
    """Действие над собственной учётной записью запрещено (защита от
    случайной блокировки самого себя)."""


class InviteInvalidError(ManagerError):
    """Приглашение не найдено, уже использовано, отозвано или истекло.

    Причина намеренно не уточняется: наружу уходит одно и то же сообщение.
    """


class WeakPasswordError(ManagerError):
    """Пароль не подходит (например, совпадает с email)."""
