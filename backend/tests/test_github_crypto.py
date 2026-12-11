import base64
import os

import pytest

from app.core.config import Settings
from app.integrations.github.crypto import (
    TokenDecryptionError,
    TokenEncryptionConfigError,
    VersionedTokenCipher,
)


def _b64_key(seed: int) -> str:
    raw = bytes([seed] * 32)
    return base64.urlsafe_b64encode(raw).decode("ascii")


def test_encrypt_decrypt_roundtrip_and_unique_nonces():
    key_v1 = os.urandom(32)
    cipher = VersionedTokenCipher(keyring={"v1": key_v1}, active_version="v1")

    token = "ghu_example_super_secret_token_value"
    enc1 = cipher.encrypt(token)
    enc2 = cipher.encrypt(token)

    assert enc1.key_version == "v1"
    assert enc1.ciphertext != token
    assert enc2.ciphertext != token
    # Unique random nonce per encryption call
    assert enc1.ciphertext != enc2.ciphertext
    assert cipher.decrypt(enc1.ciphertext, enc1.key_version) == token
    assert cipher.decrypt(enc2.ciphertext, enc2.key_version) == token


def test_decrypt_fails_with_incorrect_key_or_tampered_payload():
    cipher_a = VersionedTokenCipher(keyring={"v1": os.urandom(32)}, active_version="v1")
    cipher_b = VersionedTokenCipher(keyring={"v1": os.urandom(32)}, active_version="v1")

    enc = cipher_a.encrypt("ghu_secret_payload")

    with pytest.raises(TokenDecryptionError) as exc_wrong_key:
        cipher_b.decrypt(enc.ciphertext, "v1")
    assert "ghu_secret_payload" not in str(exc_wrong_key.value)

    tampered = enc.ciphertext[:-4] + ("AAAA" if not enc.ciphertext.endswith("AAAA") else "BBBB")
    with pytest.raises(TokenDecryptionError):
        cipher_a.decrypt(tampered, "v1")


def test_key_version_compatibility_and_reencryption():
    k1 = _b64_key(11)
    k2 = _b64_key(22)

    settings_v1 = Settings(
        _env_file=None,
        GITHUB_TOKEN_ENCRYPTION_KEYS=f"v1={k1}",
        GITHUB_TOKEN_ACTIVE_KEY_VERSION="v1",
    )
    cipher_v1 = VersionedTokenCipher.from_settings(settings_v1)
    legacy_payload = cipher_v1.encrypt("ghr_rotated_token_payload")
    assert legacy_payload.key_version == "v1"

    settings_v2 = Settings(
        _env_file=None,
        GITHUB_TOKEN_ENCRYPTION_KEYS=f"v1={k1},v2={k2}",
        GITHUB_TOKEN_ACTIVE_KEY_VERSION="v2",
    )
    cipher_v2 = VersionedTokenCipher.from_settings(settings_v2)

    # Older key version remains decryptable
    assert cipher_v2.decrypt(legacy_payload.ciphertext, "v1") == "ghr_rotated_token_payload"

    # Re-encrypt transitions record cleanly to active key version v2
    rotated_payload = cipher_v2.reencrypt(legacy_payload.ciphertext, "v1")
    assert rotated_payload.key_version == "v2"
    assert cipher_v2.decrypt(rotated_payload.ciphertext, "v2") == "ghr_rotated_token_payload"


def test_missing_encryption_keys_fail_closed():
    settings = Settings(
        _env_file=None,
        GITHUB_TOKEN_ENCRYPTION_KEYS=None,
        GITHUB_TOKEN_ACTIVE_KEY_VERSION="v1",
    )
    with pytest.raises(TokenEncryptionConfigError):
        VersionedTokenCipher.from_settings(settings)
