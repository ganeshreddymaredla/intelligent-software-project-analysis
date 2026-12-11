from typing import Optional
import uuid

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.dependencies.auth import get_current_active_user
from app.api.dependencies.github import get_repository_artifact_service
from app.api.dependencies.repository_auth import require_repository_membership
from app.core.security.cookies import apply_no_store_headers
from app.models.repository import Repository, RepositoryMembership
from app.models.user import User
from app.schemas.artifacts import (
    CommentTypeFilter,
    RepositoryCommentListResponse,
    RepositoryCommitDetailResponse,
    RepositoryCommitListResponse,
    RepositoryDocumentDetailResponse,
    RepositoryDocumentListResponse,
    RepositoryIssueListResponse,
    RepositoryOverviewResponse,
    RepositoryPullRequestListResponse,
    RepositoryPullRequestReviewListResponse,
    RepositoryReleaseListResponse,
)
from app.services.repository_artifact_service import RepositoryArtifactService

router = APIRouter()


@router.get(
    "/{repository_id}/overview",
    response_model=RepositoryOverviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Get repository overview with artifact counts and sync status",
)
def get_repository_overview(
    repository_id: uuid.UUID,
    response: Response,
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    artifact_service: RepositoryArtifactService = Depends(get_repository_artifact_service),
) -> RepositoryOverviewResponse:
    """Return authorized repository summary, live artifact counts, and sync status."""
    apply_no_store_headers(response)
    return artifact_service.get_repository_overview(user=current_user, repository_id=repository_id)


@router.get(
    "/{repository_id}/issues",
    response_model=RepositoryIssueListResponse,
    status_code=status.HTTP_200_OK,
    summary="List synchronized repository issues",
)
def list_repository_issues(
    repository_id: uuid.UUID,
    response: Response,
    state: Optional[str] = Query(default=None, pattern="^(open|closed)$"),
    search: Optional[str] = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1, le=1000),
    per_page: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    artifact_service: RepositoryArtifactService = Depends(get_repository_artifact_service),
) -> RepositoryIssueListResponse:
    apply_no_store_headers(response)
    return artifact_service.list_issues(
        user=current_user,
        repository_id=repository_id,
        state=state,
        search=search,
        page=page,
        per_page=per_page,
    )


@router.get(
    "/{repository_id}/pull-requests",
    response_model=RepositoryPullRequestListResponse,
    status_code=status.HTTP_200_OK,
    summary="List synchronized repository pull requests",
)
def list_repository_pull_requests(
    repository_id: uuid.UUID,
    response: Response,
    state: Optional[str] = Query(default=None, pattern="^(open|closed)$"),
    search: Optional[str] = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1, le=1000),
    per_page: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    artifact_service: RepositoryArtifactService = Depends(get_repository_artifact_service),
) -> RepositoryPullRequestListResponse:
    apply_no_store_headers(response)
    return artifact_service.list_pull_requests(
        user=current_user,
        repository_id=repository_id,
        state=state,
        search=search,
        page=page,
        per_page=per_page,
    )


@router.get(
    "/{repository_id}/commits",
    response_model=RepositoryCommitListResponse,
    status_code=status.HTTP_200_OK,
    summary="List synchronized repository commits",
)
def list_repository_commits(
    repository_id: uuid.UUID,
    response: Response,
    search: Optional[str] = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1, le=1000),
    per_page: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    artifact_service: RepositoryArtifactService = Depends(get_repository_artifact_service),
) -> RepositoryCommitListResponse:
    apply_no_store_headers(response)
    return artifact_service.list_commits(
        user=current_user,
        repository_id=repository_id,
        search=search,
        page=page,
        per_page=per_page,
    )


@router.get(
    "/{repository_id}/commits/{commit_id}",
    response_model=RepositoryCommitDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get commit details and changed files",
)
def get_repository_commit_detail(
    repository_id: uuid.UUID,
    commit_id: uuid.UUID,
    response: Response,
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    artifact_service: RepositoryArtifactService = Depends(get_repository_artifact_service),
) -> RepositoryCommitDetailResponse:
    apply_no_store_headers(response)
    return artifact_service.get_commit_detail(
        user=current_user,
        repository_id=repository_id,
        commit_id=commit_id,
    )


