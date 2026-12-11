from datetime import datetime, timezone
from typing import Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.user import User, normalize_email

logger = get_logger(__name__)


class DuplicateEmailError(Exception):
    """Raised when attempting to insert a user with an already-registered email."""


class RepositoryError(Exception):
    """Raised on unexpected persistence failures without leaking database details."""


class UserRepository:
    """Repository encapsulating PostgreSQL persistence operations for User entities."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_email(self, email: str) -> Optional[User]:
        """Look up a user by normalized case-insensitive email."""
        normalized_email = normalize_email(email)
        stmt = select(User).where(func.lower(User.email) == normalized_email)
        return self._db.execute(stmt).scalar_one_or_none()

    def get_by_id(self, user_id: uuid.UUID) -> Optional[User]:
        """Look up a user by UUID primary key."""
        stmt = select(User).where(User.id == user_id)
        return self._db.execute(stmt).scalar_one_or_none()

    def create_user(
        self,
        *,
        name: str,
        email: str,
        password_hash: str,
        status: str = "active",
    ) -> User:
        """Persist a new User record and return the refreshed ORM instance."""
        user = User(
            name=name.strip(),
            email=normalize_email(email),
            password_hash=password_hash,
            status=status,
        )
        self._db.add(user)
        try:
            self._db.commit()
            self._db.refresh(user)
            return user
        except IntegrityError as exc:
            self._db.rollback()
            logger.warning("Database integrity conflict during user creation (%s).", type(exc).__name__)
            raise DuplicateEmailError("Email is already registered.") from exc
        except SQLAlchemyError as exc:
            self._db.rollback()
            logger.error("Unexpected database error during user creation (%s).", type(exc).__name__)
            raise RepositoryError("Failed to create user record.") from exc

    def update_last_login(
        self,
        user: User,
        login_time: Optional[datetime] = None,
    ) -> User:
        """Update the user's last_login_at timestamp and persist the change."""
        user.last_login_at = login_time or datetime.now(timezone.utc)
        try:
            self._db.commit()
            self._db.refresh(user)
            return user
        except SQLAlchemyError as exc:
            self._db.rollback()
            logger.error("Unexpected database error updating last_login_at (%s).", type(exc).__name__)
            raise RepositoryError("Failed to update user login timestamp.") from exc
