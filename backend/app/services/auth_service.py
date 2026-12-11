import uuid

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password, verify_password
from app.models.user import User, normalize_email
from app.repositories.user_repository import DuplicateEmailError, RepositoryError, UserRepository
from app.schemas.auth import LoginRequest, RegisterRequest

logger = get_logger(__name__)

# Precomputed once at startup for constant-time dummy verification when an email is unknown.
_DUMMY_PASSWORD_HASH = hash_password("timing-parity-dummy-password-placeholder")


class EmailAlreadyExistsException(AppException):
    """Raised when registration attempts to reuse an existing email address."""

    def __init__(self) -> None:
        super().__init__(
            message="An account with this email already exists.",
            status_code=409,
        )


class InvalidCredentialsException(AppException):
    """Raised on failed authentication without revealing which credential failed."""

    def __init__(self) -> None:
        super().__init__(
            message="Invalid email or password.",
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )


class InactiveAccountException(AppException):
    """Raised when an authenticated account is inactive or suspended."""

    def __init__(self) -> None:
        super().__init__(
            message="Account is unavailable.",
            status_code=403,
        )


class AuthService:
    """Service layer encapsulating registration, authentication, and user identity rules."""

    def __init__(self, user_repository: UserRepository, settings: Settings) -> None:
        self._user_repository = user_repository
        self._settings = settings

    def register_user(self, payload: RegisterRequest) -> tuple[User, str]:
        """Register a new active user, hash password with Argon2id, and issue an access token."""
        normalized_email = normalize_email(payload.email)
        existing_user = self._user_repository.get_by_email(normalized_email)
        if existing_user is not None:
            raise EmailAlreadyExistsException()

        password_hash = hash_password(payload.password)
        try:
            user = self._user_repository.create_user(
                name=payload.name,
                email=normalized_email,
                password_hash=password_hash,
                status="active",
            )
        except DuplicateEmailError as exc:
            raise EmailAlreadyExistsException() from exc
        except RepositoryError as exc:
            raise AppException("Failed to register user.", status_code=500) from exc

        access_token = create_access_token(subject=user.id, settings=self._settings)
        logger.info("Registered new user account (id=%s).", user.id)
        return user, access_token

    def authenticate_user(self, payload: LoginRequest) -> tuple[User, str]:
        """Authenticate credentials, enforce active status, update last_login_at, and issue JWT."""
        normalized_email = normalize_email(payload.email)
        user = self._user_repository.get_by_email(normalized_email)

        if user is None:
            # Perform dummy verification to mitigate timing-based account enumeration.
            verify_password(payload.password, _DUMMY_PASSWORD_HASH)
            raise InvalidCredentialsException()

        if not verify_password(payload.password, user.password_hash):
            raise InvalidCredentialsException()

        if user.status != "active":
            logger.warning("Blocked login for non-active user (id=%s).", user.id)
            raise InactiveAccountException()

        updated_user = self.update_last_login(user)
        access_token = create_access_token(subject=updated_user.id, settings=self._settings)
        logger.info("User authenticated successfully (id=%s).", updated_user.id)
        return updated_user, access_token

    def get_current_user(self, user_id: uuid.UUID) -> User:
        """Retrieve an authenticated user by UUID and verify active account status."""
        user = self._user_repository.get_by_id(user_id)
        if user is None:
            raise InvalidCredentialsException()
        if user.status != "active":
            raise InactiveAccountException()
        return user

    def update_last_login(self, user: User) -> User:
        """Persist updated last_login_at timestamp for an authenticated user."""
        try:
            return self._user_repository.update_last_login(user)
        except RepositoryError as exc:
            raise AppException("Failed to update user login timestamp.", status_code=500) from exc
