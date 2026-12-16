import base64

import pytest
from pydantic import ValidationError

from sell_bot.config import Settings
from sell_bot.crypto import DecryptionError, SecretCipher, content_hash

VALID = {
    "database_url": "postgresql+asyncpg://sell_bot:secret@localhost:5432/sell_bot",
    "encryption_master_key": base64.b64encode(b"k" * 32).decode(),
    "platform_bot_token": "123456:ABC-DEF",
    "_env_file": None,
}


def test_settings_accept_valid_values():
    settings = Settings(**VALID)
    assert len(settings.master_key_bytes) == 32
    assert settings.telegram_mode.value == "polling"


@pytest.mark.parametrize(
    "override",
    [
        {"database_url": "postgresql+asyncpg://sell_bot:change-me@localhost/db"},
        {"encryption_master_key": "replace-with-base64-32-byte-key"},
        {"encryption_master_key": base64.b64encode(b"short").decode()},
        {"encryption_master_key": "not-base64!!"},
        {"platform_bot_token": "replace-with-token"},
        {"platform_bot_token": "no-colon-here"},
        {"default_language": "fr"},
        {"telegram_mode": "webhook"},
        {
            "telegram_mode": "webhook",
            "webhook_base_url": "https://example.invalid",
            "webhook_secret": "x" * 32,
        },
    ],
)
def test_settings_fail_fast(override):
    with pytest.raises(ValidationError):
        Settings(**{**VALID, **override})


def test_admin_ids_parsing():
    settings = Settings(**VALID, platform_admin_telegram_ids="111, 222,,333")
    assert settings.platform_admin_ids == frozenset({111, 222, 333})


def test_cipher_round_trip_and_no_plaintext():
    cipher = SecretCipher(b"k" * 32)
    secret = "123456:super-secret-bot-token"
    stored = cipher.encrypt(secret)
    assert secret not in stored
    assert stored.startswith("v1:")
    assert cipher.decrypt(stored) == secret
    # Random nonce: encrypting twice yields different ciphertext.
    assert cipher.encrypt(secret) != stored


def test_cipher_rejects_wrong_key_and_plaintext():
    stored = SecretCipher(b"k" * 32).encrypt("gas-shared-secret")
    with pytest.raises(DecryptionError):
        SecretCipher(b"x" * 32).decrypt(stored)
    with pytest.raises(DecryptionError):
        SecretCipher(b"k" * 32).decrypt("gas-shared-secret")


def test_content_hash_is_stable():
    assert content_hash(" account|pass ") == content_hash("account|pass")
    assert content_hash("a") != content_hash("b")
