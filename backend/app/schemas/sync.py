from datetime import datetime
from typing import Literal, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

ArtifactCategory = Literal[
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
]
SyncJobType = Literal["initial", "incremental", "manual"]


class SyncTriggerRequest(BaseModel):
    """Optional configuration payload when triggering a repository synchronization job."""

    job_type: SyncJobType = "manual"
    artifacts: Optional[list[ArtifactCategory]] = None

    @field_validator("artifacts")
    @classmethod
    def deduplicate_artifacts(cls, value: Optional[list[ArtifactCategory]]) -> Optional[list[ArtifactCategory]]:
        if value is None:
            return None
        if not value:
            raise ValueError("If provided, artifacts must contain at least one category.")
        ordered = []
        seen = set()
        for item in value:
            if item not in seen:
                seen.add(item)
                ordered.append(item)
        return ordered


class SyncArtifactStatusSummary(BaseModel):
    """Safe per-artifact synchronization status summary."""

    model_config = ConfigDict(from_attributes=True)

    artifact_type: str
    status: str
    items_synced: int
    last_started_at: Optional[datetime] = None
    last_completed_at: Optional[datetime] = None
    last_success_at: Optional[datetime] = None
    error_code: Optional[str] = None
    error_summary: Optional[str] = None


class SyncJobSummary(BaseModel):
    """User-safe representation of a repository synchronization job."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    job_type: str
    status: str
    requested_artifacts: list[str]
    current_stage: Optional[str] = None
    stages_total: int
    stages_completed: int
    progress_percent: int
    items_processed: int
    history_window_days: int
    history_max_records: int
    retry_count: int
    max_retries: int
    next_retry_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    last_heartbeat_at: Optional[datetime] = None
    error_code: Optional[str] = None
    error_summary: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class RepositorySyncStatusResponse(BaseModel):
    """Response for GET /api/v1/repositories/{repository_id}/sync/status."""

    repository_id: uuid.UUID
    sync_status: str
    last_successful_sync_at: Optional[datetime] = None
    active_job: Optional[SyncJobSummary] = None
    latest_job: Optional[SyncJobSummary] = None
    artifact_statuses: list[SyncArtifactStatusSummary] = Field(default_factory=list)


class RepositorySyncJobListResponse(BaseModel):
    """Paginated response for GET /api/v1/repositories/{repository_id}/sync/jobs."""

    repository_id: uuid.UUID
    jobs: list[SyncJobSummary]
    total: int
    page: int
    per_page: int
    has_next: bool
