import base64
import binascii
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import posixpath
import re
import time
from typing import Any, Optional
from urllib.parse import quote

import httpx
import jwt

from app.core.config import Settings
from app.core.logging import get_logger
from app.integrations.github.oauth_client import GITHUB_API_VERSION, GitHubProviderError
from app.integrations.github.repository_client import (
    GitHubPermissionError,
    GitHubRateLimitError,
    GitHubRepositoryClient,
    GitHubRepositoryDTO,
    GitHubResourceNotFoundError,
    GitHubUnauthorizedTokenError,
    TRANSIENT_STATUS_CODES,
    _compute_retry_after_seconds,
    _is_rate_limit_response,
    _parse_github_datetime,
    _same_origin,
    parse_next_link_url,
)

logger = get_logger(__name__)

_SAFE_FULL_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
_SAFE_PERM_HEADER_RE = re.compile(r"^[A-Za-z0-9_=;,\s-]+$")
_ISSUE_OR_PR_NUM_RE = re.compile(r"/(?:issues|pulls)/(\d+)$")
_MAX_PATCH_CHARS = 65536
_IGNORED_DOC_PREFIXES = (
    "node_modules/",
    ".git/",
    "vendor/",
    "dist/",
    "build/",
    "venv/",
    ".venv/",
    "__pycache__/",
)
_ROOT_DOC_STEMS = (
    "readme",
    "contributing",
    "changelog",
    "history",
    "architecture",
    "security",
    "code_of_conduct",
)


def _format_permission_denied_message(response: httpx.Response) -> str:
    """Build a safe 403 diagnostic message including sanitized accepted GitHub permission hints."""
    base_msg = "GitHub denied access to the requested repository artifacts."
    accepted_perms = (response.headers.get("x-accepted-github-permissions") or "").strip()
    if accepted_perms and len(accepted_perms) <= 120 and _SAFE_PERM_HEADER_RE.fullmatch(accepted_perms):
        return f"{base_msg} Required GitHub App permission(s): {accepted_perms}."
    return base_msg


@dataclass(frozen=True)
class InstallationTokenGrant:
    """In-memory ephemeral GitHub App installation access token grant (never persisted)."""

    token: str
    expires_at: Optional[datetime]


@dataclass(frozen=True)
class GitHubBranchDTO:
    """Normalized representation of a GitHub branch."""

    name: str
    commit_sha: str
    commit_url: Optional[str]
    is_protected: bool


@dataclass(frozen=True)
class GitHubLabelDTO:
    """Normalized representation of a GitHub label."""

    github_label_id: int
    node_id: Optional[str]
    name: str
    color: str
    description: Optional[str]
    is_default: bool
    url: Optional[str]


@dataclass(frozen=True)
class GitHubMilestoneDTO:
    """Normalized representation of a GitHub milestone."""

    github_milestone_id: int
    node_id: Optional[str]
    number: int
    title: str
    description: Optional[str]
    state: str
    open_issues_count: int
    closed_issues_count: int
    creator_github_id: Optional[int]
    creator_login: Optional[str]
    html_url: str
    due_on: Optional[datetime]
    closed_at: Optional[datetime]
    github_created_at: Optional[datetime]
    github_updated_at: Optional[datetime]


@dataclass(frozen=True)
class GitHubIssueDTO:
    """Normalized representation of a genuine GitHub issue (never a pull request)."""

    github_issue_id: int
    node_id: Optional[str]
    number: int
    title: str
    body: Optional[str]
    state: str
    state_reason: Optional[str]
    author_github_id: Optional[int]
    author_login: Optional[str]
    author_type: Optional[str]
    assignee_logins: list[str]
    label_github_ids: list[int]
    milestone_github_id: Optional[int]
    comments_count: int
    is_locked: bool
    html_url: str
    closed_at: Optional[datetime]
    github_created_at: Optional[datetime]
    github_updated_at: Optional[datetime]


@dataclass(frozen=True)
class GitHubPullRequestDTO:
    """Normalized representation of a GitHub pull request."""

    github_pr_id: int
    node_id: Optional[str]
    number: int
    title: str
    body: Optional[str]
    state: str
    is_draft: bool
    is_merged: bool
    is_locked: bool
    merged_at: Optional[datetime]
    closed_at: Optional[datetime]
    head_ref: str
    head_sha: str
    base_ref: str
    base_sha: Optional[str]
    merge_commit_sha: Optional[str]
    author_github_id: Optional[int]
    author_login: Optional[str]
    author_type: Optional[str]
    assignee_logins: list[str]
    requested_reviewer_logins: list[str]
    label_github_ids: list[int]
    milestone_github_id: Optional[int]
    html_url: str
    github_created_at: Optional[datetime]
    github_updated_at: Optional[datetime]


@dataclass(frozen=True)
class GitHubCommitDTO:
    """Normalized representation of a GitHub commit summary."""

    sha: str
    node_id: Optional[str]
    message: str
    message_summary: str
    author_name: Optional[str]
    author_email: Optional[str]
    author_github_id: Optional[int]
    author_login: Optional[str]
    committer_name: Optional[str]
    committer_email: Optional[str]
    committer_github_id: Optional[int]
    committer_login: Optional[str]
    authored_at: Optional[datetime]
    committed_at: Optional[datetime]
    html_url: str
    verification_verified: bool
    verification_reason: Optional[str]
    parent_shas: list[str]


@dataclass(frozen=True)
class GitHubCommitFileDTO:
    """Normalized changed file entry returned from GET /repos/{owner}/{repo}/commits/{ref}."""

    file_path: str
    filename: str
    status: str
    additions: int
    deletions: int
    changes: int
    previous_filename: Optional[str]
    patch: Optional[str]
    has_patch: bool
    blob_url: Optional[str]
    raw_url: Optional[str]
    sha: Optional[str]


@dataclass(frozen=True)
class GitHubCommitDetailDTO:
    """Normalized commit statistics and changed files."""

    sha: str
    additions: int
    deletions: int
    total_changes: int
    files: list[GitHubCommitFileDTO]


@dataclass(frozen=True)
class GitHubPullRequestReviewDTO:
    """Normalized representation of a pull request review."""

    github_review_id: int
    node_id: Optional[str]
    reviewer_github_id: Optional[int]
    reviewer_login: Optional[str]
    reviewer_type: Optional[str]
    state: str
    body: Optional[str]
    commit_sha: Optional[str]
    html_url: str
    submitted_at: Optional[datetime]


@dataclass(frozen=True)
class GitHubCommentDTO:
    """Normalized representation of an issue, PR review, or commit comment."""

    github_comment_id: int
    node_id: Optional[str]
    comment_type: str
    author_github_id: Optional[int]
    author_login: Optional[str]
    author_type: Optional[str]
    author_association: Optional[str]
    body: str
    html_url: str
    issue_or_pr_number: Optional[int]
    pr_review_github_id: Optional[int]
    in_reply_to_github_comment_id: Optional[int]
    file_path: Optional[str]
    line: Optional[int]
    commit_sha: Optional[str]
    github_created_at: Optional[datetime]
    github_updated_at: Optional[datetime]