@router.get(
    "/{repository_id}/pull-requests/{pull_request_id}/reviews",
    response_model=RepositoryPullRequestReviewListResponse,
    status_code=status.HTTP_200_OK,
    summary="List reviews for a specific pull request",
)
def list_pull_request_reviews(
    repository_id: uuid.UUID,
    pull_request_id: uuid.UUID,
    response: Response,
    page: int = Query(default=1, ge=1, le=1000),
    per_page: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    artifact_service: RepositoryArtifactService = Depends(get_repository_artifact_service),
) -> RepositoryPullRequestReviewListResponse:
    apply_no_store_headers(response)
    return artifact_service.list_pull_request_reviews(
        user=current_user,
        repository_id=repository_id,
        pull_request_id=pull_request_id,
        page=page,
        per_page=per_page,
    )


@router.get(
    "/{repository_id}/reviews",
    response_model=RepositoryPullRequestReviewListResponse,
    status_code=status.HTTP_200_OK,
    summary="List pull-request reviews across a repository",
)
def list_repository_reviews(
    repository_id: uuid.UUID,
    response: Response,
    page: int = Query(default=1, ge=1, le=1000),
    per_page: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    artifact_service: RepositoryArtifactService = Depends(get_repository_artifact_service),
) -> RepositoryPullRequestReviewListResponse:
    apply_no_store_headers(response)
    return artifact_service.list_pull_request_reviews(
        user=current_user,
        repository_id=repository_id,
        pull_request_id=None,
        page=page,
        per_page=per_page,
    )


@router.get(
    "/{repository_id}/comments",
    response_model=RepositoryCommentListResponse,
    status_code=status.HTTP_200_OK,
    summary="List synchronized repository comments with type and parent filters",
)
def list_repository_comments(
    repository_id: uuid.UUID,
    response: Response,
    comment_type: Optional[CommentTypeFilter] = Query(default=None),
    issue_id: Optional[uuid.UUID] = Query(default=None),
    pull_request_id: Optional[uuid.UUID] = Query(default=None),
    commit_id: Optional[uuid.UUID] = Query(default=None),
    page: int = Query(default=1, ge=1, le=1000),
    per_page: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    artifact_service: RepositoryArtifactService = Depends(get_repository_artifact_service),
) -> RepositoryCommentListResponse:
    apply_no_store_headers(response)
    return artifact_service.list_comments(
        user=current_user,
        repository_id=repository_id,
        comment_type=comment_type,
        issue_id=issue_id,
        pull_request_id=pull_request_id,
        commit_id=commit_id,
        page=page,
        per_page=per_page,
    )


@router.get(
    "/{repository_id}/releases",
    response_model=RepositoryReleaseListResponse,
    status_code=status.HTTP_200_OK,
    summary="List synchronized repository releases",
)
def list_repository_releases(
    repository_id: uuid.UUID,
    response: Response,
    page: int = Query(default=1, ge=1, le=1000),
    per_page: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    artifact_service: RepositoryArtifactService = Depends(get_repository_artifact_service),
) -> RepositoryReleaseListResponse:
    apply_no_store_headers(response)
    return artifact_service.list_releases(
        user=current_user,
        repository_id=repository_id,
        page=page,
        per_page=per_page,
    )


@router.get(
    "/{repository_id}/documents",
    response_model=RepositoryDocumentListResponse,
    status_code=status.HTTP_200_OK,
    summary="List synchronized text documentation files",
)
def list_repository_documents(
    repository_id: uuid.UUID,
    response: Response,
    doc_type: Optional[str] = Query(default=None, pattern="^(readme|docs|markdown|text)$"),
    page: int = Query(default=1, ge=1, le=1000),
    per_page: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    artifact_service: RepositoryArtifactService = Depends(get_repository_artifact_service),
) -> RepositoryDocumentListResponse:
    apply_no_store_headers(response)
    return artifact_service.list_documents(
        user=current_user,
        repository_id=repository_id,
        doc_type=doc_type,
        page=page,
        per_page=per_page,
    )


@router.get(
    "/{repository_id}/documents/{document_id}",
    response_model=RepositoryDocumentDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get synchronized documentation file content",
)
def get_repository_document_detail(
    repository_id: uuid.UUID,
    document_id: uuid.UUID,
    response: Response,
    current_user: User = Depends(get_current_active_user),
    _authorized: tuple[Repository, RepositoryMembership] = Depends(require_repository_membership),
    artifact_service: RepositoryArtifactService = Depends(get_repository_artifact_service),
) -> RepositoryDocumentDetailResponse:
    apply_no_store_headers(response)
    return artifact_service.get_document_detail(
        user=current_user,
        repository_id=repository_id,
        document_id=document_id,
    )
