from datetime import datetime, timezone
from typing import Any, Optional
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

ALLOWED_INSTALLATION_ACCOUNT_TYPES = ("User", "Organization")
ALLOWED_REPOSITORY_SELECTIONS = ("all", "selected")
ALLOWED_INSTALLATION_STATUSES = ("active", "suspended", "removed")
ALLOWED_REPOSITORY_OWNER_TYPES = ("User", "Organization", "Bot")
ALLOWED_REPOSITORY_VISIBILITIES = ("public", "private", "internal")
ALLOWED_MEMBERSHIP_STATUSES = ("active", "disconnected", "revoked")


class RepositoryInstallation(Base):
    """GitHub App installation metadata accessible to connected users (zero tokens stored)."""

    __tablename__ = "repository_installations"
    __table_args__ = (
        UniqueConstraint("github_installation_id", name="uq_repository_installations_github_installation_id"),
        CheckConstraint(
            "account_type IN ('User', 'Organization')",
            name="ck_repository_installations_account_type",
        ),
        CheckConstraint(
            "repository_selection IN ('all', 'selected')",
            name="ck_repository_installations_repo_selection",
        ),
        CheckConstraint(
            "status IN ('active', 'suspended', 'removed')",
            name="ck_repository_installations_status",
        ),
        Index("ix_repository_installations_account_id", "github_account_id"),
        Index("ix_repository_installations_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    github_installation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    github_account_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    account_login: Mapped[str] = mapped_column(String(100), nullable=False)
    account_type: Mapped[str] = mapped_column(String(30), nullable=False, default="User")
    account_avatar_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    html_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    repository_selection: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="selected",
        server_default=text("'selected'"),
    )
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )
    permissions: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    suspended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_verified_at: Mapped[datetime] = mapped_column(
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

    installation_links: Mapped[list["RepositoryInstallationRepository"]] = relationship(
        back_populates="installation",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return (
            f"<RepositoryInstallation id={self.id!s} github_installation_id={self.github_installation_id} "
            f"login={self.account_login!r} status={self.status!r}>"
        )


class Repository(Base):
    """Canonical GitHub repository metadata keyed uniquely by numeric github_repo_id."""

    __tablename__ = "repositories"
    __table_args__ = (
        UniqueConstraint("github_repo_id", name="uq_repositories_github_repo_id"),
        CheckConstraint(
            "owner_type IN ('User', 'Organization', 'Bot')",
            name="ck_repositories_owner_type",
        ),
        CheckConstraint(
            "visibility IN ('public', 'private', 'internal')",
            name="ck_repositories_visibility",
        ),
        CheckConstraint("stargazers_count >= 0", name="ck_repositories_stargazers_nonneg"),
        CheckConstraint("forks_count >= 0", name="ck_repositories_forks_nonneg"),
        CheckConstraint("open_issues_count >= 0", name="ck_repositories_open_issues_nonneg"),
        Index("ix_repositories_full_name_lower", text("LOWER(full_name)")),
        Index("ix_repositories_owner_github_id", "owner_github_id"),
        Index("ix_repositories_visibility", "visibility"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    github_repo_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    node_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    full_name: Mapped[str] = mapped_column(String(305), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    html_url: Mapped[str] = mapped_column(String(512), nullable=False)
    owner_github_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    owner_login: Mapped[str] = mapped_column(String(100), nullable=False)
    owner_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="User",
        server_default=text("'User'"),
    )
    visibility: Mapped[str] = mapped_column(String(20), nullable=False)
    is_private: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    default_branch: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="main",
        server_default=text("'main'"),
    )
    language: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    is_archived: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    is_disabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    is_fork: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    stargazers_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    forks_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    open_issues_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    github_created_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    github_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    github_pushed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_metadata_refresh_at: Mapped[datetime] = mapped_column(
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

    installation_links: Mapped[list["RepositoryInstallationRepository"]] = relationship(
        back_populates="repository",
        cascade="all, delete-orphan",
    )
    memberships: Mapped[list["RepositoryMembership"]] = relationship(
        back_populates="repository",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return (
            f"<Repository id={self.id!s} github_repo_id={self.github_repo_id} "
            f"full_name={self.full_name!r} visibility={self.visibility!r}>"
        )


class RepositoryInstallationRepository(Base):
    """Associates discovered repositories with the GitHub App installation(s) exposing them."""

    __tablename__ = "repository_installation_repositories"
    __table_args__ = (
        UniqueConstraint(
            "installation_id",
            "repository_id",
            name="uq_repo_installation_repos_pair",
        ),
        Index("ix_repo_installation_repos_installation_id", "installation_id"),
        Index("ix_repo_installation_repos_repository_id", "repository_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    installation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repository_installations.id", ondelete="CASCADE"),
        nullable=False,
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    is_accessible: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    last_seen_at: Mapped[datetime] = mapped_column(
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

    installation: Mapped[RepositoryInstallation] = relationship(back_populates="installation_links")
    repository: Mapped[Repository] = relationship(back_populates="installation_links")


class RepositoryMembership(Base):
    """Per-user repository ownership & authorization record (strict isolation boundary)."""

    __tablename__ = "repository_memberships"
    __table_args__ = (
        UniqueConstraint("user_id", "repository_id", name="uq_repository_memberships_user_repo"),
        CheckConstraint(
            "status IN ('active', 'disconnected', 'revoked')",
            name="ck_repository_memberships_status",
        ),
        Index("ix_repository_memberships_user_status", "user_id", "status"),
        Index("ix_repository_memberships_repository_id", "repository_id"),
        Index(
            "ix_repository_memberships_active_user_repo",
            "user_id",
            "repository_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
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
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    last_verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    disconnected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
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

    repository: Mapped[Repository] = relationship(back_populates="memberships")

    def __repr__(self) -> str:
        return (
            f"<RepositoryMembership id={self.id!s} user_id={self.user_id!s} "
            f"repository_id={self.repository_id!s} status={self.status!r}>"
        )
