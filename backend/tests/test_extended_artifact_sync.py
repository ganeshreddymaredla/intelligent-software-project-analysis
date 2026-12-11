import base64
from datetime import datetime, timedelta, timezone
import os
import uuid

import httpx
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security.password import hash_password
from app.integrations.github.crypto import VersionedTokenCipher
from app.integrations.github.oauth_client import GitHubOAuthClient
from app.integrations.github.repository_client import GitHubRepositoryClient
from app.integrations.github.sync_client import GitHubArtifactSyncClient
from app.models.artifacts import (
    RepositoryComment,
    RepositoryCommit,
    RepositoryCommitFile,
    RepositoryDocument,
    RepositoryIssue,
    RepositoryPullRequest,
    RepositoryPullRequestReview,
    RepositoryRelease,
)
from app.models.github import GitHubAccount, GitHubConnection
from app.models.repository import Repository, RepositoryInstallation, RepositoryMembership
from app.models.user import User
from app.repositories.sync_job_repository import SyncJobRepository
from app.services.sync_worker_service import SyncWorkerService

TEST_JWT_SECRET = "phase-3-5-ext-sync-test-jwt-secret-32b!"
KEY_V1 = base64.urlsafe_b64encode(bytes([71] * 32)).decode("ascii")


def _build_test_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "APP_ENV": "testing",
        "JWT_SECRET": TEST_JWT_SECRET,
        "GITHUB_APP_CLIENT_ID": "Iv1.testphase35ext",
        "GITHUB_APP_CLIENT_SECRET": "test-phase35-secret",
        "GITHUB_APP_ID": "350001",
        "GITHUB_TOKEN_ENCRYPTION_KEYS": f"v1={KEY_V1}",
        "GITHUB_TOKEN_ACTIVE_KEY_VERSION": "v1",
        "GITHUB_API_MAX_RETRIES": 0,
        "GITHUB_API_TIMEOUT_SECONDS": 5.0,
        "SYNC_PAGE_SIZE": 2,
        "SYNC_JOB_MAX_RETRIES": 2,
        "SYNC_RETRY_BASE_DELAY_SECONDS": 15,
        "SYNC_COMMIT_LOOKBACK_DAYS": 90,
        "SYNC_MAX_COMMITS_PER_RUN": 50,
        "SYNC_MAX_FILES_PER_COMMIT": 2,
        "SYNC_MAX_COMMENTS_PER_TYPE": 50,
        "SYNC_MAX_RELEASES_PER_RUN": 20,
        "SYNC_DOC_MAX_FILE_SIZE_BYTES": 2048,
        "SYNC_DOC_MAX_FILES_PER_RUN": 10,
    }
    defaults.update(overrides)
    return Settings(**defaults)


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


def _seed_repo(db: Session, settings: Settings, *, gh_uid: int = 9501, login: str = "ext-owner"):
    now = datetime.now(timezone.utc)
    suffix = uuid.uuid4().hex[:6]
    user = User(
        name=login,
        email=f"{login}-{suffix}@example.com",
        password_hash=hash_password("StrongPassword!123"),
        status="active",
    )
    db.add(user)
    db.flush()

    acct = GitHubAccount(
        github_user_id=gh_uid,
        login=login,
        html_url=f"https://github.com/{login}",
        account_type="User",
    )
    db.add(acct)
    db.flush()

    cipher = VersionedTokenCipher.from_settings(settings)
    enc_acc = cipher.encrypt(f"ghu_ext_{gh_uid}")
    enc_ref = cipher.encrypt(f"ghr_ext_{gh_uid}", key_version=enc_acc.key_version)
    conn = GitHubConnection(
        user_id=user.id,
        github_account_id=acct.id,
        encrypted_access_token=enc_acc.ciphertext,
        encrypted_refresh_token=enc_ref.ciphertext,
        access_token_expires_at=now + timedelta(hours=4),
        refresh_token_expires_at=now + timedelta(days=90),
        encryption_key_version=enc_acc.key_version,
        token_type="bearer",
        granted_scope="offline_access",
        status="active",
    )
    db.add(conn)
    db.flush()

    inst = RepositoryInstallation(
        github_installation_id=78500 + gh_uid,
        github_account_id=gh_uid,
        account_login=login,
        account_type="User",
        repository_selection="selected",
        status="active",
    )
    db.add(inst)
    db.flush()

    repo = Repository(
        github_repo_id=68500 + gh_uid,
        name="intel-hub",
        full_name=f"{login}/intel-hub",
        html_url=f"https://github.com/{login}/intel-hub",
        owner_github_id=gh_uid,
        owner_login=login,
        owner_type="User",
        visibility="private",
        is_private=True,
        default_branch="main",
    )
    db.add(repo)
    db.flush()

    db.add(
        RepositoryMembership(
            user_id=user.id,
            repository_id=repo.id,
            github_connection_id=conn.id,
            installation_id=inst.id,
            status="active",
        )
    )
    db.commit()
    return user, conn, inst, repo


