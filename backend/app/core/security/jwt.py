import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import jwt

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException

ALLOWED_JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_TYPE = "access"


class TokenError(AppException):
    """Base exception for JWT creation and validation errors."""

    def __init__(self, message: str = "Invalid authentication token.", status_code: int = 401) -> None:
        super().__init__(message=message, status_code=status_code)


class ExpiredTokenError(TokenError):
    """Raised when an access token has expired."""

    def __init__(self, message: str = "Access token has expired.") -> None:
        super().__init__(message=message, status_code=401)


class InvalidTokenError(TokenError):
    """Raised when an access token is malformed, unsigned, or fails verification."""

    def __init__(self, message: str = "Invalid access token.") -> None:
        super().__init__(message=message, status_code=401)


class JWTConfigurationError(TokenError):
    """Raised when JWT signing configuration is missing or weak."""

    def __init__(self, message: str = "JWT signing configuration is invalid.") -> None:
        super().__init__(message=message, status_code=500)


def _resolve_jwt_secret(settings: Optional[Settings] = None) -> str:
    resolved_settings = settings or get_settings()
    if resolved_settings.JWT_ALGORITHM != ALLOWED_JWT_ALGORITHM:
        raise JWTConfigurationError("Unsupported JWT algorithm configuration.")
    try:
        return resolved_settings.require_jwt_secret()
    except ValueError as exc:
        raise JWTConfigurationError(str(exc)) from exc


def create_access_token(
    subject: str | uuid.UUID,
    settings: Optional[Settings] = None,
    expires_delta: Optional[timedelta] = None,
    additional_claims: Optional[dict[str, Any]] = None,
) -> str:
    """Create a signed HS256 JWT access token for a user UUID subject."""
    if subject is None or not str(subject).strip():
        raise InvalidTokenError("Token subject must not be empty.")

    try:
        subject_uuid = str(uuid.UUID(str(subject)))
    except ValueError as exc:
        raise InvalidTokenError("Token subject must be a valid UUID.") from exc

    resolved_settings = settings or get_settings()
    secret = _resolve_jwt_secret(resolved_settings)

    now = datetime.now(timezone.utc)
    lifetime = (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=resolved_settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    expire_at = now + lifetime

    payload: dict[str, Any] = {}
    if additional_claims:
        for key, value in additional_claims.items():
            if key not in {"sub", "iat", "exp", "jti", "type"}:
                payload[key] = value

    payload.update(
        {
            "sub": subject_uuid,
            "iat": int(now.timestamp()),
            "exp": int(expire_at.timestamp()),
            "jti": str(uuid.uuid4()),
            "type": ACCESS_TOKEN_TYPE,
        }
    )

    return jwt.encode(payload, secret, algorithm=ALLOWED_JWT_ALGORITHM)


def decode_access_token(
    token: str,
    settings: Optional[Settings] = None,
) -> dict[str, Any]:
    """Decode and strictly verify an HS256 JWT access token."""
    if not isinstance(token, str) or not token.strip():
        raise InvalidTokenError("Access token must be a non-empty string.")

    resolved_settings = settings or get_settings()
    secret = _resolve_jwt_secret(resolved_settings)

    try:
        unverified_header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Malformed access token header.") from exc

    if unverified_header.get("alg") != ALLOWED_JWT_ALGORITHM:
        raise InvalidTokenError("Unsupported or missing JWT signing algorithm.")

    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALLOWED_JWT_ALGORITHM],
            options={
                "require": ["sub", "iat", "exp", "jti", "type"],
                "verify_signature": True,
                "verify_exp": True,
                "verify_iat": True,
            },
        )
    except jwt.ExpiredSignatureError as exc:
        raise ExpiredTokenError("Access token has expired.") from exc
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Invalid access token.") from exc

    if payload.get("type") != ACCESS_TOKEN_TYPE:
        raise InvalidTokenError("Invalid access token type.")

    try:
        uuid.UUID(str(payload["sub"]))
    except (KeyError, ValueError, TypeError) as exc:
        raise InvalidTokenError("Invalid access token subject.") from exc

    jti = payload.get("jti")
    if not isinstance(jti, str) or not jti.strip():
        raise InvalidTokenError("Invalid access token identifier.")

    return payload
