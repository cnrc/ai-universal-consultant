import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag

from app.core.config import settings

IV_LENGTH = 12


def encrypt_value(plaintext: str) -> bytes:
    """
    Шифрует значение активным ключом и добавляет префикс версии.
    Формат: {version}:{base64(iv + ciphertext)}
    """
    version = settings.ACTIVE_ENCRYPTION_KEY_VERSION
    key_bytes = settings.encryption_keys_bytes[version]

    aesgcm = AESGCM(key_bytes)
    iv = os.urandom(IV_LENGTH)
    ciphertext = aesgcm.encrypt(iv, plaintext.encode("utf-8"), None)

    encoded_payload = base64.b64encode(iv + ciphertext).decode("ascii")
    return f"{version}:{encoded_payload}".encode("ascii")


def decrypt_value(data: bytes) -> str:
    """
    Расшифровывает значение, используя префикс версии.
    Если префикса нет (Legacy), используется версия 'v1'.
    """
    data_str = data.decode("ascii")

    if ":" in data_str:
        version, encoded_payload = data_str.split(":", 1)
    else:
        version = "v1"
        encoded_payload = data_str

    if version not in settings.encryption_keys_bytes:
        raise ValueError(
            f"Decryption failed: key version '{version}' not found in configuration."
        )

    key_bytes = settings.encryption_keys_bytes[version]

    try:
        raw = base64.b64decode(encoded_payload, validate=True)
    except Exception as exc:
        raise ValueError("Decryption failed: payload is not valid base64") from exc

    if len(raw) <= IV_LENGTH:
        raise ValueError("Encrypted payload is invalid.")

    iv = raw[:IV_LENGTH]
    ciphertext = raw[IV_LENGTH:]

    try:
        aesgcm = AESGCM(key_bytes)
        return aesgcm.decrypt(iv, ciphertext, None).decode("utf-8")
    except InvalidTag as exc:
        raise ValueError("Decryption failed: invalid key or corrupted data.") from exc
