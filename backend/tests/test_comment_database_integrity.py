from datetime import datetime, timezone
import os
import uuid

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security.password import hash_password
from app.integrations.github.sync_client import GitHubCommentDTO
from app.models.artifacts import (
    RepositoryComment,
    RepositoryCommit,
    RepositoryIssue,
    RepositoryPullRequest,
    RepositoryPullRequestReview,
)
from app.models.repository import Repository
from app.models.user import User
from app.repositories.sync_artifact_repository import SyncArtifactRepository


@pytest.fixture
def docker_db_session():
    pw = os.environ.get("DB_PASSWORD", "postgres")
    db_name = os.environ.get("DB_NAME", "software_intelligence_db")
    db_user = os.environ.get("DB_USER", "postgres")
    db_host = os.environ.get("DB_HOST", "localhost")
    db_port = int(os.environ.get("DOCKER_DB_PORT", "5433"))
    url = URL.create(
        drivername="postgresql+psycopg",
        username=db_user,
        password=pw,
        host=db_host,
        port=db_port,
        database=db_name,
    )
    engine = create_engine(url, future=True)
    try:
        with engine.connect() as conn:
            outer_tx = conn.begin()
            try:
                session = Session(bind=conn, join_transaction_mode="create_savepoint")
                try:
                    yield session
                finally:
                    session.close()
            finally:
                outer_tx.rollback()
    finally:
        engine.dispose()


def _seed_two_repos(db: Session):
    now = datetime.now(timezone.utc)
    user = User(
        name="Integrity Tester",
        email=f"integrity-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("StrongPassword!123"),
        status="active",
    )
    db.add(user)
    db.flush()

    base_gh_id = int(uuid.uuid4().int % 1_000_000_000) + 10000
    repo_a = Repository(
        github_repo_id=base_gh_id,
        name="repo-a",
        full_name=f"owner-a/repo-a-{base_gh_id}",
        html_url=f"https://github.com/owner-a/repo-a-{base_gh_id}",
        owner_github_id=1001,
        owner_login="owner-a",
        owner_type="User",
        visibility="private",
        is_private=True,
        default_branch="main",
    )
    repo_b = Repository(
        github_repo_id=base_gh_id + 1,
        name="repo-b",
        full_name=f"owner-b/repo-b-{base_gh_id}",
        html_url=f"https://github.com/owner-b/repo-b-{base_gh_id}",
        owner_github_id=1002,
        owner_login="owner-b",
        owner_type="User",
        visibility="private",
        is_private=True,
        default_branch="main",
    )
    db.add_all([repo_a, repo_b])
    db.flush()

    issue_a = RepositoryIssue(
        repository_id=repo_a.id,
        github_issue_id=101,
        number=1,
        title="Issue A1",
        state="open",
        html_url=f"{repo_a.html_url}/issues/1",
        github_created_at=now,
        github_updated_at=now,
    )
    issue_b = RepositoryIssue(
        repository_id=repo_b.id,
        github_issue_id=201,
        number=1,
        title="Issue B1",
        state="open",
        html_url=f"{repo_b.html_url}/issues/1",
        github_created_at=now,
        github_updated_at=now,
    )
    pr_a = RepositoryPullRequest(
        repository_id=repo_a.id,
        github_pr_id=301,
        number=2,
        title="PR A2",
        state="open",
        head_ref="feat-a",
        head_sha="sha_pr_a",
        base_ref="main",
        html_url=f"{repo_a.html_url}/pull/2",
        github_created_at=now,
        github_updated_at=now,
    )
    pr_b = RepositoryPullRequest(
        repository_id=repo_b.id,
        github_pr_id=401,
        number=2,
        title="PR B2",
        state="open",
        head_ref="feat-b",
        head_sha="sha_pr_b",
        base_ref="main",
        html_url=f"{repo_b.html_url}/pull/2",
        github_created_at=now,
        github_updated_at=now,
    )
    commit_a = RepositoryCommit(
        repository_id=repo_a.id,
        sha="aaaa" * 10,
        message="Commit A",
        message_summary="Commit A",
        html_url=f"{repo_a.html_url}/commit/{'aaaa' * 10}",
    )
    commit_b = RepositoryCommit(
        repository_id=repo_b.id,
        sha="bbbb" * 10,
        message="Commit B",
        message_summary="Commit B",
        html_url=f"{repo_b.html_url}/commit/{'bbbb' * 10}",
    )
    db.add_all([issue_a, issue_b, pr_a, pr_b, commit_a, commit_b])
    db.flush()

    review_a = RepositoryPullRequestReview(
        repository_id=repo_a.id,
        pull_request_id=pr_a.id,
        github_review_id=501,
        state="APPROVED",
        html_url=f"{repo_a.html_url}/pull/2#review-501",
    )
    review_b = RepositoryPullRequestReview(
        repository_id=repo_b.id,
        pull_request_id=pr_b.id,
        github_review_id=601,
        state="COMMENTED",
        html_url=f"{repo_b.html_url}/pull/2#review-601",
    )
    db.add_all([review_a, review_b])
    db.commit()

    return {
        "repo_a": repo_a,
        "repo_b": repo_b,
        "issue_a": issue_a,
        "issue_b": issue_b,
        "pr_a": pr_a,
        "pr_b": pr_b,
        "commit_a": commit_a,
        "commit_b": commit_b,
        "review_a": review_a,
        "review_b": review_b,
    }