def test_extended_artifacts_sync_checkpoint_resume_bounds_and_incremental_sync(docker_db_session: Session):
    settings = _build_test_settings()
    user, conn, inst, repo = _seed_repo(docker_db_session, settings)
    now = datetime.now(timezone.utc)
    recent_iso = (now - timedelta(days=2)).isoformat().replace("+00:00", "Z")

    # Seed 1 issue & 1 PR cleanly so reviews and comments link to real parent UUIDs.
    seeded_issue = RepositoryIssue(
        repository_id=repo.id,
        github_issue_id=9901,
        number=10,
        title="Tracked issue #10",
        state="open",
        html_url=f"{repo.html_url}/issues/10",
        github_created_at=now,
        github_updated_at=now,
    )
    seeded_pr = RepositoryPullRequest(
        repository_id=repo.id,
        github_pr_id=9902,
        number=20,
        title="Tracked PR #20",
        state="open",
        head_ref="feat/ext",
        head_sha="sha_pr_head",
        base_ref="main",
        html_url=f"{repo.html_url}/pull/20",
        github_created_at=now,
        github_updated_at=now,
    )
    docker_db_session.add_all([seeded_issue, seeded_pr])
    docker_db_session.commit()

    commit_page2_fail_once = True
    content_download_paths: list[str] = []
    commit_etags_sent: list[str] = []

    readme_b64 = base64.b64encode(b"# Intel Hub\n\nProject README.").decode("ascii")
    arch_b64 = base64.b64encode(b"# Architecture\n\nModular design.").decode("ascii")
    bad_bin_b64 = base64.b64encode(b"\xff\xfe\x00\x01binary").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal commit_page2_fail_once
        path = request.url.path
        if path == "/user/installations":
            return httpx.Response(200, json={"installations": [{"id": inst.github_installation_id, "account": {"id": 9501, "login": "ext-owner", "type": "User"}}]})
        if path == f"/user/installations/{inst.github_installation_id}/repositories":
            return httpx.Response(200, json={"total_count": 1, "repositories": [{"id": repo.github_repo_id, "name": "intel-hub", "full_name": repo.full_name, "html_url": repo.html_url, "owner": {"id": 9501, "login": "ext-owner", "type": "User"}, "private": True, "visibility": "private", "default_branch": "main"}]})
        if path == f"/repos/{repo.full_name}/commits":
            if request.headers.get("if-none-match"):
                commit_etags_sent.append(request.headers["if-none-match"])
                return httpx.Response(304, headers={"ETag": '"commits-etag-1"'})
            page = request.url.params.get("page", "1")
            if page == "1":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "sha": "commit_sha_1",
                            "html_url": f"{repo.html_url}/commit/commit_sha_1",
                            "author": {"id": 9501, "login": "ext-owner"},
                            "committer": {"id": 9501, "login": "ext-owner"},
                            "parents": [{"sha": "commit_sha_0"}],
                            "commit": {
                                "message": "feat: add engine\n\nDetailed body",
                                "author": {"name": "Ext Owner", "email": "ext@example.com", "date": recent_iso},
                                "committer": {"name": "Ext Owner", "email": "ext@example.com", "date": recent_iso},
                                "verification": {"verified": True, "reason": "valid"},
                            },
                        }
                    ],
                    headers={
                        "ETag": '"commits-etag-1"',
                        "Link": f'<https://api.github.com/repos/{repo.full_name}/commits?page=2&per_page=2>; rel="next"',
                    },
                )
            if commit_page2_fail_once:
                commit_page2_fail_once = False
                return httpx.Response(502, json={"message": "Transient upstream 502"})
            return httpx.Response(
                200,
                json=[
                    {
                        "sha": "commit_sha_2",
                        "html_url": f"{repo.html_url}/commit/commit_sha_2",
                        "author": {"id": 9501, "login": "ext-owner"},
                        "parents": [],
                        "commit": {
                            "message": "chore: binary asset commit",
                            "author": {"name": "Ext Owner", "date": recent_iso},
                            "committer": {"name": "Ext Owner", "date": recent_iso},
                        },
                    }
                ],
            )
        if path == f"/repos/{repo.full_name}/commits/commit_sha_1":
            return httpx.Response(
                200,
                json={
                    "sha": "commit_sha_1",
                    "stats": {"additions": 15, "deletions": 3, "total": 18},
                    "files": [
                        {
                            "filename": "src/app.py",
                            "status": "renamed",
                            "previous_filename": "src/old_app.py",
                            "additions": 10,
                            "deletions": 3,
                            "changes": 13,
                            "patch": "@@ -1,3 +1,10 @@\n+print('hi')",
                            "sha": "blob1",
                        },
                        {
                            "filename": "assets/logo.png",
                            "status": "added",
                            "additions": 5,
                            "deletions": 0,
                            "changes": 5,
                            # Intentionally missing patch (binary file)
                        },
                        {
                            "filename": "src/extra_excluded_by_max_files.py",
                            "status": "added",
                            "additions": 1,
                            "deletions": 0,
                            "changes": 1,
                        },
                    ],
                },
            )
        if path == f"/repos/{repo.full_name}/commits/commit_sha_2":
            return httpx.Response(200, json={"sha": "commit_sha_2", "stats": {"additions": 0, "deletions": 0, "total": 0}, "files": []})
        if path == f"/repos/{repo.full_name}/pulls/20/reviews":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 5001,
                        "state": "APPROVED",
                        "body": "Looks solid!",
                        "commit_id": "sha_pr_head",
                        "html_url": f"{repo.html_url}/pull/20#pullrequestreview-5001",
                        "submitted_at": recent_iso,
                        "user": {"id": 9502, "login": "reviewer-1", "type": "User"},
                    },
                    {
                        "id": 5002,
                        "state": "CHANGES_REQUESTED",
                        "body": "Please add tests.",
                        "commit_id": "sha_pr_head",
                        "html_url": f"{repo.html_url}/pull/20#pullrequestreview-5002",
                        "submitted_at": recent_iso,
                        "user": None,  # Deleted/ghost GitHub user supported cleanly
                    },
                ],
            )
        if path == f"/repos/{repo.full_name}/issues/comments":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 6001,
                        "body": "Issue conversation reply",
                        "html_url": f"{repo.html_url}/issues/10#issuecomment-6001",
                        "issue_url": f"https://api.github.com/repos/{repo.full_name}/issues/10",
                        "user": {"id": 9501, "login": "ext-owner", "type": "User"},
                        "created_at": recent_iso,
                        "updated_at": recent_iso,
                    },
                    {
                        "id": 6002,
                        "body": "Comment from deleted user on Issue #10",
                        "html_url": f"{repo.html_url}/issues/10#issuecomment-6002",
                        "issue_url": f"https://api.github.com/repos/{repo.full_name}/issues/10",
                        "user": None,
                        "created_at": recent_iso,
                        "updated_at": recent_iso,
                    },
                    {
                        "id": 6003,
                        "body": "PR conversation comment skipped cleanly from issue_comment table",
                        "html_url": f"{repo.html_url}/pull/20#issuecomment-6003",
                        "issue_url": f"https://api.github.com/repos/{repo.full_name}/issues/20",
                        "user": {"id": 9501, "login": "ext-owner", "type": "User"},
                        "created_at": recent_iso,
                        "updated_at": recent_iso,
                    },
                ],
                headers={"ETag": '"ic-etag-1"'},
            )
        if path == f"/repos/{repo.full_name}/pulls/20/comments":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 7001,
                        "body": "Inline nit on app.py",
                        "html_url": f"{repo.html_url}/pull/20#discussion_r7001",
                        "pull_request_url": f"https://api.github.com/repos/{repo.full_name}/pulls/20",
                        "pull_request_review_id": 5001,
                        "in_reply_to_id": 7000,
                        "path": "src/app.py",
                        "line": 12,
                        "commit_id": "sha_pr_head",
                        "user": {"id": 9502, "login": "reviewer-1", "type": "User"},
                        "created_at": recent_iso,
                        "updated_at": recent_iso,
                    }
                ],
            )
        if path == f"/repos/{repo.full_name}/commits/commit_sha_1/comments":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 8001,
                        "body": "Direct commit feedback",
                        "html_url": f"{repo.html_url}/commit/commit_sha_1#commitcomment-8001",
                        "path": "src/app.py",
                        "line": 4,
                        "commit_id": "commit_sha_1",
                        "user": {"id": 9502, "login": "reviewer-1", "type": "User"},
                        "created_at": recent_iso,
                        "updated_at": recent_iso,
                    }
                ],
            )
        if path == f"/repos/{repo.full_name}/commits/commit_sha_2/comments":
            return httpx.Response(200, json=[])
        if path == f"/repos/{repo.full_name}/releases":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 8501,
                        "tag_name": "v1.0.0-rc1",
                        "target_commitish": "main",
                        "name": "v1.0 RC1",
                        "body": "Release notes.",
                        "draft": False,
                        "prerelease": True,
                        "author": {"id": 9501, "login": "ext-owner"},
                        "html_url": f"{repo.html_url}/releases/tag/v1.0.0-rc1",
                        "created_at": recent_iso,
                        "published_at": recent_iso,
                    },
                    {
                        "id": 8502,
                        "tag_name": "v1.1.0-draft",
                        "name": "Draft Release",
                        "draft": True,
                        "prerelease": False,
                        "html_url": f"{repo.html_url}/releases/tag/v1.1.0-draft",
                        "created_at": recent_iso,
                    },
                ],
                headers={"ETag": '"rel-etag-1"'},
            )
        if path == f"/repos/{repo.full_name}/readme":
            return httpx.Response(
                200,
                json={
                    "type": "file",
                    "path": "README.md",
                    "sha": "readme_sha_1",
                    "size": 29,
                    "encoding": "base64",
                    "content": readme_b64,
                    "html_url": f"{repo.html_url}/blob/main/README.md",
                    "download_url": f"https://raw.githubusercontent.com/{repo.full_name}/main/README.md",
                },
            )
        if path == f"/repos/{repo.full_name}/git/trees/main":
            return httpx.Response(
                200,
                json={
                    "tree": [
                        {"type": "blob", "path": "docs/architecture.md", "sha": "arch_sha_1", "size": 34},
                        {"type": "blob", "path": "docs/diagram.png", "sha": "img_sha", "size": 500},
                        {"type": "blob", "path": "docs/huge.md", "sha": "huge_sha", "size": 50000},
                        {"type": "blob", "path": "docs/corrupt.md", "sha": "corrupt_sha", "size": 16},
                        {"type": "blob", "path": "node_modules/pkg/README.md", "sha": "nm_sha", "size": 40},
                    ]
                },
            )
        if path.startswith(f"/repos/{repo.full_name}/contents/"):
            rel_path = path.split(f"/repos/{repo.full_name}/contents/", 1)[1]
            content_download_paths.append(rel_path)
            if rel_path == "docs/architecture.md":
                return httpx.Response(
                    200,
                    json={
                        "type": "file",
                        "path": "docs/architecture.md",
                        "sha": "arch_sha_1",
                        "size": 34,
                        "encoding": "base64",
                        "content": arch_b64,
                        "html_url": f"{repo.html_url}/blob/main/docs/architecture.md",
                    },
                )
            if rel_path == "docs/corrupt.md":
                return httpx.Response(
                    200,
                    json={
                        "type": "file",
                        "path": "docs/corrupt.md",
                        "sha": "corrupt_sha",
                        "size": 16,
                        "encoding": "base64",
                        "content": bad_bin_b64,
                        "html_url": f"{repo.html_url}/blob/main/docs/corrupt.md",
                    },
                )
        return httpx.Response(404, json={})

    job_repo = SyncJobRepository(docker_db_session)
    artifacts_scope = ["commits", "commit_files", "pr_reviews", "comments", "releases", "documents"]
    job = job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="manual",
        requested_artifacts=artifacts_scope,
        history_window_days=90,
        history_max_records=50,
        max_retries=2,
        now=now,
    )
    docker_db_session.commit()

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    worker = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        repo_client=GitHubRepositoryClient(settings=settings, http_client=http_client),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=http_client),
    )

    # First attempt fails transiently on commit page 2 -> retries with checkpoint saved!
    res1 = worker.process_next_pending_job(worker_id="w-ext-1")
    assert res1 is not None and res1.status == "pending" and res1.retry_count == 1
    assert docker_db_session.execute(select(func.count()).select_from(RepositoryCommit)).scalar_one() == 1

    # Make retry immediately eligible and run worker -> resumes from commit page 2 and completes all stages!
    job_row = job_repo.get_job_by_id(job.id)
    assert job_row is not None
    job_row.next_retry_at = now - timedelta(seconds=1)
    docker_db_session.commit()

    res2 = worker.process_next_pending_job(worker_id="w-ext-2")
    assert res2 is not None and res2.status == "completed" and res2.progress_percent == 100

    # Verify commits & files (bounded at max_files=2, missing patch handled cleanly).
    commits = list(docker_db_session.execute(select(RepositoryCommit)).scalars().all())
    assert len(commits) == 2
    files = list(docker_db_session.execute(select(RepositoryCommitFile)).scalars().all())
    assert len(files) == 2
    img_file = next(f for f in files if f.file_path == "assets/logo.png")
    assert img_file.has_patch is False and img_file.patch is None

    # Verify PR reviews (including deleted user reviewer).
    reviews = list(docker_db_session.execute(select(RepositoryPullRequestReview)).scalars().all())
    assert {r.state for r in reviews} == {"APPROVED", "CHANGES_REQUESTED"}

    # Verify all 3 comment types & strict commit_id association (never linked to issue/PR).
    comments = list(docker_db_session.execute(select(RepositoryComment)).scalars().all())
    assert {c.comment_type for c in comments} == {"issue_comment", "pr_review_comment", "commit_comment"}
    commit_comment = next(c for c in comments if c.comment_type == "commit_comment")
    c1 = next(c for c in commits if c.sha == "commit_sha_1")
    assert commit_comment.commit_id == c1.id
    assert commit_comment.issue_id is None and commit_comment.pull_request_id is None
    issue_comment_on_issue = next(c for c in comments if c.github_comment_id == 6001)
    assert issue_comment_on_issue.issue_id == seeded_issue.id
    issue_comment_deleted_user = next(c for c in comments if c.github_comment_id == 6002)
    assert issue_comment_deleted_user.issue_id == seeded_issue.id
    assert issue_comment_deleted_user.pull_request_id is None
    assert issue_comment_deleted_user.author_login is None
    # PR-targeted /issues/comments item (6003) is not persisted as an issue_comment without an issue parent.
    assert all(c.github_comment_id != 6003 for c in comments)

    # Verify releases (draft & prerelease preserved).
    releases = list(docker_db_session.execute(select(RepositoryRelease)).scalars().all())
    assert len(releases) == 2 and any(r.is_draft for r in releases) and any(r.is_prerelease for r in releases)

    # Verify documents (README + docs/architecture.md stored; .png, >2048B huge.md, node_modules, binary corrupt.md excluded).
    docs = list(docker_db_session.execute(select(RepositoryDocument)).scalars().all())
    assert {d.document_path for d in docs} == {"README.md", "docs/architecture.md"}
    assert "docs/huge.md" not in content_download_paths

    # Incremental second run: commits returns 304 ETag hit, docs skip downloading unchanged architecture.md blob_sha!
    content_download_paths.clear()
    job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="incremental",
        requested_artifacts=artifacts_scope,
        history_window_days=90,
        history_max_records=50,
        max_retries=2,
        now=datetime.now(timezone.utc),
    )
    docker_db_session.commit()
    res3 = worker.process_next_pending_job(worker_id="w-ext-3")
    assert res3 is not None and res3.status == "completed"
    assert commit_etags_sent == ['"commits-etag-1"']
    assert "docs/architecture.md" not in content_download_paths
    assert docker_db_session.execute(select(func.count()).select_from(RepositoryCommit)).scalar_one() == 2
    assert docker_db_session.execute(select(func.count()).select_from(RepositoryDocument)).scalar_one() == 2


