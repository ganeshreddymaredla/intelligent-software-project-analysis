from datetime import datetime, timedelta, timezone
from typing import Callable, Optional, TypeVar
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.integrations.github.crypto import TokenEncryptionError
from app.integrations.github.oauth_client import GitHubOAuthClient, GitHubProviderError
from app.integrations.github.repository_client import (
    GitHubPermissionError,
    GitHubRateLimitError,
    GitHubRepositoryClient,
    GitHubResourceNotFoundError,
    GitHubUnauthorizedTokenError,
)
from app.integrations.github.sync_client import (
    GitHubArtifactSyncClient,
    InstallationTokenGrant,
)
from app.models.github import GitHubConnection
from app.models.repository import Repository, RepositoryInstallation, RepositoryMembership
from app.models.sync import ALLOWED_ARTIFACT_TYPES, RepositorySyncJob
from app.models.user import User
from app.repositories.github_repository import GitHubRepository
from app.repositories.repository_repository import RepositoryRepository
from app.repositories.sync_artifact_repository import SyncArtifactRepository
from app.repositories.sync_job_repository import SyncJobRepository
from app.services.github_token_service import (
    GitHubNotConnectedError,
    GitHubReauthorizationRequiredError,
    GitHubTokenService,
)

logger = get_logger(__name__)
T = TypeVar("T")


class AuthorizationRevokedDuringSyncError(Exception):
    """Raised when user, GitHub connection, membership, or installation access is revoked."""


class WorkerLeaseLostError(Exception):
    """Raised when another worker reclaimed or cancelled the active job lease."""


class TransientSyncError(Exception):
    """Raised for rate limits, timeouts, and transient 5xx errors eligible for backoff retry."""

    def __init__(self, code: str, safe_message: str, retry_delay_seconds: Optional[int] = None) -> None:
        self.code = code
        self.safe_message = safe_message
        self.retry_delay_seconds = retry_delay_seconds
        super().__init__(safe_message)


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _compute_backoff_seconds(settings: Settings, retry_count: int) -> int:
    base = max(1, int(settings.SYNC_RETRY_BASE_DELAY_SECONDS))
    cap = max(base, int(settings.SYNC_RETRY_MAX_DELAY_SECONDS))
    return min(cap, base * (2 ** max(0, retry_count)))


class _JobCredentialProvider:
    """Resolves ephemeral GitHub credentials in memory (installation token preferred when configured)."""

    def __init__(
        self,
        *,
        user_id: uuid.UUID,
        repo: Repository,
        installation: Optional[RepositoryInstallation],
        settings: Settings,
        token_service: GitHubTokenService,
        sync_client: GitHubArtifactSyncClient,
    ) -> None:
        self._user_id = user_id
        self._repo = repo
        self._installation = installation
        self._settings = settings
        self._token_service = token_service
        self._sync_client = sync_client
        self._cached_installation_grant: Optional[InstallationTokenGrant] = None

    def get_sync_token(self, *, force_refresh: bool = False) -> str:
        """Return repository-scoped installation token when configured, else user access token."""
        if (
            self._settings.has_github_app_signing_credentials
            and self._installation is not None
        ):
            now = datetime.now(timezone.utc)
            grant = self._cached_installation_grant
            if (
                not force_refresh
                and grant is not None
                and (grant.expires_at is None or grant.expires_at > now + timedelta(seconds=60))
            ):
                return grant.token

            grant = self._sync_client.create_installation_access_token(
                github_installation_id=self._installation.github_installation_id,
                github_repo_ids=[self._repo.github_repo_id],
            )
            self._cached_installation_grant = grant
            return grant.token

        if force_refresh:
            refreshed = self._token_service.refresh_connection_for_user(self._user_id, force=True)
            return self._token_service.get_valid_access_token(refreshed.user_id)
        return self._token_service.get_valid_access_token(self._user_id)