def _assert_insert_rejected(db: Session, **values):
    """Execute a raw SQL INSERT into repository_comments inside a savepoint and assert IntegrityError."""
    payload = {
        "id": uuid.uuid4(),
        "github_comment_id": int(uuid.uuid4().int % 1_000_000_000) + 1000,
        "body": "Test comment body",
        "html_url": "https://github.com/test/repo/comments/1",
        "issue_id": None,
        "pull_request_id": None,
        "commit_id": None,
        "pr_review_id": None,
    }
    payload.update(values)

    nested = db.begin_nested()
    try:
        with pytest.raises(IntegrityError):
            db.execute(
                text(
                    """
                    INSERT INTO repository_comments (
                        id, repository_id, github_comment_id, comment_type,
                        body, html_url, issue_id, pull_request_id, commit_id, pr_review_id
                    ) VALUES (
                        :id, :repository_id, :github_comment_id, :comment_type,
                        :body, :html_url, :issue_id, :pull_request_id, :commit_id, :pr_review_id
                    )
                    """
                ),
                payload,
            )
            db.flush()
    finally:
        nested.rollback()


def _make_comment_dto(
    *,
    github_comment_id: int,
    comment_type: str,
    body: str,
    html_url: str,
    issue_or_pr_number: int | None = None,
    pr_review_github_id: int | None = None,
    commit_sha: str | None = None,
) -> GitHubCommentDTO:
    return GitHubCommentDTO(
        github_comment_id=github_comment_id,
        node_id=None,
        comment_type=comment_type,
        author_github_id=None,
        author_login=None,
        author_type=None,
        author_association=None,
        body=body,
        html_url=html_url,
        issue_or_pr_number=issue_or_pr_number,
        pr_review_github_id=pr_review_github_id,
        in_reply_to_github_comment_id=None,
        file_path=None,
        line=None,
        commit_sha=commit_sha,
        github_created_at=None,
        github_updated_at=None,
    )


