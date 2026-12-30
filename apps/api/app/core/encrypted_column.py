"""Прозрачное шифрование строковых секретов в БД (AES-256-GCM).

Значение в Python/ORM остаётся обычной строкой, а в БД хранится в виде
``enc:<version>:<base64(iv+ciphertext)>``. Старые plaintext-значения читаются
как есть (до backfill), чтобы миграция и восстановление не ломали чтение.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import Text
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator

from app.core.crypto import decrypt_value, encrypt_value

ENCRYPTED_TEXT_PREFIX = "enc:"


def encrypt_text_at_rest(value: str) -> str:
    return ENCRYPTED_TEXT_PREFIX + encrypt_value(value).decode("ascii")


def decrypt_text_at_rest(value: str) -> str:
    if not value.startswith(ENCRYPTED_TEXT_PREFIX):
        # Legacy plaintext-строки (до миграции 0029) читаются как есть.
        return value
    raw = value[len(ENCRYPTED_TEXT_PREFIX) :].encode("ascii")
    return decrypt_value(raw)


class EncryptedString(TypeDecorator[str]):
    """String-колонка, шифруемая AES-GCM на границе ORM/БД."""

    impl = Text
    cache_ok = True

    def process_bind_param(
        self, value: Optional[str], dialect: Dialect
    ) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise TypeError("EncryptedString expects str or None")
        return encrypt_text_at_rest(value)

    def process_result_value(self, value: Any, dialect: Dialect) -> Optional[str]:
        if value is None:
            return None
        return decrypt_text_at_rest(str(value))
