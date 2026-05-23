"""Исключения слоя объектного хранилища."""


class StorageError(Exception):
    """Базовое исключение для операций с object storage."""


class ObjectNotFoundError(StorageError):
    """Объект с указанным ключом не найден."""


class InvalidObjectKeyError(StorageError):
    """Некорректный ключ объекта или имя файла."""
