import uuid
from datetime import datetime, timedelta, timezone

import jwt as pyjwt
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.security.jwt import (
    ExpiredTokenError,
    InvalidTokenError,
    JWTConfigurationError,
    create_access_token,
    decode_access_token,
)

TEST_JWT_SECRET = "test-only-256-bit-secret-key-at-least-32-bytes-long!"


def _make_settings(
    secret: str | None = TEST_JWT_SECRET,
    expire_minutes: int = 30,
) -> Settings:
    return Settings(
        _env_file=None,
        JWT_SECRET=secret,
        JWT_ALGORITHM="HS256",
        JWT_ACCESS_TOKEN_EXPIRE_MINUTES=expire_minutes,
    )


def test_create_and_decode_access_token_succeeds():
    """Verify valid HS256 token creation, decoding, subject, type, and required claims."""
    settings = _make_settings()
    user_id = uuid.uuid4()

    token = create_access_token(subject=user_id, settings=settings)
    payload = decode_access_token(token, settings=settings)

    assert payload["sub"] == str(user_id)
    assert payload["type"] == "access"
    assert isinstance(payload["iat"], int)
    assert isinstance(payload["exp"], int)
    assert payload["exp"] > payload["iat"]
    assert uuid.UUID(payload["jti"])


def test_expired_token_is_rejected():
    """Verify expired access tokens raise ExpiredTokenError deterministically without sleeping."""
    settings = _make_settings()
    user_id = uuid.uuid4()

    expired_token = create_access_token(
        subject=user_id,
        settings=settings,
        expires_delta=timedelta(seconds=-5),
    )
    with pytest.raises(ExpiredTokenError):
        decode_access_token(expired_token, settings=settings)


def test_invalid_or_malformed_token_is_rejected():
    """Verify tampered, malformed, and empty tokens raise InvalidTokenError."""
    settings = _make_settings()
    valid_token = create_access_token(subject=uuid.uuid4(), settings=settings)

    tampered_token = valid_token[:-4] + ("AAAA" if not valid_token.endswith("AAAA") else "BBBB")
    with pytest.raises(InvalidTokenError):
        decode_access_token(tampered_token, settings=settings)

    with pytest.raises(InvalidTokenError):
        decode_access_token("not.a.valid.jwt", settings=settings)

    with pytest.raises(InvalidTokenError):
        decode_access_token("", settings=settings)


def test_wrong_signing_secret_is_rejected():
    """Verify tokens signed with a different secret fail verification."""
    issuer_settings = _make_settings(secret="issuer-secret-key-minimum-32-bytes-0001")
    verifier_settings = _make_settings(secret="verifier-secret-key-minimum-32-bytes-0002")

    token = create_access_token(subject=uuid.uuid4(), settings=issuer_settings)
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, settings=verifier_settings)


def test_wrong_and_none_algorithms_are_rejected():
    """Verify alg=none, HS512 tokens, and non-HS256 settings are strictly rejected."""
    settings = _make_settings()
    now = datetime.now(timezone.utc)
    claims = {
        "sub": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=10)).timestamp()),
        "jti": str(uuid.uuid4()),
        "type": "access",
    }

    none_token = pyjwt.encode(claims, key=None, algorithm="none")
    with pytest.raises(InvalidTokenError):
        decode_access_token(none_token, settings=settings)

    hs512_token = pyjwt.encode(
        claims,
        key="hs512-secret-key-minimum-64-bytes-for-testing-algorithm-rejection-0001",
        algorithm="HS512",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(hs512_token, settings=settings)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, JWT_SECRET=TEST_JWT_SECRET, JWT_ALGORITHM="RS256")


def test_missing_required_claim_or_wrong_token_type_is_rejected():
    """Verify tokens missing required claims or carrying wrong token type are rejected."""
    settings = _make_settings()
    now = datetime.now(timezone.utc)

    missing_jti = pyjwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "type": "access",
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(missing_jti, settings=settings)

    wrong_type = pyjwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "jti": str(uuid.uuid4()),
            "type": "refresh",
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(wrong_type, settings=settings)


def test_missing_or_weak_jwt_secret_fails_closed():
    """Verify missing or under-256-bit JWT_SECRET raises JWTConfigurationError."""
    missing_secret = _make_settings(secret=None)
    with pytest.raises(JWTConfigurationError):
        create_access_token(subject=uuid.uuid4(), settings=missing_secret)

    weak_secret = _make_settings(secret="too-short-secret")
    with pytest.raises(JWTConfigurationError):
        create_access_token(subject=uuid.uuid4(), settings=weak_secret)

    with pytest.raises(JWTConfigurationError):
        decode_access_token("eyJhbGciOiJIUzI1NiJ9.e30.abc", settings=weak_secret)
