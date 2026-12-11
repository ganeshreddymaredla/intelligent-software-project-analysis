import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from typing import Optional
from urllib.parse import urlencode

import httpx

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger

logger = get_logger(__name__)

GITHUB_API_VERSION = "2022-11-28"
ALLOWED_GITHUB_ACCOUNT_TYPES = frozenset({"User", "Organization", "Bot"})


class GitHubConfigurationError(AppException):
    """Raised when required GitHub App settings are missing or invalid."""

    def __init__(self, message: str = "GitHub App integration is not configured.") -> None:
        super().__init__(message=message, status_code=503)


class GitHubProviderError(AppException):
    """Raised when GitHub upstream HTTP requests fail safely."""

    def __init__(
        self,
        message: str = "GitHub authorization service could not be reached.",
        status_code: int = 502,
    ) -> None:
        super().__init__(message=message, status_code=status_code)


class GitHubRefreshInvalidError(AppException):
    """Raised when GitHub rejects a refresh token as expired, revoked, or invalid."""

    def __init__(
        self,
        message: str = "GitHub authorization expired or was revoked. Please reconnect.",
    ) -> None:
        super().__init__(message=message, status_code=401)


@dataclass(frozen=True)
class GitHubTokenBundle:
    """Validated OAuth token exchange response returned by GitHub."""

    access_token: str
    token_type: str
    scope: str
    refresh_token: Optional[str]
    access_token_expires_at: Optional[datetime]
    refresh_token_expires_at: Optional[datetime]


@dataclass(frozen=True)
class GitHubUserIdentity:
    """Stable external GitHub account identity returned by /user."""

    github_user_id: int
    login: str
    display_name: Optional[str]
    avatar_url: Optional[str]
    html_url: str
    account_type: str


def generate_oauth_state() -> tuple[str, str]:
    """Generate a high-entropy OAuth state token and its SHA-256 hex digest."""
    raw_state = secrets.token_urlsafe(32)
    return raw_state, hash_oauth_state(raw_state)


def hash_oauth_state(raw_state: str) -> str:
    """Hash a raw OAuth state token with SHA-256 for storage/lookup."""
    return hashlib.sha256(raw_state.encode("utf-8")).hexdigest()


def generate_pkce_pair() -> tuple[str, str]:
    """Generate a PKCE verifier and S256 Base64URL challenge."""
    code_verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return code_verifier, code_challenge


def build_authorize_url(settings: Settings, state: str, code_challenge: str) -> str:
    """Build GitHub App web application authorization URL with PKCE S256 and offline_access."""
    params = urlencode(
        {
            "client_id": settings.GITHUB_APP_CLIENT_ID,
            "redirect_uri": settings.GITHUB_APP_CALLBACK_URL,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "scope": "offline_access",
        }
    )
    base_url = settings.GITHUB_OAUTH_AUTHORIZE_URL.rstrip("?")
    return f"{base_url}?{params}"


def _compute_expiry(expires_in: object, now: datetime) -> Optional[datetime]:
    if isinstance(expires_in, (int, float)) and expires_in > 0:
        return now + timedelta(seconds=int(expires_in))
    return None


def _parse_token_response(payload: dict, now: datetime) -> GitHubTokenBundle:
    access_token = payload.get("access_token")
    if not isinstance(access_token, str) or not access_token.strip():
        raise GitHubProviderError("GitHub did not return a valid access token.", status_code=502)

    refresh_token_raw = payload.get("refresh_token")
    refresh_token = (
        refresh_token_raw.strip()
        if isinstance(refresh_token_raw, str) and refresh_token_raw.strip()
        else None
    )
    token_type_raw = payload.get("token_type")
    token_type = (
        token_type_raw.strip().lower()
        if isinstance(token_type_raw, str) and token_type_raw.strip()
        else "bearer"
    )
    scope_raw = payload.get("scope")
    scope = (
        scope_raw.strip()
        if isinstance(scope_raw, str) and scope_raw.strip()
        else "offline_access"
    )

    return GitHubTokenBundle(
        access_token=access_token.strip(),
        token_type=token_type,
        scope=scope,
        refresh_token=refresh_token,
        access_token_expires_at=_compute_expiry(payload.get("expires_in"), now),
        refresh_token_expires_at=_compute_expiry(payload.get("refresh_token_expires_in"), now),
    )


