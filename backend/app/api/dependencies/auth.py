import uuid

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security.jwt import JWTConfigurationError, TokenError, decode_access_token
from app.database.session import get_db
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService, InvalidCredentialsException


def get_auth_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthService:
    """Construct an AuthService wired to the scoped request database session."""
    return AuthService(
        user_repository=UserRepository(db),
        settings=settings,
    )


def get_current_active_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    """Authenticate request from HttpOnly JWT cookie and return the active User."""
    token = request.cookies.get(settings.AUTH_COOKIE_NAME)
    if not token:
        raise InvalidCredentialsException()

    try:
        payload = decode_access_token(token, settings=settings)
        user_id = uuid.UUID(str(payload["sub"]))
    except JWTConfigurationError:
        raise
    except (TokenError, KeyError, ValueError) as exc:
        raise InvalidCredentialsException() from exc

    auth_service = AuthService(
        user_repository=UserRepository(db),
        settings=settings,
    )
    return auth_service.get_current_user(user_id)
