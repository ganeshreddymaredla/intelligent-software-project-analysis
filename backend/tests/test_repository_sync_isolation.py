import base64
from datetime import datetime, timedelta, timezone
import os

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, select, text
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
from app.models.github import GitHubAccount, GitHubConnection
from app.models.repository import (
    Repository,
    RepositoryInstallation,
    RepositoryMembership,
)
from app.models.user import User
from app.repositories.sync_job_repository import SyncJobRepository
from app.services.sync_worker_service import SyncWorkerService

TEST_JWT_SECRET = "phase-3-4-sync-isolation-test-jwt-secret-32b!"
TRUSTED_ORIGIN = "http://localhost:5173"
KEY_V1 = base64.urlsafe_b64encode(bytes([63] * 32)).decode("ascii")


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
        "GITHUB_APP_CLIENT_ID": "Iv1.testphase34iso",
        "GITHUB_APP_CLIENT_SECRET": "test-phase34-iso-secret",
        "GITHUB_APP_ID": "340003",
        "GITHUB_TOKEN_ENCRYPTION_KEYS": f"v1={KEY_V1}",
        "GITHUB_TOKEN_ACTIVE_KEY_VERSION": "v1",
        "GITHUB_API_MAX_RETRIES": 0,
        "SYNC_JOB_MAX_RETRIES": 1,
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


def _create_user_with_github(
    db: Session,
    settings: Settings,
    *,
    email: str,
    gh_user_id: int,
    login: str,
    inst_id: int,
) -> tuple[User, GitHubConnection, RepositoryInstallation]:
    now = datetime.now(timezone.utc)
    user = User(
        name=login,
        email=email,
        password_hash=hash_password("StrongPassword!123"),
        status="active",
    )
    db.add(user)
    db.flush()

    acct = GitHubAccount(
        github_user_id=gh_user_id,
        login=login,
        html_url=f"https://github.com/{login}",
        account_type="User",
    )
    db.add(acct)
    db.flush()

    cipher = VersionedTokenCipher.from_settings(settings)
    enc_access = cipher.encrypt(f"ghu_iso_{gh_user_id}")
    enc_refresh = cipher.encrypt(f"ghr_iso_{gh_user_id}", key_version=enc_access.key_version)
    conn = GitHubConnection(
        user_id=user.id,
        github_account_id=acct.id,
        encrypted_access_token=enc_access.ciphertext,
        encrypted_refresh_token=enc_refresh.ciphertext,
        access_token_expires_at=now + timedelta(hours=4),
        refresh_token_expires_at=now + timedelta(days=90),
        encryption_key_version=enc_access.key_version,
        token_type="bearer",
        granted_scope="offline_access",
        status="active",
    )
    db.add(conn)
    db.flush()

    inst = RepositoryInstallation(
        github_installation_id=inst_id,
        github_account_id=gh_user_id,
        account_login=login,
        account_type="User",
        repository_selection="selected",
        status="active",
    )
    db.add(inst)
    db.flush()
    return user, conn, inst


def _client_for_user(settings: Settings, db: Session, user: User) -> tuple[TestClient, dict[str, str]]:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    token = create_access_token(subject=user.id, settings=settings)
    csrf = generate_csrf_token()
    client.cookies.set(settings.AUTH_COOKIE_NAME, token)
    client.cookies.set(settings.CSRF_COOKIE_NAME, csrf)
    headers = {settings.CSRF_HEADER_NAME: csrf, "Origin": TRUSTED_ORIGIN}
    return client, headers


