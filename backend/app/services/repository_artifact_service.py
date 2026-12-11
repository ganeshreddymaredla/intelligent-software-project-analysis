from typing import Optional
import uuid

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.models.user import User
from app.repositories.artifact_query_repository import ArtifactQueryRepository
from app.schemas.artifacts import (
    RepositoryArtifactCounts,
    RepositoryCommentListResponse,
    RepositoryCommentSummary,
    RepositoryCommitDetailResponse,
    RepositoryCommitFileSummary,
    RepositoryCommitListResponse,
    RepositoryCommitSummary,
    RepositoryDocumentDetailResponse,
    RepositoryDocumentListResponse,
    RepositoryDocumentSummary,
    RepositoryIssueListResponse,
    RepositoryIssueSummary,
    RepositoryOverviewResponse,
    RepositoryPullRequestListResponse,
    RepositoryPullRequestReviewListResponse,
    RepositoryPullRequestReviewSummary,
    RepositoryPullRequestSummary,
    RepositoryReleaseListResponse,
    RepositoryReleaseSummary,
)
from app.services.repository_authorization_service import RepositoryAuthorizationService
from app.services.repository_service import RepositoryService
from app.services.repository_sync_service import RepositorySyncService


class ArtifactNotFoundError(AppException):
    """Uniform 404 raised when an artifact does not exist within an authorized repository."""

    def __init__(self, label: str = "Artifact") -> None:
        super().__init__(message=f"{label} not found.", status_code=404)


class RepositoryArtifactService:
    """Per-user authorized Repository Hub query service returning synchronized PostgreSQL artifacts."""

    def __init__(self, *, db: Session, settings: Settings) -> None:
        self._db = db
        self._settings = settings
        self._authz = RepositoryAuthorizationService(db)
        self._queries = ArtifactQueryRepository(db)
        self._repo_service = RepositoryService(db)
        self._sync_service = RepositorySyncService(db=db, settings=settings)

    def get_repository_overview(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
    ) -> RepositoryOverviewResponse:
        repo_summary = self._repo_service.get_repository_detail(user, repository_id)
        counts = self._queries.get_artifact_counts(repository_id)
        sync_status = self._sync_service.get_sync_status(user=user, repository_id=repository_id)
        return RepositoryOverviewResponse(
            repository=repo_summary,
            artifact_counts=RepositoryArtifactCounts(**counts),
            sync_status=sync_status,
        )

    def list_issues(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        state: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> RepositoryIssueListResponse:
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)
        rows, total = self._queries.list_issues(
            repo.id,
            state=state,
            search=search,
            page=page,
            per_page=per_page,
        )
        return RepositoryIssueListResponse(
            repository_id=repo.id,
            issues=[RepositoryIssueSummary.model_validate(item) for item in rows],
            total=total,
            page=page,
            per_page=per_page,
            has_next=(page * per_page) < total,
        )

    def list_pull_requests(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        state: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> RepositoryPullRequestListResponse:
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)
        rows, total = self._queries.list_pull_requests(
            repo.id,
            state=state,
            search=search,
            page=page,
            per_page=per_page,
        )
        return RepositoryPullRequestListResponse(
            repository_id=repo.id,
            pull_requests=[RepositoryPullRequestSummary.model_validate(item) for item in rows],
            total=total,
            page=page,
            per_page=per_page,
            has_next=(page * per_page) < total,
        )

    def list_commits(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        search: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> RepositoryCommitListResponse:
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)
        rows, total = self._queries.list_commits(
            repo.id,
            search=search,
            page=page,
            per_page=per_page,
        )
        return RepositoryCommitListResponse(
            repository_id=repo.id,
            commits=[RepositoryCommitSummary.model_validate(item) for item in rows],
            total=total,
            page=page,
            per_page=per_page,
            has_next=(page * per_page) < total,
        )

    def get_commit_detail(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        commit_id: uuid.UUID,
    ) -> RepositoryCommitDetailResponse:
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)
        result = self._queries.get_commit_with_files(repo.id, commit_id)
        if result is None:
            raise ArtifactNotFoundError("Commit")
        commit, files = result
        return RepositoryCommitDetailResponse(
            commit=RepositoryCommitSummary.model_validate(commit),
            files=[RepositoryCommitFileSummary.model_validate(f) for f in files],
        )

    def list_pull_request_reviews(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        pull_request_id: Optional[uuid.UUID] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> RepositoryPullRequestReviewListResponse:
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)
        if pull_request_id is not None:
            pr = self._queries.get_pull_request(repo.id, pull_request_id)
            if pr is None:
                raise ArtifactNotFoundError("Pull request")

        rows, total = self._queries.list_pr_reviews(
            repo.id,
            pull_request_id=pull_request_id,
            page=page,
            per_page=per_page,
        )
        summaries = []
        for rev, pr_num, pr_title in rows:
            item = RepositoryPullRequestReviewSummary.model_validate(rev)
            summaries.append(
                item.model_copy(update={"pull_request_number": pr_num, "pull_request_title": pr_title})
            )
        return RepositoryPullRequestReviewListResponse(
            repository_id=repo.id,
            pull_request_id=pull_request_id,
            reviews=summaries,
            total=total,
            page=page,
            per_page=per_page,
            has_next=(page * per_page) < total,
        )

    def list_comments(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        comment_type: Optional[str] = None,
        issue_id: Optional[uuid.UUID] = None,
        pull_request_id: Optional[uuid.UUID] = None,
        commit_id: Optional[uuid.UUID] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> RepositoryCommentListResponse:
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)
        rows, total = self._queries.list_comments(
            repo.id,
            comment_type=comment_type,
            issue_id=issue_id,
            pull_request_id=pull_request_id,
            commit_id=commit_id,
            page=page,
            per_page=per_page,
        )
        return RepositoryCommentListResponse(
            repository_id=repo.id,
            comments=[RepositoryCommentSummary.model_validate(item) for item in rows],
            total=total,
            page=page,
            per_page=per_page,
            has_next=(page * per_page) < total,
        )

    def list_releases(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        page: int = 1,
        per_page: int = 20,
    ) -> RepositoryReleaseListResponse:
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)
        rows, total = self._queries.list_releases(repo.id, page=page, per_page=per_page)
        return RepositoryReleaseListResponse(
            repository_id=repo.id,
            releases=[RepositoryReleaseSummary.model_validate(item) for item in rows],
            total=total,
            page=page,
            per_page=per_page,
            has_next=(page * per_page) < total,
        )

    def list_documents(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        doc_type: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> RepositoryDocumentListResponse:
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)
        rows, total = self._queries.list_documents(
            repo.id,
            doc_type=doc_type,
            page=page,
            per_page=per_page,
        )
        return RepositoryDocumentListResponse(
            repository_id=repo.id,
            documents=[RepositoryDocumentSummary.model_validate(item) for item in rows],
            total=total,
            page=page,
            per_page=per_page,
            has_next=(page * per_page) < total,
        )

    def get_document_detail(
        self,
        *,
        user: User,
        repository_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> RepositoryDocumentDetailResponse:
        repo, _ = self._authz.require_active_membership(user_id=user.id, repository_id=repository_id)
        doc = self._queries.get_document(repo.id, document_id)
        if doc is None:
            raise ArtifactNotFoundError("Document")
        return RepositoryDocumentDetailResponse.model_validate(doc)
