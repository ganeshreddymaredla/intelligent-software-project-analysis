from dataclasses import dataclass
from datetime import datetime, timezone
import re
import time
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.integrations.github.oauth_client import (
    GITHUB_API_VERSION,
    GitHubProviderError,
)

logger = get_logger(__name__)

_LINK_NEXT_RE = re.compile(r'<([^>]+)>\s*;\s*rel="next"')
MAX_DISCOVERY_PAGES = 20
TRANSIENT_STATUS_CODES = frozenset({502, 503, 504})


class GitHubUnauthorizedTokenError(AppException):
    """Raised when GitHub rejects the user access token with HTTP 401."""

    def __init__(self, message: str = "GitHub access token is unauthorized or expired.") -> None:
        super().__init__(message=message, status_code=401)


class GitHubRateLimitError(AppException):
    """Raised when GitHub primary or secondary rate limits throttle a request."""

    def __init__(self, retry_after: int = 60, message: Optional[str] = None) -> None:
        wait_seconds = max(1, retry_after)
        super().__init__(
            message=message or f"GitHub API rate limit exceeded. Please retry after {wait_seconds} seconds.",
            status_code=429,
            headers={"Retry-After": str(wait_seconds)},
        )


class GitHubPermissionError(AppException):
    """Raised when GitHub denies access due to missing permissions or suspended installation."""

    def __init__(self, message: str = "GitHub installation permissions are insufficient or suspended.") -> None:
        super().__init__(message=message, status_code=403)


class GitHubResourceNotFoundError(AppException):
    """Raised when a GitHub installation or repository does not exist or is inaccessible."""

    def __init__(self, message: str = "Requested GitHub resource could not be found.") -> None:
        super().__init__(message=message, status_code=404)


@dataclass(frozen=True)
class GitHubInstallationDTO:
    """Normalized representation of an item returned by GET /user/installations."""

    github_installation_id: int
    github_account_id: int
    account_login: str
    account_type: str
    account_avatar_url: Optional[str]
    html_url: Optional[str]
    repository_selection: str
    status: str
    permissions: dict[str, Any]
    suspended_at: Optional[datetime]


@dataclass(frozen=True)
class GitHubRepositoryDTO:
    """Normalized representation of a repository returned by GET /user/installations/{id}/repositories."""

    github_repo_id: int
    node_id: Optional[str]
    name: str
    full_name: str
    description: Optional[str]
    html_url: str
    owner_github_id: int
    owner_login: str
    owner_type: str
    visibility: str
    is_private: bool
    default_branch: str
    language: Optional[str]
    is_archived: bool
    is_disabled: bool
    is_fork: bool
    stargazers_count: int
    forks_count: int
    open_issues_count: int
    github_created_at: Optional[datetime]
    github_updated_at: Optional[datetime]
    github_pushed_at: Optional[datetime]


def _parse_github_datetime(raw: object) -> Optional[datetime]:
    if not isinstance(raw, str) or not raw.strip():
        return None
    normalized = raw.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _same_origin(candidate_url: str, base_url: str) -> bool:
    cand = urlsplit(candidate_url.strip())
    base = urlsplit(base_url.strip())
    return (
        cand.scheme in {"http", "https"}
        and cand.scheme == base.scheme
        and cand.netloc.lower() == base.netloc.lower()
    )


def parse_next_link_url(link_header: Optional[str], api_base_url: str) -> Optional[str]:
    """Extract and origin-validate rel='next' URL from GitHub Link header."""
    if not link_header or not isinstance(link_header, str):
        return None
    match = _LINK_NEXT_RE.search(link_header)
    if not match:
        return None
    next_url = match.group(1).strip()
    if not _same_origin(next_url, api_base_url):
        logger.warning("Ignored GitHub pagination Link header outside configured API origin.")
        return None
    return next_url


def _compute_retry_after_seconds(headers: httpx.Headers) -> int:
    raw_retry = headers.get("retry-after")
    if raw_retry and raw_retry.strip().isdigit():
        return max(1, int(raw_retry.strip()))

    raw_reset = headers.get("x-ratelimit-reset")
    if raw_reset and raw_reset.strip().isdigit():
        reset_epoch = int(raw_reset.strip())
        now_epoch = int(datetime.now(timezone.utc).timestamp())
        return max(1, reset_epoch - now_epoch)

    return 60


def _is_rate_limit_response(response: httpx.Response) -> bool:
    if response.status_code == 429:
        return True
    if response.status_code != 403:
        return False
    if response.headers.get("retry-after") is not None:
        return True
    if response.headers.get("x-ratelimit-remaining") == "0":
        return True
    body_lower = response.text.lower()
    return "rate limit" in body_lower


