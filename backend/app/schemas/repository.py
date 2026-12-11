from datetime import datetime
from typing import Any, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.sync import SyncJobSummary


class GitHubInstallationSummary(BaseModel):
    """Safe GitHub App installation metadata exposed to the authenticated owner."""

    model_config = ConfigDict(from_attributes=True)

    github_installation_id: int
    github_account_id: int
    account_login: str
    account_type: str
    account_avatar_url: Optional[str] = None
    html_url: Optional[str] = None
    repository_selection: str
    status: str
    permissions: dict[str, Any] = Field(default_factory=dict)
    suspended_at: Optional[datetime] = None
    repository_count: Optional[int] = None


class GitHubInstallationListResponse(BaseModel):
    """Response for GET /api/v1/integrations/github/installations."""

    installed: bool
    installations: list[GitHubInstallationSummary]
    total_count: int
    install_url: str


class DiscoveredRepositoryItem(BaseModel):
    """Normalized repository discovered through a validated GitHub installation."""

    github_repo_id: int
    name: str
    full_name: str
    description: Optional[str] = None
    html_url: str
    owner_github_id: int
    owner_login: str
    owner_type: str
    visibility: str
    is_private: bool
    default_branch: str
    language: Optional[str] = None
    is_archived: bool
    is_disabled: bool
    is_fork: bool
    already_connected: bool
    connected_repository_id: Optional[uuid.UUID] = None


class InstallationRepositoriesResponse(BaseModel):
    """Paginated response for GET /api/v1/integrations/github/installations/{id}/repositories."""

    installation: GitHubInstallationSummary
    repositories: list[DiscoveredRepositoryItem]
    total_count: int
    page: int
    per_page: int
    has_next: bool


class RepositoryConnectRequest(BaseModel):
    """Explicit repository-selection payload validated server-side against GitHub."""

    github_installation_id: int = Field(..., gt=0)
    github_repo_ids: list[int] = Field(..., min_length=1, max_length=100)

    @field_validator("github_repo_ids")
    @classmethod
    def validate_and_deduplicate_ids(cls, value: list[int]) -> list[int]:
        deduped: list[int] = []
        seen: set[int] = set()
        for repo_id in value:
            if repo_id <= 0:
                raise ValueError("Repository IDs must be positive integers.")
            if repo_id not in seen:
                seen.add(repo_id)
                deduped.append(repo_id)
        return deduped


class ConnectedRepositorySummary(BaseModel):
    """Per-user authorized repository representation (only returned to active members)."""

    id: uuid.UUID
    github_repo_id: int
    name: str
    full_name: str
    description: Optional[str] = None
    html_url: str
    owner_github_id: int
    owner_login: str
    owner_type: str
    visibility: str
    is_private: bool
    default_branch: str
    language: Optional[str] = None
    is_archived: bool
    is_disabled: bool
    is_fork: bool
    stargazers_count: int
    forks_count: int
    open_issues_count: int
    membership_status: str
    connected_at: datetime
    last_verified_at: datetime
    last_metadata_refresh_at: datetime
    sync_status: str = "idle"
    last_synced_at: Optional[datetime] = None
    latest_sync_job: Optional[SyncJobSummary] = None


class RepositoryConnectResponse(BaseModel):
    """Result of explicit repository selection and membership creation."""

    connected_count: int
    already_connected_count: int
    repositories: list[ConnectedRepositorySummary]


class RepositoryListResponse(BaseModel):
    """User-scoped list of connected repositories."""

    repositories: list[ConnectedRepositorySummary]
    total: int


class RepositoryDisconnectResponse(BaseModel):
    """Safe confirmation of single-user repository membership disconnection."""

    message: str
    repository_id: uuid.UUID
    status: str
    disconnected_at: datetime
