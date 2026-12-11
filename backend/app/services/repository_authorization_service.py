import uuid

from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.models.repository import Repository, RepositoryMembership
from app.repositories.repository_repository import RepositoryRepository


class RepositoryNotFoundException(AppException):
    """Uniform 404 raised when a repository does not exist or is not accessible to the user."""

    def __init__(self) -> None:
        super().__init__(message="Repository not found.", status_code=404)


class RepositoryAuthorizationService:
    """Centralized authorization boundary enforcing strict per-user repository membership."""

    def __init__(self, db: Session) -> None:
        self._repository = RepositoryRepository(db)

    def require_active_membership(
        self,
        *,
        user_id: uuid.UUID,
        repository_id: uuid.UUID,
    ) -> tuple[Repository, RepositoryMembership]:
        """Verify user_id holds an active membership for repository_id or fail closed with 404."""
        result = self._repository.get_active_membership_for_user_and_repo(user_id, repository_id)
        if result is None:
            raise RepositoryNotFoundException()
        membership, repository = result
        return repository, membership