@dataclass(frozen=True)
class GitHubReleaseDTO:
    """Normalized representation of a repository release."""

    github_release_id: int
    node_id: Optional[str]
    tag_name: str
    target_commitish: Optional[str]
    name: Optional[str]
    body: Optional[str]
    is_draft: bool
    is_prerelease: bool
    author_github_id: Optional[int]
    author_login: Optional[str]
    html_url: str
    github_created_at: Optional[datetime]
    published_at: Optional[datetime]


@dataclass(frozen=True)
class GitHubTreeDocEntryDTO:
    """Candidate documentation file identified from GitHub Git Trees or README API."""

    path: str
    filename: str
    extension: str
    doc_type: str
    blob_sha: str
    size: int


@dataclass(frozen=True)
class GitHubDocumentDTO:
    """Normalized text-based documentation artifact retrieved safely from GitHub."""

    document_path: str
    filename: str
    file_extension: str
    doc_type: str
    blob_sha: str
    branch_name: str
    html_url: str
    raw_url: Optional[str]
    content_text: str
    content_hash: str
    file_size: int


def validate_repo_full_name(full_name: str) -> str:
    """Ensure repository full_name matches safe owner/repo characters before building GitHub paths."""
    cleaned = (full_name or "").strip()
    if not _SAFE_FULL_NAME_RE.fullmatch(cleaned) or ".." in cleaned:
        raise ValueError("Invalid repository full_name format for GitHub API access.")
    return cleaned


def is_pull_request_issue_item(raw: dict[str, Any]) -> bool:
    """Detect whether an item from GitHub's /issues endpoint is actually a Pull Request."""
    return isinstance(raw.get("pull_request"), dict) or raw.get("pull_request") is not None


def _extract_issue_or_pr_number(url_value: object) -> Optional[int]:
    if not isinstance(url_value, str):
        return None
    match = _ISSUE_OR_PR_NUM_RE.search(url_value.strip())
    if not match:
        return None
    return int(match.group(1))


def classify_doc_candidate(
    file_path: str,
    *,
    supported_extensions: frozenset[str],
) -> Optional[tuple[str, str, str]]:
    """Return (filename, extension, doc_type) if file_path is a supported text documentation path."""
    cleaned = file_path.strip().lstrip("/")
    if not cleaned or ".." in cleaned.split("/"):
        return None
    lower = cleaned.lower()
    if lower.startswith(_IGNORED_DOC_PREFIXES):
        return None

    filename = posixpath.basename(cleaned)
    ext = posixpath.splitext(filename)[1].lower()
    if not ext or ext not in supported_extensions:
        return None

    stem = posixpath.splitext(filename)[0].lower()
    is_root = "/" not in cleaned
    in_docs_dir = lower.startswith(("docs/", "doc/", "documentation/"))

    if is_root and stem == "readme":
        return filename, ext, "readme"
    if in_docs_dir:
        return filename, ext, "docs"
    if is_root and any(stem.startswith(prefix) for prefix in _ROOT_DOC_STEMS):
        return filename, ext, "markdown" if ext in {".md", ".mdx"} else "text"
    if ext in {".md", ".mdx", ".rst", ".adoc"}:
        return filename, ext, "markdown" if ext in {".md", ".mdx"} else "text"
    return None


