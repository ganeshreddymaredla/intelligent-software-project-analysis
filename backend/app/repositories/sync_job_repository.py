from datetime import datetime
from typing import Optional
import uuid

from sqlalchemy import asc, desc, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.sync import (
    ALLOWED_ARTIFACT_TYPES,
    RepositoryArtifactSyncStatus,
    RepositorySyncCheckpoint,
    RepositorySyncJob,
    VALID_SYNC_JOB_TRANSITIONS,
)


def _validate_transition(current_status: str, target_status: str) -> None:
    allowed = VALID_SYNC_JOB_TRANSITIONS.get(current_status, frozenset())
    if target_status not in allowed:
        raise ValueError(f"Invalid sync job status transition: {current_status!r} -> {target_status!r}")


class SyncJobAlreadyActiveError(Exception):
    """Raised when an active (pending/running) sync job already exists for a repository."""


class SyncJobRepository:
    """PostgreSQL persistence layer for sync jobs, checkpoints, and per-artifact sync statuses."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_active_job_for_repository(self, repository_id: uuid.UUID) -> Optional[RepositorySyncJob]:
        stmt = select(RepositorySyncJob).where(
            RepositorySyncJob.repository_id == repository_id,
            RepositorySyncJob.status.in_(("pending", "running")),
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def enqueue_job(
        self,
        *,
        repository_id: uuid.UUID,
        initiating_user_id: uuid.UUID,
        github_connection_id: Optional[uuid.UUID],
        installation_id: Optional[uuid.UUID],
        job_type: str,
        requested_artifacts: list[str],
        history_window_days: int,
        history_max_records: int,
        max_retries: int,
        now: datetime,
    ) -> RepositorySyncJob:
        """Insert a new pending sync job guarded by the partial unique active-job index."""
        job = RepositorySyncJob(
            repository_id=repository_id,
            initiating_user_id=initiating_user_id,
            github_connection_id=github_connection_id,
            installation_id=installation_id,
            job_type=job_type,
            status="pending",
            requested_artifacts=requested_artifacts,
            current_stage=None,
            stages_total=len(requested_artifacts),
            stages_completed=0,
            progress_percent=0,
            items_processed=0,
            history_window_days=history_window_days,
            history_max_records=history_max_records,
            max_retries=max_retries,
            created_at=now,
            updated_at=now,
        )
        self._db.add(job)
        try:
            self._db.flush()
        except IntegrityError as exc:
            self._db.rollback()
            raise SyncJobAlreadyActiveError() from exc
        return job

    def get_job_by_id(self, job_id: uuid.UUID) -> Optional[RepositorySyncJob]:
        return self._db.execute(
            select(RepositorySyncJob).where(RepositorySyncJob.id == job_id)
        ).scalar_one_or_none()

    def get_job_for_user(
        self,
        *,
        repository_id: uuid.UUID,
        job_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> Optional[RepositorySyncJob]:
        stmt = select(RepositorySyncJob).where(
            RepositorySyncJob.id == job_id,
            RepositorySyncJob.repository_id == repository_id,
            RepositorySyncJob.initiating_user_id == user_id,
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def get_latest_job_for_user(
        self,
        *,
        repository_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> Optional[RepositorySyncJob]:
        stmt = (
            select(RepositorySyncJob)
            .where(
                RepositorySyncJob.repository_id == repository_id,
                RepositorySyncJob.initiating_user_id == user_id,
            )
            .order_by(desc(RepositorySyncJob.created_at), desc(RepositorySyncJob.id))
            .limit(1)
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def get_last_successful_sync_at_for_user(
        self,
        *,
        repository_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> Optional[datetime]:
        stmt = (
            select(RepositorySyncJob.completed_at)
            .where(
                RepositorySyncJob.repository_id == repository_id,
                RepositorySyncJob.initiating_user_id == user_id,
                RepositorySyncJob.status.in_(("completed", "partially_completed")),
                RepositorySyncJob.completed_at.is_not(None),
            )
            .order_by(desc(RepositorySyncJob.completed_at))
            .limit(1)
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def get_latest_jobs_map_for_user_repos(
        self,
        *,
        user_id: uuid.UUID,
        repository_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, tuple[Optional[RepositorySyncJob], Optional[datetime]]]:
        """Batch fetch (latest_job, last_successful_sync_at) per repository strictly owned by user_id."""
        if not repository_ids:
            return {}

        jobs = list(
            self._db.execute(
                select(RepositorySyncJob)
                .where(
                    RepositorySyncJob.initiating_user_id == user_id,
                    RepositorySyncJob.repository_id.in_(repository_ids),
                )
                .order_by(desc(RepositorySyncJob.created_at))
            )
            .scalars()
            .all()
        )
        latest_by_repo: dict[uuid.UUID, RepositorySyncJob] = {}
        last_success_by_repo: dict[uuid.UUID, datetime] = {}
        for job in jobs:
            if job.repository_id not in latest_by_repo:
                latest_by_repo[job.repository_id] = job
            if (
                job.repository_id not in last_success_by_repo
                and job.status in {"completed", "partially_completed"}
                and job.completed_at is not None
            ):
                last_success_by_repo[job.repository_id] = job.completed_at

        return {
            repo_id: (latest_by_repo.get(repo_id), last_success_by_repo.get(repo_id))
            for repo_id in repository_ids
        }

    def list_jobs_for_user(
        self,
        *,
        repository_id: uuid.UUID,
        user_id: uuid.UUID,
        page: int = 1,
        per_page: int = 20,
    ) -> tuple[list[RepositorySyncJob], int]:
        base_where = (
            RepositorySyncJob.repository_id == repository_id,
            RepositorySyncJob.initiating_user_id == user_id,
        )
        total = int(
            self._db.execute(select(func.count()).select_from(RepositorySyncJob).where(*base_where)).scalar_one()
        )
        offset = max(0, (page - 1) * per_page)
        rows = list(
            self._db.execute(
                select(RepositorySyncJob)
                .where(*base_where)
                .order_by(desc(RepositorySyncJob.created_at), desc(RepositorySyncJob.id))
                .offset(offset)
                .limit(per_page)
            )
            .scalars()
            .all()
        )
        return rows, total

    def list_artifact_statuses_for_user(
        self,
        *,
        repository_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> list[RepositoryArtifactSyncStatus]:
        """Return per-artifact sync status rows only when associated with caller's jobs."""
        stmt = (
            select(RepositoryArtifactSyncStatus)
            .join(
                RepositorySyncJob,
                RepositoryArtifactSyncStatus.last_sync_job_id == RepositorySyncJob.id,
            )
            .where(
                RepositoryArtifactSyncStatus.repository_id == repository_id,
                RepositorySyncJob.initiating_user_id == user_id,
            )
        )
        rows = list(self._db.execute(stmt).scalars().all())
        order_index = {name: idx for idx, name in enumerate(ALLOWED_ARTIFACT_TYPES)}
        rows.sort(key=lambda item: order_index.get(item.artifact_type, 999))
        return rows

    def recover_stale_jobs(
        self,
        *,
        stale_before: datetime,
        now: datetime,
    ) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
        """Requeue or fail abandoned running jobs whose worker heartbeat expired."""
        stmt = (
            select(RepositorySyncJob)
            .where(
                RepositorySyncJob.status == "running",
                or_(
                    RepositorySyncJob.last_heartbeat_at <= stale_before,
                    (
                        RepositorySyncJob.last_heartbeat_at.is_(None)
                        & (RepositorySyncJob.started_at <= stale_before)
                    ),
                ),
            )
            .with_for_update(skip_locked=True)
        )
        stale_jobs = list(self._db.execute(stmt).scalars().all())
        requeued: list[uuid.UUID] = []
        failed: list[uuid.UUID] = []

        for job in stale_jobs:
            if job.retry_count < job.max_retries:
                _validate_transition(job.status, "pending")
                job.status = "pending"
                job.retry_count += 1
                job.next_retry_at = now
                job.worker_id = None
                job.claim_token = None
                job.error_code = "STALE_JOB_RECOVERED"
                job.error_summary = "Worker lease expired; synchronization resumed automatically."
                job.updated_at = now
                requeued.append(job.id)
            else:
                _validate_transition(job.status, "failed")
                job.status = "failed"
                job.completed_at = now
                job.worker_id = None
                job.claim_token = None
                job.error_code = "STALE_WORKER_TIMEOUT"
                job.error_summary = "Synchronization worker timed out after maximum recovery attempts."
                job.updated_at = now
                failed.append(job.id)

        if stale_jobs:
            self._db.commit()
        return requeued, failed

    def claim_next_pending_job(
        self,
        *,
        worker_id: str,
        now: datetime,
    ) -> Optional[RepositorySyncJob]:
        """Atomically claim the oldest eligible pending job using SKIP LOCKED."""
        stmt = (
            select(RepositorySyncJob)
            .where(
                RepositorySyncJob.status == "pending",
                or_(
                    RepositorySyncJob.next_retry_at.is_(None),
                    RepositorySyncJob.next_retry_at <= now,
                ),
            )
            .order_by(asc(RepositorySyncJob.created_at), asc(RepositorySyncJob.id))
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        job = self._db.execute(stmt).scalar_one_or_none()
        if job is None:
            return None

        _validate_transition(job.status, "running")
        job.status = "running"
        job.worker_id = worker_id[:120]
        job.claim_token = uuid.uuid4()
        if job.started_at is None:
            job.started_at = now
        job.last_heartbeat_at = now
        job.next_retry_at = None
        job.updated_at = now
        self._db.commit()
        self._db.refresh(job)
        return job

    def update_job_lease_progress(
        self,
        *,
        job_id: uuid.UUID,
        claim_token: uuid.UUID,
        now: datetime,
        current_stage: Optional[str] = None,
        stages_completed: Optional[int] = None,
        progress_percent: Optional[int] = None,
        items_processed_delta: int = 0,
    ) -> bool:
        """Fenced heartbeat & progress update; returns False if job lease was lost."""
        values: dict = {
            "last_heartbeat_at": now,
            "updated_at": now,
        }
        if current_stage is not None:
            values["current_stage"] = current_stage
        if stages_completed is not None:
            values["stages_completed"] = stages_completed
        if progress_percent is not None:
            values["progress_percent"] = max(0, min(100, progress_percent))
        if items_processed_delta > 0:
            values["items_processed"] = RepositorySyncJob.items_processed + items_processed_delta

        stmt = (
            update(RepositorySyncJob)
            .where(
                RepositorySyncJob.id == job_id,
                RepositorySyncJob.status == "running",
                RepositorySyncJob.claim_token == claim_token,
            )
            .values(**values)
        )
        result = self._db.execute(stmt)
        self._db.commit()
        return (result.rowcount or 0) == 1

    def transition_running_job(
        self,
        *,
        job_id: uuid.UUID,
        claim_token: uuid.UUID,
        target_status: str,
        now: datetime,
        stages_completed: Optional[int] = None,
        progress_percent: Optional[int] = None,
        error_code: Optional[str] = None,
        error_summary: Optional[str] = None,
        next_retry_at: Optional[datetime] = None,
        increment_retry: bool = False,
    ) -> bool:
        """Enforce state transition and lease fencing when finishing or retrying a running job."""
        _validate_transition("running", target_status)
        values: dict = {
            "status": target_status,
            "worker_id": None,
            "claim_token": None,
            "error_code": error_code,
            "error_summary": error_summary[:1000] if error_summary else None,
            "next_retry_at": next_retry_at,
            "updated_at": now,
        }
        if stages_completed is not None:
            values["stages_completed"] = stages_completed
        if progress_percent is not None:
            values["progress_percent"] = max(0, min(100, progress_percent))
        if increment_retry:
            values["retry_count"] = RepositorySyncJob.retry_count + 1
        if target_status in {"completed", "partially_completed", "failed", "cancelled"}:
            values["completed_at"] = now
            values["last_heartbeat_at"] = now
            values["current_stage"] = None

        stmt = (
            update(RepositorySyncJob)
            .where(
                RepositorySyncJob.id == job_id,
                RepositorySyncJob.status == "running",
                RepositorySyncJob.claim_token == claim_token,
            )
            .values(**values)
        )
        result = self._db.execute(stmt)
        self._db.commit()
        return (result.rowcount or 0) == 1

    def get_checkpoint(
        self,
        *,
        repository_id: uuid.UUID,
        artifact_type: str,
        scope_key: str = "",
    ) -> Optional[RepositorySyncCheckpoint]:
        stmt = select(RepositorySyncCheckpoint).where(
            RepositorySyncCheckpoint.repository_id == repository_id,
            RepositorySyncCheckpoint.artifact_type == artifact_type,
            RepositorySyncCheckpoint.scope_key == scope_key,
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def upsert_checkpoint(
        self,
        *,
        repository_id: uuid.UUID,
        artifact_type: str,
        scope_key: str,
        job_id: uuid.UUID,
        next_page: Optional[int],
        next_url: Optional[str],
        processed_count: int,
        last_seen_github_id: Optional[int] = None,
        watermark_updated_at: Optional[datetime] = None,
        last_etag: Optional[str] = None,
        last_commit_sha: Optional[str] = None,
        completed_for_job: bool = False,
        now: datetime,
    ) -> None:
        """Atomically persist page/cursor checkpoint so interrupted runs resume cleanly."""
        values = {
            "id": uuid.uuid4(),
            "repository_id": repository_id,
            "artifact_type": artifact_type,
            "scope_key": scope_key,
            "last_sync_job_id": job_id,
            "in_progress_job_id": None if completed_for_job else job_id,
            "completed_job_id": job_id if completed_for_job else None,
            "next_page": next_page,
            "next_url": next_url[:1024] if next_url else None,
            "last_etag": last_etag[:255] if last_etag else None,
            "last_commit_sha": last_commit_sha[:64] if last_commit_sha else None,
            "last_seen_github_id": last_seen_github_id,
            "processed_count": max(0, processed_count),
            "created_at": now,
            "updated_at": now,
        }
        update_set: dict = {
            "last_sync_job_id": job_id,
            "in_progress_job_id": None if completed_for_job else job_id,
            "next_page": next_page,
            "next_url": next_url[:1024] if next_url else None,
            "processed_count": max(0, processed_count),
            "updated_at": now,
        }
        if completed_for_job:
            update_set["completed_job_id"] = job_id
        if last_etag is not None:
            update_set["last_etag"] = last_etag[:255]
        if last_commit_sha is not None:
            update_set["last_commit_sha"] = last_commit_sha[:64]
        if last_seen_github_id is not None:
            update_set["last_seen_github_id"] = last_seen_github_id
        if watermark_updated_at is not None:
            values["watermark_updated_at"] = watermark_updated_at
            update_set["watermark_updated_at"] = func.greatest(
                RepositorySyncCheckpoint.watermark_updated_at,
                watermark_updated_at,
            )

        stmt = (
            pg_insert(RepositorySyncCheckpoint)
            .values(**values)
            .on_conflict_do_update(
                constraint="uq_sync_checkpoints_repo_artifact_scope",
                set_=update_set,
            )
        )
        self._db.execute(stmt)

    def upsert_artifact_status(
        self,
        *,
        repository_id: uuid.UUID,
        artifact_type: str,
        status: str,
        job_id: uuid.UUID,
        items_synced: int,
        now: datetime,
        started_at: Optional[datetime] = None,
        completed_at: Optional[datetime] = None,
        success_at: Optional[datetime] = None,
        error_code: Optional[str] = None,
        error_summary: Optional[str] = None,
    ) -> None:
        """Atomically record per-artifact sync outcome."""
        values = {
            "id": uuid.uuid4(),
            "repository_id": repository_id,
            "artifact_type": artifact_type,
            "status": status,
            "last_sync_job_id": job_id,
            "items_synced": max(0, items_synced),
            "last_started_at": started_at,
            "last_completed_at": completed_at,
            "last_success_at": success_at,
            "error_code": error_code,
            "error_summary": error_summary[:500] if error_summary else None,
            "created_at": now,
            "updated_at": now,
        }
        update_set: dict = {
            "status": status,
            "last_sync_job_id": job_id,
            "items_synced": max(0, items_synced),
            "error_code": error_code,
            "error_summary": error_summary[:500] if error_summary else None,
            "updated_at": now,
        }
        if started_at is not None:
            update_set["last_started_at"] = started_at
        if completed_at is not None:
            update_set["last_completed_at"] = completed_at
        if success_at is not None:
            update_set["last_success_at"] = success_at

        stmt = (
            pg_insert(RepositoryArtifactSyncStatus)
            .values(**values)
            .on_conflict_do_update(
                constraint="uq_artifact_sync_status_repo_type",
                set_=update_set,
            )
        )
        self._db.execute(stmt)
