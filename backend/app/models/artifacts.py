from datetime import datetime, timezone
from typing import Optional
import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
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

ALLOWED_ISSUE_AND_PR_STATES = ("open", "closed")
ALLOWED_COMMIT_FILE_STATUSES = ("added", "modified", "removed", "renamed", "copied", "changed", "unchanged")
ALLOWED_PR_REVIEW_STATES = ("APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED", "PENDING")
ALLOWED_COMMENT_TYPES = ("issue_comment", "pr_review_comment", "commit_comment")
ALLOWED_DOC_TYPES = ("readme", "docs", "markdown", "text")


class RepositoryBranch(Base):
    """Synchronized Git branch state for a repository."""

    __tablename__ = "repository_branches"
    __table_args__ = (
        UniqueConstraint("repository_id", "name", name="uq_repository_branches_repo_name"),
        Index("ix_repository_branches_repo_id", "repository_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    commit_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    is_default: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    is_protected: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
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



class RepositoryLabel(Base):
    """Synchronized GitHub repository label keyed uniquely by (repository_id, github_label_id)."""

    __tablename__ = "repository_labels"
    __table_args__ = (
        UniqueConstraint("repository_id", "github_label_id", name="uq_repository_labels_repo_gh_id"),
        Index("ix_repository_labels_repo_name", "repository_id", "name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    github_label_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    node_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    color: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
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



class RepositoryMilestone(Base):
    """Synchronized GitHub repository milestone."""

    __tablename__ = "repository_milestones"
    __table_args__ = (
        UniqueConstraint("repository_id", "github_milestone_id", name="uq_repository_milestones_repo_gh_id"),
        UniqueConstraint("repository_id", "number", name="uq_repository_milestones_repo_number"),
        CheckConstraint("state IN ('open', 'closed')", name="ck_repository_milestones_state"),
        CheckConstraint("open_issues_count >= 0", name="ck_repository_milestones_open_nonneg"),
        CheckConstraint("closed_issues_count >= 0", name="ck_repository_milestones_closed_nonneg"),
        Index("ix_repository_milestones_repo_state", "repository_id", "state"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    github_milestone_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    node_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    open_issues_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    closed_issues_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    creator_github_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    creator_login: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    html_url: Mapped[str] = mapped_column(String(512), nullable=False)
    due_on: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    github_created_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    github_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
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



class RepositoryIssue(Base):
    """Synchronized GitHub repository issue (strictly excludes pull requests)."""

    __tablename__ = "repository_issues"
    __table_args__ = (
        UniqueConstraint("repository_id", "github_issue_id", name="uq_repository_issues_repo_gh_id"),
        UniqueConstraint("repository_id", "number", name="uq_repository_issues_repo_number"),
        UniqueConstraint("repository_id", "id", name="uq_repository_issues_repo_id_id"),
        CheckConstraint("state IN ('open', 'closed')", name="ck_repository_issues_state"),
        CheckConstraint("comments_count >= 0", name="ck_repository_issues_comments_nonneg"),
        Index(
            "ix_repository_issues_repo_state_updated",
            "repository_id",
            "state",
            text("github_updated_at DESC"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    github_issue_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    node_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(1000), nullable=False)
    body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    state_reason: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    author_github_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    author_login: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    author_type: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    assignee_logins: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    milestone_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_milestones.id", ondelete="SET NULL"),
        nullable=True,
    )
    comments_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    is_locked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    html_url: Mapped[str] = mapped_column(String(512), nullable=False)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    github_created_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    github_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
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


    label_links: Mapped[list["RepositoryIssueLabel"]] = relationship(
        back_populates="issue",
        cascade="all, delete-orphan",
    )


class RepositoryIssueLabel(Base):
    """Many-to-many link between synchronized issues and labels."""

    __tablename__ = "repository_issue_labels"

    issue_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_issues.id", ondelete="CASCADE"),
        primary_key=True,
    )
    label_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_labels.id", ondelete="CASCADE"),
        primary_key=True,
    )

    issue: Mapped[RepositoryIssue] = relationship(back_populates="label_links")


class RepositoryPullRequest(Base):
    """Synchronized GitHub pull request populated exclusively from GitHub Pulls API."""

    __tablename__ = "repository_pull_requests"
    __table_args__ = (
        UniqueConstraint("repository_id", "github_pr_id", name="uq_repository_prs_repo_gh_id"),
        UniqueConstraint("repository_id", "number", name="uq_repository_prs_repo_number"),
        UniqueConstraint("repository_id", "id", name="uq_repository_prs_repo_id_id"),
        CheckConstraint("state IN ('open', 'closed')", name="ck_repository_prs_state"),
        Index(
            "ix_repository_prs_repo_state_updated",
            "repository_id",
            "state",
            text("github_updated_at DESC"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    github_pr_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    node_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(1000), nullable=False)
    body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    is_draft: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    is_merged: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    is_locked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    merged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    head_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    head_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    base_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    base_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    merge_commit_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    author_github_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    author_login: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    author_type: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    assignee_logins: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    requested_reviewer_logins: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    milestone_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_milestones.id", ondelete="SET NULL"),
        nullable=True,
    )
    html_url: Mapped[str] = mapped_column(String(512), nullable=False)
    github_created_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    github_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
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


    label_links: Mapped[list["RepositoryPullRequestLabel"]] = relationship(
        back_populates="pull_request",
        cascade="all, delete-orphan",
    )


class RepositoryPullRequestLabel(Base):
    """Many-to-many link between synchronized pull requests and labels."""

    __tablename__ = "repository_pr_labels"

    pull_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_pull_requests.id", ondelete="CASCADE"),
        primary_key=True,
    )
    label_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_labels.id", ondelete="CASCADE"),
        primary_key=True,
    )

    pull_request: Mapped[RepositoryPullRequest] = relationship(back_populates="label_links")


class RepositoryCommit(Base):
    """Synchronized Git commit record for a connected repository."""

    __tablename__ = "repository_commits"
    __table_args__ = (
        UniqueConstraint("repository_id", "sha", name="uq_repository_commits_repo_sha"),
        UniqueConstraint("repository_id", "id", name="uq_repository_commits_repo_id_id"),
        CheckConstraint("additions >= 0", name="ck_repository_commits_additions_nonneg"),
        CheckConstraint("deletions >= 0", name="ck_repository_commits_deletions_nonneg"),
        CheckConstraint("total_changes >= 0", name="ck_repository_commits_changes_nonneg"),
        CheckConstraint("files_count >= 0", name="ck_repository_commits_files_nonneg"),
        Index(
            "ix_repository_commits_repo_committed",
            "repository_id",
            text("committed_at DESC"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    sha: Mapped[str] = mapped_column(String(64), nullable=False)
    node_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    message_summary: Mapped[str] = mapped_column(String(500), nullable=False)
    author_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    author_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    author_github_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    author_login: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    committer_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    committer_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    committer_github_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    committer_login: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    authored_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    committed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    html_url: Mapped[str] = mapped_column(String(512), nullable=False)
    verification_verified: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    verification_reason: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    parent_shas: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    additions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    deletions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    total_changes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    files_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    details_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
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


    files: Mapped[list["RepositoryCommitFile"]] = relationship(
        back_populates="commit",
        cascade="all, delete-orphan",
    )


class RepositoryCommitFile(Base):
    """Changed file record associated with a synchronized Git commit."""

    __tablename__ = "repository_commit_files"
    __table_args__ = (
        UniqueConstraint("commit_id", "file_path", name="uq_repository_commit_files_commit_path"),
        CheckConstraint(
            "status IN ('added', 'modified', 'removed', 'renamed', 'copied', 'changed', 'unchanged')",
            name="ck_repository_commit_files_status",
        ),
        CheckConstraint("additions >= 0", name="ck_repository_commit_files_additions_nonneg"),
        CheckConstraint("deletions >= 0", name="ck_repository_commit_files_deletions_nonneg"),
        CheckConstraint("changes >= 0", name="ck_repository_commit_files_changes_nonneg"),
        Index("ix_repository_commit_files_repo_commit", "repository_id", "commit_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    commit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_commits.id", ondelete="CASCADE"),
        nullable=False,
    )
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    additions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    deletions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    changes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    previous_filename: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    patch: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    has_patch: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    blob_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    raw_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    commit: Mapped[RepositoryCommit] = relationship(back_populates="files")


class RepositoryPullRequestReview(Base):
    """Synchronized review submitted on a pull request."""

    __tablename__ = "repository_pr_reviews"
    __table_args__ = (
        UniqueConstraint("repository_id", "github_review_id", name="uq_repository_pr_reviews_repo_gh_id"),
        UniqueConstraint("repository_id", "id", name="uq_repository_pr_reviews_repo_id_id"),
        UniqueConstraint(
            "repository_id",
            "pull_request_id",
            "id",
            name="uq_repository_pr_reviews_repo_pr_id_id",
        ),
        CheckConstraint(
            "state IN ('APPROVED', 'CHANGES_REQUESTED', 'COMMENTED', 'DISMISSED', 'PENDING')",
            name="ck_repository_pr_reviews_state",
        ),
        Index(
            "ix_repository_pr_reviews_pr_submitted",
            "pull_request_id",
            text("submitted_at DESC"),
        ),
        Index("ix_repository_pr_reviews_repo_id", "repository_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    pull_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_pull_requests.id", ondelete="CASCADE"),
        nullable=False,
    )
    github_review_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    node_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    reviewer_github_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    reviewer_login: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    reviewer_type: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    state: Mapped[str] = mapped_column(String(30), nullable=False)
    body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    commit_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    html_url: Mapped[str] = mapped_column(String(512), nullable=False)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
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


    pull_request: Mapped[RepositoryPullRequest] = relationship()


class RepositoryComment(Base):
    """Synchronized repository discussion/review/commit comment with strict parent association."""

    __tablename__ = "repository_comments"
    __table_args__ = (
        UniqueConstraint(
            "repository_id",
            "comment_type",
            "github_comment_id",
            name="uq_repository_comments_repo_type_gh_id",
        ),
        CheckConstraint(
            "comment_type IN ('issue_comment', 'pr_review_comment', 'commit_comment')",
            name="ck_repository_comments_type",
        ),
        CheckConstraint(
            "("
            "(comment_type = 'commit_comment' AND commit_id IS NOT NULL AND issue_id IS NULL AND pull_request_id IS NULL AND pr_review_id IS NULL) OR "
            "(comment_type = 'issue_comment' AND issue_id IS NOT NULL AND commit_id IS NULL AND pull_request_id IS NULL AND pr_review_id IS NULL) OR "
            "(comment_type = 'pr_review_comment' AND pull_request_id IS NOT NULL AND pr_review_id IS NOT NULL AND commit_id IS NULL AND issue_id IS NULL)"
            ")",
            name="ck_repository_comments_parent_integrity",
        ),
        ForeignKeyConstraint(
            ["repository_id", "issue_id"],
            ["repository_issues.repository_id", "repository_issues.id"],
            name="fk_repository_comments_repo_issue",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["repository_id", "pull_request_id"],
            ["repository_pull_requests.repository_id", "repository_pull_requests.id"],
            name="fk_repository_comments_repo_pr",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["repository_id", "commit_id"],
            ["repository_commits.repository_id", "repository_commits.id"],
            name="fk_repository_comments_repo_commit",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["repository_id", "pr_review_id"],
            ["repository_pr_reviews.repository_id", "repository_pr_reviews.id"],
            name="fk_repository_comments_repo_pr_review",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["repository_id", "pull_request_id", "pr_review_id"],
            [
                "repository_pr_reviews.repository_id",
                "repository_pr_reviews.pull_request_id",
                "repository_pr_reviews.id",
            ],
            name="fk_repository_comments_repo_pr_review_exact",
            ondelete="CASCADE",
        ),
        Index("ix_repository_comments_repo_type_created", "repository_id", "comment_type", text("github_created_at DESC")),
        Index("ix_repository_comments_issue_id", "issue_id"),
        Index("ix_repository_comments_pr_id", "pull_request_id"),
        Index("ix_repository_comments_commit_id", "commit_id"),
        Index("ix_repository_comments_pr_review_id", "pr_review_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    github_comment_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    node_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    comment_type: Mapped[str] = mapped_column(String(30), nullable=False)
    author_github_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    author_login: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    author_type: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    author_association: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    html_url: Mapped[str] = mapped_column(String(512), nullable=False)
    issue_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    pull_request_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    commit_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    pr_review_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    in_reply_to_github_comment_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    file_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    line: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    commit_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    github_created_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    github_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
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

    issue: Mapped[Optional[RepositoryIssue]] = relationship(
        "RepositoryIssue",
        primaryjoin="and_(RepositoryComment.repository_id == RepositoryIssue.repository_id, RepositoryComment.issue_id == RepositoryIssue.id)",
        foreign_keys="[RepositoryComment.repository_id, RepositoryComment.issue_id]",
        overlaps="pull_request,commit,pr_review",
    )
    pull_request: Mapped[Optional[RepositoryPullRequest]] = relationship(
        "RepositoryPullRequest",
        primaryjoin="and_(RepositoryComment.repository_id == RepositoryPullRequest.repository_id, RepositoryComment.pull_request_id == RepositoryPullRequest.id)",
        foreign_keys="[RepositoryComment.repository_id, RepositoryComment.pull_request_id]",
        overlaps="issue,commit,pr_review",
    )
    commit: Mapped[Optional[RepositoryCommit]] = relationship(
        "RepositoryCommit",
        primaryjoin="and_(RepositoryComment.repository_id == RepositoryCommit.repository_id, RepositoryComment.commit_id == RepositoryCommit.id)",
        foreign_keys="[RepositoryComment.repository_id, RepositoryComment.commit_id]",
        overlaps="issue,pull_request,pr_review",
    )
    pr_review: Mapped[Optional[RepositoryPullRequestReview]] = relationship(
        "RepositoryPullRequestReview",
        primaryjoin="and_(RepositoryComment.repository_id == RepositoryPullRequestReview.repository_id, RepositoryComment.pr_review_id == RepositoryPullRequestReview.id)",
        foreign_keys="[RepositoryComment.repository_id, RepositoryComment.pr_review_id]",
        overlaps="issue,pull_request,commit",
    )



class RepositoryRelease(Base):
    """Synchronized GitHub repository release record."""

    __tablename__ = "repository_releases"
    __table_args__ = (
        UniqueConstraint("repository_id", "github_release_id", name="uq_repository_releases_repo_gh_id"),
        Index("ix_repository_releases_repo_published", "repository_id", text("published_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    github_release_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    node_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    tag_name: Mapped[str] = mapped_column(String(255), nullable=False)
    target_commitish: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_draft: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    is_prerelease: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    author_github_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    author_login: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    html_url: Mapped[str] = mapped_column(String(512), nullable=False)
    github_created_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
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



class RepositoryDocument(Base):
    """Synchronized text-based repository documentation file (never binary or executable)."""

    __tablename__ = "repository_documents"
    __table_args__ = (
        UniqueConstraint("repository_id", "document_path", name="uq_repository_documents_repo_path"),
        CheckConstraint(
            "doc_type IN ('readme', 'docs', 'markdown', 'text')",
            name="ck_repository_documents_doc_type",
        ),
        CheckConstraint("file_size >= 0", name="ck_repository_documents_size_nonneg"),
        Index("ix_repository_documents_repo_type", "repository_id", "doc_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    document_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    file_extension: Mapped[str] = mapped_column(String(32), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(40), nullable=False)
    blob_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    branch_name: Mapped[str] = mapped_column(String(255), nullable=False)
    html_url: Mapped[str] = mapped_column(String(512), nullable=False)
    raw_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    last_fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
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