class GitHubOAuthClient:
    """HTTP adapter for GitHub App user authorization, identity lookup, refresh, and revocation."""

    def __init__(self, settings: Settings, http_client: Optional[httpx.Client] = None) -> None:
        self._settings = settings
        self._http_client = http_client

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        if self._http_client is not None:
            return self._http_client.request(method, url, **kwargs)
        with httpx.Client(timeout=15.0) as client:
            return client.request(method, url, **kwargs)

    def exchange_code(self, *, code: str, code_verifier: str) -> GitHubTokenBundle:
        """Exchange authorization code and PKCE verifier server-side for GitHub user tokens."""
        try:
            response = self._request(
                "POST",
                self._settings.GITHUB_OAUTH_TOKEN_URL,
                headers={"Accept": "application/json"},
                json={
                    "client_id": self._settings.GITHUB_APP_CLIENT_ID,
                    "client_secret": self._settings.GITHUB_APP_CLIENT_SECRET,
                    "code": code,
                    "redirect_uri": self._settings.GITHUB_APP_CALLBACK_URL,
                    "code_verifier": code_verifier,
                },
            )
        except httpx.HTTPError as exc:
            logger.warning("GitHub token exchange HTTP transport error (%s).", type(exc).__name__)
            raise GitHubProviderError("Failed to communicate with GitHub authorization server.") from exc

        if response.status_code >= 400:
            logger.warning("GitHub token exchange returned HTTP %s.", response.status_code)
            raise GitHubProviderError("GitHub rejected the authorization exchange.", status_code=502)

        try:
            payload = response.json()
        except ValueError as exc:
            raise GitHubProviderError("GitHub returned an unreadable token response.") from exc

        if not isinstance(payload, dict) or payload.get("error"):
            error_code = str(payload.get("error", "unknown_error")) if isinstance(payload, dict) else "invalid"
            logger.warning("GitHub token exchange reported provider error (%s).", error_code)
            raise GitHubProviderError("GitHub authorization exchange was rejected.", status_code=502)

        return _parse_token_response(payload, datetime.now(timezone.utc))

    def refresh_access_token(self, *, refresh_token: str) -> GitHubTokenBundle:
        """Rotate a GitHub App user refresh token to obtain fresh access and refresh tokens."""
        try:
            response = self._request(
                "POST",
                self._settings.GITHUB_OAUTH_TOKEN_URL,
                headers={"Accept": "application/json"},
                json={
                    "client_id": self._settings.GITHUB_APP_CLIENT_ID,
                    "client_secret": self._settings.GITHUB_APP_CLIENT_SECRET,
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                },
            )
        except httpx.HTTPError as exc:
            logger.warning("GitHub refresh HTTP transport error (%s).", type(exc).__name__)
            raise GitHubProviderError("Failed to refresh GitHub authorization due to network error.") from exc

        if response.status_code in (400, 401, 403):
            logger.warning("GitHub refresh rejected with HTTP %s.", response.status_code)
            raise GitHubRefreshInvalidError()

        if response.status_code >= 500:
            logger.warning("GitHub refresh upstream failure HTTP %s.", response.status_code)
            raise GitHubProviderError("GitHub authorization service is temporarily unavailable.", status_code=502)

        try:
            payload = response.json()
        except ValueError as exc:
            raise GitHubProviderError("GitHub returned an unreadable refresh response.") from exc

        if not isinstance(payload, dict):
            raise GitHubProviderError("GitHub returned an invalid refresh payload.")

        if payload.get("error"):
            err = str(payload.get("error"))
            logger.warning("GitHub refresh reported error code (%s).", err)
            if err in {"bad_refresh_token", "invalid_grant", "bad_verification_code", "expired_token"}:
                raise GitHubRefreshInvalidError()
            raise GitHubProviderError("GitHub refresh request failed.", status_code=502)

        return _parse_token_response(payload, datetime.now(timezone.utc))

    def get_authenticated_user(self, *, access_token: str) -> GitHubUserIdentity:
        """Retrieve authenticated GitHub account identity using user access token."""
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        try:
            response = self._request(
                "GET",
                f"{api_base}/user",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": GITHUB_API_VERSION,
                    "User-Agent": self._settings.APP_NAME,
                },
            )
        except httpx.HTTPError as exc:
            logger.warning("GitHub /user identity fetch HTTP error (%s).", type(exc).__name__)
            raise GitHubProviderError("Failed to retrieve GitHub account identity.") from exc

        if response.status_code == 401:
            raise GitHubProviderError("GitHub rejected the authorized access token.", status_code=502)
        if response.status_code >= 400:
            logger.warning("GitHub /user returned HTTP %s.", response.status_code)
            raise GitHubProviderError("GitHub account profile could not be retrieved.", status_code=502)

        try:
            data = response.json()
        except ValueError as exc:
            raise GitHubProviderError("GitHub returned an unreadable user profile.") from exc

        github_id = data.get("id") if isinstance(data, dict) else None
        login = data.get("login") if isinstance(data, dict) else None
        html_url = data.get("html_url") if isinstance(data, dict) else None
        if not isinstance(github_id, int) or github_id <= 0 or not isinstance(login, str) or not login.strip():
            raise GitHubProviderError("GitHub user profile lacked required stable account identifiers.")

        raw_type = data.get("type")
        account_type = raw_type if raw_type in ALLOWED_GITHUB_ACCOUNT_TYPES else "User"
        resolved_html_url = (
            html_url.strip()
            if isinstance(html_url, str) and html_url.strip()
            else f"https://github.com/{login.strip()}"
        )
        display_name = data.get("name")
        avatar_url = data.get("avatar_url")

        return GitHubUserIdentity(
            github_user_id=github_id,
            login=login.strip(),
            display_name=display_name.strip() if isinstance(display_name, str) and display_name.strip() else None,
            avatar_url=avatar_url.strip() if isinstance(avatar_url, str) and avatar_url.strip() else None,
            html_url=resolved_html_url,
            account_type=account_type,
        )

    def revoke_user_token(self, *, access_token: str) -> bool:
        """Attempt best-effort revocation of a GitHub App user access token."""
        if not (self._settings.GITHUB_APP_CLIENT_ID and self._settings.GITHUB_APP_CLIENT_SECRET):
            return False

        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        url = f"{api_base}/applications/{self._settings.GITHUB_APP_CLIENT_ID}/token"
        try:
            response = self._request(
                "DELETE",
                url,
                auth=(self._settings.GITHUB_APP_CLIENT_ID, self._settings.GITHUB_APP_CLIENT_SECRET),
                headers={
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": GITHUB_API_VERSION,
                    "User-Agent": self._settings.APP_NAME,
                },
                json={"access_token": access_token},
            )
        except httpx.HTTPError as exc:
            logger.warning("Best-effort GitHub token revocation failed (%s).", type(exc).__name__)
            return False

        if response.status_code in (204, 404):
            return True
        logger.warning("GitHub token revocation returned HTTP %s.", response.status_code)
        return False
