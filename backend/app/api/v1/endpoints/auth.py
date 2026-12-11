from fastapi import APIRouter, Depends, Response, status

from app.api.dependencies.auth import get_auth_service, get_current_active_user
from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limit_login, rate_limit_register
from app.core.security.cookies import apply_no_store_headers, clear_auth_cookie, set_auth_cookie
from app.core.security.csrf import (
    clear_csrf_cookie,
    generate_csrf_token,
    require_csrf,
    set_csrf_cookie,
)
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    CSRFTokenResponse,
    LoginRequest,
    LogoutResponse,
    RegisterRequest,
)
from app.schemas.user import UserResponse
from app.services.auth_service import AuthService

router = APIRouter()


@router.get(
    "/csrf",
    response_model=CSRFTokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Bootstrap CSRF protection token",
    description=(
        "Generates a cryptographically random CSRF token, sets a non-HttpOnly CSRF cookie, "
        "and returns the token in JSON. Clients must send this value in the X-CSRF-Token "
        "header for POST /auth/register, POST /auth/login, and POST /auth/logout."
    ),
)
def get_csrf_token(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> CSRFTokenResponse:
    """Issue a CSRF double-submit token and cookie without authenticating a user."""
    token = generate_csrf_token()
    set_csrf_cookie(response, token, settings)
    apply_no_store_headers(response)
    return CSRFTokenResponse(csrf_token=token)


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf), Depends(rate_limit_register)],
    summary="Register a new user account",
    description=(
        "Creates an active user account using Argon2id password hashing, issues an HS256 JWT "
        "inside an HttpOnly cookie, and returns safe user details. Requires a valid X-CSRF-Token "
        "header matching the CSRF cookie and is rate-limited per client IP."
    ),
    responses={
        403: {"description": "Missing/invalid CSRF token or untrusted Origin."},
        409: {"description": "Email address is already registered."},
        422: {"description": "Request validation failed (e.g., password mismatch or invalid email)."},
        429: {"description": "Too many registration attempts; see Retry-After header."},
    },
)
def register(
    payload: RegisterRequest,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    """Register a new active user and set an HttpOnly authentication cookie."""
    user, access_token = auth_service.register_user(payload)
    set_auth_cookie(response, access_token, settings)
    apply_no_store_headers(response)
    return AuthResponse(
        message="Registration successful.",
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/login",
    response_model=AuthResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_csrf), Depends(rate_limit_login)],
    summary="Authenticate user and start cookie session",
    description=(
        "Validates normalized email and Argon2id password hash, checks active account status, "
        "updates last_login_at, and sets an HttpOnly HS256 JWT cookie. Requires X-CSRF-Token "
        "header matching the CSRF cookie and is rate-limited per client IP."
    ),
    responses={
        401: {"description": "Invalid email or password."},
        403: {"description": "Account unavailable or CSRF/Origin validation failed."},
        429: {"description": "Too many login attempts; see Retry-After header."},
    },
)
def login(
    payload: LoginRequest,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    """Authenticate an active user and deliver the JWT in an HttpOnly cookie."""
    user, access_token = auth_service.authenticate_user(payload)
    set_auth_cookie(response, access_token, settings)
    apply_no_store_headers(response)
    return AuthResponse(
        message="Login successful.",
        user=UserResponse.model_validate(user),
    )


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Get current authenticated user",
    description=(
        "Validates the HttpOnly authentication cookie, verifies the HS256 JWT, confirms the user "
        "exists and is active in PostgreSQL, and returns public-safe user metadata."
    ),
    responses={
        401: {"description": "Missing, expired, or invalid authentication cookie."},
        403: {"description": "Authenticated account is inactive or suspended."},
    },
)
def read_current_user(
    response: Response,
    current_user: User = Depends(get_current_active_user),
) -> UserResponse:
    """Return the currently authenticated active user's safe profile details."""
    apply_no_store_headers(response)
    return UserResponse.model_validate(current_user)


@router.post(
    "/logout",
    response_model=LogoutResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_csrf)],
    summary="Log out current session",
    description=(
        "Clears both the HttpOnly authentication cookie and the CSRF cookie using matching cookie "
        "attributes. Requires a valid X-CSRF-Token header matching the CSRF cookie."
    ),
    responses={
        403: {"description": "Missing/invalid CSRF token or untrusted Origin."},
    },
)
def logout(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> LogoutResponse:
    """Clear authentication and CSRF cookies to end the session."""
    clear_auth_cookie(response, settings)
    clear_csrf_cookie(response, settings)
    apply_no_store_headers(response)
    return LogoutResponse(message="Logged out successfully.")
