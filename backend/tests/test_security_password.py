import pytest

from app.core.security.password import hash_password, verify_password


def test_hash_password_produces_argon2id_salted_hashes():
    """Verify Argon2id hashing generates distinct hashes per call and differs from plaintext."""
    plain = "Correct-Horse-Battery-Staple!99"
    hash_one = hash_password(plain)
    hash_two = hash_password(plain)

    assert hash_one != plain
    assert hash_two != plain
    assert hash_one.startswith("$argon2id$")
    assert hash_two.startswith("$argon2id$")
    assert hash_one != hash_two


def test_verify_password_succeeds_for_match_and_fails_for_mismatch():
    """Verify password verification succeeds for matching password and fails otherwise."""
    plain = "S3cure!Pass#2026"
    stored_hash = hash_password(plain)

    assert verify_password(plain, stored_hash) is True
    assert verify_password("WrongPassword", stored_hash) is False
    assert verify_password("", stored_hash) is False


def test_verify_password_handles_invalid_hashes_safely():
    """Verify malformed or empty hashes return False without raising exceptions."""
    assert verify_password("some-password", "") is False
    assert verify_password("some-password", "not-a-valid-argon2-hash") is False
    assert verify_password("some-password", "$2b$12$invalidformat") is False
    assert verify_password("some-password", None) is False  # type: ignore[arg-type]


def test_hash_password_rejects_empty_input():
    """Verify hash_password rejects empty or non-string inputs."""
    with pytest.raises(ValueError):
        hash_password("")
