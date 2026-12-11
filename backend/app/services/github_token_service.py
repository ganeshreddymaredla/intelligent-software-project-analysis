from datetime import datetime, timedelta, timezone
from typing import Optional
import uuid

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.integrations.github.crypto import TokenEncryptionError, VersionedTokenCipher
from app.integrations.github.oauth_client import (
    GitHubOAuthClient,
    GitHubProviderError,
    GitHubRefreshInvalidError,
)
from app.models.github import GitHubConnection
from app.repositories.github_repository import GitHubRepository

logger = get_logger(__name__)


class GitHubNotConnectedError(AppException):
    """Raised when a user has no linked GitHub connection."""

    def __init__(self, message: str = "No GitHub account is connected.") -> None:
        super().__init__(message=message, status_code=412)


class GitHubReauthorizationRequiredError(AppException):
    """Raised when stored GitHub credentials expired or were revoked and require reconnect."""

    def __init__(
        self,
        message: str = "GitHub authorization expired or was revoked. Please reconnect your GitHub account.",
    ) -> None:
        super().__init__(message=message, status_code=401)


class GitHubTokenService:
    """Service responsible for decrypting, validating, refreshing, and rotating GitHub tokens."""

    def __init__(
        self,
        *,
        db: Session,
        repository: GitHubRepository,
        oauth_client: GitHubOAuthClient,
        settings: Settings,
        cipher: Optional[VersionedTokenCipher] = None,
    ) -> None:
        self._db = db
        self._repository = repository
        self._oauth_client = oauth_client
        self._settings = settings
        self._cipher = cipher

    def _get_cipher(self) -> VersionedTokenCipher:
        if self._cipher is None:
            self._cipher = VersionedTokenCipher.from_settings(self._settings)
        return self._cipher

    def _validate_config(self, *, require_oauth: bool) -> None:
        try:
            self._settings.validate_github_app_config(
                require_oauth=require_oauth,
                require_encryption=True,
            )
        except ValueError as exc:
            raise AppException(str(exc), status_code=503) from exc

    def _needs_refresh(self, connection: GitHubConnection, now: datetime) -> bool:
        if connection.access_token_expires_at is None:
            return False
        leeway = timedelta(seconds=self._settings.GITHUB_TOKEN_REFRESH_LEEWAY_SECONDS)
        return connection.access_token_expires_at <= (now + leeway)

    def _mark_reauth_required(
        self,
        connection: GitHubConnection,
        *,
        now: datetime,
        error_code: str,
        error_message: str,
    ) -> None:
        connection.status = "reauth_required"
        connection.encrypted_refresh_token = None
        connection.last_error_at = now
        connection.last_error_code = error_code
        connection.last_error_message = error_message[:500]
        self._db.commit()

    def get_valid_access_token(self, user_id: uuid.UUID) -> str:
        """Return a valid decrypted GitHub user access token, refreshing under DB lock if needed."""
        self._validate_config(require_oauth=False)
        cipher = self._get_cipher()

        connection = self._repository.get_linked_connection_for_user(user_id, for_update=True)
        if connection is None:
            raise GitHubNotConnectedError()

        if connection.status == "reauth_required":
            raise GitHubReauthorizationRequiredError()

        now = datetime.now(timezone.utc)
        if self._needs_refresh(connection, now):
            connection = self._refresh_locked_connection(connection, now=now, force=False)

        if not connection.encrypted_access_token:
            raise GitHubNotConnectedError()

        return cipher.decrypt(connection.encrypted_access_token, connection.encryption_key_version)

    def refresh_connection_for_user(
        self,
        user_id: uuid.UUID,
        *,
        force: bool = False,
    ) -> GitHubConnection:
        """Acquire a DB row lock and refresh the user's GitHub tokens safely."""
        self._validate_config(require_oauth=True)
        connection = self._repository.get_linked_connection_for_user(user_id, for_update=True)
        if connection is None:
            raise GitHubNotConnectedError()

        if connection.status == "reauth_required":
            raise GitHubReauthorizationRequiredError()

        now = datetime.now(timezone.utc)
        return self._refresh_locked_connection(connection, now=now, force=force)

    def _refresh_locked_connection(
        self,
        connection: GitHubConnection,
        *,
        now: datetime,
        force: bool,
    ) -> GitHubConnection:
        self._validate_config(require_oauth=True)
        cipher = self._get_cipher()

        # Re-check after lock acquisition so concurrent callers reuse a freshly rotated token.
        if not force and connection.status == "active" and not self._needs_refresh(connection, now):
            return connection

        if not connection.encrypted_refresh_token:
            self._mark_reauth_required(
                connection,
                now=now,
                error_code="REFRESH_TOKEN_MISSING",
                error_message="GitHub session expired and no refresh token is available. Please reconnect.",
            )
            raise GitHubReauthorizationRequiredError()

        if (
            connection.refresh_token_expires_at is not None
            and connection.refresh_token_expires_at <= now
        ):
            self._mark_reauth_required(
                connection,
                now=now,
                error_code="REFRESH_TOKEN_EXPIRED",
                error_message="GitHub refresh token has expired. Please reconnect your GitHub account.",
            )
            raise GitHubReauthorizationRequiredError()

        try:
            decrypted_refresh = cipher.decrypt(
                connection.encrypted_refresh_token,
                connection.encryption_key_version,
            )
        except TokenEncryptionError as exc:
            self._mark_reauth_required(
                connection,
                now=now,
                error_code="CREDENTIAL_DECRYPTION_FAILED",
                error_message="Stored GitHub credentials could not be verified. Please reconnect.",
            )
            raise GitHubReauthorizationRequiredError() from exc

        try:
            refreshed_bundle = self._oauth_client.refresh_access_token(refresh_token=decrypted_refresh)
        except GitHubRefreshInvalidError as exc:
            logger.warning(
                "GitHub refresh rejected for user connection (user_id=%s, connection_id=%s).",
                connection.user_id,
                connection.id,
            )
            self._mark_reauth_required(
                connection,
                now=now,
                error_code="REFRESH_TOKEN_INVALID",
                error_message="GitHub authorization was revoked or expired. Please reconnect.",
            )
            raise GitHubReauthorizationRequiredError() from exc
        except GitHubProviderError as exc:
            connection.last_error_at = now
            connection.last_error_code = "PROVIDER_REFRESH_ERROR"
            connection.last_error_message = str(exc)[:500]
            self._db.commit()
            raise

        enc_access = cipher.encrypt(refreshed_bundle.access_token)
        # Rotate refresh token using active key version; preserve old encrypted value re-encrypted if omitted.
        refresh_plaintext = refreshed_bundle.refresh_token or decrypted_refresh
        enc_refresh = cipher.encrypt(refresh_plaintext, key_version=enc_access.key_version)

        connection.encrypted_access_token = enc_access.ciphertext
        connection.encrypted_refresh_token = enc_refresh.ciphertext
        connection.encryption_key_version = enc_access.key_version
        connection.token_type = refreshed_bundle.token_type
        connection.granted_scope = refreshed_bundle.scope
        connection.access_token_expires_at = refreshed_bundle.access_token_expires_at
        if refreshed_bundle.refresh_token_expires_at is not None:
            connection.refresh_token_expires_at = refreshed_bundle.refresh_token_expires_at
        connection.status = "active"
        connection.last_refreshed_at = now
        connection.last_verified_at = now
        connection.last_error_at = None
        connection.last_error_code = None
        connection.last_error_message = None

        self._db.commit()
        self._db.refresh(connection)
        logger.info(
            "Refreshed GitHub user tokens cleanly (user_id=%s, connection_id=%s).",
            connection.user_id,
            connection.id,
        )
        return connection

    def rotate_encryption_keys(self, user_id: Optional[uuid.UUID] = None) -> int:
        """Re-encrypt stored GitHub tokens using the configured active encryption key version."""
        self._validate_config(require_oauth=False)
        cipher = self._get_cipher()
        active_version = cipher.active_version

        connections = (
            [conn for conn in [self._repository.get_linked_connection_for_user(user_id, for_update=True)] if conn]
            if user_id is not None
            else self._repository.list_linked_connections()
        )
        rotated_count = 0
        for conn in connections:
            if conn.encryption_key_version == active_version:
                continue
            if conn.encrypted_access_token:
                new_access = cipher.reencrypt(conn.encrypted_access_token, conn.encryption_key_version)
                conn.encrypted_access_token = new_access.ciphertext
            if conn.encrypted_refresh_token:
                new_refresh = cipher.reencrypt(conn.encrypted_refresh_token, conn.encryption_key_version)
                conn.encrypted_refresh_token = new_refresh.ciphertext
            conn.encryption_key_version = active_version
            rotated_count += 1

        if rotated_count > 0:
            self._db.commit()
        return rotated_count
