import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

AES_KEY_LENGTH = 32
IV_LENGTH = 12


def _derive_key(master_key: str) -> bytes:
    key = master_key.encode("utf-8")
    if len(key) >= AES_KEY_LENGTH:
        return key[:AES_KEY_LENGTH]
    return key.ljust(AES_KEY_LENGTH, b"\0")[:AES_KEY_LENGTH]


def encrypt_value(plaintext: str) -> bytes:
    key = _derive_key(settings.APP_ENCRYPTION_KEY)
    aesgcm = AESGCM(key)
    iv = os.urandom(IV_LENGTH)
    ciphertext = aesgcm.encrypt(iv, plaintext.encode("utf-8"), None)
    return base64.b64encode(iv + ciphertext)


def decrypt_value(data: bytes) -> str:
    key = _derive_key(settings.APP_ENCRYPTION_KEY)
    aesgcm = AESGCM(key)
    raw = base64.b64decode(data)
    iv = raw[:IV_LENGTH]
    ciphertext = raw[IV_LENGTH:]
    return aesgcm.decrypt(iv, ciphertext, None).decode("utf-8")