class GitHubRepositoryClient:
    """Rate-limit-aware REST client for GitHub App installation and repository discovery."""

    def __init__(self, settings: Settings, http_client: Optional[httpx.Client] = None) -> None:
        self._settings = settings
        self._http_client = http_client

    def _headers(self, access_token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
            "User-Agent": self._settings.APP_NAME,
        }

    def _request_with_retry(
        self,
        url: str,
        *,
        access_token: str,
        params: Optional[dict[str, Any]] = None,
    ) -> httpx.Response:
        max_retries = max(0, int(self._settings.GITHUB_API_MAX_RETRIES))
        timeout = float(self._settings.GITHUB_API_TIMEOUT_SECONDS)

        for attempt in range(max_retries + 1):
            try:
                if self._http_client is not None:
                    response = self._http_client.request(
                        "GET",
                        url,
                        headers=self._headers(access_token),
                        params=params,
                    )
                else:
                    with httpx.Client(timeout=timeout) as client:
                        response = client.request(
                            "GET",
                            url,
                            headers=self._headers(access_token),
                            params=params,
                        )
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                logger.warning(
                    "GitHub API transient transport error on attempt %s (%s).",
                    attempt + 1,
                    type(exc).__name__,
                )
                if attempt < max_retries:
                    time.sleep(min(0.25 * (attempt + 1), 1.0))
                    continue
                raise GitHubProviderError("GitHub API timed out or could not be reached.", status_code=502) from exc
            except httpx.HTTPError as exc:
                logger.warning("GitHub API HTTP error (%s).", type(exc).__name__)
                raise GitHubProviderError("GitHub API request failed.", status_code=502) from exc

            if response.status_code == 401:
                raise GitHubUnauthorizedTokenError()

            if _is_rate_limit_response(response):
                wait_seconds = _compute_retry_after_seconds(response.headers)
                logger.warning("GitHub API rate limit encountered (status=%s, retry_after=%s).", response.status_code, wait_seconds)
                raise GitHubRateLimitError(retry_after=wait_seconds)

            if response.status_code == 403:
                raise GitHubPermissionError("GitHub denied access to this installation or repository.")

            if response.status_code == 404:
                raise GitHubResourceNotFoundError("GitHub installation or repository was not found.")

            if response.status_code in TRANSIENT_STATUS_CODES:
                logger.warning("GitHub API returned transient status %s on attempt %s.", response.status_code, attempt + 1)
                if attempt < max_retries:
                    time.sleep(min(0.25 * (attempt + 1), 1.0))
                    continue
                raise GitHubProviderError("GitHub API is temporarily unavailable.", status_code=502)

            if response.status_code >= 400:
                logger.warning("GitHub API returned unexpected client/server status %s.", response.status_code)
                raise GitHubProviderError("GitHub API rejected the request.", status_code=502)

            return response

        raise GitHubProviderError("GitHub API request failed after retries.", status_code=502)

    @staticmethod
    def _normalize_installation(raw: dict[str, Any]) -> Optional[GitHubInstallationDTO]:
        inst_id = raw.get("id")
        account = raw.get("account") if isinstance(raw.get("account"), dict) else {}
        account_id = account.get("id")
        account_login = account.get("login")
        if not isinstance(inst_id, int) or not isinstance(account_id, int) or not isinstance(account_login, str):
            return None

        raw_type = account.get("type") or raw.get("target_type")
        account_type = raw_type if raw_type in {"User", "Organization"} else "User"
        raw_selection = raw.get("repository_selection")
        repo_selection = raw_selection if raw_selection in {"all", "selected"} else "selected"
        suspended_at = _parse_github_datetime(raw.get("suspended_at"))
        status = "suspended" if suspended_at is not None else "active"
        permissions = raw.get("permissions") if isinstance(raw.get("permissions"), dict) else {}

        return GitHubInstallationDTO(
            github_installation_id=inst_id,
            github_account_id=account_id,
            account_login=account_login.strip(),
            account_type=account_type,
            account_avatar_url=account.get("avatar_url") if isinstance(account.get("avatar_url"), str) else None,
            html_url=raw.get("html_url") if isinstance(raw.get("html_url"), str) else None,
            repository_selection=repo_selection,
            status=status,
            permissions={str(k): str(v) for k, v in permissions.items()},
            suspended_at=suspended_at,
        )

    @staticmethod
    def _normalize_repository(raw: dict[str, Any]) -> Optional[GitHubRepositoryDTO]:
        repo_id = raw.get("id")
        name = raw.get("name")
        full_name = raw.get("full_name")
        html_url = raw.get("html_url")
        owner = raw.get("owner") if isinstance(raw.get("owner"), dict) else {}
        owner_id = owner.get("id")
        owner_login = owner.get("login")
        if (
            not isinstance(repo_id, int)
            or not isinstance(name, str)
            or not isinstance(full_name, str)
            or not isinstance(html_url, str)
            or not isinstance(owner_id, int)
            or not isinstance(owner_login, str)
        ):
            return None

        is_private = bool(raw.get("private", False))
        raw_visibility = raw.get("visibility")
        if raw_visibility in {"public", "private", "internal"}:
            visibility = raw_visibility
        else:
            visibility = "private" if is_private else "public"

        raw_owner_type = owner.get("type")
        owner_type = raw_owner_type if raw_owner_type in {"User", "Organization", "Bot"} else "User"
        default_branch = raw.get("default_branch")
        resolved_branch = default_branch.strip() if isinstance(default_branch, str) and default_branch.strip() else "main"

        return GitHubRepositoryDTO(
            github_repo_id=repo_id,
            node_id=raw.get("node_id") if isinstance(raw.get("node_id"), str) else None,
            name=name.strip(),
            full_name=full_name.strip(),
            description=raw.get("description") if isinstance(raw.get("description"), str) else None,
            html_url=html_url.strip(),
            owner_github_id=owner_id,
            owner_login=owner_login.strip(),
            owner_type=owner_type,
            visibility=visibility,
            is_private=is_private,
            default_branch=resolved_branch,
            language=raw.get("language") if isinstance(raw.get("language"), str) else None,
            is_archived=bool(raw.get("archived", False)),
            is_disabled=bool(raw.get("disabled", False)),
            is_fork=bool(raw.get("fork", False)),
            stargazers_count=max(0, int(raw.get("stargazers_count") or 0)),
            forks_count=max(0, int(raw.get("forks_count") or 0)),
            open_issues_count=max(0, int(raw.get("open_issues_count") or 0)),
            github_created_at=_parse_github_datetime(raw.get("created_at")),
            github_updated_at=_parse_github_datetime(raw.get("updated_at")),
            github_pushed_at=_parse_github_datetime(raw.get("pushed_at")),
        )

    def list_user_installations(self, *, access_token: str) -> list[GitHubInstallationDTO]:
        """List all GitHub App installations accessible to the user's access token."""
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        next_url: Optional[str] = f"{api_base}/user/installations"
        params: Optional[dict[str, Any]] = {"per_page": 100}
        installations: list[GitHubInstallationDTO] = []

        for _ in range(MAX_DISCOVERY_PAGES):
            if not next_url:
                break
            response = self._request_with_retry(next_url, access_token=access_token, params=params)
            params = None  # Subsequent Link URLs already include query string.
            try:
                payload = response.json()
            except ValueError as exc:
                raise GitHubProviderError("GitHub returned unreadable installations metadata.") from exc

            raw_items = payload.get("installations") if isinstance(payload, dict) else None
            if not isinstance(raw_items, list):
                raise GitHubProviderError("GitHub returned an invalid installations response shape.")

            for raw_item in raw_items:
                if isinstance(raw_item, dict):
                    dto = self._normalize_installation(raw_item)
                    if dto is not None:
                        installations.append(dto)

            next_url = parse_next_link_url(response.headers.get("link"), api_base)

        return installations

    def list_installation_repositories(
        self,
        *,
        access_token: str,
        installation_id: int,
        page: int = 1,
        per_page: int = 30,
        fetch_all: bool = False,
    ) -> tuple[list[GitHubRepositoryDTO], int, bool]:
        """List repositories accessible through a specific installation for the user token."""
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        bounded_per_page = min(100, max(1, per_page))
        next_url: Optional[str] = f"{api_base}/user/installations/{installation_id}/repositories"
        params: Optional[dict[str, Any]] = {"page": max(1, page), "per_page": bounded_per_page}

        repos: list[GitHubRepositoryDTO] = []
        total_count = 0
        has_next = False
        max_loops = MAX_DISCOVERY_PAGES if fetch_all else 1

        for _ in range(max_loops):
            if not next_url:
                break
            response = self._request_with_retry(next_url, access_token=access_token, params=params)
            params = None
            try:
                payload = response.json()
            except ValueError as exc:
                raise GitHubProviderError("GitHub returned unreadable installation repositories data.") from exc

            raw_repos = payload.get("repositories") if isinstance(payload, dict) else None
            if not isinstance(raw_repos, list):
                raise GitHubProviderError("GitHub returned an invalid installation repositories response shape.")

            if isinstance(payload.get("total_count"), int):
                total_count = max(0, payload["total_count"])

            for raw_repo in raw_repos:
                if isinstance(raw_repo, dict):
                    dto = self._normalize_repository(raw_repo)
                    if dto is not None:
                        repos.append(dto)

            following = parse_next_link_url(response.headers.get("link"), api_base)
            has_next = following is not None
            next_url = following
            if not fetch_all:
                break

        if total_count == 0 and repos:
            total_count = len(repos)

        return repos, total_count, has_next
