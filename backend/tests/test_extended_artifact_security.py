import base64
from datetime import datetime, timedelta, timezone
import json
import os
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security.csrf import generate_csrf_token
from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.database.session import get_db
from app.integrations.github.crypto import VersionedTokenCipher
from app.integrations.github.repository_client import GitHubRepositoryClient
from app.integrations.github.sync_client import GitHubArtifactSyncClient
from app.main import create_app
from app.models.artifacts import (
    RepositoryComment,
    RepositoryCommit,
    RepositoryCommitFile,
    RepositoryDocument,
    RepositoryPullRequest,
    RepositoryPullRequestReview,
    RepositoryRelease,
)
from app.models.github import GitHubAccount, GitHubConnection
from app.models.repository import Repository, RepositoryInstallation, RepositoryMembership
from app.models.user import User
from app.repositories.sync_job_repository import SyncJobRepository
from app.services.sync_worker_service import SyncWorkerService

TEST_JWT_SECRET = "phase-3-5-artifact-sec-test-jwt-secret-32b!"
TRUSTED_ORIGIN = "http://localhost:5173"
KEY_V1 = base64.urlsafe_b64encode(bytes([72] * 32)).decode("ascii")


def _build_test_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "APP_ENV": "testing",
        "FRONTEND_URL": TRUSTED_ORIGIN,
        "BACKEND_URL": "http://localhost:8000",
        "JWT_SECRET": TEST_JWT_SECRET,
        "JWT_ALGORITHM": "HS256",
        "JWT_ACCESS_TOKEN_EXPIRE_MINUTES": 30,
        "AUTH_COOKIE_SECURE": False,
        "GITHUB_APP_CLIENT_ID": "Iv1.testphase35sec",
        "GITHUB_APP_CLIENT_SECRET": "test-phase35-sec-secret",
        "GITHUB_APP_ID": "350002",
        "GITHUB_TOKEN_ENCRYPTION_KEYS": f"v1={KEY_V1}",
        "GITHUB_TOKEN_ACTIVE_KEY_VERSION": "v1",
        "GITHUB_API_MAX_RETRIES": 0,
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


def _create_user_with_conn(db: Session, settings: Settings, *, gh_uid: int, login: str):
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
    enc_acc = cipher.encrypt(f"ghu_sec_{gh_uid}")
    enc_ref = cipher.encrypt(f"ghr_sec_{gh_uid}", key_version=enc_acc.key_version)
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
        github_installation_id=88500 + gh_uid,
        github_account_id=gh_uid,
        account_login=login,
        account_type="User",
        repository_selection="selected",
        status="active",
    )
    db.add(inst)
    db.flush()
    return user, conn, inst


def _client_for(settings: Settings, db: Session, user: User) -> tuple[TestClient, dict[str, str]]:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    token = create_access_token(subject=user.id, settings=settings)
    csrf = generate_csrf_token()
    client.cookies.set(settings.AUTH_COOKIE_NAME, token)
    client.cookies.set(settings.CSRF_COOKIE_NAME, csrf)
    return client, {settings.CSRF_HEADER_NAME: csrf, "Origin": TRUSTED_ORIGIN}


