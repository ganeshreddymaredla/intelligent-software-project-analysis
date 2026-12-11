from datetime import datetime, timezone
from typing import Optional
import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

ALLOWED_SYNC_JOB_TYPES = ("initial", "incremental", "manual")
ALLOWED_SYNC_JOB_STATUSES = (
    "pending",
    "running",
    "completed",
    "partially_completed",
    "failed",
    "cancelled",
)
ALLOWED_ARTIFACT_TYPES = (
    "metadata",
    "branches",
    "labels",
    "milestones",
    "issues",
    "pull_requests",
    "commits",
    "commit_files",
    "pr_reviews",
    "comments",
    "releases",
    "documents",
)
ALLOWED_ARTIFACT_SYNC_STATUSES = (
    "pending",
    "running",
    "completed",
    "failed",
    "skipped",
)

VALID_SYNC_JOB_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"running", "cancelled", "failed"}),
    "running": frozenset({"pending", "completed", "partially_completed", "failed", "cancelled"}),
    "completed": frozenset(),
    "partially_completed": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}


class RepositorySyncJob(Base):
    """Persistent repository synchronization job with worker lease & progress metadata."""

    __tablename__ = "repository_sync_jobs"
    __table_args__ = (
        CheckConstraint(
            "job_type IN ('initial', 'incremental', 'manual')",
            name="ck_repository_sync_jobs_job_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'partially_completed', 'failed', 'cancelled')",
            name="ck_repository_sync_jobs_status",
        ),
        CheckConstraint("retry_count >= 0", name="ck_repository_sync_jobs_retry_nonneg"),
        CheckConstraint("max_retries >= 0", name="ck_repository_sync_jobs_max_retries_nonneg"),
        CheckConstraint("stages_total >= 0", name="ck_repository_sync_jobs_stages_total_nonneg"),
        CheckConstraint("stages_completed >= 0", name="ck_repository_sync_jobs_stages_done_nonneg"),
        CheckConstraint(
            "progress_percent >= 0 AND progress_percent <= 100",
            name="ck_repository_sync_jobs_progress_range",
        ),
        CheckConstraint("items_processed >= 0", name="ck_repository_sync_jobs_items_nonneg"),
        CheckConstraint("history_window_days >= 0", name="ck_repository_sync_jobs_window_nonneg"),
        CheckConstraint("history_max_records >= 0", name="ck_repository_sync_jobs_max_rec_nonneg"),
        Index(
            "ix_sync_jobs_repo_user_created",
            "repository_id",
            "initiating_user_id",
            text("created_at DESC"),
        ),
        Index("ix_sync_jobs_status_retry", "status", "next_retry_at"),
        Index(
            "ix_sync_jobs_one_active_per_repo",
            "repository_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'running')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    initiating_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    github_connection_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("github_connections.id", ondelete="SET NULL"),
        nullable=True,
    )
    installation_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_installations.id", ondelete="SET NULL"),
        nullable=True,
    )
    job_type: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="manual",
        server_default=text("'manual'"),
    )
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    requested_artifacts: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: list(ALLOWED_ARTIFACT_TYPES),
        server_default=text(
            "'[\"metadata\",\"branches\",\"labels\",\"milestones\",\"issues\",\"pull_requests\","
            "\"commits\",\"commit_files\",\"pr_reviews\",\"comments\",\"releases\",\"documents\"]'::jsonb"
        ),
    )
    current_stage: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    stages_total: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=len(ALLOWED_ARTIFACT_TYPES),
        server_default=text("12"),
    )
    stages_completed: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    progress_percent: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    items_processed: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    history_window_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=90,
        server_default=text("90"),
    )
    history_max_records: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=500,
        server_default=text("500"),
    )
    worker_id: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    claim_token: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    max_retries: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=3,
        server_default=text("3"),
    )
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_heartbeat_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    repository = relationship("Repository")

    def __repr__(self) -> str:
        return (
            f"<RepositorySyncJob id={self.id!s} repository_id={self.repository_id!s} "
            f"status={self.status!r} stage={self.current_stage!r}>"
        )


class RepositorySyncCheckpoint(Base):
    """Resumable pagination cursor & incremental watermark per repository, artifact, and scope."""

    __tablename__ = "repository_sync_checkpoints"
    __table_args__ = (
        UniqueConstraint(
            "repository_id",
            "artifact_type",
            "scope_key",
            name="uq_sync_checkpoints_repo_artifact_scope",
        ),
        CheckConstraint(
            "artifact_type IN ('metadata', 'branches', 'labels', 'milestones', 'issues', 'pull_requests', "
            "'commits', 'commit_files', 'pr_reviews', 'comments', 'releases', 'documents')",
            name="ck_sync_checkpoints_artifact_type",
        ),
        CheckConstraint("processed_count >= 0", name="ck_sync_checkpoints_processed_nonneg"),
        Index("ix_sync_checkpoints_repo_id", "repository_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    artifact_type: Mapped[str] = mapped_column(String(40), nullable=False)
    scope_key: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        default="",
        server_default=text("''"),
    )
    last_sync_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_sync_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    in_progress_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    completed_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    next_page: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    next_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    last_etag: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    watermark_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_commit_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    last_seen_github_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    processed_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class RepositoryArtifactSyncStatus(Base):
    """Latest per-artifact synchronization outcome and counts for each repository."""

    __tablename__ = "repository_artifact_sync_statuses"
    __table_args__ = (
        UniqueConstraint(
            "repository_id",
            "artifact_type",
            name="uq_artifact_sync_status_repo_type",
        ),
        CheckConstraint(
            "artifact_type IN ('metadata', 'branches', 'labels', 'milestones', 'issues', 'pull_requests', "
            "'commits', 'commit_files', 'pr_reviews', 'comments', 'releases', 'documents')",
            name="ck_artifact_sync_status_artifact_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'skipped')",
            name="ck_artifact_sync_status_status",
        ),
        CheckConstraint("items_synced >= 0", name="ck_artifact_sync_status_items_nonneg"),
        Index("ix_artifact_sync_status_repo_id", "repository_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    artifact_type: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    last_sync_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_sync_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    items_synced: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    last_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error_summary: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        onupdate=lambda: datetime.now(timezone.utc),
    )
