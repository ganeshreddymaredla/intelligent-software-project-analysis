import secrets
from urllib.parse import urlsplit

from fastapi import Depends, Request, Response

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException

SAFE_HTTP_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class CSRFValidationError(AppException):
    """Raised when CSRF token or origin validation fails."""

    def __init__(self, message: str = "CSRF validation failed.") -> None:
        super().__init__(message=message, status_code=403)


def generate_csrf_token() -> str:
    """Generate a cryptographically random URL-safe CSRF token."""
    return secrets.token_urlsafe(32)


def set_csrf_cookie(response: Response, token: str, settings: Settings) -> None:
    """Set the non-HttpOnly CSRF cookie aligned with application security settings."""
    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=token,
        max_age=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path=settings.CSRF_COOKIE_PATH,
        secure=settings.auth_cookie_secure,
        httponly=False,
        samesite=settings.AUTH_COOKIE_SAMESITE,
    )


def clear_csrf_cookie(response: Response, settings: Settings) -> None:
    """Clear the CSRF cookie using matching path and security attributes."""
    response.delete_cookie(
        key=settings.CSRF_COOKIE_NAME,
        path=settings.CSRF_COOKIE_PATH,
        secure=settings.auth_cookie_secure,
        httponly=False,
        samesite=settings.AUTH_COOKIE_SAMESITE,
    )


def _extract_origin_from_referer(referer: str) -> str:
    parsed = urlsplit(referer.strip())
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")


def validate_request_origin(request: Request, settings: Settings) -> None:
    """Validate Origin (or Referer fallback) against configured trusted frontend origins."""
    trusted_origins = set(settings.cors_origins)
    origin = request.headers.get("origin")
    if origin is not None:
        normalized_origin = origin.strip().rstrip("/")
        if normalized_origin not in trusted_origins:
            raise CSRFValidationError("Untrusted request origin.")
        return

    referer = request.headers.get("referer")
    if referer is not None:
        referer_origin = _extract_origin_from_referer(referer)
        if not referer_origin or referer_origin not in trusted_origins:
            raise CSRFValidationError("Untrusted request origin.")


def require_csrf(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """Enforce Origin and double-submit CSRF validation on state-changing requests."""
    if request.method.upper() in SAFE_HTTP_METHODS:
        return

    validate_request_origin(request, settings)

    csrf_cookie = request.cookies.get(settings.CSRF_COOKIE_NAME)
    csrf_header = request.headers.get(settings.CSRF_HEADER_NAME)

    if not csrf_cookie or not csrf_header:
        raise CSRFValidationError("Missing CSRF token.")

    if not secrets.compare_digest(csrf_cookie, csrf_header):
        raise CSRFValidationError("Invalid CSRF token.")
