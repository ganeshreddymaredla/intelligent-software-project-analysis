from typing import Optional
import uuid

from fastapi import APIRouter, Body, Depends, Query, Response, status

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.github import (
    get_repository_discovery_service,
    get_repository_service,
    get_repository_sync_service,
)
from app.api.dependencies.repository_auth import require_repository_membership
from app.core.security.cookies import apply_no_store_headers
from app.core.security.csrf import require_csrf
from app.models.repository import Repository, RepositoryMembership
from app.models.user import User
from app.schemas.repository import (
    ConnectedRepositorySummary,
    RepositoryConnectRequest,
    RepositoryConnectResponse,
    RepositoryDisconnectResponse,
    RepositoryListResponse,
)
from app.schemas.sync import (
    RepositorySyncJobListResponse,
    RepositorySyncStatusResponse,
    SyncJobSummary,
    SyncTriggerRequest,
)
from app.services.repository_discovery_service import (
    RepositoryDiscoveryService,
    to_connected_summary,
)
from app.services.repository_service import RepositoryService
from app.services.repository_sync_service import RepositorySyncService

router = APIRouter()


@router.post(
    "/connect",
    response_model=RepositoryConnectResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
    summary="Connect selected repositories",
    description=(
        "Validates installation and repository authorization live via GitHub and creates "
        "isolated per-user repository memberships."
    ),
)
def connect_repositories(
    payload: RepositoryConnectRequest,
    response: Response,
    current_user: User = Depends(get_current_active_user),
    discovery_service: RepositoryDiscoveryService = Depends(get_repository_discovery_service),
) -> RepositoryConnectResponse:
    """Authorize and connect one or more repositories for the authenticated user."""
    apply_no_store_headers(response)
    return discovery_service.connect_repositories(current_user, payload=payload)


@router.get(
    "",
    response_model=RepositoryListResponse,
    status_code=status.HTTP_200_OK,
    summary="List connected repositories",
    description="Returns only repositories belonging to the authenticated user's active memberships.",
)
def list_connected_repositories(
    response: Response,
    current_user: User = Depends(get_current_active_user),
    repository_service: RepositoryService = Depends(get_repository_service),
) -> RepositoryListResponse:
    """List repositories authorized for the current user."""
    apply_no_store_headers(response)
    return repository_service.list_connected_repositories(current_user)


@router.get(
    "/{repository_id}",
    response_model=ConnectedRepositorySummary,
    status_code=status.HTTP_200_OK,
    summary="Get connected repository details",
    description=(
        "Returns repository details strictly when the authenticated user holds an active membership; "
        "returns 404 otherwise to avoid leaking private repository existence."
    ),
)
def get_repository_details(
    repository_id: uuid.UUID,
    response: Response,
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    repository_service: RepositoryService = Depends(get_repository_service),
) -> ConnectedRepositorySummary:
    """Return details for a repository the current user is actively authorized to access."""
    apply_no_store_headers(response)
    return repository_service.get_repository_detail(current_user, repository_id)


@router.delete(
    "/{repository_id}/disconnect",
    response_model=RepositoryDisconnectResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_csrf)],
    summary="Disconnect a repository membership",
    description=(
        "Removes only the current user's active repository membership without deleting canonical "
        "repository data when other users retain active memberships."
    ),
)
def disconnect_repository(
    repository_id: uuid.UUID,
    response: Response,
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    repository_service: RepositoryService = Depends(get_repository_service),
) -> RepositoryDisconnectResponse:
    """Disconnect the authenticated user's membership for repository_id."""
    apply_no_store_headers(response)
    return repository_service.disconnect_repository(current_user, repository_id)


@router.post(
    "/{repository_id}/sync",
    response_model=SyncJobSummary,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_csrf)],
    summary="Enqueue a repository synchronization job",
    description=(
        "Validates active repository membership and GitHub authorization, then enqueues a "
        "persistent synchronization job for background execution."
    ),
)
def trigger_repository_sync(
    repository_id: uuid.UUID,
    response: Response,
    payload: Optional[SyncTriggerRequest] = Body(default=None),
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    sync_service: RepositorySyncService = Depends(get_repository_sync_service),
) -> SyncJobSummary:
    """Enqueue an asynchronous artifact synchronization job for repository_id."""
    apply_no_store_headers(response)
    return sync_service.enqueue_sync_job(
        user=current_user,
        repository_id=repository_id,
        payload=payload,
    )


@router.get(
    "/{repository_id}/sync/status",
    response_model=RepositorySyncStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Get latest synchronization status",
    description="Returns the caller's latest sync job, active progress, and per-artifact sync states.",
)
def get_repository_sync_status(
    repository_id: uuid.UUID,
    response: Response,
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    sync_service: RepositorySyncService = Depends(get_repository_sync_service),
) -> RepositorySyncStatusResponse:
    """Inspect latest synchronization state for a repository owned by current_user."""
    apply_no_store_headers(response)
    return sync_service.get_sync_status(user=current_user, repository_id=repository_id)


@router.get(
    "/{repository_id}/sync/jobs",
    response_model=RepositorySyncJobListResponse,
    status_code=status.HTTP_200_OK,
    summary="List synchronization job history",
    description="Returns paginated synchronization job history scoped strictly to the authenticated caller.",
)
def list_repository_sync_jobs(
    repository_id: uuid.UUID,
    response: Response,
    page: int = Query(default=1, ge=1, le=1000),
    per_page: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    sync_service: RepositorySyncService = Depends(get_repository_sync_service),
) -> RepositorySyncJobListResponse:
    """List paginated synchronization jobs owned by current_user for repository_id."""
    apply_no_store_headers(response)
    return sync_service.list_sync_jobs(
        user=current_user,
        repository_id=repository_id,
        page=page,
        per_page=per_page,
    )


@router.get(
    "/{repository_id}/sync/jobs/{job_id}",
    response_model=SyncJobSummary,
    status_code=status.HTTP_200_OK,
    summary="Get synchronization job details",
    description="Returns detailed sync job status strictly when caller owns both repository and job.",
)
def get_repository_sync_job_detail(
    repository_id: uuid.UUID,
    job_id: uuid.UUID,
    response: Response,
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    sync_service: RepositorySyncService = Depends(get_repository_sync_service),
) -> SyncJobSummary:
    """Return details for a specific synchronization job if owned by current_user."""
    apply_no_store_headers(response)
    return sync_service.get_sync_job_detail(
        user=current_user,
        repository_id=repository_id,
        job_id=job_id,
    )
