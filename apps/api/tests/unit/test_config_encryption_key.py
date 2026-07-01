import pytest

from app.core.config import DEFAULT_APP_ENCRYPTION_KEYS, Settings
from app.core.crypto import encrypt_value, decrypt_value

pytestmark = pytest.mark.unit


def test_app_encryption_keys_accepts_valid_json() -> None:
    settings = Settings(
        APP_ENCRYPTION_KEYS='{"v1": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=", "v2": "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="}'
    )

    assert settings.encryption_keys_bytes["v1"] == b"0123456789abcdef0123456789abcdef"
    assert settings.encryption_keys_bytes["v2"] == bytes(range(32))


def test_app_encryption_keys_rejects_invalid_json() -> None:
    with pytest.raises(ValueError, match="valid JSON string"):
        Settings(APP_ENCRYPTION_KEYS="{invalid-json}")


def test_app_encryption_keys_rejects_invalid_key_length() -> None:
    with pytest.raises(ValueError, match="exactly 32 bytes"):
        Settings(APP_ENCRYPTION_KEYS='{"v1": "Zm9v"}')


def test_app_encryption_keys_rejects_default_in_production() -> None:
    with pytest.raises(ValueError, match="must be changed in production"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="not-the-default-secret-key",
            APP_ENCRYPTION_KEYS=DEFAULT_APP_ENCRYPTION_KEYS,
        )


def test_active_key_version_must_exist_in_keys() -> None:
    with pytest.raises(ValueError, match="not found in APP_ENCRYPTION_KEYS"):
        Settings(
            APP_ENCRYPTION_KEYS='{"v1": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="}',
            ACTIVE_ENCRYPTION_KEY_VERSION="v2",
        )


def test_key_versioning_encryption_decryption(monkeypatch) -> None:
    """Тестирует шифрование и расшифровку с префиксами версий."""
    keys_json = '{"v1": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=", "v2": "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="}'

    monkeypatch.setenv("APP_ENCRYPTION_KEYS", keys_json)
    monkeypatch.setenv("ACTIVE_ENCRYPTION_KEY_VERSION", "v2")
    settings_v2 = Settings()
    monkeypatch.setattr("app.core.crypto.settings", settings_v2)

    payload = "my-super-secret-key"
    encrypted_v2 = encrypt_value(payload)

    assert encrypted_v2.startswith(b"v2:")

    assert decrypt_value(encrypted_v2) == payload

    monkeypatch.setenv("ACTIVE_ENCRYPTION_KEY_VERSION", "v1")
    settings_v1 = Settings()
    monkeypatch.setattr("app.core.crypto.settings", settings_v1)

    assert decrypt_value(encrypted_v2) == payload

    encrypted_v1 = encrypt_value("another-secret")
    assert encrypted_v1.startswith(b"v1:")
    assert decrypt_value(encrypted_v1) == "another-secret"
