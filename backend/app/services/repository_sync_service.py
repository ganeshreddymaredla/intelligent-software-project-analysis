from datetime import datetime, timezone
from typing import Optional
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.models.repository import RepositoryInstallation
from app.models.sync import ALLOWED_ARTIFACT_TYPES, RepositorySyncJob
from app.models.user import User
from app.repositories.github_repository import GitHubRepository
from app.repositories.sync_job_repository import SyncJobAlreadyActiveError, SyncJobRepository
from app.schemas.sync import (
    RepositorySyncJobListResponse,
    RepositorySyncStatusResponse,
    SyncArtifactStatusSummary,
    SyncJobSummary,
    SyncTriggerRequest,
)
from app.services.github_token_service import (
    GitHubNotConnectedError,
    GitHubReauthorizationRequiredError,
)
from app.services.repository_authorization_service import RepositoryAuthorizationService

logger = get_logger(__name__)


class SyncJobConflictError(AppException):
    """Raised when attempting to enqueue a duplicate sync job while one is already active."""

    def __init__(self, message: str = "A synchronization job is already active for this repository.") -> None:
        super().__init__(message=message, status_code=409)


class SyncJobNotFoundError(AppException):
    """Uniform 404 raised when a sync job does not exist or belongs to another user/repository."""

    def __init__(self) -> None:
        super().__init__(message="Synchronization job not found.", status_code=404)


def to_sync_job_summary(job: RepositorySyncJob) -> SyncJobSummary:
    """Convert ORM job record into user-safe API schema without worker lease or internal secrets."""
    return SyncJobSummary(
        id=job.id,
        repository_id=job.repository_id,
        job_type=job.job_type,
        status=job.status,
        requested_artifacts=list(job.requested_artifacts or ALLOWED_ARTIFACT_TYPES),
        current_stage=job.current_stage,
        stages_total=job.stages_total,
        stages_completed=job.stages_completed,
        progress_percent=job.progress_percent,
        items_processed=job.items_processed,
        history_window_days=job.history_window_days,
        history_max_records=job.history_max_records,
        retry_count=job.retry_count,
        max_retries=job.max_retries,
        next_retry_at=job.next_retry_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
        last_heartbeat_at=job.last_heartbeat_at,
        error_code=job.error_code,
        error_summary=job.error_summary,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


class RepositorySyncService:
    """User-isolated synchronization job enqueue and status inspection service."""

    def __init__(self, *, db: Session, settings: Settings) -> None:
        self._db = db
        self._settings = settings
        self._authz = RepositoryAuthorizationService(db)
        self._github_repo = GitHubRepository(db)
        self._job_repo = SyncJobRepository(db)

    def enqueue_sync_job(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        payload: Optional[SyncTriggerRequest] = None,
    ) -> SyncJobSummary:
        """Validate active membership + GitHub authorization and enqueue a pending sync job."""
        repo, membership = self._authz.require_active_membership(
            user_id=user.id,
            repository_id=repository_id,
        )

        connection = self._github_repo.get_linked_connection_for_user(user.id)
        if connection is None:
            raise GitHubNotConnectedError("An active GitHub connection is required to synchronize repositories.")
        if connection.status == "reauth_required":
            raise GitHubReauthorizationRequiredError()

        if membership.installation_id is None:
            raise AppException(
                "Repository is missing an active GitHub App installation association. Please reconnect it.",
                status_code=412,
            )

        installation = self._db.execute(
            select(RepositoryInstallation).where(RepositoryInstallation.id == membership.installation_id)
        ).scalar_one_or_none()
        if installation is None or installation.status != "active":
            raise AppException(
                "The GitHub App installation for this repository is suspended or unavailable.",
                status_code=403,
            )

        existing_active = self._job_repo.get_active_job_for_repository(repo.id)
        if existing_active is not None:
            raise SyncJobConflictError()

        req = payload or SyncTriggerRequest()
        requested_artifacts = list(req.artifacts) if req.artifacts else list(ALLOWED_ARTIFACT_TYPES)
        now = datetime.now(timezone.utc)

        try:
            job = self._job_repo.enqueue_job(
                repository_id=repo.id,
                initiating_user_id=user.id,
                github_connection_id=connection.id,
                installation_id=installation.id,
                job_type=req.job_type,
                requested_artifacts=requested_artifacts,
                history_window_days=int(self._settings.SYNC_HISTORY_LOOKBACK_DAYS),
                history_max_records=int(self._settings.SYNC_HISTORY_MAX_RECORDS_PER_ARTIFACT),
                max_retries=int(self._settings.SYNC_JOB_MAX_RETRIES),
                now=now,
            )
            self._db.commit()
            self._db.refresh(job)
        except SyncJobAlreadyActiveError as exc:
            raise SyncJobConflictError() from exc

        logger.info(
            "Enqueued repository sync job cleanly (job_id=%s, repository_id=%s, user_id=%s, job_type=%s).",
            job.id,
            repo.id,
            user.id,
            job.job_type,
        )
        return to_sync_job_summary(job)

    def get_sync_status(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
    ) -> RepositorySyncStatusResponse:
        """Return caller-scoped latest synchronization status and per-artifact summary."""
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)

        latest_job = self._job_repo.get_latest_job_for_user(repository_id=repo.id, user_id=user.id)
        last_success_at = self._job_repo.get_last_successful_sync_at_for_user(
            repository_id=repo.id,
            user_id=user.id,
        )
        artifact_rows = self._job_repo.list_artifact_statuses_for_user(
            repository_id=repo.id,
            user_id=user.id,
        )

        active_job = (
            to_sync_job_summary(latest_job)
            if latest_job is not None and latest_job.status in {"pending", "running"}
            else None
        )
        latest_summary = to_sync_job_summary(latest_job) if latest_job is not None else None
        sync_status = latest_job.status if latest_job is not None else "idle"

        return RepositorySyncStatusResponse(
            repository_id=repo.id,
            sync_status=sync_status,
            last_successful_sync_at=last_success_at,
            active_job=active_job,
            latest_job=latest_summary,
            artifact_statuses=[
                SyncArtifactStatusSummary(
                    artifact_type=row.artifact_type,
                    status=row.status,
                    items_synced=row.items_synced,
                    last_started_at=row.last_started_at,
                    last_completed_at=row.last_completed_at,
                    last_success_at=row.last_success_at,
                    error_code=row.error_code,
                    error_summary=row.error_summary,
                )
                for row in artifact_rows
            ],
        )

    def list_sync_jobs(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        page: int = 1,
        per_page: int = 20,
    ) -> RepositorySyncJobListResponse:
        """Return paginated sync job history strictly scoped to caller and repository."""
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)
        jobs, total = self._job_repo.list_jobs_for_user(
            repository_id=repo.id,
            user_id=user.id,
            page=page,
            per_page=per_page,
        )
        has_next = (page * per_page) < total
        return RepositorySyncJobListResponse(
            repository_id=repo.id,
            jobs=[to_sync_job_summary(job) for job in jobs],
            total=total,
            page=page,
            per_page=per_page,
            has_next=has_next,
        )

    def get_sync_job_detail(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        job_id: uuid.UUID,
    ) -> SyncJobSummary:
        """Return sync job details strictly if caller owns both repository membership and job."""
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)
        job = self._job_repo.get_job_for_user(
            repository_id=repo.id,
            job_id=job_id,
            user_id=user.id,
        )
        if job is None:
            raise SyncJobNotFoundError()
        return to_sync_job_summary(job)
