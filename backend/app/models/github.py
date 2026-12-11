from datetime import datetime, timezone
from typing import Optional
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

ALLOWED_GITHUB_ACCOUNT_TYPES = ("User", "Organization", "Bot")
ALLOWED_GITHUB_CONNECTION_STATUSES = ("active", "reauth_required", "disconnected")


class GitHubOAuthState(Base):
    """Short-lived, single-use, user-bound OAuth state + encrypted PKCE verifier."""

    __tablename__ = "github_oauth_states"
    __table_args__ = (
        UniqueConstraint("state_hash", name="uq_github_oauth_states_state_hash"),
        Index("ix_github_oauth_states_user_id", "user_id"),
        Index("ix_github_oauth_states_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    state_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    pkce_verifier_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    encryption_key_version: Mapped[str] = mapped_column(String(32), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    def __repr__(self) -> str:
        return f"<GitHubOAuthState id={self.id!s} user_id={self.user_id!s} consumed={self.consumed_at is not None}>"


class GitHubAccount(Base):
    """Stable external GitHub user account identity keyed by numeric GitHub user ID."""

    __tablename__ = "github_accounts"
    __table_args__ = (
        UniqueConstraint("github_user_id", name="uq_github_accounts_github_user_id"),
        CheckConstraint(
            "account_type IN ('User', 'Organization', 'Bot')",
            name="ck_github_accounts_account_type",
        ),
        Index("ix_github_accounts_login_lower", text("LOWER(login)")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    github_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    login: Mapped[str] = mapped_column(String(100), nullable=False)
    display_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    html_url: Mapped[str] = mapped_column(String(512), nullable=False)
    account_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="User",
        server_default=text("'User'"),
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

    connections: Mapped[list["GitHubConnection"]] = relationship(back_populates="github_account")

    def __repr__(self) -> str:
        return f"<GitHubAccount id={self.id!s} github_user_id={self.github_user_id} login={self.login!r}>"


class GitHubConnection(Base):
    """Per-user GitHub App authorization link storing AES-GCM encrypted tokens."""

    __tablename__ = "github_connections"
    __table_args__ = (
        UniqueConstraint("user_id", "github_account_id", name="uq_github_connections_user_account"),
        CheckConstraint(
            "status IN ('active', 'reauth_required', 'disconnected')",
            name="ck_github_connections_status",
        ),
        CheckConstraint(
            "status = 'disconnected' OR encrypted_access_token IS NOT NULL",
            name="ck_github_connections_token_present_when_linked",
        ),
        Index("ix_github_connections_status", "status"),
        Index(
            "ix_github_connections_one_linked_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("status != 'disconnected'"),
        ),
        Index(
            "ix_github_connections_one_linked_per_account",
            "github_account_id",
            unique=True,
            postgresql_where=text("status != 'disconnected'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    github_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("github_accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    encrypted_access_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    encrypted_refresh_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    access_token_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    refresh_token_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    encryption_key_version: Mapped[str] = mapped_column(String(32), nullable=False)
    token_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="bearer",
        server_default=text("'bearer'"),
    )
    granted_scope: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        default="offline_access",
        server_default=text("'offline_access'"),
    )
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )
    last_refreshed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    last_error_message: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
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

    github_account: Mapped[GitHubAccount] = relationship(back_populates="connections")

    def __repr__(self) -> str:
        return (
            f"<GitHubConnection id={self.id!s} user_id={self.user_id!s} "
            f"status={self.status!r} key_version={self.encryption_key_version!r}>"
        )
