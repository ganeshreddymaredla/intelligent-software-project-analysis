from fastapi import Response

from app.core.config import Settings


def set_auth_cookie(response: Response, access_token: str, settings: Settings) -> None:
    """Attach the signed JWT access token inside a hardened HttpOnly cookie."""
    response.set_cookie(
        key=settings.AUTH_COOKIE_NAME,
        value=access_token,
        max_age=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path=settings.AUTH_COOKIE_PATH,
        secure=settings.auth_cookie_secure,
        httponly=True,
        samesite=settings.AUTH_COOKIE_SAMESITE,
    )


def clear_auth_cookie(response: Response, settings: Settings) -> None:
    """Clear the authentication cookie using matching path and security attributes."""
    response.delete_cookie(
        key=settings.AUTH_COOKIE_NAME,
        path=settings.AUTH_COOKIE_PATH,
        secure=settings.auth_cookie_secure,
        httponly=True,
        samesite=settings.AUTH_COOKIE_SAMESITE,
    )


def apply_no_store_headers(response: Response) -> None:
    """Prevent browsers and proxies from caching sensitive authentication responses."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