def test_strict_two_user_sync_isolation_membership_removal_and_mid_run_revocation(
    docker_db_session: Session,
):
    settings = _build_test_settings()
    user_a, conn_a, inst_a = _create_user_with_github(
        docker_db_session, settings, email="usera@example.com", gh_user_id=101, login="user-a", inst_id=901
    )
    user_b, conn_b, inst_b = _create_user_with_github(
        docker_db_session, settings, email="userb@example.com", gh_user_id=102, login="user-b", inst_id=902
    )

    now = datetime.now(timezone.utc)
    repo_b_private = Repository(
        github_repo_id=55501,
        name="b-secret",
        full_name="user-b/b-secret",
        html_url="https://github.com/user-b/b-secret",
        owner_github_id=102,
        owner_login="user-b",
        owner_type="User",
        visibility="private",
        is_private=True,
        default_branch="main",
    )
    shared_public_repo = Repository(
        github_repo_id=55502,
        name="shared-oss",
        full_name="octo-org/shared-oss",
        html_url="https://github.com/octo-org/shared-oss",
        owner_github_id=999,
        owner_login="octo-org",
        owner_type="Organization",
        visibility="public",
        is_private=False,
        default_branch="main",
    )
    docker_db_session.add_all([repo_b_private, shared_public_repo])
    docker_db_session.flush()

    docker_db_session.add_all(
        [
            RepositoryMembership(
                user_id=user_b.id,
                repository_id=repo_b_private.id,
                github_connection_id=conn_b.id,
                installation_id=inst_b.id,
                status="active",
            ),
            RepositoryMembership(
                user_id=user_b.id,
                repository_id=shared_public_repo.id,
                github_connection_id=conn_b.id,
                installation_id=inst_b.id,
                status="active",
            ),
            RepositoryMembership(
                user_id=user_a.id,
                repository_id=shared_public_repo.id,
                github_connection_id=conn_a.id,
                installation_id=inst_a.id,
                status="active",
            ),
        ]
    )
    docker_db_session.commit()

    client_a, headers_a = _client_for_user(settings, docker_db_session, user_a)
    client_b, headers_b = _client_for_user(settings, docker_db_session, user_b)

    # User B enqueues sync on User B's private repo AND on shared public repo.
    b_priv_sync = client_b.post(f"/api/v1/repositories/{repo_b_private.id}/sync", headers=headers_b)
    assert b_priv_sync.status_code == 202
    b_priv_job_id = b_priv_sync.json()["id"]

    # Mark B's private job completed so shared repo isn't blocked when testing shared repo below.
    b_shared_sync = client_b.post(f"/api/v1/repositories/{shared_public_repo.id}/sync", headers=headers_b)
    assert b_shared_sync.status_code == 202
    b_shared_job_id = b_shared_sync.json()["id"]

    # 1. User A cannot enqueue sync, check status, check history, or inspect job for User B's private repo -> 404.
    assert client_a.post(f"/api/v1/repositories/{repo_b_private.id}/sync", headers=headers_a).status_code == 404
    assert client_a.get(f"/api/v1/repositories/{repo_b_private.id}/sync/status").status_code == 404
    assert client_a.get(f"/api/v1/repositories/{repo_b_private.id}/sync/jobs").status_code == 404
    assert (
        client_a.get(f"/api/v1/repositories/{repo_b_private.id}/sync/jobs/{b_priv_job_id}").status_code == 404
    )

    # 2. Even on a SHARED canonical public repo connected by both users, User A cannot see User B's jobs -> idle / 404!
    a_shared_status = client_a.get(f"/api/v1/repositories/{shared_public_repo.id}/sync/status")
    assert a_shared_status.status_code == 200
    assert a_shared_status.json()["sync_status"] == "idle"
    assert a_shared_status.json()["latest_job"] is None
    assert client_a.get(f"/api/v1/repositories/{shared_public_repo.id}/sync/jobs").json()["total"] == 0
    assert (
        client_a.get(f"/api/v1/repositories/{shared_public_repo.id}/sync/jobs/{b_shared_job_id}").status_code
        == 404
    )

    # 3. Removing User A's membership prevents User A from syncing shared repo without affecting User B!
    disc_a = client_a.delete(f"/api/v1/repositories/{shared_public_repo.id}/disconnect", headers=headers_a)
    assert disc_a.status_code == 200
    assert client_a.post(f"/api/v1/repositories/{shared_public_repo.id}/sync", headers=headers_a).status_code == 404
    b_still_active = client_b.get(f"/api/v1/repositories/{shared_public_repo.id}/sync/status")
    assert b_still_active.status_code == 200
    assert b_still_active.json()["latest_job"]["id"] == b_shared_job_id

    # 4. Running job stops safely if initiating user's membership is revoked mid-execution!
    def mid_run_revoke_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/user/installations":
            return httpx.Response(200, json={"installations": [{"id": inst_b.github_installation_id, "account": {"id": 102, "login": "user-b", "type": "User"}}]})
        if path == f"/user/installations/{inst_b.github_installation_id}/repositories":
            return httpx.Response(200, json={"total_count": 1, "repositories": [{"id": repo_b_private.github_repo_id, "name": "b-secret", "full_name": repo_b_private.full_name, "html_url": repo_b_private.html_url, "owner": {"id": 102, "login": "user-b", "type": "User"}, "private": True, "visibility": "private", "default_branch": "main"}]})
        if path == f"/repos/{repo_b_private.full_name}":
            # Simulate admin/user disconnecting repository membership right during metadata fetch!
            membership = docker_db_session.execute(
                select(RepositoryMembership).where(
                    RepositoryMembership.user_id == user_b.id,
                    RepositoryMembership.repository_id == repo_b_private.id,
                )
            ).scalar_one()
            membership.status = "revoked"
            docker_db_session.commit()
            return httpx.Response(200, json={"id": repo_b_private.github_repo_id, "name": "b-secret", "full_name": repo_b_private.full_name, "html_url": repo_b_private.html_url, "owner": {"id": 102, "login": "user-b", "type": "User"}, "private": True, "visibility": "private", "default_branch": "main"})
        return httpx.Response(200, json=[])

    # Cancel shared job temporarily so process_next_pending_job claims b_priv_job_id cleanly.
    job_repo = SyncJobRepository(docker_db_session)
    shared_job = job_repo.get_job_by_id(b_shared_sync.json()["id"])
    assert shared_job is not None
    shared_job.status = "completed"
    shared_job.completed_at = now
    docker_db_session.commit()

    http_client = httpx.Client(transport=httpx.MockTransport(mid_run_revoke_handler))
    result = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        repo_client=GitHubRepositoryClient(settings=settings, http_client=http_client),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=http_client),
    ).process_next_pending_job(worker_id="w-revoke-check")

    assert result is not None
    assert str(result.id) == b_priv_job_id
    assert result.status == "cancelled"
    assert result.error_code == "AUTHORIZATION_REVOKED"
