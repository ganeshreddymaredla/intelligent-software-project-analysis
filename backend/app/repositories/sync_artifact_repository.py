from datetime import datetime
from typing import Optional
import uuid

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.integrations.github.sync_client import (
    GitHubBranchDTO,
    GitHubCommentDTO,
    GitHubCommitDTO,
    GitHubCommitDetailDTO,
    GitHubDocumentDTO,
    GitHubIssueDTO,
    GitHubLabelDTO,
    GitHubMilestoneDTO,
    GitHubPullRequestDTO,
    GitHubPullRequestReviewDTO,
    GitHubReleaseDTO,
)
from app.models.artifacts import (
    RepositoryBranch,
    RepositoryComment,
    RepositoryCommit,
    RepositoryCommitFile,
    RepositoryDocument,
    RepositoryIssue,
    RepositoryIssueLabel,
    RepositoryLabel,
    RepositoryMilestone,
    RepositoryPullRequest,
    RepositoryPullRequestLabel,
    RepositoryPullRequestReview,
    RepositoryRelease,
)


class SyncArtifactRepository:
    """Idempotent PostgreSQL upserts for synchronized GitHub engineering artifacts."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def upsert_branches(
        self,
        repository_id: uuid.UUID,
        branches: list[GitHubBranchDTO],
        *,
        default_branch: str,
        now: datetime,
    ) -> int:
        """Upsert branch records idempotently by (repository_id, name)."""
        if not branches:
            return 0

        deduped: dict[str, GitHubBranchDTO] = {b.name: b for b in branches}
        rows = [
            {
                "id": uuid.uuid4(),
                "repository_id": repository_id,
                "name": dto.name,
                "commit_sha": dto.commit_sha,
                "commit_url": dto.commit_url,
                "is_default": dto.name == default_branch,
                "is_protected": dto.is_protected,
                "created_at": now,
                "updated_at": now,
            }
            for dto in deduped.values()
        ]
        stmt = pg_insert(RepositoryBranch).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_repository_branches_repo_name",
            set_={
                "commit_sha": stmt.excluded.commit_sha,
                "commit_url": stmt.excluded.commit_url,
                "is_default": stmt.excluded.is_default,
                "is_protected": stmt.excluded.is_protected,
                "updated_at": now,
            },
        )
        self._db.execute(stmt)
        return len(rows)

    def upsert_labels(
        self,
        repository_id: uuid.UUID,
        labels: list[GitHubLabelDTO],
        *,
        now: datetime,
    ) -> int:
        """Upsert label records idempotently by (repository_id, github_label_id)."""
        if not labels:
            return 0

        deduped: dict[int, GitHubLabelDTO] = {lbl.github_label_id: lbl for lbl in labels}
        rows = [
            {
                "id": uuid.uuid4(),
                "repository_id": repository_id,
                "github_label_id": dto.github_label_id,
                "node_id": dto.node_id,
                "name": dto.name,
                "color": dto.color,
                "description": dto.description,
                "is_default": dto.is_default,
                "url": dto.url,
                "created_at": now,
                "updated_at": now,
            }
            for dto in deduped.values()
        ]
        stmt = pg_insert(RepositoryLabel).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_repository_labels_repo_gh_id",
            set_={
                "node_id": stmt.excluded.node_id,
                "name": stmt.excluded.name,
                "color": stmt.excluded.color,
                "description": stmt.excluded.description,
                "is_default": stmt.excluded.is_default,
                "url": stmt.excluded.url,
                "updated_at": now,
            },
        )
        self._db.execute(stmt)
        return len(rows)

    def upsert_milestones(
        self,
        repository_id: uuid.UUID,
        milestones: list[GitHubMilestoneDTO],
        *,
        now: datetime,
    ) -> int:
        """Upsert milestone records idempotently by (repository_id, github_milestone_id)."""
        if not milestones:
            return 0

        deduped: dict[int, GitHubMilestoneDTO] = {ms.github_milestone_id: ms for ms in milestones}
        rows = [
            {
                "id": uuid.uuid4(),
                "repository_id": repository_id,
                "github_milestone_id": dto.github_milestone_id,
                "node_id": dto.node_id,
                "number": dto.number,
                "title": dto.title,
                "description": dto.description,
                "state": dto.state,
                "open_issues_count": dto.open_issues_count,
                "closed_issues_count": dto.closed_issues_count,
                "creator_github_id": dto.creator_github_id,
                "creator_login": dto.creator_login,
                "html_url": dto.html_url,
                "due_on": dto.due_on,
                "closed_at": dto.closed_at,
                "github_created_at": dto.github_created_at,
                "github_updated_at": dto.github_updated_at,
                "created_at": now,
                "updated_at": now,
            }
            for dto in deduped.values()
        ]
        stmt = pg_insert(RepositoryMilestone).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_repository_milestones_repo_gh_id",
            set_={
                "node_id": stmt.excluded.node_id,
                "number": stmt.excluded.number,
                "title": stmt.excluded.title,
                "description": stmt.excluded.description,
                "state": stmt.excluded.state,
                "open_issues_count": stmt.excluded.open_issues_count,
                "closed_issues_count": stmt.excluded.closed_issues_count,
                "creator_github_id": stmt.excluded.creator_github_id,
                "creator_login": stmt.excluded.creator_login,
                "html_url": stmt.excluded.html_url,
                "due_on": stmt.excluded.due_on,
                "closed_at": stmt.excluded.closed_at,
                "github_created_at": stmt.excluded.github_created_at,
                "github_updated_at": stmt.excluded.github_updated_at,
                "updated_at": now,
            },
        )
        self._db.execute(stmt)
        return len(rows)

    def _get_label_id_map(self, repository_id: uuid.UUID, gh_label_ids: set[int]) -> dict[int, uuid.UUID]:
        if not gh_label_ids:
            return {}
        rows = self._db.execute(
            select(RepositoryLabel.github_label_id, RepositoryLabel.id).where(
                RepositoryLabel.repository_id == repository_id,
                RepositoryLabel.github_label_id.in_(gh_label_ids),
            )
        ).all()
        return {int(gh_id): row_id for gh_id, row_id in rows}

    def _get_milestone_id_map(self, repository_id: uuid.UUID, gh_ms_ids: set[int]) -> dict[int, uuid.UUID]:
        if not gh_ms_ids:
            return {}
        rows = self._db.execute(
            select(RepositoryMilestone.github_milestone_id, RepositoryMilestone.id).where(
                RepositoryMilestone.repository_id == repository_id,
                RepositoryMilestone.github_milestone_id.in_(gh_ms_ids),
            )
        ).all()
        return {int(gh_id): row_id for gh_id, row_id in rows}

    def upsert_issues(
        self,
        repository_id: uuid.UUID,
        issues: list[GitHubIssueDTO],
        *,
        now: datetime,
    ) -> int:
        """Upsert genuine issues idempotently and refresh their label links."""
        if not issues:
            return 0

        deduped: dict[int, GitHubIssueDTO] = {issue.github_issue_id: issue for issue in issues}
        needed_label_ids = {lid for dto in deduped.values() for lid in dto.label_github_ids}
        needed_ms_ids = {dto.milestone_github_id for dto in deduped.values() if dto.milestone_github_id is not None}
        label_map = self._get_label_id_map(repository_id, needed_label_ids)
        milestone_map = self._get_milestone_id_map(repository_id, needed_ms_ids)

        rows = [
            {
                "id": uuid.uuid4(),
                "repository_id": repository_id,
                "github_issue_id": dto.github_issue_id,
                "node_id": dto.node_id,
                "number": dto.number,
                "title": dto.title,
                "body": dto.body,
                "state": dto.state,
                "state_reason": dto.state_reason,
                "author_github_id": dto.author_github_id,
                "author_login": dto.author_login,
                "author_type": dto.author_type,
                "assignee_logins": dto.assignee_logins,
                "milestone_id": milestone_map.get(dto.milestone_github_id) if dto.milestone_github_id else None,
                "comments_count": dto.comments_count,
                "is_locked": dto.is_locked,
                "html_url": dto.html_url,
                "closed_at": dto.closed_at,
                "github_created_at": dto.github_created_at,
                "github_updated_at": dto.github_updated_at,
                "created_at": now,
                "updated_at": now,
            }
            for dto in deduped.values()
        ]
        stmt = pg_insert(RepositoryIssue).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_repository_issues_repo_gh_id",
            set_={
                "node_id": stmt.excluded.node_id,
                "number": stmt.excluded.number,
                "title": stmt.excluded.title,
                "body": stmt.excluded.body,
                "state": stmt.excluded.state,
                "state_reason": stmt.excluded.state_reason,
                "author_github_id": stmt.excluded.author_github_id,
                "author_login": stmt.excluded.author_login,
                "author_type": stmt.excluded.author_type,
                "assignee_logins": stmt.excluded.assignee_logins,
                "milestone_id": stmt.excluded.milestone_id,
                "comments_count": stmt.excluded.comments_count,
                "is_locked": stmt.excluded.is_locked,
                "html_url": stmt.excluded.html_url,
                "closed_at": stmt.excluded.closed_at,
                "github_created_at": stmt.excluded.github_created_at,
                "github_updated_at": stmt.excluded.github_updated_at,
                "updated_at": now,
            },
        ).returning(RepositoryIssue.github_issue_id, RepositoryIssue.id)

        persisted_map = {int(gh_id): row_id for gh_id, row_id in self._db.execute(stmt).all()}
        persisted_issue_uuids = list(persisted_map.values())
        if persisted_issue_uuids:
            self._db.execute(
                delete(RepositoryIssueLabel).where(RepositoryIssueLabel.issue_id.in_(persisted_issue_uuids))
            )
            link_rows = []
            for gh_issue_id, dto in deduped.items():
                issue_uuid = persisted_map.get(gh_issue_id)
                if not issue_uuid:
                    continue
                for gh_label_id in set(dto.label_github_ids):
                    label_uuid = label_map.get(gh_label_id)
                    if label_uuid:
                        link_rows.append({"issue_id": issue_uuid, "label_id": label_uuid})
            if link_rows:
                self._db.execute(pg_insert(RepositoryIssueLabel).values(link_rows).on_conflict_do_nothing())

        return len(rows)

    def upsert_pull_requests(
        self,
        repository_id: uuid.UUID,
        pull_requests: list[GitHubPullRequestDTO],
        *,
        now: datetime,
    ) -> int:
        """Upsert pull requests idempotently and refresh their label links."""
        if not pull_requests:
            return 0

        deduped: dict[int, GitHubPullRequestDTO] = {pr.github_pr_id: pr for pr in pull_requests}
        needed_label_ids = {lid for dto in deduped.values() for lid in dto.label_github_ids}
        needed_ms_ids = {dto.milestone_github_id for dto in deduped.values() if dto.milestone_github_id is not None}
        label_map = self._get_label_id_map(repository_id, needed_label_ids)
        milestone_map = self._get_milestone_id_map(repository_id, needed_ms_ids)

        rows = [
            {
                "id": uuid.uuid4(),
                "repository_id": repository_id,
                "github_pr_id": dto.github_pr_id,
                "node_id": dto.node_id,
                "number": dto.number,
                "title": dto.title,
                "body": dto.body,
                "state": dto.state,
                "is_draft": dto.is_draft,
                "is_merged": dto.is_merged,
                "is_locked": dto.is_locked,
                "merged_at": dto.merged_at,
                "closed_at": dto.closed_at,
                "head_ref": dto.head_ref,
                "head_sha": dto.head_sha,
                "base_ref": dto.base_ref,
                "base_sha": dto.base_sha,
                "merge_commit_sha": dto.merge_commit_sha,
                "author_github_id": dto.author_github_id,
                "author_login": dto.author_login,
                "author_type": dto.author_type,
                "assignee_logins": dto.assignee_logins,
                "requested_reviewer_logins": dto.requested_reviewer_logins,
                "milestone_id": milestone_map.get(dto.milestone_github_id) if dto.milestone_github_id else None,
                "html_url": dto.html_url,
                "github_created_at": dto.github_created_at,
                "github_updated_at": dto.github_updated_at,
                "created_at": now,
                "updated_at": now,
            }
            for dto in deduped.values()
        ]
        stmt = pg_insert(RepositoryPullRequest).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_repository_prs_repo_gh_id",
            set_={
                "node_id": stmt.excluded.node_id,
                "number": stmt.excluded.number,
                "title": stmt.excluded.title,
                "body": stmt.excluded.body,
                "state": stmt.excluded.state,
                "is_draft": stmt.excluded.is_draft,
                "is_merged": stmt.excluded.is_merged,
                "is_locked": stmt.excluded.is_locked,
                "merged_at": stmt.excluded.merged_at,
                "closed_at": stmt.excluded.closed_at,
                "head_ref": stmt.excluded.head_ref,
                "head_sha": stmt.excluded.head_sha,
                "base_ref": stmt.excluded.base_ref,
                "base_sha": stmt.excluded.base_sha,
                "merge_commit_sha": stmt.excluded.merge_commit_sha,
                "author_github_id": stmt.excluded.author_github_id,
                "author_login": stmt.excluded.author_login,
                "author_type": stmt.excluded.author_type,
                "assignee_logins": stmt.excluded.assignee_logins,
                "requested_reviewer_logins": stmt.excluded.requested_reviewer_logins,
                "milestone_id": stmt.excluded.milestone_id,
                "html_url": stmt.excluded.html_url,
                "github_created_at": stmt.excluded.github_created_at,
                "github_updated_at": stmt.excluded.github_updated_at,
                "updated_at": now,
            },
        ).returning(RepositoryPullRequest.github_pr_id, RepositoryPullRequest.id)

        persisted_map = {int(gh_id): row_id for gh_id, row_id in self._db.execute(stmt).all()}
        persisted_pr_uuids = list(persisted_map.values())
        if persisted_pr_uuids:
            self._db.execute(
                delete(RepositoryPullRequestLabel).where(
                    RepositoryPullRequestLabel.pull_request_id.in_(persisted_pr_uuids)
                )
            )
            link_rows = []
            for gh_pr_id, dto in deduped.items():
                pr_uuid = persisted_map.get(gh_pr_id)
                if not pr_uuid:
                    continue
                for gh_label_id in set(dto.label_github_ids):
                    label_uuid = label_map.get(gh_label_id)
                    if label_uuid:
                        link_rows.append({"pull_request_id": pr_uuid, "label_id": label_uuid})
            if link_rows:
                self._db.execute(pg_insert(RepositoryPullRequestLabel).values(link_rows).on_conflict_do_nothing())

        return len(rows)

    def upsert_commits(
        self,
        repository_id: uuid.UUID,
        commits: list[GitHubCommitDTO],
        *,
        now: datetime,
    ) -> int:
        """Upsert commits idempotently by (repository_id, sha)."""
        if not commits:
            return 0

        deduped: dict[str, GitHubCommitDTO] = {c.sha: c for c in commits}
        rows = [
            {
                "id": uuid.uuid4(),
                "repository_id": repository_id,
                "sha": dto.sha,
                "node_id": dto.node_id,
                "message": dto.message,
                "message_summary": dto.message_summary,
                "author_name": dto.author_name,
                "author_email": dto.author_email,
                "author_github_id": dto.author_github_id,
                "author_login": dto.author_login,
                "committer_name": dto.committer_name,
                "committer_email": dto.committer_email,
                "committer_github_id": dto.committer_github_id,
                "committer_login": dto.committer_login,
                "authored_at": dto.authored_at,
                "committed_at": dto.committed_at,
                "html_url": dto.html_url,
                "verification_verified": dto.verification_verified,
                "verification_reason": dto.verification_reason,
                "parent_shas": dto.parent_shas,
                "created_at": now,
                "updated_at": now,
            }
            for dto in deduped.values()
        ]
        stmt = pg_insert(RepositoryCommit).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_repository_commits_repo_sha",
            set_={
                "node_id": stmt.excluded.node_id,
                "message": stmt.excluded.message,
                "message_summary": stmt.excluded.message_summary,
                "author_name": stmt.excluded.author_name,
                "author_email": stmt.excluded.author_email,
                "author_github_id": stmt.excluded.author_github_id,
                "author_login": stmt.excluded.author_login,
                "committer_name": stmt.excluded.committer_name,
                "committer_email": stmt.excluded.committer_email,
                "committer_github_id": stmt.excluded.committer_github_id,
                "committer_login": stmt.excluded.committer_login,
                "authored_at": stmt.excluded.authored_at,
                "committed_at": stmt.excluded.committed_at,
                "html_url": stmt.excluded.html_url,
                "verification_verified": stmt.excluded.verification_verified,
                "verification_reason": stmt.excluded.verification_reason,
                "parent_shas": stmt.excluded.parent_shas,
                "updated_at": now,
            },
        )
        self._db.execute(stmt)
        return len(rows)

    def list_commits_needing_details(
        self,
        repository_id: uuid.UUID,
        *,
        limit: int,
    ) -> list[RepositoryCommit]:
        """Return commits in repository_id whose file diffs have not yet been fetched."""
        stmt = (
            select(RepositoryCommit)
            .where(
                RepositoryCommit.repository_id == repository_id,
                RepositoryCommit.details_synced_at.is_(None),
            )
            .order_by(RepositoryCommit.committed_at.desc().nullslast())
            .limit(max(0, limit))
        )
        return list(self._db.execute(stmt).scalars().all())

    def upsert_commit_files_and_stats(
        self,
        repository_id: uuid.UUID,
        commit_id: uuid.UUID,
        detail: GitHubCommitDetailDTO,
        *,
        now: datetime,
    ) -> int:
        """Persist changed files for a commit idempotently and mark commit details synced."""
        deduped = {f.file_path: f for f in detail.files}
        if deduped:
            rows = [
                {
                    "id": uuid.uuid4(),
                    "repository_id": repository_id,
                    "commit_id": commit_id,
                    "file_path": dto.file_path,
                    "filename": dto.filename,
                    "status": dto.status,
                    "additions": dto.additions,
                    "deletions": dto.deletions,
                    "changes": dto.changes,
                    "previous_filename": dto.previous_filename,
                    "patch": dto.patch,
                    "has_patch": dto.has_patch,
                    "blob_url": dto.blob_url,
                    "raw_url": dto.raw_url,
                    "sha": dto.sha,
                    "created_at": now,
                }
                for dto in deduped.values()
            ]
            stmt = pg_insert(RepositoryCommitFile).values(rows)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_repository_commit_files_commit_path",
                set_={
                    "filename": stmt.excluded.filename,
                    "status": stmt.excluded.status,
                    "additions": stmt.excluded.additions,
                    "deletions": stmt.excluded.deletions,
                    "changes": stmt.excluded.changes,
                    "previous_filename": stmt.excluded.previous_filename,
                    "patch": stmt.excluded.patch,
                    "has_patch": stmt.excluded.has_patch,
                    "blob_url": stmt.excluded.blob_url,
                    "raw_url": stmt.excluded.raw_url,
                    "sha": stmt.excluded.sha,
                },
            )
            self._db.execute(stmt)

        self._db.execute(
            update(RepositoryCommit)
            .where(RepositoryCommit.id == commit_id, RepositoryCommit.repository_id == repository_id)
            .values(
                additions=detail.additions,
                deletions=detail.deletions,
                total_changes=detail.total_changes,
                files_count=len(deduped),
                details_synced_at=now,
                updated_at=now,
            )
        )
        return len(deduped)

    def list_pull_requests_for_sync(self, repository_id: uuid.UUID) -> list[tuple[uuid.UUID, int]]:
        stmt = (
            select(RepositoryPullRequest.id, RepositoryPullRequest.number)
            .where(RepositoryPullRequest.repository_id == repository_id)
            .order_by(RepositoryPullRequest.github_updated_at.desc().nullslast())
        )
        return [(row[0], int(row[1])) for row in self._db.execute(stmt).all()]

    def list_commits_for_comment_sync(
        self,
        repository_id: uuid.UUID,
        *,
        limit: int,
    ) -> list[tuple[uuid.UUID, str]]:
        stmt = (
            select(RepositoryCommit.id, RepositoryCommit.sha)
            .where(RepositoryCommit.repository_id == repository_id)
            .order_by(RepositoryCommit.committed_at.desc().nullslast())
            .limit(max(0, limit))
        )
        return [(row[0], str(row[1])) for row in self._db.execute(stmt).all()]

    def upsert_pull_request_reviews(
        self,
        repository_id: uuid.UUID,
        pull_request_id: uuid.UUID,
        reviews: list[GitHubPullRequestReviewDTO],
        *,
        now: datetime,
    ) -> int:
        if not reviews:
            return 0
        deduped = {r.github_review_id: r for r in reviews}
        rows = [
            {
                "id": uuid.uuid4(),
                "repository_id": repository_id,
                "pull_request_id": pull_request_id,
                "github_review_id": dto.github_review_id,
                "node_id": dto.node_id,
                "reviewer_github_id": dto.reviewer_github_id,
                "reviewer_login": dto.reviewer_login,
                "reviewer_type": dto.reviewer_type,
                "state": dto.state,
                "body": dto.body,
                "commit_sha": dto.commit_sha,
                "html_url": dto.html_url,
                "submitted_at": dto.submitted_at,
                "created_at": now,
                "updated_at": now,
            }
            for dto in deduped.values()
        ]
        stmt = pg_insert(RepositoryPullRequestReview).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_repository_pr_reviews_repo_gh_id",
            set_={
                "pull_request_id": stmt.excluded.pull_request_id,
                "node_id": stmt.excluded.node_id,
                "reviewer_github_id": stmt.excluded.reviewer_github_id,
                "reviewer_login": stmt.excluded.reviewer_login,
                "reviewer_type": stmt.excluded.reviewer_type,
                "state": stmt.excluded.state,
                "body": stmt.excluded.body,
                "commit_sha": stmt.excluded.commit_sha,
                "html_url": stmt.excluded.html_url,
                "submitted_at": stmt.excluded.submitted_at,
                "updated_at": now,
            },
        )
        self._db.execute(stmt)
        return len(rows)

    def upsert_comments(
        self,
        repository_id: uuid.UUID,
        comment_type: str,
        comments: list[GitHubCommentDTO],
        *,
        pull_request_id: Optional[uuid.UUID] = None,
        commit_id: Optional[uuid.UUID] = None,
        now: datetime,
    ) -> int:
        """Persist issue, PR review, or commit comments with strict parent relationship integrity."""
        if not comments:
            return 0

        deduped = {c.github_comment_id: c for c in comments}

        issue_map: dict[int, uuid.UUID] = {}
        review_map: dict[int, uuid.UUID] = {}
        commit_map: dict[str, uuid.UUID] = {}

        if comment_type == "issue_comment":
            nums = {c.issue_or_pr_number for c in deduped.values() if c.issue_or_pr_number is not None}
            if nums:
                issue_rows = self._db.execute(
                    select(RepositoryIssue.number, RepositoryIssue.id).where(
                        RepositoryIssue.repository_id == repository_id,
                        RepositoryIssue.number.in_(nums),
                    )
                ).all()
                issue_map = {int(n): rid for n, rid in issue_rows}

        if comment_type == "pr_review_comment":
            if pull_request_id is None:
                return 0
            gh_rev_ids = {c.pr_review_github_id for c in deduped.values() if c.pr_review_github_id is not None}
            if gh_rev_ids:
                rev_rows = self._db.execute(
                    select(RepositoryPullRequestReview.github_review_id, RepositoryPullRequestReview.id).where(
                        RepositoryPullRequestReview.repository_id == repository_id,
                        RepositoryPullRequestReview.pull_request_id == pull_request_id,
                        RepositoryPullRequestReview.github_review_id.in_(gh_rev_ids),
                    )
                ).all()
                review_map = {int(gid): rid for gid, rid in rev_rows}

        if comment_type == "commit_comment" and commit_id is None:
            shas = {c.commit_sha for c in deduped.values() if c.commit_sha}
            if shas:
                c_rows = self._db.execute(
                    select(RepositoryCommit.sha, RepositoryCommit.id).where(
                        RepositoryCommit.repository_id == repository_id,
                        RepositoryCommit.sha.in_(shas),
                    )
                ).all()
                commit_map = {str(sha): cid for sha, cid in c_rows}

        rows = []
        for dto in deduped.values():
            resolved_issue_id = None
            resolved_pr_id = None
            resolved_commit_id = None
            resolved_review_id = None

            if comment_type == "issue_comment":
                num = dto.issue_or_pr_number
                if num is not None:
                    resolved_issue_id = issue_map.get(num)
                if resolved_issue_id is None:
                    # Strict DB integrity: issue_comment requires a persisted RepositoryIssue in the same repository.
                    continue
            elif comment_type == "pr_review_comment":
                resolved_pr_id = pull_request_id
                if dto.pr_review_github_id is not None:
                    resolved_review_id = review_map.get(dto.pr_review_github_id)
                if resolved_pr_id is None or resolved_review_id is None:
                    # Strict DB integrity: pr_review_comment requires both pull_request_id and pr_review_id.
                    continue
            elif comment_type == "commit_comment":
                # Strict invariant: commit comments associate strictly to commits, never issues or PRs.
                resolved_commit_id = commit_id or (commit_map.get(dto.commit_sha) if dto.commit_sha else None)
                if resolved_commit_id is None:
                    continue
            else:
                continue

            rows.append(
                {
                    "id": uuid.uuid4(),
                    "repository_id": repository_id,
                    "github_comment_id": dto.github_comment_id,
                    "node_id": dto.node_id,
                    "comment_type": comment_type,
                    "author_github_id": dto.author_github_id,
                    "author_login": dto.author_login,
                    "author_type": dto.author_type,
                    "author_association": dto.author_association,
                    "body": dto.body,
                    "html_url": dto.html_url,
                    "issue_id": resolved_issue_id,
                    "pull_request_id": resolved_pr_id,
                    "commit_id": resolved_commit_id,
                    "pr_review_id": resolved_review_id,
                    "in_reply_to_github_comment_id": dto.in_reply_to_github_comment_id,
                    "file_path": dto.file_path,
                    "line": dto.line,
                    "commit_sha": dto.commit_sha,
                    "github_created_at": dto.github_created_at,
                    "github_updated_at": dto.github_updated_at,
                    "created_at": now,
                    "updated_at": now,
                }
            )

        if not rows:
            return 0

        stmt = pg_insert(RepositoryComment).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_repository_comments_repo_type_gh_id",
            set_={
                "node_id": stmt.excluded.node_id,
                "author_github_id": stmt.excluded.author_github_id,
                "author_login": stmt.excluded.author_login,
                "author_type": stmt.excluded.author_type,
                "author_association": stmt.excluded.author_association,
                "body": stmt.excluded.body,
                "html_url": stmt.excluded.html_url,
                "issue_id": stmt.excluded.issue_id,
                "pull_request_id": stmt.excluded.pull_request_id,
                "commit_id": stmt.excluded.commit_id,
                "pr_review_id": stmt.excluded.pr_review_id,
                "in_reply_to_github_comment_id": stmt.excluded.in_reply_to_github_comment_id,
                "file_path": stmt.excluded.file_path,
                "line": stmt.excluded.line,
                "commit_sha": stmt.excluded.commit_sha,
                "github_created_at": stmt.excluded.github_created_at,
                "github_updated_at": stmt.excluded.github_updated_at,
                "updated_at": now,
            },
        )
        self._db.execute(stmt)
        return len(rows)

    def upsert_releases(
        self,
        repository_id: uuid.UUID,
        releases: list[GitHubReleaseDTO],
        *,
        now: datetime,
    ) -> int:
        if not releases:
            return 0
        deduped = {r.github_release_id: r for r in releases}
        rows = [
            {
                "id": uuid.uuid4(),
                "repository_id": repository_id,
                "github_release_id": dto.github_release_id,
                "node_id": dto.node_id,
                "tag_name": dto.tag_name,
                "target_commitish": dto.target_commitish,
                "name": dto.name,
                "body": dto.body,
                "is_draft": dto.is_draft,
                "is_prerelease": dto.is_prerelease,
                "author_github_id": dto.author_github_id,
                "author_login": dto.author_login,
                "html_url": dto.html_url,
                "github_created_at": dto.github_created_at,
                "published_at": dto.published_at,
                "created_at": now,
                "updated_at": now,
            }
            for dto in deduped.values()
        ]
        stmt = pg_insert(RepositoryRelease).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_repository_releases_repo_gh_id",
            set_={
                "node_id": stmt.excluded.node_id,
                "tag_name": stmt.excluded.tag_name,
                "target_commitish": stmt.excluded.target_commitish,
                "name": stmt.excluded.name,
                "body": stmt.excluded.body,
                "is_draft": stmt.excluded.is_draft,
                "is_prerelease": stmt.excluded.is_prerelease,
                "author_github_id": stmt.excluded.author_github_id,
                "author_login": stmt.excluded.author_login,
                "html_url": stmt.excluded.html_url,
                "github_created_at": stmt.excluded.github_created_at,
                "published_at": stmt.excluded.published_at,
                "updated_at": now,
            },
        )
        self._db.execute(stmt)
        return len(rows)

    def get_existing_documents_map(self, repository_id: uuid.UUID) -> dict[str, tuple[str, str]]:
        """Return {document_path: (blob_sha, content_hash)} for incremental doc sync."""
        rows = self._db.execute(
            select(
                RepositoryDocument.document_path,
                RepositoryDocument.blob_sha,
                RepositoryDocument.content_hash,
            ).where(RepositoryDocument.repository_id == repository_id)
        ).all()
        return {str(r[0]): (str(r[1]), str(r[2])) for r in rows}

    def upsert_document(
        self,
        repository_id: uuid.UUID,
        doc: GitHubDocumentDTO,
        *,
        now: datetime,
    ) -> None:
        values = {
            "id": uuid.uuid4(),
            "repository_id": repository_id,
            "document_path": doc.document_path,
            "filename": doc.filename,
            "file_extension": doc.file_extension,
            "doc_type": doc.doc_type,
            "blob_sha": doc.blob_sha,
            "branch_name": doc.branch_name,
            "html_url": doc.html_url,
            "raw_url": doc.raw_url,
            "content_text": doc.content_text,
            "content_hash": doc.content_hash,
            "file_size": doc.file_size,
            "last_fetched_at": now,
            "created_at": now,
            "updated_at": now,
        }
        stmt = pg_insert(RepositoryDocument).values(**values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_repository_documents_repo_path",
            set_={
                "filename": stmt.excluded.filename,
                "file_extension": stmt.excluded.file_extension,
                "doc_type": stmt.excluded.doc_type,
                "blob_sha": stmt.excluded.blob_sha,
                "branch_name": stmt.excluded.branch_name,
                "html_url": stmt.excluded.html_url,
                "raw_url": stmt.excluded.raw_url,
                "content_text": stmt.excluded.content_text,
                "content_hash": stmt.excluded.content_hash,
                "file_size": stmt.excluded.file_size,
                "last_fetched_at": now,
                "updated_at": now,
            },
        )
        self._db.execute(stmt)
