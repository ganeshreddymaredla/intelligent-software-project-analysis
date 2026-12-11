from typing import Optional
import uuid

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.models.artifacts import (
    RepositoryBranch,
    RepositoryComment,
    RepositoryCommit,
    RepositoryCommitFile,
    RepositoryDocument,
    RepositoryIssue,
    RepositoryLabel,
    RepositoryMilestone,
    RepositoryPullRequest,
    RepositoryPullRequestReview,
    RepositoryRelease,
)


class ArtifactQueryRepository:
    """Strictly repository-scoped PostgreSQL read/pagination queries for Repository Hub."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_artifact_counts(self, repository_id: uuid.UUID) -> dict[str, int]:
        models = {
            "branches": RepositoryBranch,
            "labels": RepositoryLabel,
            "milestones": RepositoryMilestone,
            "issues": RepositoryIssue,
            "pull_requests": RepositoryPullRequest,
            "commits": RepositoryCommit,
            "pr_reviews": RepositoryPullRequestReview,
            "comments": RepositoryComment,
            "releases": RepositoryRelease,
            "documents": RepositoryDocument,
        }
        return {
            key: int(
                self._db.execute(
                    select(func.count()).select_from(model).where(model.repository_id == repository_id)
                ).scalar_one()
            )
            for key, model in models.items()
        }

    def list_issues(
        self,
        repository_id: uuid.UUID,
        *,
        state: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> tuple[list[RepositoryIssue], int]:
        filters = [RepositoryIssue.repository_id == repository_id]
        if state in {"open", "closed"}:
            filters.append(RepositoryIssue.state == state)
        if search and search.strip():
            term = f"%{search.strip()}%"
            filters.append(or_(RepositoryIssue.title.ilike(term), RepositoryIssue.author_login.ilike(term)))

        total = int(
            self._db.execute(select(func.count()).select_from(RepositoryIssue).where(*filters)).scalar_one()
        )
        rows = list(
            self._db.execute(
                select(RepositoryIssue)
                .where(*filters)
                .order_by(desc(RepositoryIssue.github_updated_at), desc(RepositoryIssue.number))
                .offset(max(0, (page - 1) * per_page))
                .limit(per_page)
            )
            .scalars()
            .all()
        )
        return rows, total

    def list_pull_requests(
        self,
        repository_id: uuid.UUID,
        *,
        state: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> tuple[list[RepositoryPullRequest], int]:
        filters = [RepositoryPullRequest.repository_id == repository_id]
        if state in {"open", "closed"}:
            filters.append(RepositoryPullRequest.state == state)
        if search and search.strip():
            term = f"%{search.strip()}%"
            filters.append(
                or_(RepositoryPullRequest.title.ilike(term), RepositoryPullRequest.author_login.ilike(term))
            )

        total = int(
            self._db.execute(select(func.count()).select_from(RepositoryPullRequest).where(*filters)).scalar_one()
        )
        rows = list(
            self._db.execute(
                select(RepositoryPullRequest)
                .where(*filters)
                .order_by(desc(RepositoryPullRequest.github_updated_at), desc(RepositoryPullRequest.number))
                .offset(max(0, (page - 1) * per_page))
                .limit(per_page)
            )
            .scalars()
            .all()
        )
        return rows, total

    def list_commits(
        self,
        repository_id: uuid.UUID,
        *,
        search: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> tuple[list[RepositoryCommit], int]:
        filters = [RepositoryCommit.repository_id == repository_id]
        if search and search.strip():
            term = f"%{search.strip()}%"
            filters.append(
                or_(
                    RepositoryCommit.message_summary.ilike(term),
                    RepositoryCommit.sha.ilike(term),
                    RepositoryCommit.author_login.ilike(term),
                    RepositoryCommit.author_name.ilike(term),
                )
            )

        total = int(
            self._db.execute(select(func.count()).select_from(RepositoryCommit).where(*filters)).scalar_one()
        )
        rows = list(
            self._db.execute(
                select(RepositoryCommit)
                .where(*filters)
                .order_by(desc(RepositoryCommit.committed_at), desc(RepositoryCommit.created_at))
                .offset(max(0, (page - 1) * per_page))
                .limit(per_page)
            )
            .scalars()
            .all()
        )
        return rows, total

    def get_commit_with_files(
        self,
        repository_id: uuid.UUID,
        commit_id: uuid.UUID,
    ) -> Optional[tuple[RepositoryCommit, list[RepositoryCommitFile]]]:
        commit = self._db.execute(
            select(RepositoryCommit).where(
                RepositoryCommit.id == commit_id,
                RepositoryCommit.repository_id == repository_id,
            )
        ).scalar_one_or_none()
        if commit is None:
            return None

        files = list(
            self._db.execute(
                select(RepositoryCommitFile)
                .where(
                    RepositoryCommitFile.repository_id == repository_id,
                    RepositoryCommitFile.commit_id == commit.id,
                )
                .order_by(RepositoryCommitFile.file_path.asc())
            )
            .scalars()
            .all()
        )
        return commit, files

    def get_pull_request(
        self,
        repository_id: uuid.UUID,
        pull_request_id: uuid.UUID,
    ) -> Optional[RepositoryPullRequest]:
        return self._db.execute(
            select(RepositoryPullRequest).where(
                RepositoryPullRequest.id == pull_request_id,
                RepositoryPullRequest.repository_id == repository_id,
            )
        ).scalar_one_or_none()

    def list_pr_reviews(
        self,
        repository_id: uuid.UUID,
        *,
        pull_request_id: Optional[uuid.UUID] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> tuple[list[tuple[RepositoryPullRequestReview, Optional[int], Optional[str]]], int]:
        filters = [RepositoryPullRequestReview.repository_id == repository_id]
        if pull_request_id is not None:
            filters.append(RepositoryPullRequestReview.pull_request_id == pull_request_id)

        total = int(
            self._db.execute(
                select(func.count()).select_from(RepositoryPullRequestReview).where(*filters)
            ).scalar_one()
        )
        rows = self._db.execute(
            select(
                RepositoryPullRequestReview,
                RepositoryPullRequest.number,
                RepositoryPullRequest.title,
            )
            .join(
                RepositoryPullRequest,
                RepositoryPullRequest.id == RepositoryPullRequestReview.pull_request_id,
            )
            .where(*filters)
            .order_by(
                desc(RepositoryPullRequestReview.submitted_at),
                desc(RepositoryPullRequestReview.created_at),
            )
            .offset(max(0, (page - 1) * per_page))
            .limit(per_page)
        ).all()
        return [(row[0], row[1], row[2]) for row in rows], total

    def list_comments(
        self,
        repository_id: uuid.UUID,
        *,
        comment_type: Optional[str] = None,
        issue_id: Optional[uuid.UUID] = None,
        pull_request_id: Optional[uuid.UUID] = None,
        commit_id: Optional[uuid.UUID] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> tuple[list[RepositoryComment], int]:
        filters = [RepositoryComment.repository_id == repository_id]
        if comment_type in {"issue_comment", "pr_review_comment", "commit_comment"}:
            filters.append(RepositoryComment.comment_type == comment_type)
        if issue_id is not None:
            filters.append(RepositoryComment.issue_id == issue_id)
        if pull_request_id is not None:
            filters.append(RepositoryComment.pull_request_id == pull_request_id)
        if commit_id is not None:
            filters.append(RepositoryComment.commit_id == commit_id)

        total = int(
            self._db.execute(select(func.count()).select_from(RepositoryComment).where(*filters)).scalar_one()
        )
        rows = list(
            self._db.execute(
                select(RepositoryComment)
                .where(*filters)
                .order_by(desc(RepositoryComment.github_created_at), desc(RepositoryComment.created_at))
                .offset(max(0, (page - 1) * per_page))
                .limit(per_page)
            )
            .scalars()
            .all()
        )
        return rows, total

    def list_releases(
        self,
        repository_id: uuid.UUID,
        *,
        page: int = 1,
        per_page: int = 20,
    ) -> tuple[list[RepositoryRelease], int]:
        filters = [RepositoryRelease.repository_id == repository_id]
        total = int(
            self._db.execute(select(func.count()).select_from(RepositoryRelease).where(*filters)).scalar_one()
        )
        rows = list(
            self._db.execute(
                select(RepositoryRelease)
                .where(*filters)
                .order_by(desc(RepositoryRelease.published_at), desc(RepositoryRelease.github_created_at))
                .offset(max(0, (page - 1) * per_page))
                .limit(per_page)
            )
            .scalars()
            .all()
        )
        return rows, total

    def list_documents(
        self,
        repository_id: uuid.UUID,
        *,
        doc_type: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> tuple[list[RepositoryDocument], int]:
        filters = [RepositoryDocument.repository_id == repository_id]
        if doc_type in {"readme", "docs", "markdown", "text"}:
            filters.append(RepositoryDocument.doc_type == doc_type)

        total = int(
            self._db.execute(select(func.count()).select_from(RepositoryDocument).where(*filters)).scalar_one()
        )
        rows = list(
            self._db.execute(
                select(RepositoryDocument)
                .where(*filters)
                .order_by(RepositoryDocument.doc_type.asc(), RepositoryDocument.document_path.asc())
                .offset(max(0, (page - 1) * per_page))
                .limit(per_page)
            )
            .scalars()
            .all()
        )
        return rows, total

    def get_document(
        self,
        repository_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> Optional[RepositoryDocument]:
        return self._db.execute(
            select(RepositoryDocument).where(
                RepositoryDocument.id == document_id,
                RepositoryDocument.repository_id == repository_id,
            )
        ).scalar_one_or_none()
