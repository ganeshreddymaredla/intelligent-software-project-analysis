from datetime import datetime
from typing import Optional
import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload

from app.integrations.github.oauth_client import GitHubUserIdentity
from app.models.github import GitHubAccount, GitHubConnection, GitHubOAuthState


class GitHubRepository:
    """Database persistence layer for GitHub OAuth states, accounts, and encrypted connections."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create_oauth_state(
        self,
        *,
        user_id: uuid.UUID,
        state_hash: str,
        pkce_verifier_encrypted: str,
        encryption_key_version: str,
        expires_at: datetime,
    ) -> GitHubOAuthState:
        """Persist a short-lived, single-use OAuth state record bound to user_id."""
        record = GitHubOAuthState(
            user_id=user_id,
            state_hash=state_hash,
            pkce_verifier_encrypted=pkce_verifier_encrypted,
            encryption_key_version=encryption_key_version,
            expires_at=expires_at,
        )
        self._db.add(record)
        self._db.commit()
        self._db.refresh(record)
        return record

    def get_oauth_state_by_hash(self, state_hash: str) -> Optional[GitHubOAuthState]:
        """Look up an OAuth state row by SHA-256 state hash."""
        stmt = select(GitHubOAuthState).where(GitHubOAuthState.state_hash == state_hash)
        return self._db.execute(stmt).scalar_one_or_none()

    def try_consume_oauth_state(
        self,
        *,
        state_id: uuid.UUID,
        user_id: uuid.UUID,
        consumed_at: datetime,
    ) -> bool:
        """Atomically mark a valid unconsumed, unexpired state row as consumed."""
        from sqlalchemy import update

        stmt = (
            update(GitHubOAuthState)
            .where(
                GitHubOAuthState.id == state_id,
                GitHubOAuthState.user_id == user_id,
                GitHubOAuthState.consumed_at.is_(None),
                GitHubOAuthState.expires_at > consumed_at,
            )
            .values(consumed_at=consumed_at)
        )
        result = self._db.execute(stmt)
        self._db.commit()
        return (result.rowcount or 0) == 1

    def delete_pending_states_for_user(self, user_id: uuid.UUID) -> int:
        """Delete all OAuth state records associated with user_id."""
        stmt = delete(GitHubOAuthState).where(GitHubOAuthState.user_id == user_id)
        result = self._db.execute(stmt)
        return int(result.rowcount or 0)

    def upsert_github_account(self, identity: GitHubUserIdentity) -> GitHubAccount:
        """Create or update canonical GitHubAccount keyed by stable numeric github_user_id."""
        stmt = select(GitHubAccount).where(GitHubAccount.github_user_id == identity.github_user_id)
        account = self._db.execute(stmt).scalar_one_or_none()
        if account is None:
            account = GitHubAccount(
                github_user_id=identity.github_user_id,
                login=identity.login,
                display_name=identity.display_name,
                avatar_url=identity.avatar_url,
                html_url=identity.html_url,
                account_type=identity.account_type,
            )
            self._db.add(account)
            self._db.flush()
            return account

        account.login = identity.login
        account.display_name = identity.display_name
        account.avatar_url = identity.avatar_url
        account.html_url = identity.html_url
        account.account_type = identity.account_type
        self._db.flush()
        return account

    def get_linked_connection_for_user(
        self,
        user_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Optional[GitHubConnection]:
        """Return the user's non-disconnected GitHubConnection, optionally locked FOR UPDATE."""
        stmt = select(GitHubConnection).where(
            GitHubConnection.user_id == user_id,
            GitHubConnection.status != "disconnected",
        )
        if for_update:
            stmt = stmt.with_for_update()
        else:
            stmt = stmt.options(joinedload(GitHubConnection.github_account))
        return self._db.execute(stmt).scalar_one_or_none()

    def get_linked_connection_for_github_account(
        self,
        github_account_id: uuid.UUID,
    ) -> Optional[GitHubConnection]:
        """Return any active or reauth-pending connection using github_account_id."""
        stmt = select(GitHubConnection).where(
            GitHubConnection.github_account_id == github_account_id,
            GitHubConnection.status != "disconnected",
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def get_connection_by_user_and_account(
        self,
        user_id: uuid.UUID,
        github_account_id: uuid.UUID,
    ) -> Optional[GitHubConnection]:
        """Return existing connection record (including disconnected) for reconnect updates."""
        stmt = select(GitHubConnection).where(
            GitHubConnection.user_id == user_id,
            GitHubConnection.github_account_id == github_account_id,
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def list_linked_connections(self) -> list[GitHubConnection]:
        """Return all non-disconnected GitHubConnections (used for key-rotation operations)."""
        stmt = select(GitHubConnection).where(GitHubConnection.status != "disconnected")
        return list(self._db.execute(stmt).scalars().all())