def test_valid_comment_types_relationships_and_idempotent_upsert(docker_db_session: Session):
    env = _seed_two_repos(docker_db_session)
    repo_a = env["repo_a"]
    now = datetime.now(timezone.utc)

    # 1. Valid commit_comment, issue_comment, and pr_review_comment via ORM + null deleted user support.
    c_commit = RepositoryComment(
        repository_id=repo_a.id,
        github_comment_id=11001,
        comment_type="commit_comment",
        commit_id=env["commit_a"].id,
        commit_sha=env["commit_a"].sha,
        author_github_id=None,
        author_login=None,
        body="Commit comment body",
        html_url=f"{repo_a.html_url}/commit/{env['commit_a'].sha}#c1",
    )
    c_issue = RepositoryComment(
        repository_id=repo_a.id,
        github_comment_id=11002,
        comment_type="issue_comment",
        issue_id=env["issue_a"].id,
        author_github_id=1001,
        author_login="owner-a",
        body="Issue comment body",
        html_url=f"{repo_a.html_url}/issues/1#c2",
    )
    c_pr_review = RepositoryComment(
        repository_id=repo_a.id,
        github_comment_id=11003,
        comment_type="pr_review_comment",
        pull_request_id=env["pr_a"].id,
        pr_review_id=env["review_a"].id,
        file_path="app.py",
        line=10,
        body="PR review comment body",
        html_url=f"{repo_a.html_url}/pull/2#r3",
    )
    docker_db_session.add_all([c_commit, c_issue, c_pr_review])
    docker_db_session.commit()

    docker_db_session.expire_all()
    fetched_commit = docker_db_session.get(RepositoryComment, c_commit.id)
    fetched_issue = docker_db_session.get(RepositoryComment, c_issue.id)
    fetched_review = docker_db_session.get(RepositoryComment, c_pr_review.id)

    assert fetched_commit is not None and fetched_commit.commit is not None and fetched_commit.commit.id == env["commit_a"].id
    assert fetched_issue is not None and fetched_issue.issue is not None and fetched_issue.issue.id == env["issue_a"].id
    assert fetched_review is not None and fetched_review.pull_request is not None and fetched_review.pr_review is not None
    assert fetched_review.pull_request.id == env["pr_a"].id and fetched_review.pr_review.id == env["review_a"].id

    # 2. Idempotent SyncArtifactRepository.upsert_comments preserves existing records and skips invalid parents.
    sync_repo = SyncArtifactRepository(docker_db_session)
    written_issues = sync_repo.upsert_comments(
        repo_a.id,
        "issue_comment",
        [
            _make_comment_dto(
                github_comment_id=11002,
                comment_type="issue_comment",
                body="Updated issue comment body",
                html_url=f"{repo_a.html_url}/issues/1#c2",
                issue_or_pr_number=1,
            ),
            # PR #2 in /issues/comments has no RepositoryIssue row -> must NOT write pull_request_id or orphan!
            _make_comment_dto(
                github_comment_id=11999,
                comment_type="issue_comment",
                body="PR general comment skipped",
                html_url=f"{repo_a.html_url}/pull/2#c999",
                issue_or_pr_number=2,
            ),
        ],
        now=now,
    )
    written_reviews = sync_repo.upsert_comments(
        repo_a.id,
        "pr_review_comment",
        [
            _make_comment_dto(
                github_comment_id=11003,
                comment_type="pr_review_comment",
                body="Updated PR review comment body",
                html_url=f"{repo_a.html_url}/pull/2#r3",
                issue_or_pr_number=2,
                pr_review_github_id=501,
            ),
            # Unresolved review id must be skipped safely instead of inserting NULL pr_review_id
            _make_comment_dto(
                github_comment_id=11998,
                comment_type="pr_review_comment",
                body="Missing review skipped",
                html_url=f"{repo_a.html_url}/pull/2#r998",
                issue_or_pr_number=2,
                pr_review_github_id=999999,
            ),
        ],
        pull_request_id=env["pr_a"].id,
        now=now,
    )
    docker_db_session.commit()

    assert written_issues == 1
    assert written_reviews == 1
    rows = list(
        docker_db_session.execute(
            select(RepositoryComment).where(RepositoryComment.repository_id == repo_a.id)
        )
        .scalars()
        .all()
    )
    assert len(rows) == 3
    assert next(r for r in rows if r.github_comment_id == 11002).body == "Updated issue comment body"
    assert next(r for r in rows if r.github_comment_id == 11003).body == "Updated PR review comment body"