class GitHubArtifactSyncClient:
    """Rate-limit-aware, origin-validated GitHub REST client for repository artifact sync."""

    def __init__(self, settings: Settings, http_client: Optional[httpx.Client] = None) -> None:
        self._settings = settings
        self._http_client = http_client

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
            "User-Agent": self._settings.APP_NAME,
        }

    def _build_app_jwt(self) -> str:
        """Create short-lived RS256 GitHub App JWT from configured GITHUB_APP_ID and private key."""
        app_id = (self._settings.GITHUB_APP_ID or "").strip()
        private_key = self._settings.normalized_github_app_private_key
        if not app_id or not private_key:
            raise GitHubPermissionError("GitHub App signing credentials are not configured.")

        now_epoch = int(datetime.now(timezone.utc).timestamp())
        payload = {
            "iat": now_epoch - 60,
            "exp": now_epoch + 540,
            "iss": app_id,
        }
        try:
            token = jwt.encode(payload, private_key, algorithm="RS256")
        except Exception as exc:
            logger.error("Failed signing GitHub App JWT (%s).", type(exc).__name__)
            raise GitHubProviderError("GitHub App private key configuration is invalid.", status_code=503) from exc
        return token if isinstance(token, str) else token.decode("utf-8")

    def create_installation_access_token(
        self,
        *,
        github_installation_id: int,
        github_repo_ids: Optional[list[int]] = None,
    ) -> InstallationTokenGrant:
        """Mint a repository-scoped GitHub App installation access token in memory."""
        app_jwt = self._build_app_jwt()
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        url = f"{api_base}/app/installations/{github_installation_id}/access_tokens"
        body: dict[str, Any] = {}
        if github_repo_ids:
            body["repository_ids"] = github_repo_ids

        response = self._request_with_retry(
            "POST",
            url,
            token=app_jwt,
            json_body=body if body else None,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise GitHubProviderError("GitHub returned an unreadable installation token response.") from exc

        token = payload.get("token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise GitHubProviderError("GitHub did not return a valid installation access token.")
        expires_at = _parse_github_datetime(payload.get("expires_at"))
        return InstallationTokenGrant(token=token.strip(), expires_at=expires_at)

    def _validate_target_url(self, target_url: str) -> str:
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        if not _same_origin(target_url, api_base):
            raise GitHubProviderError("Refused GitHub API request to untrusted URL origin.", status_code=502)
        return target_url

    def _request_with_retry(
        self,
        method: str,
        url: str,
        *,
        token: str,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
    ) -> httpx.Response:
        safe_url = self._validate_target_url(url)
        max_retries = max(0, int(self._settings.GITHUB_API_MAX_RETRIES))
        timeout = float(self._settings.GITHUB_API_TIMEOUT_SECONDS)

        for attempt in range(max_retries + 1):
            try:
                req_kwargs: dict[str, Any] = {
                    "headers": self._headers(token),
                    "params": params,
                }
                if json_body is not None:
                    req_kwargs["json"] = json_body

                if self._http_client is not None:
                    response = self._http_client.request(method, safe_url, **req_kwargs)
                else:
                    with httpx.Client(timeout=timeout) as client:
                        response = client.request(method, safe_url, **req_kwargs)
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                logger.warning(
                    "GitHub sync API transient transport error on attempt %s (%s).",
                    attempt + 1,
                    type(exc).__name__,
                )
                if attempt < max_retries:
                    time.sleep(min(0.25 * (attempt + 1), 1.0))
                    continue
                raise GitHubProviderError("GitHub API timed out or could not be reached.", status_code=502) from exc
            except httpx.HTTPError as exc:
                logger.warning("GitHub sync API HTTP error (%s).", type(exc).__name__)
                raise GitHubProviderError("GitHub API request failed.", status_code=502) from exc

            if response.status_code == 401:
                raise GitHubUnauthorizedTokenError()

            if _is_rate_limit_response(response):
                wait_seconds = _compute_retry_after_seconds(response.headers)
                logger.warning(
                    "GitHub sync API rate limit encountered (status=%s, retry_after=%s).",
                    response.status_code,
                    wait_seconds,
                )
                raise GitHubRateLimitError(retry_after=wait_seconds)

            if response.status_code == 403:
                raise GitHubPermissionError(_format_permission_denied_message(response))

            if response.status_code == 404:
                raise GitHubResourceNotFoundError("GitHub repository or artifact resource was not found.")

            if response.status_code in TRANSIENT_STATUS_CODES:
                logger.warning(
                    "GitHub sync API returned transient HTTP %s on attempt %s.",
                    response.status_code,
                    attempt + 1,
                )
                if attempt < max_retries:
                    time.sleep(min(0.25 * (attempt + 1), 1.0))
                    continue
                raise GitHubProviderError("GitHub API is temporarily unavailable.", status_code=502)

            if response.status_code >= 400:
                logger.warning("GitHub sync API returned unexpected status %s.", response.status_code)
                raise GitHubProviderError("GitHub API rejected the artifact synchronization request.", status_code=502)

            return response

        raise GitHubProviderError("GitHub API request failed after retries.", status_code=502)

    def fetch_repository_metadata(self, *, token: str, full_name: str) -> GitHubRepositoryDTO:
        """Fetch latest repository metadata via GET /repos/{owner}/{repo}."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        response = self._request_with_retry("GET", f"{api_base}/repos/{safe_name}", token=token)
        try:
            payload = response.json()
        except ValueError as exc:
            raise GitHubProviderError("GitHub returned unreadable repository metadata.") from exc
        if not isinstance(payload, dict):
            raise GitHubProviderError("GitHub returned invalid repository metadata.")
        dto = GitHubRepositoryClient._normalize_repository(payload)
        if dto is None:
            raise GitHubProviderError("GitHub repository metadata lacked required identifiers.")
        return dto

    def fetch_branches_page(
        self,
        *,
        token: str,
        full_name: str,
        page: int,
        per_page: int,
        next_url: Optional[str] = None,
    ) -> tuple[list[GitHubBranchDTO], Optional[str]]:
        """Fetch one page of repository branches."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        target_url = next_url or f"{api_base}/repos/{safe_name}/branches"
        params = None if next_url else {"page": max(1, page), "per_page": min(100, max(1, per_page))}

        response = self._request_with_retry("GET", target_url, token=token, params=params)
        payload = self._parse_json_list(response, "branches")
        items: list[GitHubBranchDTO] = []
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            name = raw.get("name")
            commit = raw.get("commit") if isinstance(raw.get("commit"), dict) else {}
            sha = commit.get("sha")
            if isinstance(name, str) and name.strip() and isinstance(sha, str) and sha.strip():
                items.append(
                    GitHubBranchDTO(
                        name=name.strip(),
                        commit_sha=sha.strip(),
                        commit_url=commit.get("url") if isinstance(commit.get("url"), str) else None,
                        is_protected=bool(raw.get("protected", False)),
                    )
                )
        following = parse_next_link_url(response.headers.get("link"), api_base)
        return items, following

    def fetch_labels_page(
        self,
        *,
        token: str,
        full_name: str,
        page: int,
        per_page: int,
        next_url: Optional[str] = None,
    ) -> tuple[list[GitHubLabelDTO], Optional[str]]:
        """Fetch one page of repository labels."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        target_url = next_url or f"{api_base}/repos/{safe_name}/labels"
        params = None if next_url else {"page": max(1, page), "per_page": min(100, max(1, per_page))}

        response = self._request_with_retry("GET", target_url, token=token, params=params)
        payload = self._parse_json_list(response, "labels")
        items: list[GitHubLabelDTO] = []
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            label_id = raw.get("id")
            name = raw.get("name")
            color = raw.get("color")
            if isinstance(label_id, int) and isinstance(name, str) and name.strip():
                items.append(
                    GitHubLabelDTO(
                        github_label_id=label_id,
                        node_id=raw.get("node_id") if isinstance(raw.get("node_id"), str) else None,
                        name=name.strip(),
                        color=color.strip() if isinstance(color, str) and color.strip() else "ededed",
                        description=raw.get("description") if isinstance(raw.get("description"), str) else None,
                        is_default=bool(raw.get("default", False)),
                        url=raw.get("url") if isinstance(raw.get("url"), str) else None,
                    )
                )
        following = parse_next_link_url(response.headers.get("link"), api_base)
        return items, following

    def fetch_milestones_page(
        self,
        *,
        token: str,
        full_name: str,
        page: int,
        per_page: int,
        next_url: Optional[str] = None,
    ) -> tuple[list[GitHubMilestoneDTO], Optional[str]]:
        """Fetch one page of repository milestones."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        target_url = next_url or f"{api_base}/repos/{safe_name}/milestones"
        params = (
            None
            if next_url
            else {
                "state": "all",
                "sort": "updated",
                "direction": "desc",
                "page": max(1, page),
                "per_page": min(100, max(1, per_page)),
            }
        )

        response = self._request_with_retry("GET", target_url, token=token, params=params)
        payload = self._parse_json_list(response, "milestones")
        items: list[GitHubMilestoneDTO] = []
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            ms_id = raw.get("id")
            number = raw.get("number")
            title = raw.get("title")
            html_url = raw.get("html_url")
            if (
                not isinstance(ms_id, int)
                or not isinstance(number, int)
                or not isinstance(title, str)
                or not isinstance(html_url, str)
            ):
                continue
            creator = raw.get("creator") if isinstance(raw.get("creator"), dict) else {}
            raw_state = raw.get("state")
            state = raw_state if raw_state in {"open", "closed"} else "open"
            items.append(
                GitHubMilestoneDTO(
                    github_milestone_id=ms_id,
                    node_id=raw.get("node_id") if isinstance(raw.get("node_id"), str) else None,
                    number=number,
                    title=title.strip()[:255],
                    description=raw.get("description") if isinstance(raw.get("description"), str) else None,
                    state=state,
                    open_issues_count=max(0, int(raw.get("open_issues") or 0)),
                    closed_issues_count=max(0, int(raw.get("closed_issues") or 0)),
                    creator_github_id=creator.get("id") if isinstance(creator.get("id"), int) else None,
                    creator_login=creator.get("login") if isinstance(creator.get("login"), str) else None,
                    html_url=html_url.strip(),
                    due_on=_parse_github_datetime(raw.get("due_on")),
                    closed_at=_parse_github_datetime(raw.get("closed_at")),
                    github_created_at=_parse_github_datetime(raw.get("created_at")),
                    github_updated_at=_parse_github_datetime(raw.get("updated_at")),
                )
            )
        following = parse_next_link_url(response.headers.get("link"), api_base)
        return items, following

    def fetch_issues_page(
        self,
        *,
        token: str,
        full_name: str,
        state: str,
        page: int,
        per_page: int,
        since: Optional[datetime] = None,
        next_url: Optional[str] = None,
    ) -> tuple[list[GitHubIssueDTO], Optional[str], int]:
        """Fetch one page from /issues, strictly excluding pull requests."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        target_url = next_url or f"{api_base}/repos/{safe_name}/issues"
        params: Optional[dict[str, Any]] = None
        if not next_url:
            params = {
                "state": state,
                "sort": "updated",
                "direction": "desc",
                "page": max(1, page),
                "per_page": min(100, max(1, per_page)),
            }
            if since is not None:
                params["since"] = since.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

        response = self._request_with_retry("GET", target_url, token=token, params=params)
        payload = self._parse_json_list(response, "issues")

        issues: list[GitHubIssueDTO] = []
        excluded_pr_count = 0
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            if is_pull_request_issue_item(raw):
                excluded_pr_count += 1
                continue

            issue_id = raw.get("id")
            number = raw.get("number")
            title = raw.get("title")
            html_url = raw.get("html_url")
            if (
                not isinstance(issue_id, int)
                or not isinstance(number, int)
                or not isinstance(title, str)
                or not isinstance(html_url, str)
            ):
                continue

            user_obj = raw.get("user") if isinstance(raw.get("user"), dict) else {}
            raw_state = raw.get("state")
            normalized_state = raw_state if raw_state in {"open", "closed"} else "open"
            assignees = [
                str(a.get("login"))
                for a in (raw.get("assignees") or [])
                if isinstance(a, dict) and isinstance(a.get("login"), str)
            ]
            label_ids = [
                lbl["id"]
                for lbl in (raw.get("labels") or [])
                if isinstance(lbl, dict) and isinstance(lbl.get("id"), int)
            ]
            milestone = raw.get("milestone") if isinstance(raw.get("milestone"), dict) else None
            milestone_gh_id = milestone.get("id") if milestone and isinstance(milestone.get("id"), int) else None

            issues.append(
                GitHubIssueDTO(
                    github_issue_id=issue_id,
                    node_id=raw.get("node_id") if isinstance(raw.get("node_id"), str) else None,
                    number=number,
                    title=title.strip()[:1000],
                    body=raw.get("body") if isinstance(raw.get("body"), str) else None,
                    state=normalized_state,
                    state_reason=raw.get("state_reason") if isinstance(raw.get("state_reason"), str) else None,
                    author_github_id=user_obj.get("id") if isinstance(user_obj.get("id"), int) else None,
                    author_login=user_obj.get("login") if isinstance(user_obj.get("login"), str) else None,
                    author_type=user_obj.get("type") if isinstance(user_obj.get("type"), str) else None,
                    assignee_logins=assignees,
                    label_github_ids=label_ids,
                    milestone_github_id=milestone_gh_id,
                    comments_count=max(0, int(raw.get("comments") or 0)),
                    is_locked=bool(raw.get("locked", False)),
                    html_url=html_url.strip(),
                    closed_at=_parse_github_datetime(raw.get("closed_at")),
                    github_created_at=_parse_github_datetime(raw.get("created_at")),
                    github_updated_at=_parse_github_datetime(raw.get("updated_at")),
                )
            )

        following = parse_next_link_url(response.headers.get("link"), api_base)
        return issues, following, excluded_pr_count

    def fetch_pull_requests_page(
        self,
        *,
        token: str,
        full_name: str,
        state: str,
        page: int,
        per_page: int,
        next_url: Optional[str] = None,
    ) -> tuple[list[GitHubPullRequestDTO], Optional[str]]:
        """Fetch one page from /pulls."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        target_url = next_url or f"{api_base}/repos/{safe_name}/pulls"
        params = (
            None
            if next_url
            else {
                "state": state,
                "sort": "updated",
                "direction": "desc",
                "page": max(1, page),
                "per_page": min(100, max(1, per_page)),
            }
        )

        response = self._request_with_retry("GET", target_url, token=token, params=params)
        payload = self._parse_json_list(response, "pull_requests")

        prs: list[GitHubPullRequestDTO] = []
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            pr_id = raw.get("id")
            number = raw.get("number")
            title = raw.get("title")
            html_url = raw.get("html_url")
            if (
                not isinstance(pr_id, int)
                or not isinstance(number, int)
                or not isinstance(title, str)
                or not isinstance(html_url, str)
            ):
                continue

            head = raw.get("head") if isinstance(raw.get("head"), dict) else {}
            base = raw.get("base") if isinstance(raw.get("base"), dict) else {}
            head_ref = head.get("ref") if isinstance(head.get("ref"), str) and head.get("ref").strip() else "unknown"
            head_sha = head.get("sha") if isinstance(head.get("sha"), str) and head.get("sha").strip() else "0" * 40
            base_ref = base.get("ref") if isinstance(base.get("ref"), str) and base.get("ref").strip() else "main"
            base_sha = base.get("sha") if isinstance(base.get("sha"), str) else None

            user_obj = raw.get("user") if isinstance(raw.get("user"), dict) else {}
            raw_state = raw.get("state")
            normalized_state = raw_state if raw_state in {"open", "closed"} else "open"
            merged_at = _parse_github_datetime(raw.get("merged_at"))
            assignees = [
                str(a.get("login"))
                for a in (raw.get("assignees") or [])
                if isinstance(a, dict) and isinstance(a.get("login"), str)
            ]
            reviewers = [
                str(r.get("login"))
                for r in (raw.get("requested_reviewers") or [])
                if isinstance(r, dict) and isinstance(r.get("login"), str)
            ]
            label_ids = [
                lbl["id"]
                for lbl in (raw.get("labels") or [])
                if isinstance(lbl, dict) and isinstance(lbl.get("id"), int)
            ]
            milestone = raw.get("milestone") if isinstance(raw.get("milestone"), dict) else None
            milestone_gh_id = milestone.get("id") if milestone and isinstance(milestone.get("id"), int) else None

            prs.append(
                GitHubPullRequestDTO(
                    github_pr_id=pr_id,
                    node_id=raw.get("node_id") if isinstance(raw.get("node_id"), str) else None,
                    number=number,
                    title=title.strip()[:1000],
                    body=raw.get("body") if isinstance(raw.get("body"), str) else None,
                    state=normalized_state,
                    is_draft=bool(raw.get("draft", False)),
                    is_merged=merged_at is not None,
                    is_locked=bool(raw.get("locked", False)),
                    merged_at=merged_at,
                    closed_at=_parse_github_datetime(raw.get("closed_at")),
                    head_ref=head_ref.strip()[:255],
                    head_sha=head_sha.strip()[:64],
                    base_ref=base_ref.strip()[:255],
                    base_sha=base_sha.strip()[:64] if base_sha else None,
                    merge_commit_sha=(
                        raw.get("merge_commit_sha") if isinstance(raw.get("merge_commit_sha"), str) else None
                    ),
                    author_github_id=user_obj.get("id") if isinstance(user_obj.get("id"), int) else None,
                    author_login=user_obj.get("login") if isinstance(user_obj.get("login"), str) else None,
                    author_type=user_obj.get("type") if isinstance(user_obj.get("type"), str) else None,
                    assignee_logins=assignees,
                    requested_reviewer_logins=reviewers,
                    label_github_ids=label_ids,
                    milestone_github_id=milestone_gh_id,
                    html_url=html_url.strip(),
                    github_created_at=_parse_github_datetime(raw.get("created_at")),
                    github_updated_at=_parse_github_datetime(raw.get("updated_at")),
                )
            )

        following = parse_next_link_url(response.headers.get("link"), api_base)
        return prs, following

    def _request_with_optional_etag(
        self,
        url: str,
        *,
        token: str,
        params: Optional[dict[str, Any]] = None,
        etag: Optional[str] = None,
        allow_empty_repo_409: bool = False,
    ) -> tuple[Optional[httpx.Response], Optional[str], bool]:
        """Issue GET with optional If-None-Match; returns (response, new_etag, not_modified)."""
        safe_url = self._validate_target_url(url)
        headers = self._headers(token)
        if etag:
            headers["If-None-Match"] = etag

        max_retries = max(0, int(self._settings.GITHUB_API_MAX_RETRIES))
        timeout = float(self._settings.GITHUB_API_TIMEOUT_SECONDS)

        for attempt in range(max_retries + 1):
            try:
                if self._http_client is not None:
                    response = self._http_client.request("GET", safe_url, headers=headers, params=params)
                else:
                    with httpx.Client(timeout=timeout) as client:
                        response = client.request("GET", safe_url, headers=headers, params=params)
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                if attempt < max_retries:
                    time.sleep(min(0.25 * (attempt + 1), 1.0))
                    continue
                raise GitHubProviderError("GitHub API timed out or could not be reached.", status_code=502) from exc
            except httpx.HTTPError as exc:
                raise GitHubProviderError("GitHub API request failed.", status_code=502) from exc

            if response.status_code == 304:
                return None, etag, True
            if allow_empty_repo_409 and response.status_code == 409:
                return None, None, False
            if response.status_code == 401:
                raise GitHubUnauthorizedTokenError()
            if _is_rate_limit_response(response):
                raise GitHubRateLimitError(retry_after=_compute_retry_after_seconds(response.headers))
            if response.status_code == 403:
                raise GitHubPermissionError(_format_permission_denied_message(response))
            if response.status_code == 404:
                raise GitHubResourceNotFoundError("GitHub repository or artifact resource was not found.")
            if response.status_code in TRANSIENT_STATUS_CODES:
                if attempt < max_retries:
                    time.sleep(min(0.25 * (attempt + 1), 1.0))
                    continue
                raise GitHubProviderError("GitHub API is temporarily unavailable.", status_code=502)
            if response.status_code >= 400:
                raise GitHubProviderError("GitHub API rejected the synchronization request.", status_code=502)

            return response, response.headers.get("etag"), False

        raise GitHubProviderError("GitHub API request failed after retries.", status_code=502)

    def fetch_commits_page(
        self,
        *,
        token: str,
        full_name: str,
        sha: str,
        since: Optional[datetime],
        page: int,
        per_page: int,
        next_url: Optional[str] = None,
        etag: Optional[str] = None,
    ) -> tuple[list[GitHubCommitDTO], Optional[str], Optional[str], bool]:
        """Fetch one page from GET /repos/{owner}/{repo}/commits with empty-repo & ETag support."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        target_url = next_url or f"{api_base}/repos/{safe_name}/commits"
        params: Optional[dict[str, Any]] = None
        if not next_url:
            params = {
                "sha": sha,
                "page": max(1, page),
                "per_page": min(100, max(1, per_page)),
            }
            if since is not None:
                params["since"] = since.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

        response, new_etag, not_modified = self._request_with_optional_etag(
            target_url,
            token=token,
            params=params,
            etag=etag if (page == 1 and next_url is None) else None,
            allow_empty_repo_409=True,
        )
        if not_modified:
            return [], None, new_etag, True
        if response is None:
            return [], None, None, False

        payload = self._parse_json_list(response, "commits")
        commits: list[GitHubCommitDTO] = []
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            commit_sha = raw.get("sha")
            html_url = raw.get("html_url")
            commit_inner = raw.get("commit") if isinstance(raw.get("commit"), dict) else {}
            message = commit_inner.get("message")
            if not isinstance(commit_sha, str) or not isinstance(html_url, str) or not isinstance(message, str):
                continue

            git_author = commit_inner.get("author") if isinstance(commit_inner.get("author"), dict) else {}
            git_committer = commit_inner.get("committer") if isinstance(commit_inner.get("committer"), dict) else {}
            gh_author = raw.get("author") if isinstance(raw.get("author"), dict) else {}
            gh_committer = raw.get("committer") if isinstance(raw.get("committer"), dict) else {}
            verification = (
                commit_inner.get("verification") if isinstance(commit_inner.get("verification"), dict) else {}
            )
            parent_shas = [
                str(p["sha"]).strip()
                for p in (raw.get("parents") or [])
                if isinstance(p, dict) and isinstance(p.get("sha"), str)
            ]
            first_line = (message.splitlines()[0] if message.splitlines() else "").strip()[:500] or "(no commit message)"

            commits.append(
                GitHubCommitDTO(
                    sha=commit_sha.strip()[:64],
                    node_id=raw.get("node_id") if isinstance(raw.get("node_id"), str) else None,
                    message=message,
                    message_summary=first_line,
                    author_name=git_author.get("name") if isinstance(git_author.get("name"), str) else None,
                    author_email=git_author.get("email") if isinstance(git_author.get("email"), str) else None,
                    author_github_id=gh_author.get("id") if isinstance(gh_author.get("id"), int) else None,
                    author_login=gh_author.get("login") if isinstance(gh_author.get("login"), str) else None,
                    committer_name=git_committer.get("name") if isinstance(git_committer.get("name"), str) else None,
                    committer_email=git_committer.get("email") if isinstance(git_committer.get("email"), str) else None,
                    committer_github_id=gh_committer.get("id") if isinstance(gh_committer.get("id"), int) else None,
                    committer_login=gh_committer.get("login") if isinstance(gh_committer.get("login"), str) else None,
                    authored_at=_parse_github_datetime(git_author.get("date")),
                    committed_at=_parse_github_datetime(git_committer.get("date")),
                    html_url=html_url.strip(),
                    verification_verified=bool(verification.get("verified", False)),
                    verification_reason=(
                        verification.get("reason") if isinstance(verification.get("reason"), str) else None
                    ),
                    parent_shas=parent_shas,
                )
            )

        following = parse_next_link_url(response.headers.get("link"), api_base)
        return commits, following, new_etag, False

    def fetch_commit_detail(
        self,
        *,
        token: str,
        full_name: str,
        commit_sha: str,
        max_files: int,
    ) -> GitHubCommitDetailDTO:
        """Fetch commit stats & bounded changed files from GET /repos/{owner}/{repo}/commits/{ref}."""
        safe_name = validate_repo_full_name(full_name)
        safe_sha = quote(commit_sha.strip(), safe="")
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        response = self._request_with_retry("GET", f"{api_base}/repos/{safe_name}/commits/{safe_sha}", token=token)
        try:
            payload = response.json()
        except ValueError as exc:
            raise GitHubProviderError("GitHub returned unreadable commit detail payload.") from exc
        if not isinstance(payload, dict):
            raise GitHubProviderError("GitHub returned invalid commit detail payload shape.")

        stats = payload.get("stats") if isinstance(payload.get("stats"), dict) else {}
        raw_files = payload.get("files") if isinstance(payload.get("files"), list) else []
        bounded = raw_files[: max(0, max_files)] if max_files > 0 else []

        allowed_statuses = {"added", "modified", "removed", "renamed", "copied", "changed", "unchanged"}
        files: list[GitHubCommitFileDTO] = []
        for f in bounded:
            if not isinstance(f, dict):
                continue
            fpath = f.get("filename")
            if not isinstance(fpath, str) or not fpath.strip():
                continue
            clean_path = fpath.strip()[:1024]
            status_val = f.get("status") if f.get("status") in allowed_statuses else "modified"
            patch_raw = f.get("patch") if isinstance(f.get("patch"), str) else None
            has_patch = patch_raw is not None
            bounded_patch = patch_raw[:_MAX_PATCH_CHARS] if patch_raw is not None else None
            files.append(
                GitHubCommitFileDTO(
                    file_path=clean_path,
                    filename=posixpath.basename(clean_path)[:512] or clean_path[:512],
                    status=status_val,
                    additions=max(0, int(f.get("additions") or 0)),
                    deletions=max(0, int(f.get("deletions") or 0)),
                    changes=max(0, int(f.get("changes") or 0)),
                    previous_filename=(
                        f.get("previous_filename").strip()[:1024]
                        if isinstance(f.get("previous_filename"), str) and f.get("previous_filename").strip()
                        else None
                    ),
                    patch=bounded_patch,
                    has_patch=has_patch,
                    blob_url=f.get("blob_url") if isinstance(f.get("blob_url"), str) else None,
                    raw_url=f.get("raw_url") if isinstance(f.get("raw_url"), str) else None,
                    sha=f.get("sha") if isinstance(f.get("sha"), str) else None,
                )
            )

        return GitHubCommitDetailDTO(
            sha=commit_sha.strip()[:64],
            additions=max(0, int(stats.get("additions") or sum(item.additions for item in files))),
            deletions=max(0, int(stats.get("deletions") or sum(item.deletions for item in files))),
            total_changes=max(0, int(stats.get("total") or sum(item.changes for item in files))),
            files=files,
        )

    def fetch_pull_request_reviews_page(
        self,
        *,
        token: str,
        full_name: str,
        pull_number: int,
        page: int,
        per_page: int,
        next_url: Optional[str] = None,
    ) -> tuple[list[GitHubPullRequestReviewDTO], Optional[str]]:
        """Fetch one page of reviews for a pull request."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        target_url = next_url or f"{api_base}/repos/{safe_name}/pulls/{pull_number}/reviews"
        params = None if next_url else {"page": max(1, page), "per_page": min(100, max(1, per_page))}

        response = self._request_with_retry("GET", target_url, token=token, params=params)
        payload = self._parse_json_list(response, "pull_request_reviews")
        allowed_states = {"APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED", "PENDING"}

        reviews: list[GitHubPullRequestReviewDTO] = []
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            review_id = raw.get("id")
            html_url = raw.get("html_url")
            if not isinstance(review_id, int) or not isinstance(html_url, str):
                continue
            raw_state = str(raw.get("state") or "COMMENTED").upper()
            state = raw_state if raw_state in allowed_states else "COMMENTED"
            user_obj = raw.get("user") if isinstance(raw.get("user"), dict) else {}
            reviews.append(
                GitHubPullRequestReviewDTO(
                    github_review_id=review_id,
                    node_id=raw.get("node_id") if isinstance(raw.get("node_id"), str) else None,
                    reviewer_github_id=user_obj.get("id") if isinstance(user_obj.get("id"), int) else None,
                    reviewer_login=user_obj.get("login") if isinstance(user_obj.get("login"), str) else None,
                    reviewer_type=user_obj.get("type") if isinstance(user_obj.get("type"), str) else None,
                    state=state,
                    body=raw.get("body") if isinstance(raw.get("body"), str) else None,
                    commit_sha=raw.get("commit_id") if isinstance(raw.get("commit_id"), str) else None,
                    html_url=html_url.strip(),
                    submitted_at=_parse_github_datetime(raw.get("submitted_at")),
                )
            )
        following = parse_next_link_url(response.headers.get("link"), api_base)
        return reviews, following

    def fetch_issue_comments_page(
        self,
        *,
        token: str,
        full_name: str,
        since: Optional[datetime],
        page: int,
        per_page: int,
        next_url: Optional[str] = None,
        etag: Optional[str] = None,
    ) -> tuple[list[GitHubCommentDTO], Optional[str], Optional[str], bool]:
        """Fetch one page from GET /repos/{owner}/{repo}/issues/comments."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        target_url = next_url or f"{api_base}/repos/{safe_name}/issues/comments"
        params: Optional[dict[str, Any]] = None
        if not next_url:
            params = {
                "sort": "updated",
                "direction": "desc",
                "page": max(1, page),
                "per_page": min(100, max(1, per_page)),
            }
            if since is not None:
                params["since"] = since.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

        response, new_etag, not_modified = self._request_with_optional_etag(
            target_url,
            token=token,
            params=params,
            etag=etag if (page == 1 and next_url is None) else None,
        )
        if not_modified:
            return [], None, new_etag, True
        if response is None:
            return [], None, None, False

        payload = self._parse_json_list(response, "issue_comments")
        comments = self._normalize_comment_list(payload, comment_type="issue_comment")
        following = parse_next_link_url(response.headers.get("link"), api_base)
        return comments, following, new_etag, False

    def fetch_pr_review_comments_page(
        self,
        *,
        token: str,
        full_name: str,
        pull_number: int,
        since: Optional[datetime],
        page: int,
        per_page: int,
        next_url: Optional[str] = None,
    ) -> tuple[list[GitHubCommentDTO], Optional[str]]:
        """Fetch one page from GET /repos/{owner}/{repo}/pulls/{pull_number}/comments."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        target_url = next_url or f"{api_base}/repos/{safe_name}/pulls/{pull_number}/comments"
        params: Optional[dict[str, Any]] = None
        if not next_url:
            params = {
                "sort": "updated",
                "direction": "desc",
                "page": max(1, page),
                "per_page": min(100, max(1, per_page)),
            }
            if since is not None:
                params["since"] = since.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

        response = self._request_with_retry("GET", target_url, token=token, params=params)
        payload = self._parse_json_list(response, "pr_review_comments")
        comments = self._normalize_comment_list(payload, comment_type="pr_review_comment", forced_number=pull_number)
        following = parse_next_link_url(response.headers.get("link"), api_base)
        return comments, following

    def fetch_commit_comments_page(
        self,
        *,
        token: str,
        full_name: str,
        commit_sha: str,
        page: int,
        per_page: int,
        next_url: Optional[str] = None,
    ) -> tuple[list[GitHubCommentDTO], Optional[str]]:
        """Fetch one page from GET /repos/{owner}/{repo}/commits/{commit_sha}/comments."""
        safe_name = validate_repo_full_name(full_name)
        safe_sha = quote(commit_sha.strip(), safe="")
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        target_url = next_url or f"{api_base}/repos/{safe_name}/commits/{safe_sha}/comments"
        params = None if next_url else {"page": max(1, page), "per_page": min(100, max(1, per_page))}

        response = self._request_with_retry("GET", target_url, token=token, params=params)
        payload = self._parse_json_list(response, "commit_comments")
        comments = self._normalize_comment_list(payload, comment_type="commit_comment", forced_commit_sha=commit_sha)
        following = parse_next_link_url(response.headers.get("link"), api_base)
        return comments, following

    @staticmethod
    def _normalize_comment_list(
        payload: list[Any],
        *,
        comment_type: str,
        forced_number: Optional[int] = None,
        forced_commit_sha: Optional[str] = None,
    ) -> list[GitHubCommentDTO]:
        items: list[GitHubCommentDTO] = []
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            comment_id = raw.get("id")
            html_url = raw.get("html_url")
            body = raw.get("body")
            if not isinstance(comment_id, int) or not isinstance(html_url, str) or not isinstance(body, str):
                continue

            user_obj = raw.get("user") if isinstance(raw.get("user"), dict) else {}
            issue_or_pr_num = forced_number
            if issue_or_pr_num is None and comment_type == "issue_comment":
                issue_or_pr_num = _extract_issue_or_pr_number(raw.get("issue_url"))
            elif issue_or_pr_num is None and comment_type == "pr_review_comment":
                issue_or_pr_num = _extract_issue_or_pr_number(raw.get("pull_request_url"))

            raw_commit_sha = forced_commit_sha or (
                raw.get("commit_id") if isinstance(raw.get("commit_id"), str) else None
            )
            items.append(
                GitHubCommentDTO(
                    github_comment_id=comment_id,
                    node_id=raw.get("node_id") if isinstance(raw.get("node_id"), str) else None,
                    comment_type=comment_type,
                    author_github_id=user_obj.get("id") if isinstance(user_obj.get("id"), int) else None,
                    author_login=user_obj.get("login") if isinstance(user_obj.get("login"), str) else None,
                    author_type=user_obj.get("type") if isinstance(user_obj.get("type"), str) else None,
                    author_association=(
                        raw.get("author_association") if isinstance(raw.get("author_association"), str) else None
                    ),
                    body=body,
                    html_url=html_url.strip(),
                    issue_or_pr_number=issue_or_pr_num,
                    pr_review_github_id=(
                        raw.get("pull_request_review_id")
                        if isinstance(raw.get("pull_request_review_id"), int)
                        else None
                    ),
                    in_reply_to_github_comment_id=(
                        raw.get("in_reply_to_id") if isinstance(raw.get("in_reply_to_id"), int) else None
                    ),
                    file_path=raw.get("path").strip()[:1024] if isinstance(raw.get("path"), str) else None,
                    line=raw.get("line") if isinstance(raw.get("line"), int) else None,
                    commit_sha=raw_commit_sha.strip()[:64] if raw_commit_sha else None,
                    github_created_at=_parse_github_datetime(raw.get("created_at")),
                    github_updated_at=_parse_github_datetime(raw.get("updated_at")),
                )
            )
        return items

    def fetch_releases_page(
        self,
        *,
        token: str,
        full_name: str,
        page: int,
        per_page: int,
        next_url: Optional[str] = None,
        etag: Optional[str] = None,
    ) -> tuple[list[GitHubReleaseDTO], Optional[str], Optional[str], bool]:
        """Fetch one page from GET /repos/{owner}/{repo}/releases."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        target_url = next_url or f"{api_base}/repos/{safe_name}/releases"
        params = None if next_url else {"page": max(1, page), "per_page": min(100, max(1, per_page))}

        response, new_etag, not_modified = self._request_with_optional_etag(
            target_url,
            token=token,
            params=params,
            etag=etag if (page == 1 and next_url is None) else None,
        )
        if not_modified:
            return [], None, new_etag, True
        if response is None:
            return [], None, None, False

        payload = self._parse_json_list(response, "releases")
        releases: list[GitHubReleaseDTO] = []
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            rel_id = raw.get("id")
            tag_name = raw.get("tag_name")
            html_url = raw.get("html_url")
            if not isinstance(rel_id, int) or not isinstance(tag_name, str) or not isinstance(html_url, str):
                continue
            author = raw.get("author") if isinstance(raw.get("author"), dict) else {}
            releases.append(
                GitHubReleaseDTO(
                    github_release_id=rel_id,
                    node_id=raw.get("node_id") if isinstance(raw.get("node_id"), str) else None,
                    tag_name=tag_name.strip()[:255],
                    target_commitish=(
                        raw.get("target_commitish").strip()[:255]
                        if isinstance(raw.get("target_commitish"), str) and raw.get("target_commitish").strip()
                        else None
                    ),
                    name=raw.get("name").strip()[:255] if isinstance(raw.get("name"), str) else None,
                    body=raw.get("body") if isinstance(raw.get("body"), str) else None,
                    is_draft=bool(raw.get("draft", False)),
                    is_prerelease=bool(raw.get("prerelease", False)),
                    author_github_id=author.get("id") if isinstance(author.get("id"), int) else None,
                    author_login=author.get("login") if isinstance(author.get("login"), str) else None,
                    html_url=html_url.strip(),
                    github_created_at=_parse_github_datetime(raw.get("created_at")),
                    published_at=_parse_github_datetime(raw.get("published_at")),
                )
            )
        following = parse_next_link_url(response.headers.get("link"), api_base)
        return releases, following, new_etag, False

    def fetch_readme(
        self,
        *,
        token: str,
        full_name: str,
        branch_name: str,
        max_bytes: int,
    ) -> Optional[GitHubDocumentDTO]:
        """Fetch repository README cleanly via GET /repos/{owner}/{repo}/readme (404 returns None)."""
        safe_name = validate_repo_full_name(full_name)
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        try:
            response = self._request_with_retry(
                "GET",
                f"{api_base}/repos/{safe_name}/readme",
                token=token,
                params={"ref": branch_name},
            )
        except GitHubResourceNotFoundError:
            return None

        try:
            payload = response.json()
        except ValueError:
            return None
        if not isinstance(payload, dict):
            return None
        return self._decode_content_payload_to_doc(
            payload,
            branch_name=branch_name,
            doc_type="readme",
            max_bytes=max_bytes,
            supported_extensions=self._settings.supported_doc_extension_set,
        )

    def fetch_git_tree_docs(
        self,
        *,
        token: str,
        full_name: str,
        branch_name: str,
        max_bytes: int,
    ) -> list[GitHubTreeDocEntryDTO]:
        """List supported non-binary documentation files in default branch tree (empty/404/409 returns [])."""
        safe_name = validate_repo_full_name(full_name)
        safe_ref = quote(branch_name.strip(), safe="")
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        try:
            response, _, _ = self._request_with_optional_etag(
                f"{api_base}/repos/{safe_name}/git/trees/{safe_ref}",
                token=token,
                params={"recursive": "1"},
                allow_empty_repo_409=True,
            )
        except GitHubResourceNotFoundError:
            return []

        if response is None:
            return []
        try:
            payload = response.json()
        except ValueError as exc:
            raise GitHubProviderError("GitHub returned unreadable git tree metadata.") from exc
        raw_tree = payload.get("tree") if isinstance(payload, dict) else None
        if not isinstance(raw_tree, list):
            return []

        supported = self._settings.supported_doc_extension_set
        entries: list[GitHubTreeDocEntryDTO] = []
        for node in raw_tree:
            if not isinstance(node, dict) or node.get("type") != "blob":
                continue
            path = node.get("path")
            sha = node.get("sha")
            size = int(node.get("size") or 0)
            if not isinstance(path, str) or not isinstance(sha, str) or size < 0 or size > max_bytes:
                continue
            classified = classify_doc_candidate(path, supported_extensions=supported)
            if classified is None:
                continue
            filename, ext, doc_type = classified
            entries.append(
                GitHubTreeDocEntryDTO(
                    path=path.strip()[:1024],
                    filename=filename[:512],
                    extension=ext[:32],
                    doc_type=doc_type,
                    blob_sha=sha.strip()[:64],
                    size=size,
                )
            )
        return entries

    def fetch_document_content(
        self,
        *,
        token: str,
        full_name: str,
        file_path: str,
        branch_name: str,
        doc_type: str,
        max_bytes: int,
    ) -> Optional[GitHubDocumentDTO]:
        """Fetch and validate UTF-8 text documentation file via GET /repos/{owner}/{repo}/contents/{path}."""
        safe_name = validate_repo_full_name(full_name)
        encoded_path = "/".join(quote(part, safe="") for part in file_path.strip("/").split("/") if part)
        if not encoded_path:
            return None
        api_base = self._settings.GITHUB_API_BASE_URL.rstrip("/")
        try:
            response = self._request_with_retry(
                "GET",
                f"{api_base}/repos/{safe_name}/contents/{encoded_path}",
                token=token,
                params={"ref": branch_name},
            )
        except GitHubResourceNotFoundError:
            return None

        try:
            payload = response.json()
        except ValueError:
            return None
        if not isinstance(payload, dict):
            return None
        return self._decode_content_payload_to_doc(
            payload,
            branch_name=branch_name,
            doc_type=doc_type,
            max_bytes=max_bytes,
            supported_extensions=self._settings.supported_doc_extension_set,
        )

    @staticmethod
    def _decode_content_payload_to_doc(
        payload: dict[str, Any],
        *,
        branch_name: str,
        doc_type: str,
        max_bytes: int,
        supported_extensions: frozenset[str],
    ) -> Optional[GitHubDocumentDTO]:
        if payload.get("type") != "file":
            return None
        path = payload.get("path")
        sha = payload.get("sha")
        html_url = payload.get("html_url")
        reported_size = int(payload.get("size") or 0)
        if (
            not isinstance(path, str)
            or not isinstance(sha, str)
            or not isinstance(html_url, str)
            or reported_size < 0
            or reported_size > max_bytes
        ):
            return None

        clean_path = path.strip()[:1024]
        filename = posixpath.basename(clean_path)[:512]
        ext = posixpath.splitext(filename)[1].lower()[:32]
        # Allow README without extension on readme endpoint, otherwise strictly enforce extension allowlist.
        if doc_type != "readme" and (not ext or ext not in supported_extensions):
            return None
        if doc_type == "readme" and ext and ext not in supported_extensions:
            return None

        if payload.get("encoding") != "base64" or not isinstance(payload.get("content"), str):
            return None
        try:
            raw_bytes = base64.b64decode(payload["content"], validate=False)
        except (binascii.Error, ValueError):
            return None
        if len(raw_bytes) > max_bytes or b"\x00" in raw_bytes:
            return None
        try:
            text_content = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            return None

        content_hash = hashlib.sha256(text_content.encode("utf-8")).hexdigest()
        return GitHubDocumentDTO(
            document_path=clean_path,
            filename=filename,
            file_extension=ext or ".txt",
            doc_type=doc_type,
            blob_sha=sha.strip()[:64],
            branch_name=branch_name[:255],
            html_url=html_url.strip(),
            raw_url=payload.get("download_url") if isinstance(payload.get("download_url"), str) else None,
            content_text=text_content,
            content_hash=content_hash,
            file_size=len(raw_bytes),
        )

    @staticmethod
    def _parse_json_list(response: httpx.Response, artifact_label: str) -> list[Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise GitHubProviderError(f"GitHub returned unreadable {artifact_label} payload.") from exc
        if not isinstance(payload, list):
            raise GitHubProviderError(f"GitHub returned an invalid {artifact_label} response shape.")
        return payload