def test_extended_artifacts_cross_user_isolation_guessed_uuids_and_mid_run_revocation(
    docker_db_session: Session,
):
    settings = _build_test_settings()
    user_a, conn_a, inst_a = _create_user_with_conn(docker_db_session, settings, gh_uid=9601, login="sec-a")
    user_b, conn_b, inst_b = _create_user_with_conn(docker_db_session, settings, gh_uid=9602, login="sec-b")
    now = datetime.now(timezone.utc)

    repo_a = Repository(
        github_repo_id=77601,
        name="a-proj",
        full_name="sec-a/a-proj",
        html_url="https://github.com/sec-a/a-proj",
        owner_github_id=9601,
        owner_login="sec-a",
        owner_type="User",
        visibility="private",
        is_private=True,
        default_branch="main",
    )
    repo_b = Repository(
        github_repo_id=77602,
        name="b-secret-proj",
        full_name="sec-b/b-secret-proj",
        html_url="https://github.com/sec-b/b-secret-proj",
        owner_github_id=9602,
        owner_login="sec-b",
        owner_type="User",
        visibility="private",
        is_private=True,
        default_branch="main",
    )
    docker_db_session.add_all([repo_a, repo_b])
    docker_db_session.flush()

    docker_db_session.add_all(
        [
            RepositoryMembership(
                user_id=user_a.id,
                repository_id=repo_a.id,
                github_connection_id=conn_a.id,
                installation_id=inst_a.id,
                status="active",
            ),
            RepositoryMembership(
                user_id=user_b.id,
                repository_id=repo_b.id,
                github_connection_id=conn_b.id,
                installation_id=inst_b.id,
                status="active",
            ),
        ]
    )
    docker_db_session.flush()

    pr_b = RepositoryPullRequest(
        repository_id=repo_b.id,
        github_pr_id=4401,
        number=1,
        title="B Secret PR",
        state="open",
        head_ref="secret",
        head_sha="sha_b_pr",
        base_ref="main",
        html_url="https://github.com/sec-b/b-secret-proj/pull/1",
    )
    commit_b = RepositoryCommit(
        repository_id=repo_b.id,
        sha="sha_b_secret",
        message="Secret commit",
        message_summary="Secret commit",
        html_url="https://github.com/sec-b/b-secret-proj/commit/sha_b_secret",
    )
    doc_b = RepositoryDocument(
        repository_id=repo_b.id,
        document_path="README.md",
        filename="README.md",
        file_extension=".md",
        doc_type="readme",
        blob_sha="blob_b",
        branch_name="main",
        html_url="https://github.com/sec-b/b-secret-proj/blob/main/README.md",
        content_text="CONFIDENTIAL B DOC",
        content_hash="h" * 64,
        file_size=18,
    )
    release_b = RepositoryRelease(
        repository_id=repo_b.id,
        github_release_id=8801,
        tag_name="v0.1-secret",
        html_url="https://github.com/sec-b/b-secret-proj/releases/v0.1",
    )
    docker_db_session.add_all([pr_b, commit_b, doc_b, release_b])
    docker_db_session.flush()

    docker_db_session.add_all(
        [
            RepositoryCommitFile(
                repository_id=repo_b.id,
                commit_id=commit_b.id,
                file_path="secret.py",
                filename="secret.py",
                status="added",
                additions=1,
                deletions=0,
                changes=1,
            ),
            RepositoryPullRequestReview(
                repository_id=repo_b.id,
                pull_request_id=pr_b.id,
                github_review_id=9901,
                state="APPROVED",
                body="Secret approval",
                html_url="https://github.com/sec-b/b-secret-proj/pull/1#review",
            ),
            RepositoryComment(
                repository_id=repo_b.id,
                github_comment_id=9902,
                comment_type="commit_comment",
                body="Secret commit comment",
                html_url="https://github.com/sec-b/b-secret-proj/commit/sha_b_secret#c",
                commit_id=commit_b.id,
                commit_sha="sha_b_secret",
            ),
        ]
    )
    docker_db_session.commit()

    client_a, headers_a = _client_for(settings, docker_db_session, user_a)
    client_b, _ = _client_for(settings, docker_db_session, user_b)

    # 1. User B can inspect all own artifacts, zero tokens in payload.
    b_overview = client_b.get(f"/api/v1/repositories/{repo_b.id}/overview")
    assert b_overview.status_code == 200
    assert b_overview.json()["artifact_counts"]["commits"] == 1
    assert b_overview.json()["artifact_counts"]["documents"] == 1
    assert "ghu_sec" not in json.dumps(b_overview.json())

    assert client_b.get(f"/api/v1/repositories/{repo_b.id}/commits/{commit_b.id}").status_code == 200
    assert client_b.get(f"/api/v1/repositories/{repo_b.id}/pull-requests/{pr_b.id}/reviews").status_code == 200
    assert client_b.get(f"/api/v1/repositories/{repo_b.id}/comments").status_code == 200
    assert client_b.get(f"/api/v1/repositories/{repo_b.id}/releases").status_code == 200
    assert client_b.get(f"/api/v1/repositories/{repo_b.id}/documents/{doc_b.id}").status_code == 200

    # 2. User A cannot access User B's repository OR guessed artifact UUIDs through own repo_a!
    for path in [
        f"/api/v1/repositories/{repo_b.id}/overview",
        f"/api/v1/repositories/{repo_b.id}/commits",
        f"/api/v1/repositories/{repo_b.id}/commits/{commit_b.id}",
        f"/api/v1/repositories/{repo_b.id}/pull-requests/{pr_b.id}/reviews",
        f"/api/v1/repositories/{repo_b.id}/reviews",
        f"/api/v1/repositories/{repo_b.id}/comments",
        f"/api/v1/repositories/{repo_b.id}/releases",
        f"/api/v1/repositories/{repo_b.id}/documents",
        f"/api/v1/repositories/{repo_b.id}/documents/{doc_b.id}",
        # Cross-repository guessed artifact UUID attack targeting User A's own authorized repo_a:
        f"/api/v1/repositories/{repo_a.id}/commits/{commit_b.id}",
        f"/api/v1/repositories/{repo_a.id}/pull-requests/{pr_b.id}/reviews",
        f"/api/v1/repositories/{repo_a.id}/documents/{doc_b.id}",
    ]:
        assert client_a.get(path).status_code == 404, f"Expected 404 for {path}"

    # Filter injection using User B's commit_id against repo_a returns 0 comments (never B's comments).
    filtered_comments = client_a.get(f"/api/v1/repositories/{repo_a.id}/comments?commit_id={commit_b.id}")
    assert filtered_comments.status_code == 200 and filtered_comments.json()["total"] == 0

    # 3. Disconnecting User A's membership blocks User A from repo_a artifacts cleanly.
    assert client_a.delete(f"/api/v1/repositories/{repo_a.id}/disconnect", headers=headers_a).status_code == 200
    assert client_a.get(f"/api/v1/repositories/{repo_a.id}/overview").status_code == 404
    assert client_b.get(f"/api/v1/repositories/{repo_b.id}/overview").status_code == 200

    # 4. Running worker stops safely if authorization is revoked mid-extended-sync!
    job_repo = SyncJobRepository(docker_db_session)
    job_b = job_repo.enqueue_job(
        repository_id=repo_b.id,
        initiating_user_id=user_b.id,
        github_connection_id=conn_b.id,
        installation_id=inst_b.id,
        job_type="manual",
        requested_artifacts=["releases", "documents"],
        history_window_days=90,
        history_max_records=50,
        max_retries=1,
        now=now,
    )
    docker_db_session.commit()

    def revoke_mid_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/user/installations":
            return httpx.Response(200, json={"installations": [{"id": inst_b.github_installation_id, "account": {"id": 9602, "login": "sec-b", "type": "User"}}]})
        if request.url.path == f"/user/installations/{inst_b.github_installation_id}/repositories":
            return httpx.Response(200, json={"total_count": 1, "repositories": [{"id": repo_b.github_repo_id, "name": "b-secret-proj", "full_name": repo_b.full_name, "html_url": repo_b.html_url, "owner": {"id": 9602, "login": "sec-b", "type": "User"}, "private": True, "visibility": "private", "default_branch": "main"}]})
        if request.url.path == f"/repos/{repo_b.full_name}/releases":
            m = docker_db_session.execute(
                select(RepositoryMembership).where(
                    RepositoryMembership.user_id == user_b.id,
                    RepositoryMembership.repository_id == repo_b.id,
                )
            ).scalar_one()
            m.status = "revoked"
            docker_db_session.commit()
            return httpx.Response(200, json=[])
        return httpx.Response(404, json={})

    c_mid = httpx.Client(transport=httpx.MockTransport(revoke_mid_handler))
    res = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        repo_client=GitHubRepositoryClient(settings=settings, http_client=c_mid),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=c_mid),
    ).process_next_pending_job(worker_id="w-sec-mid")
    assert res is not None and res.id == job_b.id
    assert res.status == "cancelled"
    assert res.error_code == "AUTHORIZATION_REVOKED"
    assert client_b.get(f"/api/v1/repositories/{repo_b.id}/overview").status_code == 404