def test_invalid_comment_parent_combinations_and_cross_repo_fk_rejected_by_postgres(docker_db_session: Session):
    env = _seed_two_repos(docker_db_session)
    repo_a = env["repo_a"]

    # Missing required parents
    _assert_insert_rejected(docker_db_session, repository_id=repo_a.id, comment_type="commit_comment")
    _assert_insert_rejected(docker_db_session, repository_id=repo_a.id, comment_type="issue_comment")
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="pr_review_comment",
        pr_review_id=env["review_a"].id,
    )
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="pr_review_comment",
        pull_request_id=env["pr_a"].id,
    )

    # Incorrect parent combinations per comment type
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="commit_comment",
        commit_id=env["commit_a"].id,
        issue_id=env["issue_a"].id,
    )
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="commit_comment",
        commit_id=env["commit_a"].id,
        pull_request_id=env["pr_a"].id,
    )
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="commit_comment",
        commit_id=env["commit_a"].id,
        pr_review_id=env["review_a"].id,
    )
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="issue_comment",
        pull_request_id=env["pr_a"].id,  # Old bug: issue_comment on PR instead of issue
    )
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="issue_comment",
        issue_id=env["issue_a"].id,
        commit_id=env["commit_a"].id,
    )
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="issue_comment",
        issue_id=env["issue_a"].id,
        pr_review_id=env["review_a"].id,
    )
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="pr_review_comment",
        pull_request_id=env["pr_a"].id,
        pr_review_id=env["review_a"].id,
        issue_id=env["issue_a"].id,
    )
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="pr_review_comment",
        pull_request_id=env["pr_a"].id,
        pr_review_id=env["review_a"].id,
        commit_id=env["commit_a"].id,
    )

    # Unknown comment_type rejected
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="unknown_type",
        issue_id=env["issue_a"].id,
    )

    # Cross-repository parent references rejected by composite FKs (repo_a comment pointing to repo_b parent)
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="commit_comment",
        commit_id=env["commit_b"].id,
    )
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="issue_comment",
        issue_id=env["issue_b"].id,
    )
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="pr_review_comment",
        pull_request_id=env["pr_b"].id,
        pr_review_id=env["review_a"].id,
    )
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="pr_review_comment",
        pull_request_id=env["pr_a"].id,
        pr_review_id=env["review_b"].id,
    )


def test_composite_fk_cascade_delete_and_fail_closed_diagnostic_guard(docker_db_session: Session):
    env = _seed_two_repos(docker_db_session)
    repo_a = env["repo_a"]

    c_commit = RepositoryComment(
        repository_id=repo_a.id,
        github_comment_id=21001,
        comment_type="commit_comment",
        commit_id=env["commit_a"].id,
        body="Cascade commit comment",
        html_url=f"{repo_a.html_url}/commit/{env['commit_a'].sha}#c21001",
    )
    c_issue = RepositoryComment(
        repository_id=repo_a.id,
        github_comment_id=21002,
        comment_type="issue_comment",
        issue_id=env["issue_a"].id,
        body="Cascade issue comment",
        html_url=f"{repo_a.html_url}/issues/1#c21002",
    )
    c_review = RepositoryComment(
        repository_id=repo_a.id,
        github_comment_id=21003,
        comment_type="pr_review_comment",
        pull_request_id=env["pr_a"].id,
        pr_review_id=env["review_a"].id,
        body="Cascade review comment",
        html_url=f"{repo_a.html_url}/pull/2#r21003",
    )
    docker_db_session.add_all([c_commit, c_issue, c_review])
    docker_db_session.commit()

    # Deleting each parent cascades cleanly via composite (repository_id, parent_id) FK.
    docker_db_session.execute(text("DELETE FROM repository_commits WHERE id = :cid"), {"cid": env["commit_a"].id})
    docker_db_session.execute(text("DELETE FROM repository_issues WHERE id = :iid"), {"iid": env["issue_a"].id})
    docker_db_session.execute(text("DELETE FROM repository_pr_reviews WHERE id = :rid"), {"rid": env["review_a"].id})
    docker_db_session.commit()

    remaining = docker_db_session.execute(
        select(RepositoryComment).where(RepositoryComment.repository_id == repo_a.id)
    ).scalars().all()
    assert remaining == []


