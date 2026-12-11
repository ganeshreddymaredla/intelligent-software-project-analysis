from datetime import datetime
from typing import Literal, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.repository import ConnectedRepositorySummary
from app.schemas.sync import RepositorySyncStatusResponse


class RepositoryArtifactCounts(BaseModel):
    """Aggregate database counts for synchronized engineering artifacts."""

    branches: int = 0
    labels: int = 0
    milestones: int = 0
    issues: int = 0
    pull_requests: int = 0
    commits: int = 0
    pr_reviews: int = 0
    comments: int = 0
    releases: int = 0
    documents: int = 0


class RepositoryOverviewResponse(BaseModel):
    """Combined Repository Hub detail response combining repo, counts, and sync status."""

    repository: ConnectedRepositorySummary
    artifact_counts: RepositoryArtifactCounts
    sync_status: RepositorySyncStatusResponse


class RepositoryIssueSummary(BaseModel):
    """Synchronized issue record without raw provider tokens."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    github_issue_id: int
    number: int
    title: str
    body: Optional[str] = None
    state: str
    state_reason: Optional[str] = None
    author_github_id: Optional[int] = None
    author_login: Optional[str] = None
    assignee_logins: list[str] = Field(default_factory=list)
    comments_count: int
    html_url: str
    closed_at: Optional[datetime] = None
    github_created_at: Optional[datetime] = None
    github_updated_at: Optional[datetime] = None


class RepositoryIssueListResponse(BaseModel):
    """Paginated list of synchronized issues."""

    repository_id: uuid.UUID
    issues: list[RepositoryIssueSummary]
    total: int
    page: int
    per_page: int
    has_next: bool


class RepositoryPullRequestSummary(BaseModel):
    """Synchronized pull request record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    github_pr_id: int
    number: int
    title: str
    body: Optional[str] = None
    state: str
    is_draft: bool
    is_merged: bool
    head_ref: str
    head_sha: str
    base_ref: str
    author_github_id: Optional[int] = None
    author_login: Optional[str] = None
    assignee_logins: list[str] = Field(default_factory=list)
    requested_reviewer_logins: list[str] = Field(default_factory=list)
    html_url: str
    merged_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    github_created_at: Optional[datetime] = None
    github_updated_at: Optional[datetime] = None


class RepositoryPullRequestListResponse(BaseModel):
    """Paginated list of synchronized pull requests."""

    repository_id: uuid.UUID
    pull_requests: list[RepositoryPullRequestSummary]
    total: int
    page: int
    per_page: int
    has_next: bool


class RepositoryCommitSummary(BaseModel):
    """Synchronized commit summary entry for paginated listing."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    sha: str
    message: str
    message_summary: str
    author_name: Optional[str] = None
    author_login: Optional[str] = None
    committer_name: Optional[str] = None
    committer_login: Optional[str] = None
    authored_at: Optional[datetime] = None
    committed_at: Optional[datetime] = None
    html_url: str
    verification_verified: bool
    verification_reason: Optional[str] = None
    parent_shas: list[str] = Field(default_factory=list)
    additions: int
    deletions: int
    total_changes: int
    files_count: int
    details_synced_at: Optional[datetime] = None


class RepositoryCommitListResponse(BaseModel):
    """Paginated list of commits for a repository."""

    repository_id: uuid.UUID
    commits: list[RepositoryCommitSummary]
    total: int
    page: int
    per_page: int
    has_next: bool


class RepositoryCommitFileSummary(BaseModel):
    """Changed file details inside a commit."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    file_path: str
    filename: str
    status: str
    additions: int
    deletions: int
    changes: int
    previous_filename: Optional[str] = None
    patch: Optional[str] = None
    has_patch: bool
    blob_url: Optional[str] = None
    raw_url: Optional[str] = None
    sha: Optional[str] = None


class RepositoryCommitDetailResponse(BaseModel):
    """Detailed commit metadata and changed files."""

    commit: RepositoryCommitSummary
    files: list[RepositoryCommitFileSummary]


class RepositoryPullRequestReviewSummary(BaseModel):
    """Pull request review record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    pull_request_id: uuid.UUID
    github_review_id: int
    reviewer_github_id: Optional[int] = None
    reviewer_login: Optional[str] = None
    reviewer_type: Optional[str] = None
    state: str
    body: Optional[str] = None
    commit_sha: Optional[str] = None
    html_url: str
    submitted_at: Optional[datetime] = None
    pull_request_number: Optional[int] = None
    pull_request_title: Optional[str] = None


class RepositoryPullRequestReviewListResponse(BaseModel):
    """Paginated pull request reviews list."""

    repository_id: uuid.UUID
    pull_request_id: Optional[uuid.UUID] = None
    reviews: list[RepositoryPullRequestReviewSummary]
    total: int
    page: int
    per_page: int
    has_next: bool


CommentTypeFilter = Literal["issue_comment", "pr_review_comment", "commit_comment"]


class RepositoryCommentSummary(BaseModel):
    """Synchronized comment across issues, pull requests, or commits."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    github_comment_id: int
    comment_type: str
    author_github_id: Optional[int] = None
    author_login: Optional[str] = None
    author_type: Optional[str] = None
    author_association: Optional[str] = None
    body: str
    html_url: str
    issue_id: Optional[uuid.UUID] = None
    pull_request_id: Optional[uuid.UUID] = None
    commit_id: Optional[uuid.UUID] = None
    pr_review_id: Optional[uuid.UUID] = None
    in_reply_to_github_comment_id: Optional[int] = None
    file_path: Optional[str] = None
    line: Optional[int] = None
    commit_sha: Optional[str] = None
    github_created_at: Optional[datetime] = None
    github_updated_at: Optional[datetime] = None


class RepositoryCommentListResponse(BaseModel):
    """Paginated repository comments response."""

    repository_id: uuid.UUID
    comments: list[RepositoryCommentSummary]
    total: int
    page: int
    per_page: int
    has_next: bool


class RepositoryReleaseSummary(BaseModel):
    """Synchronized GitHub repository release."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    github_release_id: int
    tag_name: str
    target_commitish: Optional[str] = None
    name: Optional[str] = None
    body: Optional[str] = None
    is_draft: bool
    is_prerelease: bool
    author_github_id: Optional[int] = None
    author_login: Optional[str] = None
    html_url: str
    github_created_at: Optional[datetime] = None
    published_at: Optional[datetime] = None


class RepositoryReleaseListResponse(BaseModel):
    """Paginated list of releases."""

    repository_id: uuid.UUID
    releases: list[RepositoryReleaseSummary]
    total: int
    page: int
    per_page: int
    has_next: bool


class RepositoryDocumentSummary(BaseModel):
    """Repository documentation entry metadata for paginated listing."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    document_path: str
    filename: str
    file_extension: str
    doc_type: str
    blob_sha: str
    branch_name: str
    html_url: str
    raw_url: Optional[str] = None
    content_hash: str
    file_size: int
    last_fetched_at: datetime
    updated_at: datetime


class RepositoryDocumentDetailResponse(RepositoryDocumentSummary):
    """Document entry including extracted plain text content."""

    content_text: str


class RepositoryDocumentListResponse(BaseModel):
    """Paginated list of synchronized repository documents."""

    repository_id: uuid.UUID
    documents: list[RepositoryDocumentSummary]
    total: int
    page: int
    per_page: int
    has_next: bool
