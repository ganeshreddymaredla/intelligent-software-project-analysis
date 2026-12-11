from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.integrations.github.crypto import VersionedTokenCipher
from app.integrations.github.oauth_client import (
    GitHubConfigurationError,
    GitHubOAuthClient,
    GitHubProviderError,
    build_authorize_url,
    generate_oauth_state,
    generate_pkce_pair,
    hash_oauth_state,
)
from app.models.github import GitHubConnection
from app.models.user import User
from app.repositories.github_repository import GitHubRepository
from app.schemas.github import (
    GitHubAccountSummary,
    GitHubConnectionStatusResponse,
    GitHubDisconnectResponse,
)

logger = get_logger(__name__)

ALLOWED_FAILURE_REASONS = frozenset(
    {
        "access_denied",
        "provider_error",
        "account_already_linked",
        "oauth_exchange_failed",
    }
)


def _append_query_param(base_url: str, key: str, value: str) -> str:
    parsed = urlsplit(base_url)
    params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    params[key] = value
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(params), parsed.fragment))


class GitHubOAuthService:
    """Service orchestrating GitHub App user authorization, status checks, and disconnection."""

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

    def _require_valid_config(self) -> None:
        try:
            self._settings.validate_github_app_config(require_oauth=True, require_encryption=True)
        except ValueError as exc:
            raise GitHubConfigurationError(str(exc)) from exc

    def start_authorization(self, user: User) -> str:
        """Create user-bound single-use state + PKCE challenge and return GitHub authorize URL."""
        self._require_valid_config()
        cipher = self._get_cipher()

        raw_state, state_hash = generate_oauth_state()
        code_verifier, code_challenge = generate_pkce_pair()
        encrypted_verifier = cipher.encrypt(code_verifier)

        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(minutes=self._settings.GITHUB_OAUTH_STATE_EXPIRE_MINUTES)

        self._repository.create_oauth_state(
            user_id=user.id,
            state_hash=state_hash,
            pkce_verifier_encrypted=encrypted_verifier.ciphertext,
            encryption_key_version=encrypted_verifier.key_version,
            expires_at=expires_at,
        )
        logger.info("Initiated GitHub App authorization flow (user_id=%s).", user.id)
        return build_authorize_url(self._settings, raw_state, code_challenge)

    def handle_callback(
        self,
        *,
        user: User,
        code: Optional[str],
        state: Optional[str],
        error: Optional[str],
    ) -> str:
        """Validate OAuth state & user binding, exchange code with PKCE, and store encrypted tokens."""
        self._require_valid_config()
        cipher = self._get_cipher()

        if not state or not state.strip():
            raise AppException("Missing OAuth state parameter.", status_code=400)

        state_hash = hash_oauth_state(state.strip())
        state_row = self._repository.get_oauth_state_by_hash(state_hash)
        if state_row is None:
            raise AppException("Invalid OAuth authorization state.", status_code=400)

        if state_row.user_id != user.id:
            logger.warning(
                "Blocked cross-user OAuth callback attempt (callback_user_id=%s, state_owner_id=%s).",
                user.id,
                state_row.user_id,
            )
            raise AppException("OAuth state does not belong to the authenticated user.", status_code=403)

        now = datetime.now(timezone.utc)
        if state_row.consumed_at is not None:
            raise AppException("OAuth authorization state has already been used.", status_code=400)

        if state_row.expires_at <= now:
            raise AppException("OAuth authorization state has expired.", status_code=400)

        consumed = self._repository.try_consume_oauth_state(
            state_id=state_row.id,
            user_id=user.id,
            consumed_at=now,
        )
        if not consumed:
            raise AppException("OAuth authorization state is no longer valid.", status_code=400)

        if error:
            reason = "access_denied" if error == "access_denied" else "provider_error"
            logger.warning("GitHub authorization declined or errored (user_id=%s, reason=%s).", user.id, reason)
            return _append_query_param(self._settings.GITHUB_APP_FRONTEND_FAILURE_URL, "reason", reason)

        if not code or not code.strip():
            raise AppException("Missing GitHub authorization code.", status_code=400)

        code_verifier = cipher.decrypt(
            state_row.pkce_verifier_encrypted,
            state_row.encryption_key_version,
        )

        token_bundle = self._oauth_client.exchange_code(
            code=code.strip(),
            code_verifier=code_verifier,
        )
        identity = self._oauth_client.get_authenticated_user(access_token=token_bundle.access_token)

        github_account = self._repository.upsert_github_account(identity)

        other_holder = self._repository.get_linked_connection_for_github_account(github_account.id)
        if other_holder is not None and other_holder.user_id != user.id:
            self._db.rollback()
            raise AppException(
                "This GitHub account is already connected to another application user.",
                status_code=409,
            )

        existing_user_conn = self._repository.get_linked_connection_for_user(user.id)
        if existing_user_conn is not None and existing_user_conn.github_account_id != github_account.id:
            self._db.rollback()
            raise AppException(
                "Disconnect your existing GitHub account before linking a different GitHub account.",
                status_code=409,
            )

        enc_access = cipher.encrypt(token_bundle.access_token)
        enc_refresh = (
            cipher.encrypt(token_bundle.refresh_token, key_version=enc_access.key_version)
            if token_bundle.refresh_token
            else None
        )

        connection = self._repository.get_connection_by_user_and_account(user.id, github_account.id)
        if connection is None:
            connection = GitHubConnection(
                user_id=user.id,
                github_account_id=github_account.id,
                encrypted_access_token=enc_access.ciphertext,
                encrypted_refresh_token=enc_refresh.ciphertext if enc_refresh else None,
                access_token_expires_at=token_bundle.access_token_expires_at,
                refresh_token_expires_at=token_bundle.refresh_token_expires_at,
                encryption_key_version=enc_access.key_version,
                token_type=token_bundle.token_type,
                granted_scope=token_bundle.scope,
                status="active",
                last_verified_at=now,
            )
            self._db.add(connection)
        else:
            connection.encrypted_access_token = enc_access.ciphertext
            connection.encrypted_refresh_token = enc_refresh.ciphertext if enc_refresh else None
            connection.access_token_expires_at = token_bundle.access_token_expires_at
            connection.refresh_token_expires_at = token_bundle.refresh_token_expires_at
            connection.encryption_key_version = enc_access.key_version
            connection.token_type = token_bundle.token_type
            connection.granted_scope = token_bundle.scope
            connection.status = "active"
            connection.last_verified_at = now
            connection.disconnected_at = None
            connection.last_error_at = None
            connection.last_error_code = None
            connection.last_error_message = None

        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise AppException(
                "Unable to link GitHub account due to an existing active connection conflict.",
                status_code=409,
            ) from exc

        logger.info(
            "Linked GitHub account safely (user_id=%s, github_user_id=%s).",
            user.id,
            github_account.github_user_id,
        )
        return self._settings.GITHUB_APP_FRONTEND_SUCCESS_URL

    def get_status(self, user: User) -> GitHubConnectionStatusResponse:
        """Return safe connection metadata for the authenticated user without any tokens."""
        connection = self._repository.get_linked_connection_for_user(user.id)
        if connection is None:
            return GitHubConnectionStatusResponse(
                connected=False,
                status="disconnected",
                reauthorization_required=False,
                account=None,
            )

        account_summary = (
            GitHubAccountSummary.model_validate(connection.github_account)
            if connection.github_account is not None
            else None
        )
        return GitHubConnectionStatusResponse(
            connected=connection.status == "active",
            status=connection.status,
            reauthorization_required=connection.status == "reauth_required",
            account=account_summary,
            access_token_expires_at=connection.access_token_expires_at,
            refresh_token_expires_at=connection.refresh_token_expires_at,
            last_refreshed_at=connection.last_refreshed_at,
            last_verified_at=connection.last_verified_at,
            last_error_code=connection.last_error_code,
            last_error_message=connection.last_error_message,
        )

    def disconnect(self, user: User) -> GitHubDisconnectResponse:
        """Revoke upstream token where supported, wipe stored credentials, and clear pending states."""
        now = datetime.now(timezone.utc)
        connection = self._repository.get_linked_connection_for_user(user.id, for_update=True)
        provider_revoked = False

        if connection is not None and connection.encrypted_access_token:
            try:
                cipher = self._get_cipher()
                access_token = cipher.decrypt(
                    connection.encrypted_access_token,
                    connection.encryption_key_version,
                )
                provider_revoked = self._oauth_client.revoke_user_token(access_token=access_token)
            except Exception as exc:
                logger.warning(
                    "Skipping upstream GitHub token revocation during disconnect (user_id=%s, reason=%s).",
                    user.id,
                    type(exc).__name__,
                )
                provider_revoked = False

            connection.status = "disconnected"
            connection.encrypted_access_token = None
            connection.encrypted_refresh_token = None
            connection.access_token_expires_at = None
            connection.refresh_token_expires_at = None
            connection.disconnected_at = now
            connection.last_error_at = None
            connection.last_error_code = None
            connection.last_error_message = None

        cleared_states = self._repository.delete_pending_states_for_user(user.id)
        self._db.commit()

        logger.info(
            "Disconnected GitHub credentials cleanly (user_id=%s, cleared_states=%s, provider_revoked=%s).",
            user.id,
            cleared_states,
            provider_revoked,
        )
        return GitHubDisconnectResponse(
            message="GitHub account disconnected successfully.",
            connected=False,
            status="disconnected",
            provider_revoked=provider_revoked,
            disconnected_at=now,
        )
