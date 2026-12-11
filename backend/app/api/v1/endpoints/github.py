from typing import Optional

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import RedirectResponse

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.github import (
    get_github_oauth_service,
    get_repository_discovery_service,
)
from app.core.security.cookies import apply_no_store_headers
from app.core.security.csrf import require_csrf
from app.models.user import User
from app.schemas.github import GitHubConnectionStatusResponse, GitHubDisconnectResponse
from app.schemas.repository import (
    GitHubInstallationListResponse,
    InstallationRepositoriesResponse,
)
from app.services.github_oauth_service import GitHubOAuthService
from app.services.repository_discovery_service import RepositoryDiscoveryService

router = APIRouter()


@router.get(
    "/connect",
    status_code=status.HTTP_302_FOUND,
    summary="Start GitHub App user authorization",
    description=(
        "Generates a user-bound single-use OAuth state and PKCE S256 challenge, "
        "and redirects the authenticated user to GitHub's authorization screen."
    ),
    responses={
        302: {"description": "Redirects to GitHub App authorization endpoint."},
        401: {"description": "Authentication required."},
        503: {"description": "GitHub App configuration is incomplete."},
    },
)
def connect_github_account(
    current_user: User = Depends(get_current_active_user),
    github_service: GitHubOAuthService = Depends(get_github_oauth_service),
) -> RedirectResponse:
    """Initiate GitHub App web application flow with PKCE and offline_access."""
    authorize_url = github_service.start_authorization(current_user)
    redirect = RedirectResponse(url=authorize_url, status_code=status.HTTP_302_FOUND)
    apply_no_store_headers(redirect)
    return redirect


@router.get(
    "/callback",
    status_code=status.HTTP_302_FOUND,
    summary="Handle GitHub App authorization callback",
    description=(
        "Validates single-use OAuth state bound to the initiating user, exchanges the "
        "authorization code server-side using PKCE, retrieves GitHub identity, stores "
        "encrypted tokens, and redirects cleanly to the frontend."
    ),
    responses={
        302: {"description": "Redirects to configured frontend success or failure URL without tokens."},
        400: {"description": "Invalid, expired, reused state or missing callback code."},
        401: {"description": "Authentication required."},
        403: {"description": "OAuth state bound to a different user."},
        409: {"description": "GitHub account already linked."},
        502: {"description": "GitHub authorization server failure."},
    },
)
def github_oauth_callback(
    code: Optional[str] = Query(default=None, max_length=256),
    state: Optional[str] = Query(default=None, max_length=256),
    error: Optional[str] = Query(default=None, max_length=100),
    current_user: User = Depends(get_current_active_user),
    github_service: GitHubOAuthService = Depends(get_github_oauth_service),
) -> RedirectResponse:
    """Complete GitHub App authorization callback securely."""
    redirect_url = github_service.handle_callback(
        user=current_user,
        code=code,
        state=state,
        error=error,
    )
    redirect = RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)
    apply_no_store_headers(redirect)
    return redirect


@router.get(
    "/status",
    response_model=GitHubConnectionStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Get GitHub App connection status",
    description="Returns safe GitHub account linkage metadata without exposing tokens or secrets.",
)
def get_github_connection_status(
    response: Response,
    current_user: User = Depends(get_current_active_user),
    github_service: GitHubOAuthService = Depends(get_github_oauth_service),
) -> GitHubConnectionStatusResponse:
    """Return safe GitHub connection metadata for the authenticated user."""
    apply_no_store_headers(response)
    return github_service.get_status(current_user)


@router.delete(
    "/disconnect",
    response_model=GitHubDisconnectResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_csrf)],
    summary="Disconnect GitHub account",
    description=(
        "Attempts upstream provider token revocation where supported, clears stored encrypted "
        "GitHub credentials and pending OAuth states for the current user, and leaves other users untouched."
    ),
)
def disconnect_github_account(
    response: Response,
    current_user: User = Depends(get_current_active_user),
    github_service: GitHubOAuthService = Depends(get_github_oauth_service),
) -> GitHubDisconnectResponse:
    """Disconnect the authenticated user's GitHub App authorization."""
    apply_no_store_headers(response)
    return github_service.disconnect(current_user)


@router.get(
    "/installations",
    response_model=GitHubInstallationListResponse,
    status_code=status.HTTP_200_OK,
    summary="List accessible GitHub App installations",
    description=(
        "Retrieves GitHub App installations accessible to the authenticated user's connected "
        "GitHub account using their server-side decrypted access token."
    ),
)
def list_github_installations(
    response: Response,
    current_user: User = Depends(get_current_active_user),
    discovery_service: RepositoryDiscoveryService = Depends(get_repository_discovery_service),
) -> GitHubInstallationListResponse:
    """List accessible GitHub App installations for the authenticated user."""
    apply_no_store_headers(response)
    return discovery_service.list_installations(current_user)


@router.get(
    "/installations/{installation_id}/repositories",
    response_model=InstallationRepositoriesResponse,
    status_code=status.HTTP_200_OK,
    summary="Discover repositories for a GitHub App installation",
    description=(
        "Validates that the requested GitHub App installation belongs to the authenticated user's "
        "accessible installations, retrieves paginated repository metadata, and marks repositories "
        "already connected by this user without auto-connecting them."
    ),
)
def list_installation_repositories(
    installation_id: int,
    response: Response,
    page: int = Query(default=1, ge=1, le=500),
    per_page: int = Query(default=30, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    discovery_service: RepositoryDiscoveryService = Depends(get_repository_discovery_service),
) -> InstallationRepositoriesResponse:
    """Discover repositories accessible through a verified GitHub App installation."""
    apply_no_store_headers(response)
    return discovery_service.list_installation_repositories(
        current_user,
        installation_id=installation_id,
        page=page,
        per_page=per_page,
    )