def test_extended_sync_partial_permission_rate_limit_and_token_revocation(docker_db_session: Session):
    settings = _build_test_settings(SYNC_JOB_MAX_RETRIES=1, SYNC_RETRY_BASE_DELAY_SECONDS=12)
    user, conn, inst, repo = _seed_repo(docker_db_session, settings, gh_uid=9502, login="ext-edge")
    now = datetime.now(timezone.utc)
    job_repo = SyncJobRepository(docker_db_session)

    def partial_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/user/installations":
            return httpx.Response(200, json={"installations": [{"id": inst.github_installation_id, "account": {"id": 9502, "login": "ext-edge", "type": "User"}}]})
        if path == f"/user/installations/{inst.github_installation_id}/repositories":
            return httpx.Response(200, json={"total_count": 1, "repositories": [{"id": repo.github_repo_id, "name": "intel-hub", "full_name": repo.full_name, "html_url": repo.html_url, "owner": {"id": 9502, "login": "ext-edge", "type": "User"}, "private": True, "visibility": "private", "default_branch": "main"}]})
        if path == f"/repos/{repo.full_name}/releases":
            return httpx.Response(200, json=[{"id": 1, "tag_name": "v1", "html_url": f"{repo.html_url}/releases/v1"}])
        if path == f"/repos/{repo.full_name}/commits":
            return httpx.Response(403, headers={"x-accepted-github-permissions": "contents=read"}, json={"message": "Forbidden"})
        return httpx.Response(404, json={})

    job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="manual",
        requested_artifacts=["releases", "commits"],
        history_window_days=90,
        history_max_records=50,
        max_retries=1,
        now=now,
    )
    docker_db_session.commit()
    c_part = httpx.Client(transport=httpx.MockTransport(partial_handler))
    res_part = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        repo_client=GitHubRepositoryClient(settings=settings, http_client=c_part),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=c_part),
    ).process_next_pending_job(worker_id="w-part")
    assert res_part is not None and res_part.status == "partially_completed"
    assert docker_db_session.execute(select(func.count()).select_from(RepositoryRelease)).scalar_one() == 1

    # Rate-limit on releases queues retry cleanly
    def rl_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/repos/{repo.full_name}/releases":
            return httpx.Response(429, headers={"Retry-After": "30"}, json={"message": "rate limit"})
        return partial_handler(request)

    rl_job = job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="manual",
        requested_artifacts=["releases"],
        history_window_days=90,
        history_max_records=50,
        max_retries=2,
        now=now,
    )
    docker_db_session.commit()
    c_rl = httpx.Client(transport=httpx.MockTransport(rl_handler))
    res_rl = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        repo_client=GitHubRepositoryClient(settings=settings, http_client=c_rl),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=c_rl),
    ).process_next_pending_job(worker_id="w-rl")
    assert res_rl is not None and res_rl.status == "pending" and res_rl.error_code == "RATE_LIMITED"
    docker_db_session.execute(text("DELETE FROM repository_sync_jobs WHERE id = :jid"), {"jid": rl_job.id})
    docker_db_session.commit()

    # Token revoked during releases returns cancelled AUTHORIZATION_REVOKED
    def revoked_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/login/oauth/access_token":
            return httpx.Response(401, json={"error": "bad_refresh_token"})
        if request.url.path == f"/repos/{repo.full_name}/releases":
            return httpx.Response(401, json={"message": "Bad credentials"})
        return partial_handler(request)

    job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="manual",
        requested_artifacts=["releases"],
        history_window_days=90,
        history_max_records=50,
        max_retries=1,
        now=now,
    )
    docker_db_session.commit()
    c_rev = httpx.Client(transport=httpx.MockTransport(revoked_handler))
    res_rev = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        oauth_client=GitHubOAuthClient(settings=settings, http_client=c_rev),
        repo_client=GitHubRepositoryClient(settings=settings, http_client=c_rev),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=c_rev),
    ).process_next_pending_job(worker_id="w-rev")
    assert res_rev is not None and res_rev.status == "cancelled" and res_rev.error_code == "AUTHORIZATION_REVOKED"