class SyncWorkerService:
    """Executes persistent GitHub repository sync jobs outside HTTP request handling."""

    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        repo_client: Optional[GitHubRepositoryClient] = None,
        sync_client: Optional[GitHubArtifactSyncClient] = None,
        oauth_client: Optional[GitHubOAuthClient] = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._oauth_client = oauth_client or GitHubOAuthClient(settings=settings)
        self._repo_client = repo_client or GitHubRepositoryClient(settings=settings)
        self._sync_client = sync_client or GitHubArtifactSyncClient(settings=settings)
        self._github_repo = GitHubRepository(db)
        self._repo_repo = RepositoryRepository(db)
        self._job_repo = SyncJobRepository(db)
        self._artifact_repo = SyncArtifactRepository(db)
        self._token_service = GitHubTokenService(
            db=db,
            repository=self._github_repo,
            oauth_client=self._oauth_client,
            settings=settings,
        )

    def recover_stale_jobs(self, *, now: Optional[datetime] = None) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
        current = now or datetime.now(timezone.utc)
        stale_before = current - timedelta(seconds=int(self._settings.SYNC_JOB_STALE_TIMEOUT_SECONDS))
        return self._job_repo.recover_stale_jobs(stale_before=stale_before, now=current)

    def process_next_pending_job(self, *, worker_id: str) -> Optional[RepositorySyncJob]:
        """Recover stale leases, claim one pending job atomically, and execute it."""
        now = datetime.now(timezone.utc)
        self.recover_stale_jobs(now=now)
        job = self._job_repo.claim_next_pending_job(worker_id=worker_id, now=now)
        if job is None:
            return None
        return self.execute_claimed_job(job)

    def _verify_db_authorization(
        self,
        job: RepositorySyncJob,
    ) -> tuple[User, Repository, RepositoryMembership, GitHubConnection, Optional[RepositoryInstallation]]:
        if job.initiating_user_id is None:
            raise AuthorizationRevokedDuringSyncError("Initiating user reference no longer exists.")

        user = self._db.execute(select(User).where(User.id == job.initiating_user_id)).scalar_one_or_none()
        if user is None or user.status != "active":
            raise AuthorizationRevokedDuringSyncError("Initiating user account is inactive or missing.")

        conn = self._github_repo.get_linked_connection_for_user(user.id)
        if conn is None or conn.status != "active":
            raise AuthorizationRevokedDuringSyncError("GitHub account authorization is missing or disconnected.")
        if job.github_connection_id is not None and conn.id != job.github_connection_id:
            raise AuthorizationRevokedDuringSyncError("Original GitHub connection is no longer active.")

        membership_pair = self._repo_repo.get_active_membership_for_user_and_repo(user.id, job.repository_id)
        if membership_pair is None:
            raise AuthorizationRevokedDuringSyncError("Repository membership has been removed or revoked.")
        membership, repository = membership_pair

        inst_id = membership.installation_id or job.installation_id
        installation = None
        if inst_id is not None:
            installation = self._db.execute(
                select(RepositoryInstallation).where(RepositoryInstallation.id == inst_id)
            ).scalar_one_or_none()
        if installation is None or installation.status != "active":
            raise AuthorizationRevokedDuringSyncError("GitHub App installation is no longer active.")

        return user, repository, membership, conn, installation

    def _verify_live_github_authorization(
        self,
        *,
        user: User,
        repository: Repository,
        installation: RepositoryInstallation,
    ) -> None:
        """Confirm via user's OAuth token that installation and repository access remain granted."""
        try:
            user_token = self._token_service.get_valid_access_token(user.id)
            installations = self._repo_client.list_user_installations(access_token=user_token)
        except GitHubUnauthorizedTokenError:
            try:
                refreshed = self._token_service.refresh_connection_for_user(user.id, force=True)
                user_token = self._token_service.get_valid_access_token(refreshed.user_id)
                installations = self._repo_client.list_user_installations(access_token=user_token)
            except (GitHubNotConnectedError, GitHubReauthorizationRequiredError) as exc:
                raise AuthorizationRevokedDuringSyncError(
                    "GitHub user authorization expired or was revoked."
                ) from exc
        except (GitHubNotConnectedError, GitHubReauthorizationRequiredError, TokenEncryptionError) as exc:
            raise AuthorizationRevokedDuringSyncError(
                "GitHub user authorization is no longer valid."
            ) from exc
        except GitHubRateLimitError as exc:
            retry_after = int((exc.headers or {}).get("Retry-After", "60"))
            raise TransientSyncError("RATE_LIMITED", exc.message, retry_delay_seconds=retry_after) from exc
        except GitHubProviderError as exc:
            raise TransientSyncError("UPSTREAM_ERROR", exc.message) from exc

        matched_inst = next(
            (i for i in installations if i.github_installation_id == installation.github_installation_id),
            None,
        )
        if matched_inst is None or matched_inst.status != "active":
            raise AuthorizationRevokedDuringSyncError(
                "GitHub App installation is suspended or no longer accessible to this user."
            )

        try:
            repos, _, _ = self._repo_client.list_installation_repositories(
                access_token=user_token,
                installation_id=installation.github_installation_id,
                page=1,
                per_page=100,
                fetch_all=True,
            )
        except GitHubUnauthorizedTokenError as exc:
            raise AuthorizationRevokedDuringSyncError("GitHub access token was rejected.") from exc
        except GitHubPermissionError as exc:
            raise AuthorizationRevokedDuringSyncError("GitHub installation access was revoked.") from exc
        except GitHubResourceNotFoundError as exc:
            raise AuthorizationRevokedDuringSyncError("GitHub installation is no longer accessible.") from exc
        except GitHubRateLimitError as exc:
            retry_after = int((exc.headers or {}).get("Retry-After", "60"))
            raise TransientSyncError("RATE_LIMITED", exc.message, retry_delay_seconds=retry_after) from exc
        except GitHubProviderError as exc:
            raise TransientSyncError("UPSTREAM_ERROR", exc.message) from exc

        if not any(r.github_repo_id == repository.github_repo_id and not r.is_disabled for r in repos):
            raise AuthorizationRevokedDuringSyncError(
                "Repository is no longer accessible through your authorized GitHub App installation."
            )

    def _call_sync_api(self, cred_provider: _JobCredentialProvider, fn: Callable[[str], T]) -> T:
        token = cred_provider.get_sync_token(force_refresh=False)
        try:
            return fn(token)
        except GitHubUnauthorizedTokenError:
            try:
                fresh = cred_provider.get_sync_token(force_refresh=True)
            except (GitHubNotConnectedError, GitHubReauthorizationRequiredError) as exc:
                raise AuthorizationRevokedDuringSyncError("GitHub authorization expired or was revoked.") from exc
            return fn(fresh)

    def _assert_lease_and_auth(
        self,
        *,
        job_id: uuid.UUID,
        claim_token: uuid.UUID,
        job_snapshot: RepositorySyncJob,
        current_stage: Optional[str] = None,
        stages_completed: Optional[int] = None,
        progress_percent: Optional[int] = None,
        items_processed_delta: int = 0,
    ) -> None:
        self._verify_db_authorization(job_snapshot)
        ok = self._job_repo.update_job_lease_progress(
            job_id=job_id,
            claim_token=claim_token,
            now=datetime.now(timezone.utc),
            current_stage=current_stage,
            stages_completed=stages_completed,
            progress_percent=progress_percent,
            items_processed_delta=items_processed_delta,
        )
        if not ok:
            raise WorkerLeaseLostError("Worker lease expired or job was cancelled externally.")

    def _finish_failed_or_retry(
        self,
        *,
        job_id: uuid.UUID,
        claim_token: uuid.UUID,
        retry_count: int,
        max_retries: int,
        code: str,
        summary: str,
        stages_completed: int,
        stages_total: int,
        retryable: bool,
        retry_delay_override: Optional[int] = None,
    ) -> RepositorySyncJob:
        now = datetime.now(timezone.utc)
        if retryable and retry_count < max_retries:
            delay = (
                max(1, retry_delay_override)
                if retry_delay_override is not None
                else _compute_backoff_seconds(self._settings, retry_count)
            )
            self._job_repo.transition_running_job(
                job_id=job_id,
                claim_token=claim_token,
                target_status="pending",
                now=now,
                stages_completed=stages_completed,
                progress_percent=int((stages_completed / max(1, stages_total)) * 100),
                error_code=code,
                error_summary=summary,
                next_retry_at=now + timedelta(seconds=delay),
                increment_retry=True,
            )
        else:
            final_status = "partially_completed" if stages_completed > 0 else "failed"
            self._job_repo.transition_running_job(
                job_id=job_id,
                claim_token=claim_token,
                target_status=final_status,
                now=now,
                stages_completed=stages_completed,
                progress_percent=int((stages_completed / max(1, stages_total)) * 100),
                error_code=code,
                error_summary=summary,
                increment_retry=False,
            )
        refreshed = self._job_repo.get_job_by_id(job_id)
        return refreshed  # type: ignore[return-value]

    def execute_claimed_job(self, job: RepositorySyncJob) -> RepositorySyncJob:
        """Execute a claimed running job through all requested artifact stages."""
        if job.claim_token is None:
            raise ValueError("Claimed sync job is missing claim_token.")

        job_id = job.id
        claim_token = job.claim_token
        stages_total = len(job.requested_artifacts or ALLOWED_ARTIFACT_TYPES)
        stages_completed = int(job.stages_completed or 0)
        partial_failures: list[str] = []

        try:
            user, repository, _, _, installation = self._verify_db_authorization(job)
            self._verify_live_github_authorization(
                user=user,
                repository=repository,
                installation=installation,  # type: ignore[arg-type]
            )
        except AuthorizationRevokedDuringSyncError as exc:
            self._job_repo.transition_running_job(
                job_id=job_id,
                claim_token=claim_token,
                target_status="cancelled",
                now=datetime.now(timezone.utc),
                error_code="AUTHORIZATION_REVOKED",
                error_summary=str(exc),
            )
            return self._job_repo.get_job_by_id(job_id)  # type: ignore[return-value]
        except TransientSyncError as exc:
            return self._finish_failed_or_retry(
                job_id=job_id,
                claim_token=claim_token,
                retry_count=job.retry_count,
                max_retries=job.max_retries,
                code=exc.code,
                summary=exc.safe_message,
                stages_completed=stages_completed,
                stages_total=stages_total,
                retryable=True,
                retry_delay_override=exc.retry_delay_seconds,
            )

        cred_provider = _JobCredentialProvider(
            user_id=user.id,
            repo=repository,
            installation=installation,
            settings=self._settings,
            token_service=self._token_service,
            sync_client=self._sync_client,
        )
        stages = [s for s in (job.requested_artifacts or list(ALLOWED_ARTIFACT_TYPES)) if s in ALLOWED_ARTIFACT_TYPES]
        stages_total = len(stages)
        completed_stage_count = 0

        for idx, stage in enumerate(stages):
            try:
                self._assert_lease_and_auth(
                    job_id=job_id,
                    claim_token=claim_token,
                    job_snapshot=job,
                    current_stage=stage,
                    stages_completed=completed_stage_count,
                    progress_percent=int((idx / max(1, stages_total)) * 100),
                )
                synced_count, stage_error = self._run_artifact_stage(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                    stage=stage,
                )
                if stage_error is None:
                    completed_stage_count += 1
                    self._assert_lease_and_auth(
                        job_id=job_id,
                        claim_token=claim_token,
                        job_snapshot=job,
                        current_stage=stage,
                        stages_completed=completed_stage_count,
                        progress_percent=int(((idx + 1) / max(1, stages_total)) * 100),
                    )
                else:
                    partial_failures.append(f"{stage}: {stage_error}")
            except WorkerLeaseLostError:
                return self._job_repo.get_job_by_id(job_id)  # type: ignore[return-value]
            except AuthorizationRevokedDuringSyncError as exc:
                self._job_repo.transition_running_job(
                    job_id=job_id,
                    claim_token=claim_token,
                    target_status="cancelled",
                    now=datetime.now(timezone.utc),
                    stages_completed=completed_stage_count,
                    progress_percent=int((completed_stage_count / max(1, stages_total)) * 100),
                    error_code="AUTHORIZATION_REVOKED",
                    error_summary=str(exc),
                )
                return self._job_repo.get_job_by_id(job_id)  # type: ignore[return-value]
            except TransientSyncError as exc:
                return self._finish_failed_or_retry(
                    job_id=job_id,
                    claim_token=claim_token,
                    retry_count=job.retry_count,
                    max_retries=job.max_retries,
                    code=exc.code,
                    summary=exc.safe_message,
                    stages_completed=completed_stage_count,
                    stages_total=stages_total,
                    retryable=True,
                    retry_delay_override=exc.retry_delay_seconds,
                )

        now = datetime.now(timezone.utc)
        if partial_failures:
            final_status = "partially_completed" if completed_stage_count > 0 else "failed"
            self._job_repo.transition_running_job(
                job_id=job_id,
                claim_token=claim_token,
                target_status=final_status,
                now=now,
                stages_completed=completed_stage_count,
                progress_percent=int((completed_stage_count / max(1, stages_total)) * 100),
                error_code="PARTIAL_SYNC_FAILURE" if final_status == "partially_completed" else "PERMISSION_DENIED",
                error_summary="; ".join(partial_failures)[:1000],
            )
        else:
            self._job_repo.transition_running_job(
                job_id=job_id,
                claim_token=claim_token,
                target_status="completed",
                now=now,
                stages_completed=completed_stage_count,
                progress_percent=100,
                error_code=None,
                error_summary=None,
            )
        return self._job_repo.get_job_by_id(job_id)  # type: ignore[return-value]

    def _run_artifact_stage(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
        stage: str,
    ) -> tuple[int, Optional[str]]:
        started_at = datetime.now(timezone.utc)
        self._job_repo.upsert_artifact_status(
            repository_id=repository.id,
            artifact_type=stage,
            status="running",
            job_id=job.id,
            items_synced=0,
            started_at=started_at,
            now=started_at,
        )
        self._db.commit()

        try:
            if stage == "metadata":
                count = self._sync_metadata(job=job, repository=repository, cred_provider=cred_provider)
            elif stage == "branches":
                count = self._sync_branches(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                )
            elif stage == "labels":
                count = self._sync_labels(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                )
            elif stage == "milestones":
                count = self._sync_milestones(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                )
            elif stage == "issues":
                count = self._sync_issues(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                )
            elif stage == "pull_requests":
                count = self._sync_pull_requests(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                )
            elif stage == "commits":
                count = self._sync_commits(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                )
            elif stage == "commit_files":
                count = self._sync_commit_files(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                )
            elif stage == "pr_reviews":
                count = self._sync_pr_reviews(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                )
            elif stage == "comments":
                count = self._sync_comments(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                )
            elif stage == "releases":
                count = self._sync_releases(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                )
            elif stage == "documents":
                count = self._sync_documents(
                    job=job,
                    claim_token=claim_token,
                    repository=repository,
                    cred_provider=cred_provider,
                )
            else:
                count = 0
        except (AuthorizationRevokedDuringSyncError, WorkerLeaseLostError):
            raise
        except GitHubRateLimitError as exc:
            retry_after = int((exc.headers or {}).get("Retry-After", "60"))
            raise TransientSyncError("RATE_LIMITED", exc.message, retry_delay_seconds=retry_after) from exc
        except GitHubUnauthorizedTokenError as exc:
            raise AuthorizationRevokedDuringSyncError("GitHub access credentials were rejected.") from exc
        except (GitHubNotConnectedError, GitHubReauthorizationRequiredError, TokenEncryptionError) as exc:
            raise AuthorizationRevokedDuringSyncError("GitHub connection expired or was revoked.") from exc
        except GitHubPermissionError as exc:
            now = datetime.now(timezone.utc)
            self._job_repo.upsert_artifact_status(
                repository_id=repository.id,
                artifact_type=stage,
                status="failed",
                job_id=job.id,
                items_synced=0,
                completed_at=now,
                error_code="PERMISSION_DENIED",
                error_summary=exc.message,
                now=now,
            )
            self._db.commit()
            return 0, exc.message
        except GitHubResourceNotFoundError as exc:
            now = datetime.now(timezone.utc)
            self._job_repo.upsert_artifact_status(
                repository_id=repository.id,
                artifact_type=stage,
                status="failed",
                job_id=job.id,
                items_synced=0,
                completed_at=now,
                error_code="RESOURCE_NOT_FOUND",
                error_summary=exc.message,
                now=now,
            )
            self._db.commit()
            return 0, exc.message
        except GitHubProviderError as exc:
            raise TransientSyncError("UPSTREAM_ERROR", exc.message) from exc

        finished_at = datetime.now(timezone.utc)
        self._job_repo.upsert_artifact_status(
            repository_id=repository.id,
            artifact_type=stage,
            status="completed",
            job_id=job.id,
            items_synced=count,
            completed_at=finished_at,
            success_at=finished_at,
            error_code=None,
            error_summary=None,
            now=finished_at,
        )
        self._db.commit()
        return count, None

    def _sync_metadata(
        self,
        *,
        job: RepositorySyncJob,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        cp = self._job_repo.get_checkpoint(repository_id=repository.id, artifact_type="metadata", scope_key="")
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        dto = self._call_sync_api(
            cred_provider,
            lambda token: self._sync_client.fetch_repository_metadata(token=token, full_name=repository.full_name),
        )
        now = datetime.now(timezone.utc)
        self._repo_repo.upsert_repository(dto, refreshed_at=now)
        self._job_repo.upsert_checkpoint(
            repository_id=repository.id,
            artifact_type="metadata",
            scope_key="",
            job_id=job.id,
            next_page=None,
            next_url=None,
            processed_count=1,
            completed_for_job=True,
            now=now,
        )
        self._db.commit()
        return 1

    def _sync_paginated_simple(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        artifact_type: str,
        fetcher: Callable[[int, Optional[str]], tuple[list, Optional[str]]],
        persister: Callable[[list, datetime], int],
    ) -> int:
        cp = self._job_repo.get_checkpoint(repository_id=repository.id, artifact_type=artifact_type, scope_key="")
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        resuming = cp is not None and cp.in_progress_job_id == job.id
        page = cp.next_page or 1 if resuming and cp else 1
        next_url = cp.next_url if resuming and cp else None
        total_synced = cp.processed_count if resuming and cp else 0
        max_pages = max(1, int(self._settings.SYNC_MAX_PAGES_PER_STAGE))

        for _ in range(max_pages):
            self._assert_lease_and_auth(
                job_id=job.id,
                claim_token=claim_token,
                job_snapshot=job,
                current_stage=artifact_type,
            )
            items, following = fetcher(page, next_url)
            now = datetime.now(timezone.utc)
            upserted = persister(items, now)
            total_synced += upserted

            done = following is None or not items
            self._job_repo.upsert_checkpoint(
                repository_id=repository.id,
                artifact_type=artifact_type,
                scope_key="",
                job_id=job.id,
                next_page=None if done else page + 1,
                next_url=following if not done else None,
                processed_count=total_synced,
                completed_for_job=done,
                now=now,
            )
            self._job_repo.update_job_lease_progress(
                job_id=job.id,
                claim_token=claim_token,
                now=now,
                current_stage=artifact_type,
                items_processed_delta=upserted,
            )
            if done:
                break
            page += 1
            next_url = following

        return total_synced

    def _sync_branches(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        per_page = int(self._settings.SYNC_PAGE_SIZE)
        return self._sync_paginated_simple(
            job=job,
            claim_token=claim_token,
            repository=repository,
            artifact_type="branches",
            fetcher=lambda page, next_url: self._call_sync_api(
                cred_provider,
                lambda token: self._sync_client.fetch_branches_page(
                    token=token,
                    full_name=repository.full_name,
                    page=page,
                    per_page=per_page,
                    next_url=next_url,
                ),
            ),
            persister=lambda items, now: self._artifact_repo.upsert_branches(
                repository.id,
                items,
                default_branch=repository.default_branch,
                now=now,
            ),
        )

    def _sync_labels(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        per_page = int(self._settings.SYNC_PAGE_SIZE)
        return self._sync_paginated_simple(
            job=job,
            claim_token=claim_token,
            repository=repository,
            artifact_type="labels",
            fetcher=lambda page, next_url: self._call_sync_api(
                cred_provider,
                lambda token: self._sync_client.fetch_labels_page(
                    token=token,
                    full_name=repository.full_name,
                    page=page,
                    per_page=per_page,
                    next_url=next_url,
                ),
            ),
            persister=lambda items, now: self._artifact_repo.upsert_labels(repository.id, items, now=now),
        )

    def _sync_milestones(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        per_page = int(self._settings.SYNC_PAGE_SIZE)
        return self._sync_paginated_simple(
            job=job,
            claim_token=claim_token,
            repository=repository,
            artifact_type="milestones",
            fetcher=lambda page, next_url: self._call_sync_api(
                cred_provider,
                lambda token: self._sync_client.fetch_milestones_page(
                    token=token,
                    full_name=repository.full_name,
                    page=page,
                    per_page=per_page,
                    next_url=next_url,
                ),
            ),
            persister=lambda items, now: self._artifact_repo.upsert_milestones(repository.id, items, now=now),
        )

    def _sync_issues(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        total = 0
        # 1. All currently open issues (excluding PR items).
        total += self._sync_scoped_issues(
            job=job,
            claim_token=claim_token,
            repository=repository,
            cred_provider=cred_provider,
            scope_key="open",
            cutoff=None,
            max_records=None,
        )
        # 2. Historical closed issues within configurable lookback window & record limit.
        if job.history_window_days > 0 and job.history_max_records > 0:
            now = datetime.now(timezone.utc)
            base_cutoff = now - timedelta(days=int(job.history_window_days))
            cp = self._job_repo.get_checkpoint(
                repository_id=repository.id,
                artifact_type="issues",
                scope_key="closed",
            )
            prior_watermark = _ensure_utc(cp.watermark_updated_at) if cp else None
            effective_cutoff = max(base_cutoff, prior_watermark) if prior_watermark else base_cutoff
            total += self._sync_scoped_issues(
                job=job,
                claim_token=claim_token,
                repository=repository,
                cred_provider=cred_provider,
                scope_key="closed",
                cutoff=effective_cutoff,
                max_records=int(job.history_max_records),
            )
        return total

    def _sync_scoped_issues(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
        scope_key: str,
        cutoff: Optional[datetime],
        max_records: Optional[int],
    ) -> int:
        cp = self._job_repo.get_checkpoint(repository_id=repository.id, artifact_type="issues", scope_key=scope_key)
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        resuming = cp is not None and cp.in_progress_job_id == job.id
        page = cp.next_page or 1 if resuming and cp else 1
        next_url = cp.next_url if resuming and cp else None
        total_synced = cp.processed_count if resuming and cp else 0
        per_page = int(self._settings.SYNC_PAGE_SIZE)
        max_pages = max(1, int(self._settings.SYNC_MAX_PAGES_PER_STAGE))
        highest_updated: Optional[datetime] = _ensure_utc(cp.watermark_updated_at) if cp else None

        for _ in range(max_pages):
            self._assert_lease_and_auth(
                job_id=job.id,
                claim_token=claim_token,
                job_snapshot=job,
                current_stage="issues",
            )
            issues, following, _excluded_prs = self._call_sync_api(
                cred_provider,
                lambda token: self._sync_client.fetch_issues_page(
                    token=token,
                    full_name=repository.full_name,
                    state=scope_key,
                    page=page,
                    per_page=per_page,
                    since=cutoff if next_url is None else None,
                    next_url=next_url,
                ),
            )
            now = datetime.now(timezone.utc)
            reached_cutoff = False
            filtered = []
            for dto in issues:
                dto_updated = _ensure_utc(dto.github_updated_at)
                if cutoff is not None and dto_updated is not None and dto_updated < cutoff:
                    reached_cutoff = True
                    continue
                if max_records is not None and (total_synced + len(filtered)) >= max_records:
                    reached_cutoff = True
                    break
                filtered.append(dto)
                if dto_updated is not None and (highest_updated is None or dto_updated > highest_updated):
                    highest_updated = dto_updated

            upserted = self._artifact_repo.upsert_issues(repository.id, filtered, now=now)
            total_synced += upserted

            done = following is None or reached_cutoff or (not issues and _excluded_prs == 0)
            self._job_repo.upsert_checkpoint(
                repository_id=repository.id,
                artifact_type="issues",
                scope_key=scope_key,
                job_id=job.id,
                next_page=None if done else page + 1,
                next_url=following if not done else None,
                processed_count=total_synced,
                watermark_updated_at=highest_updated if done else None,
                completed_for_job=done,
                now=now,
            )
            self._job_repo.update_job_lease_progress(
                job_id=job.id,
                claim_token=claim_token,
                now=now,
                current_stage="issues",
                items_processed_delta=upserted,
            )
            if done:
                break
            page += 1
            next_url = following

        return total_synced

    def _sync_pull_requests(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        total = 0
        # 1. All currently open pull requests.
        total += self._sync_scoped_pull_requests(
            job=job,
            claim_token=claim_token,
            repository=repository,
            cred_provider=cred_provider,
            scope_key="open",
            cutoff=None,
            max_records=None,
        )
        # 2. Historical closed pull requests bounded by configurable lookback & max records.
        if job.history_window_days > 0 and job.history_max_records > 0:
            now = datetime.now(timezone.utc)
            base_cutoff = now - timedelta(days=int(job.history_window_days))
            cp = self._job_repo.get_checkpoint(
                repository_id=repository.id,
                artifact_type="pull_requests",
                scope_key="closed",
            )
            prior_watermark = _ensure_utc(cp.watermark_updated_at) if cp else None
            effective_cutoff = max(base_cutoff, prior_watermark) if prior_watermark else base_cutoff
            total += self._sync_scoped_pull_requests(
                job=job,
                claim_token=claim_token,
                repository=repository,
                cred_provider=cred_provider,
                scope_key="closed",
                cutoff=effective_cutoff,
                max_records=int(job.history_max_records),
            )
        return total

    def _sync_scoped_pull_requests(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
        scope_key: str,
        cutoff: Optional[datetime],
        max_records: Optional[int],
    ) -> int:
        cp = self._job_repo.get_checkpoint(
            repository_id=repository.id,
            artifact_type="pull_requests",
            scope_key=scope_key,
        )
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        resuming = cp is not None and cp.in_progress_job_id == job.id
        page = cp.next_page or 1 if resuming and cp else 1
        next_url = cp.next_url if resuming and cp else None
        total_synced = cp.processed_count if resuming and cp else 0
        per_page = int(self._settings.SYNC_PAGE_SIZE)
        max_pages = max(1, int(self._settings.SYNC_MAX_PAGES_PER_STAGE))
        highest_updated: Optional[datetime] = _ensure_utc(cp.watermark_updated_at) if cp else None

        for _ in range(max_pages):
            self._assert_lease_and_auth(
                job_id=job.id,
                claim_token=claim_token,
                job_snapshot=job,
                current_stage="pull_requests",
            )
            prs, following = self._call_sync_api(
                cred_provider,
                lambda token: self._sync_client.fetch_pull_requests_page(
                    token=token,
                    full_name=repository.full_name,
                    state=scope_key,
                    page=page,
                    per_page=per_page,
                    next_url=next_url,
                ),
            )
            now = datetime.now(timezone.utc)
            reached_cutoff = False
            filtered = []
            for dto in prs:
                dto_updated = _ensure_utc(dto.github_updated_at)
                if cutoff is not None and dto_updated is not None and dto_updated < cutoff:
                    reached_cutoff = True
                    continue
                if max_records is not None and (total_synced + len(filtered)) >= max_records:
                    reached_cutoff = True
                    break
                filtered.append(dto)
                if dto_updated is not None and (highest_updated is None or dto_updated > highest_updated):
                    highest_updated = dto_updated

            upserted = self._artifact_repo.upsert_pull_requests(repository.id, filtered, now=now)
            total_synced += upserted

            done = following is None or reached_cutoff or not prs
            self._job_repo.upsert_checkpoint(
                repository_id=repository.id,
                artifact_type="pull_requests",
                scope_key=scope_key,
                job_id=job.id,
                next_page=None if done else page + 1,
                next_url=following if not done else None,
                processed_count=total_synced,
                watermark_updated_at=highest_updated if done else None,
                completed_for_job=done,
                now=now,
            )
            self._job_repo.update_job_lease_progress(
                job_id=job.id,
                claim_token=claim_token,
                now=now,
                current_stage="pull_requests",
                items_processed_delta=upserted,
            )
            if done:
                break
            page += 1
            next_url = following

        return total_synced

    def _sync_commits(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        max_commits = int(self._settings.SYNC_MAX_COMMITS_PER_RUN)
        if max_commits <= 0:
            return 0

        branch = repository.default_branch or "main"
        cp = self._job_repo.get_checkpoint(repository_id=repository.id, artifact_type="commits", scope_key=branch)
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        resuming = cp is not None and cp.in_progress_job_id == job.id
        page = cp.next_page or 1 if resuming and cp else 1
        next_url = cp.next_url if resuming and cp else None
        total_synced = cp.processed_count if resuming and cp else 0
        stored_etag = cp.last_etag if (cp and not resuming and page == 1) else None
        prior_head_sha = cp.last_commit_sha if cp else None
        prior_watermark = _ensure_utc(cp.watermark_updated_at) if cp else None

        lookback_days = int(self._settings.SYNC_COMMIT_LOOKBACK_DAYS)
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=lookback_days) if lookback_days > 0 else None
        if prior_watermark is not None and (cutoff is None or prior_watermark > cutoff):
            since = prior_watermark
        else:
            since = cutoff

        per_page = int(self._settings.SYNC_PAGE_SIZE)
        max_pages = max(1, int(self._settings.SYNC_MAX_PAGES_PER_STAGE))
        first_seen_sha: Optional[str] = None
        highest_committed: Optional[datetime] = prior_watermark

        for _ in range(max_pages):
            self._assert_lease_and_auth(
                job_id=job.id,
                claim_token=claim_token,
                job_snapshot=job,
                current_stage="commits",
            )
            commits, following, new_etag, not_modified = self._call_sync_api(
                cred_provider,
                lambda token: self._sync_client.fetch_commits_page(
                    token=token,
                    full_name=repository.full_name,
                    sha=branch,
                    since=since if next_url is None else None,
                    page=page,
                    per_page=per_page,
                    next_url=next_url,
                    etag=stored_etag if page == 1 else None,
                ),
            )
            now = datetime.now(timezone.utc)
            if not_modified:
                self._job_repo.upsert_checkpoint(
                    repository_id=repository.id,
                    artifact_type="commits",
                    scope_key=branch,
                    job_id=job.id,
                    next_page=None,
                    next_url=None,
                    processed_count=total_synced,
                    last_etag=new_etag or stored_etag,
                    last_commit_sha=prior_head_sha,
                    watermark_updated_at=highest_committed,
                    completed_for_job=True,
                    now=now,
                )
                self._db.commit()
                break

            reached_stop = False
            filtered = []
            for dto in commits:
                if first_seen_sha is None:
                    first_seen_sha = dto.sha
                if prior_head_sha and dto.sha == prior_head_sha and not resuming:
                    reached_stop = True
                    break
                if (total_synced + len(filtered)) >= max_commits:
                    reached_stop = True
                    break
                filtered.append(dto)
                dto_dt = _ensure_utc(dto.committed_at or dto.authored_at)
                if dto_dt is not None and (highest_committed is None or dto_dt > highest_committed):
                    highest_committed = dto_dt

            upserted = self._artifact_repo.upsert_commits(repository.id, filtered, now=now)
            total_synced += upserted

            done = following is None or reached_stop or not commits
            head_to_save = (first_seen_sha or prior_head_sha) if done else None
            self._job_repo.upsert_checkpoint(
                repository_id=repository.id,
                artifact_type="commits",
                scope_key=branch,
                job_id=job.id,
                next_page=None if done else page + 1,
                next_url=following if not done else None,
                processed_count=total_synced,
                last_etag=new_etag if page == 1 else stored_etag,
                last_commit_sha=head_to_save,
                watermark_updated_at=highest_committed if done else None,
                completed_for_job=done,
                now=now,
            )
            self._job_repo.update_job_lease_progress(
                job_id=job.id,
                claim_token=claim_token,
                now=now,
                current_stage="commits",
                items_processed_delta=upserted,
            )
            if done:
                break
            page += 1
            next_url = following

        return total_synced

    def _sync_commit_files(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        cp = self._job_repo.get_checkpoint(repository_id=repository.id, artifact_type="commit_files", scope_key="")
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        max_commits = max(0, int(self._settings.SYNC_MAX_COMMITS_PER_RUN))
        max_files = max(0, int(self._settings.SYNC_MAX_FILES_PER_COMMIT))
        resuming = cp is not None and cp.in_progress_job_id == job.id
        total_files = cp.processed_count if resuming and cp else 0

        pending_commits = self._artifact_repo.list_commits_needing_details(repository.id, limit=max_commits)
        for commit_row in pending_commits:
            self._assert_lease_and_auth(
                job_id=job.id,
                claim_token=claim_token,
                job_snapshot=job,
                current_stage="commit_files",
            )
            detail = self._call_sync_api(
                cred_provider,
                lambda token, sha=commit_row.sha: self._sync_client.fetch_commit_detail(
                    token=token,
                    full_name=repository.full_name,
                    commit_sha=sha,
                    max_files=max_files,
                ),
            )
            now = datetime.now(timezone.utc)
            count = self._artifact_repo.upsert_commit_files_and_stats(
                repository.id,
                commit_row.id,
                detail,
                now=now,
            )
            total_files += count
            self._job_repo.upsert_checkpoint(
                repository_id=repository.id,
                artifact_type="commit_files",
                scope_key="",
                job_id=job.id,
                next_page=None,
                next_url=None,
                processed_count=total_files,
                last_commit_sha=commit_row.sha,
                completed_for_job=False,
                now=now,
            )
            self._job_repo.update_job_lease_progress(
                job_id=job.id,
                claim_token=claim_token,
                now=now,
                current_stage="commit_files",
                items_processed_delta=count,
            )

        now = datetime.now(timezone.utc)
        self._job_repo.upsert_checkpoint(
            repository_id=repository.id,
            artifact_type="commit_files",
            scope_key="",
            job_id=job.id,
            next_page=None,
            next_url=None,
            processed_count=total_files,
            completed_for_job=True,
            now=now,
        )
        self._db.commit()
        return total_files

    def _sync_pr_reviews(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        cp = self._job_repo.get_checkpoint(repository_id=repository.id, artifact_type="pr_reviews", scope_key="")
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        resuming = cp is not None and cp.in_progress_job_id == job.id
        total_synced = cp.processed_count if resuming and cp else 0
        last_completed_pr_num = cp.last_seen_github_id if resuming and cp else None

        prs = self._artifact_repo.list_pull_requests_for_sync(repository.id)
        per_page = int(self._settings.SYNC_PAGE_SIZE)
        max_pages = max(1, int(self._settings.SYNC_MAX_PAGES_PER_STAGE))

        start_idx = 0
        if last_completed_pr_num is not None:
            for idx, (_pid, num) in enumerate(prs):
                if num == last_completed_pr_num:
                    start_idx = idx + 1
                    break

        for pr_id, pr_number in prs[start_idx:]:
            page = 1
            next_url: Optional[str] = None
            for _ in range(max_pages):
                self._assert_lease_and_auth(
                    job_id=job.id,
                    claim_token=claim_token,
                    job_snapshot=job,
                    current_stage="pr_reviews",
                )
                reviews, following = self._call_sync_api(
                    cred_provider,
                    lambda token, p=page, nu=next_url, n=pr_number: self._sync_client.fetch_pull_request_reviews_page(
                        token=token,
                        full_name=repository.full_name,
                        pull_number=n,
                        page=p,
                        per_page=per_page,
                        next_url=nu,
                    ),
                )
                now = datetime.now(timezone.utc)
                upserted = self._artifact_repo.upsert_pull_request_reviews(
                    repository.id,
                    pr_id,
                    reviews,
                    now=now,
                )
                total_synced += upserted
                self._job_repo.update_job_lease_progress(
                    job_id=job.id,
                    claim_token=claim_token,
                    now=now,
                    current_stage="pr_reviews",
                    items_processed_delta=upserted,
                )
                if following is None or not reviews:
                    break
                page += 1
                next_url = following

            now = datetime.now(timezone.utc)
            self._job_repo.upsert_checkpoint(
                repository_id=repository.id,
                artifact_type="pr_reviews",
                scope_key="",
                job_id=job.id,
                next_page=None,
                next_url=None,
                processed_count=total_synced,
                last_seen_github_id=pr_number,
                completed_for_job=False,
                now=now,
            )
            self._db.commit()

        now = datetime.now(timezone.utc)
        self._job_repo.upsert_checkpoint(
            repository_id=repository.id,
            artifact_type="pr_reviews",
            scope_key="",
            job_id=job.id,
            next_page=None,
            next_url=None,
            processed_count=total_synced,
            completed_for_job=True,
            now=now,
        )
        self._db.commit()
        return total_synced

    def _sync_comments(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        max_per_type = int(self._settings.SYNC_MAX_COMMENTS_PER_TYPE)
        if max_per_type <= 0:
            return 0

        total = 0
        total += self._sync_issue_comments_scope(
            job=job,
            claim_token=claim_token,
            repository=repository,
            cred_provider=cred_provider,
            max_records=max_per_type,
        )
        total += self._sync_pr_review_comments_scope(
            job=job,
            claim_token=claim_token,
            repository=repository,
            cred_provider=cred_provider,
            max_records=max_per_type,
        )
        total += self._sync_commit_comments_scope(
            job=job,
            claim_token=claim_token,
            repository=repository,
            cred_provider=cred_provider,
            max_records=max_per_type,
        )
        return total

    def _sync_issue_comments_scope(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
        max_records: int,
    ) -> int:
        cp = self._job_repo.get_checkpoint(
            repository_id=repository.id,
            artifact_type="comments",
            scope_key="issue_comment",
        )
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        resuming = cp is not None and cp.in_progress_job_id == job.id
        page = cp.next_page or 1 if resuming and cp else 1
        next_url = cp.next_url if resuming and cp else None
        total_synced = cp.processed_count if resuming and cp else 0
        stored_etag = cp.last_etag if (cp and not resuming and page == 1) else None
        prior_watermark = _ensure_utc(cp.watermark_updated_at) if cp else None
        highest_updated = prior_watermark
        per_page = int(self._settings.SYNC_PAGE_SIZE)
        max_pages = max(1, int(self._settings.SYNC_MAX_PAGES_PER_STAGE))

        for _ in range(max_pages):
            self._assert_lease_and_auth(
                job_id=job.id,
                claim_token=claim_token,
                job_snapshot=job,
                current_stage="comments",
            )
            comments, following, new_etag, not_modified = self._call_sync_api(
                cred_provider,
                lambda token: self._sync_client.fetch_issue_comments_page(
                    token=token,
                    full_name=repository.full_name,
                    since=prior_watermark if next_url is None else None,
                    page=page,
                    per_page=per_page,
                    next_url=next_url,
                    etag=stored_etag if page == 1 else None,
                ),
            )
            now = datetime.now(timezone.utc)
            if not_modified:
                self._job_repo.upsert_checkpoint(
                    repository_id=repository.id,
                    artifact_type="comments",
                    scope_key="issue_comment",
                    job_id=job.id,
                    next_page=None,
                    next_url=None,
                    processed_count=total_synced,
                    last_etag=new_etag or stored_etag,
                    watermark_updated_at=highest_updated,
                    completed_for_job=True,
                    now=now,
                )
                self._db.commit()
                break

            remaining = max(0, max_records - total_synced)
            batch = comments[:remaining]
            for c in batch:
                dt = _ensure_utc(c.github_updated_at or c.github_created_at)
                if dt is not None and (highest_updated is None or dt > highest_updated):
                    highest_updated = dt

            upserted = self._artifact_repo.upsert_comments(
                repository.id,
                "issue_comment",
                batch,
                now=now,
            )
            total_synced += upserted
            done = following is None or total_synced >= max_records or not comments

            self._job_repo.upsert_checkpoint(
                repository_id=repository.id,
                artifact_type="comments",
                scope_key="issue_comment",
                job_id=job.id,
                next_page=None if done else page + 1,
                next_url=following if not done else None,
                processed_count=total_synced,
                last_etag=new_etag if page == 1 else stored_etag,
                watermark_updated_at=highest_updated if done else None,
                completed_for_job=done,
                now=now,
            )
            self._job_repo.update_job_lease_progress(
                job_id=job.id,
                claim_token=claim_token,
                now=now,
                current_stage="comments",
                items_processed_delta=upserted,
            )
            if done:
                break
            page += 1
            next_url = following

        return total_synced

    def _sync_pr_review_comments_scope(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
        max_records: int,
    ) -> int:
        cp = self._job_repo.get_checkpoint(
            repository_id=repository.id,
            artifact_type="comments",
            scope_key="pr_review_comment",
        )
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        resuming = cp is not None and cp.in_progress_job_id == job.id
        total_synced = cp.processed_count if resuming and cp else 0
        prior_watermark = _ensure_utc(cp.watermark_updated_at) if cp else None
        highest_updated = prior_watermark
        last_pr_num = cp.last_seen_github_id if resuming and cp else None

        prs = self._artifact_repo.list_pull_requests_for_sync(repository.id)
        per_page = int(self._settings.SYNC_PAGE_SIZE)
        max_pages = max(1, int(self._settings.SYNC_MAX_PAGES_PER_STAGE))

        start_idx = 0
        if last_pr_num is not None:
            for idx, (_pid, num) in enumerate(prs):
                if num == last_pr_num:
                    start_idx = idx + 1
                    break

        for pr_id, pr_number in prs[start_idx:]:
            if total_synced >= max_records:
                break
            page = 1
            next_url: Optional[str] = None
            for _ in range(max_pages):
                self._assert_lease_and_auth(
                    job_id=job.id,
                    claim_token=claim_token,
                    job_snapshot=job,
                    current_stage="comments",
                )
                comments, following = self._call_sync_api(
                    cred_provider,
                    lambda token, p=page, nu=next_url, n=pr_number: self._sync_client.fetch_pr_review_comments_page(
                        token=token,
                        full_name=repository.full_name,
                        pull_number=n,
                        since=prior_watermark if nu is None else None,
                        page=p,
                        per_page=per_page,
                        next_url=nu,
                    ),
                )
                now = datetime.now(timezone.utc)
                batch = comments[: max(0, max_records - total_synced)]
                for c in batch:
                    dt = _ensure_utc(c.github_updated_at or c.github_created_at)
                    if dt is not None and (highest_updated is None or dt > highest_updated):
                        highest_updated = dt

                upserted = self._artifact_repo.upsert_comments(
                    repository.id,
                    "pr_review_comment",
                    batch,
                    pull_request_id=pr_id,
                    now=now,
                )
                total_synced += upserted
                self._job_repo.update_job_lease_progress(
                    job_id=job.id,
                    claim_token=claim_token,
                    now=now,
                    current_stage="comments",
                    items_processed_delta=upserted,
                )
                if following is None or total_synced >= max_records or not comments:
                    break
                page += 1
                next_url = following

            now = datetime.now(timezone.utc)
            self._job_repo.upsert_checkpoint(
                repository_id=repository.id,
                artifact_type="comments",
                scope_key="pr_review_comment",
                job_id=job.id,
                next_page=None,
                next_url=None,
                processed_count=total_synced,
                last_seen_github_id=pr_number,
                completed_for_job=False,
                now=now,
            )
            self._db.commit()

        now = datetime.now(timezone.utc)
        self._job_repo.upsert_checkpoint(
            repository_id=repository.id,
            artifact_type="comments",
            scope_key="pr_review_comment",
            job_id=job.id,
            next_page=None,
            next_url=None,
            processed_count=total_synced,
            watermark_updated_at=highest_updated,
            completed_for_job=True,
            now=now,
        )
        self._db.commit()
        return total_synced

    def _sync_commit_comments_scope(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
        max_records: int,
    ) -> int:
        cp = self._job_repo.get_checkpoint(
            repository_id=repository.id,
            artifact_type="comments",
            scope_key="commit_comment",
        )
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        resuming = cp is not None and cp.in_progress_job_id == job.id
        total_synced = cp.processed_count if resuming and cp else 0
        last_sha = cp.last_commit_sha if resuming and cp else None

        commits = self._artifact_repo.list_commits_for_comment_sync(
            repository.id,
            limit=max(1, int(self._settings.SYNC_MAX_COMMITS_PER_RUN)),
        )
        per_page = int(self._settings.SYNC_PAGE_SIZE)
        max_pages = max(1, int(self._settings.SYNC_MAX_PAGES_PER_STAGE))

        start_idx = 0
        if last_sha is not None:
            for idx, (_cid, sha) in enumerate(commits):
                if sha == last_sha:
                    start_idx = idx + 1
                    break

        for commit_id, commit_sha in commits[start_idx:]:
            if total_synced >= max_records:
                break
            page = 1
            next_url: Optional[str] = None
            for _ in range(max_pages):
                self._assert_lease_and_auth(
                    job_id=job.id,
                    claim_token=claim_token,
                    job_snapshot=job,
                    current_stage="comments",
                )
                comments, following = self._call_sync_api(
                    cred_provider,
                    lambda token, p=page, nu=next_url, s=commit_sha: self._sync_client.fetch_commit_comments_page(
                        token=token,
                        full_name=repository.full_name,
                        commit_sha=s,
                        page=p,
                        per_page=per_page,
                        next_url=nu,
                    ),
                )
                now = datetime.now(timezone.utc)
                batch = comments[: max(0, max_records - total_synced)]
                upserted = self._artifact_repo.upsert_comments(
                    repository.id,
                    "commit_comment",
                    batch,
                    commit_id=commit_id,
                    now=now,
                )
                total_synced += upserted
                self._job_repo.update_job_lease_progress(
                    job_id=job.id,
                    claim_token=claim_token,
                    now=now,
                    current_stage="comments",
                    items_processed_delta=upserted,
                )
                if following is None or total_synced >= max_records or not comments:
                    break
                page += 1
                next_url = following

            now = datetime.now(timezone.utc)
            self._job_repo.upsert_checkpoint(
                repository_id=repository.id,
                artifact_type="comments",
                scope_key="commit_comment",
                job_id=job.id,
                next_page=None,
                next_url=None,
                processed_count=total_synced,
                last_commit_sha=commit_sha,
                completed_for_job=False,
                now=now,
            )
            self._db.commit()

        now = datetime.now(timezone.utc)
        self._job_repo.upsert_checkpoint(
            repository_id=repository.id,
            artifact_type="comments",
            scope_key="commit_comment",
            job_id=job.id,
            next_page=None,
            next_url=None,
            processed_count=total_synced,
            completed_for_job=True,
            now=now,
        )
        self._db.commit()
        return total_synced

    def _sync_releases(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        max_releases = int(self._settings.SYNC_MAX_RELEASES_PER_RUN)
        if max_releases <= 0:
            return 0

        cp = self._job_repo.get_checkpoint(repository_id=repository.id, artifact_type="releases", scope_key="")
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        resuming = cp is not None and cp.in_progress_job_id == job.id
        page = cp.next_page or 1 if resuming and cp else 1
        next_url = cp.next_url if resuming and cp else None
        total_synced = cp.processed_count if resuming and cp else 0
        stored_etag = cp.last_etag if (cp and not resuming and page == 1) else None
        per_page = int(self._settings.SYNC_PAGE_SIZE)
        max_pages = max(1, int(self._settings.SYNC_MAX_PAGES_PER_STAGE))

        for _ in range(max_pages):
            self._assert_lease_and_auth(
                job_id=job.id,
                claim_token=claim_token,
                job_snapshot=job,
                current_stage="releases",
            )
            releases, following, new_etag, not_modified = self._call_sync_api(
                cred_provider,
                lambda token: self._sync_client.fetch_releases_page(
                    token=token,
                    full_name=repository.full_name,
                    page=page,
                    per_page=per_page,
                    next_url=next_url,
                    etag=stored_etag if page == 1 else None,
                ),
            )
            now = datetime.now(timezone.utc)
            if not_modified:
                self._job_repo.upsert_checkpoint(
                    repository_id=repository.id,
                    artifact_type="releases",
                    scope_key="",
                    job_id=job.id,
                    next_page=None,
                    next_url=None,
                    processed_count=total_synced,
                    last_etag=new_etag or stored_etag,
                    completed_for_job=True,
                    now=now,
                )
                self._db.commit()
                break

            batch = releases[: max(0, max_releases - total_synced)]
            upserted = self._artifact_repo.upsert_releases(repository.id, batch, now=now)
            total_synced += upserted
            done = following is None or total_synced >= max_releases or not releases

            self._job_repo.upsert_checkpoint(
                repository_id=repository.id,
                artifact_type="releases",
                scope_key="",
                job_id=job.id,
                next_page=None if done else page + 1,
                next_url=following if not done else None,
                processed_count=total_synced,
                last_etag=new_etag if page == 1 else stored_etag,
                completed_for_job=done,
                now=now,
            )
            self._job_repo.update_job_lease_progress(
                job_id=job.id,
                claim_token=claim_token,
                now=now,
                current_stage="releases",
                items_processed_delta=upserted,
            )
            if done:
                break
            page += 1
            next_url = following

        return total_synced

    def _sync_documents(
        self,
        *,
        job: RepositorySyncJob,
        claim_token: uuid.UUID,
        repository: Repository,
        cred_provider: _JobCredentialProvider,
    ) -> int:
        cp = self._job_repo.get_checkpoint(repository_id=repository.id, artifact_type="documents", scope_key="")
        if cp is not None and cp.completed_job_id == job.id:
            return cp.processed_count

        max_files = max(0, int(self._settings.SYNC_DOC_MAX_FILES_PER_RUN))
        max_bytes = max(1, int(self._settings.SYNC_DOC_MAX_FILE_SIZE_BYTES))
        branch = repository.default_branch or "main"
        existing_map = self._artifact_repo.get_existing_documents_map(repository.id)

        self._assert_lease_and_auth(
            job_id=job.id,
            claim_token=claim_token,
            job_snapshot=job,
            current_stage="documents",
        )

        synced_count = 0
        seen_paths: set[str] = set()

        # 1. Discover & fetch README explicitly first.
        readme_dto = self._call_sync_api(
            cred_provider,
            lambda token: self._sync_client.fetch_readme(
                token=token,
                full_name=repository.full_name,
                branch_name=branch,
                max_bytes=max_bytes,
            ),
        )
        if readme_dto is not None:
            seen_paths.add(readme_dto.document_path)
            existing = existing_map.get(readme_dto.document_path)
            if existing is None or existing[0] != readme_dto.blob_sha or existing[1] != readme_dto.content_hash:
                now = datetime.now(timezone.utc)
                self._artifact_repo.upsert_document(repository.id, readme_dto, now=now)
                self._job_repo.update_job_lease_progress(
                    job_id=job.id,
                    claim_token=claim_token,
                    now=now,
                    current_stage="documents",
                    items_processed_delta=1,
                )
            synced_count += 1

        # 2. Discover additional supported text documentation files via Git Trees API.
        tree_entries = self._call_sync_api(
            cred_provider,
            lambda token: self._sync_client.fetch_git_tree_docs(
                token=token,
                full_name=repository.full_name,
                branch_name=branch,
                max_bytes=max_bytes,
            ),
        )

        for entry in tree_entries:
            if len(seen_paths) >= max_files:
                break
            if entry.path in seen_paths:
                continue
            seen_paths.add(entry.path)

            existing = existing_map.get(entry.path)
            if existing is not None and existing[0] == entry.blob_sha:
                # Blob SHA unchanged -> skip redundant /contents API download cleanly.
                synced_count += 1
                continue

            self._assert_lease_and_auth(
                job_id=job.id,
                claim_token=claim_token,
                job_snapshot=job,
                current_stage="documents",
            )
            doc_dto = self._call_sync_api(
                cred_provider,
                lambda token, p=entry.path, dt=entry.doc_type: self._sync_client.fetch_document_content(
                    token=token,
                    full_name=repository.full_name,
                    file_path=p,
                    branch_name=branch,
                    doc_type=dt,
                    max_bytes=max_bytes,
                ),
            )
            if doc_dto is None:
                continue
            now = datetime.now(timezone.utc)
            self._artifact_repo.upsert_document(repository.id, doc_dto, now=now)
            self._job_repo.update_job_lease_progress(
                job_id=job.id,
                claim_token=claim_token,
                now=now,
                current_stage="documents",
                items_processed_delta=1,
            )
            synced_count += 1

        now = datetime.now(timezone.utc)
        self._job_repo.upsert_checkpoint(
            repository_id=repository.id,
            artifact_type="documents",
            scope_key="",
            job_id=job.id,
            next_page=None,
            next_url=None,
            processed_count=synced_count,
            completed_for_job=True,
            now=now,
        )
        self._db.commit()
        return synced_count