def test_same_pr_review_comment_exact_fk_enforced_by_postgres(docker_db_session: Session):
    env = _seed_two_repos(docker_db_session)
    repo_a = env["repo_a"]
    now = datetime.now(timezone.utc)

    # Seed a second PR & its own review inside the SAME Repository A.
    pr_a2 = RepositoryPullRequest(
        repository_id=repo_a.id,
        github_pr_id=302,
        number=3,
        title="PR A3",
        state="open",
        head_ref="feat-a2",
        head_sha="sha_pr_a2",
        base_ref="main",
        html_url=f"{repo_a.html_url}/pull/3",
        github_created_at=now,
        github_updated_at=now,
    )
    docker_db_session.add(pr_a2)
    docker_db_session.flush()

    review_a2 = RepositoryPullRequestReview(
        repository_id=repo_a.id,
        pull_request_id=pr_a2.id,
        github_review_id=502,
        state="CHANGES_REQUESTED",
        html_url=f"{repo_a.html_url}/pull/3#review-502",
    )
    docker_db_session.add(review_a2)
    docker_db_session.commit()

    # Valid: Repository A, Pull Request A, Review A -> succeeds and ORM relationships resolve.
    valid_comment = RepositoryComment(
        repository_id=repo_a.id,
        github_comment_id=31001,
        comment_type="pr_review_comment",
        pull_request_id=env["pr_a"].id,
        pr_review_id=env["review_a"].id,
        body="Valid same-PR review comment",
        html_url=f"{repo_a.html_url}/pull/2#r31001",
    )
    docker_db_session.add(valid_comment)
    docker_db_session.commit()
    docker_db_session.expire_all()
    loaded = docker_db_session.get(RepositoryComment, valid_comment.id)
    assert loaded is not None and loaded.pull_request.id == env["pr_a"].id and loaded.pr_review.id == env["review_a"].id

    # Invalid case 1 (Different PR in SAME Repository A): PR A + Review B (belongs to PR A2) -> IntegrityError!
    nested = docker_db_session.begin_nested()
    try:
        with pytest.raises(IntegrityError) as exc_info:
            docker_db_session.execute(
                text(
                    """
                    INSERT INTO repository_comments (
                        id, repository_id, github_comment_id, comment_type,
                        body, html_url, pull_request_id, pr_review_id
                    ) VALUES (
                        :id, :repo_id, 31991, 'pr_review_comment',
                        'Mismatched same-repo review', :url, :pr_id, :rev_id
                    )
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "repo_id": repo_a.id,
                    "url": f"{repo_a.html_url}/pull/2#r31991",
                    "pr_id": env["pr_a"].id,
                    "rev_id": review_a2.id,
                },
            )
            docker_db_session.flush()
        assert "fk_repository_comments_repo_pr_review_exact" in str(exc_info.value)
    finally:
        nested.rollback()

    # Invalid case 2 (Different repository): PR A + Review from Repository B -> IntegrityError!
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="pr_review_comment",
        pull_request_id=env["pr_a"].id,
        pr_review_id=env["review_b"].id,
    )

    # Invalid case 3 (Missing parent): pr_review_comment without pr_review_id -> IntegrityError!
    _assert_insert_rejected(
        docker_db_session,
        repository_id=repo_a.id,
        comment_type="pr_review_comment",
        pull_request_id=env["pr_a"].id,
    )

    # Application-level validation: upsert_comments skips review_a2 (github_review_id=502) when syncing pr_a!
    sync_repo = SyncArtifactRepository(docker_db_session)
    written = sync_repo.upsert_comments(
        repo_a.id,
        "pr_review_comment",
        [
            _make_comment_dto(
                github_comment_id=31992,
                comment_type="pr_review_comment",
                body="Cross-PR review from PR 3 skipped for PR 2",
                html_url=f"{repo_a.html_url}/pull/2#r31992",
                issue_or_pr_number=2,
                pr_review_github_id=502,
            )
        ],
        pull_request_id=env["pr_a"].id,
        now=now,
    )
    docker_db_session.commit()
    assert written == 0


