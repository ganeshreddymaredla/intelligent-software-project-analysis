from datetime import datetime, timezone
import uuid

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.user import User
from app.repositories.repository_repository import RepositoryRepository
from app.repositories.sync_job_repository import SyncJobRepository
from app.schemas.repository import (
    ConnectedRepositorySummary,
    RepositoryDisconnectResponse,
    RepositoryListResponse,
)
from app.services.repository_authorization_service import RepositoryAuthorizationService
from app.services.repository_discovery_service import to_connected_summary
from app.services.repository_sync_service import to_sync_job_summary

logger = get_logger(__name__)


class RepositoryService:
    """User-scoped connected repository listing, inspection, and membership disconnection."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._repository_repo = RepositoryRepository(db)
        self._sync_job_repo = SyncJobRepository(db)
        self._authz = RepositoryAuthorizationService(db)

    def list_connected_repositories(self, user: User) -> RepositoryListResponse:
        """List only repositories with an active membership for user."""
        rows = self._repository_repo.list_active_memberships_for_user(user.id)
        sync_map = self._sync_job_repo.get_latest_jobs_map_for_user_repos(
            user_id=user.id,
            repository_ids=[repo.id for _, repo in rows],
        )
        items = []
        for membership, repo in rows:
            latest_job, last_success_at = sync_map.get(repo.id, (None, None))
            items.append(
                to_connected_summary(
                    repo,
                    membership,
                    latest_sync_job=to_sync_job_summary(latest_job) if latest_job else None,
                    last_synced_at=last_success_at,
                )
            )
        return RepositoryListResponse(repositories=items, total=len(items))

    def get_repository_detail(self, user: User, repository_id: uuid.UUID) -> ConnectedRepositorySummary:
        """Return repository details strictly if user holds an active membership (404 otherwise)."""
        repo, membership = self._authz.require_active_membership(
            user_id=user.id,
            repository_id=repository_id,
        )
        latest_job = self._sync_job_repo.get_latest_job_for_user(
            repository_id=repo.id,
            user_id=user.id,
        )
        last_success_at = self._sync_job_repo.get_last_successful_sync_at_for_user(
            repository_id=repo.id,
            user_id=user.id,
        )
        return to_connected_summary(
            repo,
            membership,
            latest_sync_job=to_sync_job_summary(latest_job) if latest_job else None,
            last_synced_at=last_success_at,
        )

    def disconnect_repository(
        self,
        user: User,
        repository_id: uuid.UUID,
    ) -> RepositoryDisconnectResponse:
        """Remove only user's active membership; keep canonical repo if others stay connected."""
        repo, membership = self._authz.require_active_membership(
            user_id=user.id,
            repository_id=repository_id,
        )
        now = datetime.now(timezone.utc)
        self._repository_repo.disconnect_membership(
            membership=membership,
            repository=repo,
            now=now,
        )
        self._db.commit()
        logger.info("Disconnected repository membership (user_id=%s, repository_id=%s).", user.id, repository_id)
        return RepositoryDisconnectResponse(
            message="Repository disconnected successfully.",
            repository_id=repository_id,
            status="disconnected",
            disconnected_at=now,
        )
