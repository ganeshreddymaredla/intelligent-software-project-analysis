import uuid

from fastapi import Depends
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_active_user
from app.database.session import get_db
from app.models.repository import Repository, RepositoryMembership
from app.models.user import User
from app.services.repository_authorization_service import RepositoryAuthorizationService


def require_repository_membership(
    repository_id: uuid.UUID,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> tuple[Repository, RepositoryMembership]:
    """Central dependency enforcing active per-user membership before accessing any repository resource."""
    return RepositoryAuthorizationService(db).require_active_membership(
        user_id=current_user.id,
        repository_id=repository_id,
    )
