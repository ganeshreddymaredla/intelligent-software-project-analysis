import base64
from datetime import datetime, timedelta, timezone
import json
import os
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, func, select, text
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
from app.models.artifacts import RepositoryBranch
from app.models.github import GitHubAccount, GitHubConnection
from app.models.repository import (
    Repository,
    RepositoryInstallation,
    RepositoryMembership,
)
from app.models.sync import RepositorySyncCheckpoint, RepositorySyncJob
from app.models.user import User
from app.repositories.sync_job_repository import SyncJobRepository, _validate_transition
from app.services.sync_worker_service import SyncWorkerService

TEST_JWT_SECRET = "phase-3-4-sync-jobs-test-jwt-secret-key-32b!"
TRUSTED_ORIGIN = "http://localhost:5173"
KEY_V1 = base64.urlsafe_b64encode(bytes([61] * 32)).decode("ascii")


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
        "GITHUB_APP_CLIENT_ID": "Iv1.testphase34jobs",
        "GITHUB_APP_CLIENT_SECRET": "test-phase34-client-secret",
        "GITHUB_APP_ID": "340001",
        "GITHUB_TOKEN_ENCRYPTION_KEYS": f"v1={KEY_V1}",
        "GITHUB_TOKEN_ACTIVE_KEY_VERSION": "v1",
        "GITHUB_API_MAX_RETRIES": 0,
        "GITHUB_API_TIMEOUT_SECONDS": 5.0,
        "SYNC_JOB_MAX_RETRIES": 2,
        "SYNC_JOB_STALE_TIMEOUT_SECONDS": 60,
        "SYNC_RETRY_BASE_DELAY_SECONDS": 10,
        "SYNC_RETRY_MAX_DELAY_SECONDS": 120,
        "SYNC_PAGE_SIZE": 2,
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


def _seed_connected_repo(db: Session, settings: Settings, *, gh_user_id: int = 8001, login: str = "sync-user"):
    now = datetime.now(timezone.utc)
    user = User(
        name=login,
        email=f"{login}@example.com",
        password_hash=hash_password("StrongPassword!123"),
        status="active",
    )
    db.add(user)
    db.flush()

    gh_acct = GitHubAccount(
        github_user_id=gh_user_id,
        login=login,
        html_url=f"https://github.com/{login}",
        account_type="User",
    )
    db.add(gh_acct)
    db.flush()

    cipher = VersionedTokenCipher.from_settings(settings)
    enc_access = cipher.encrypt(f"ghu_sync_{gh_user_id}")
    enc_refresh = cipher.encrypt(f"ghr_sync_{gh_user_id}", key_version=enc_access.key_version)
    conn = GitHubConnection(
        user_id=user.id,
        github_account_id=gh_acct.id,
        encrypted_access_token=enc_access.ciphertext,
        encrypted_refresh_token=enc_refresh.ciphertext,
        access_token_expires_at=now + timedelta(hours=4),
        refresh_token_expires_at=now + timedelta(days=90),
        encryption_key_version=enc_access.key_version,
        token_type="bearer",
        granted_scope="offline_access",
        status="active",
        last_verified_at=now,
    )
    db.add(conn)
    db.flush()

    inst = RepositoryInstallation(
        github_installation_id=9100 + gh_user_id,
        github_account_id=gh_user_id,
        account_login=login,
        account_type="User",
        repository_selection="selected",
        status="active",
        last_verified_at=now,
    )
    db.add(inst)
    db.flush()

    repo = Repository(
        github_repo_id=5000 + gh_user_id,
        name="core-engine",
        full_name=f"{login}/core-engine",
        html_url=f"https://github.com/{login}/core-engine",
        owner_github_id=gh_user_id,
        owner_login=login,
        owner_type="User",
        visibility="private",
        is_private=True,
        default_branch="main",
        last_metadata_refresh_at=now,
    )
    db.add(repo)
    db.flush()

    membership = RepositoryMembership(
        user_id=user.id,
        repository_id=repo.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        status="active",
        connected_at=now,
        last_verified_at=now,
    )
    db.add(membership)
    db.commit()
    return user, conn, inst, repo


def _auth_headers_and_cookies(client: TestClient, settings: Settings, user: User) -> dict[str, str]:
    token = create_access_token(subject=user.id, settings=settings)
    csrf = generate_csrf_token()
    client.cookies.set(settings.AUTH_COOKIE_NAME, token)
    client.cookies.set(settings.CSRF_COOKIE_NAME, csrf)
    return {
        settings.CSRF_HEADER_NAME: csrf,
        "Origin": TRUSTED_ORIGIN,
    }


def test_job_enqueue_concurrent_claiming_and_duplicate_prevention(docker_db_session: Session):
    settings = _build_test_settings()
    user, _conn, inst, repo = _seed_connected_repo(docker_db_session, settings)

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: docker_db_session
    client = TestClient(app)

    headers = _auth_headers_and_cookies(client, settings, user)

    # First POST enqueues a pending sync job.
    resp1 = client.post(f"/api/v1/repositories/{repo.id}/sync", headers=headers)
    assert resp1.status_code == 202
    job_payload = resp1.json()
    assert job_payload["status"] == "pending"
    assert job_payload["repository_id"] == str(repo.id)

    # Duplicate POST while job is pending is rejected cleanly with 409 Conflict.
    resp2 = client.post(f"/api/v1/repositories/{repo.id}/sync", headers=headers)
    assert resp2.status_code == 409

    # Worker 1 claims the job; Worker 2 attempts simultaneous claim -> gets None.
    job_repo = SyncJobRepository(docker_db_session)
    now = datetime.now(timezone.utc)
    claimed_1 = job_repo.claim_next_pending_job(worker_id="worker-1", now=now)
    assert claimed_1 is not None
    assert claimed_1.status == "running"
    assert claimed_1.claim_token is not None

    claimed_2 = job_repo.claim_next_pending_job(worker_id="worker-2", now=now)
    assert claimed_2 is None

    # Stale lease token fencing rejects wrong claim_token updates.
    fenced_ok = job_repo.update_job_lease_progress(
        job_id=claimed_1.id,
        claim_token=uuid.uuid4(),
        now=now,
        current_stage="branches",
    )
    assert fenced_ok is False


def test_stale_job_recovery_valid_transitions_and_resumption_from_checkpoint(docker_db_session: Session):
    settings = _build_test_settings(SYNC_JOB_STALE_TIMEOUT_SECONDS=30, SYNC_JOB_MAX_RETRIES=2)
    user, conn, inst, repo = _seed_connected_repo(docker_db_session, settings, gh_user_id=8002, login="resume-owner")

    job_repo = SyncJobRepository(docker_db_session)
    now = datetime.now(timezone.utc)
    job = job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="manual",
        requested_artifacts=["metadata", "branches"],
        history_window_days=90,
        history_max_records=500,
        max_retries=2,
        now=now,
    )
    docker_db_session.commit()

    # Invalid direct pending -> completed and terminal -> pending transitions must raise ValueError.
    with pytest.raises(ValueError, match="Invalid sync job status transition"):
        _validate_transition("pending", "completed")
    with pytest.raises(ValueError, match="Invalid sync job status transition"):
        _validate_transition("completed", "pending")
    # Unclaimed pending job cannot be transitioned as a running job lease.
    assert (
        job_repo.transition_running_job(
            job_id=job.id,
            claim_token=uuid.uuid4(),
            target_status="completed",
            now=now,
        )
        is False
    )

    # First run: metadata succeeds, branches page 1 persists, branches page 2 fails transiently -> retries!
    metadata_calls = 0
    branch_pages_fetched: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal metadata_calls
        path = request.url.path
        if path == "/user/installations":
            return httpx.Response(
                200,
                json={
                    "installations": [
                        {
                            "id": inst.github_installation_id,
                            "account": {"id": user_gh_id, "login": "resume-owner", "type": "User"},
                            "repository_selection": "selected",
                        }
                    ]
                },
            )
        if path == f"/user/installations/{inst.github_installation_id}/repositories":
            return httpx.Response(
                200,
                json={
                    "total_count": 1,
                    "repositories": [
                        {
                            "id": repo.github_repo_id,
                            "name": "core-engine",
                            "full_name": repo.full_name,
                            "html_url": repo.html_url,
                            "owner": {"id": user_gh_id, "login": "resume-owner", "type": "User"},
                            "private": True,
                            "visibility": "private",
                            "default_branch": "main",
                        }
                    ],
                },
            )
        if path == f"/repos/{repo.full_name}":
            metadata_calls += 1
            return httpx.Response(
                200,
                json={
                    "id": repo.github_repo_id,
                    "name": "core-engine",
                    "full_name": repo.full_name,
                    "html_url": repo.html_url,
                    "owner": {"id": user_gh_id, "login": "resume-owner", "type": "User"},
                    "private": True,
                    "visibility": "private",
                    "default_branch": "main",
                    "stargazers_count": 42,
                },
            )
        if path == f"/repos/{repo.full_name}/branches":
            page_q = request.url.params.get("page", "1")
            branch_pages_fetched.append(page_q)
            if page_q == "1":
                return httpx.Response(
                    200,
                    json=[{"name": "main", "commit": {"sha": "aaa111"}, "protected": True}],
                    headers={
                        "Link": f'<https://api.github.com/repos/{repo.full_name}/branches?page=2&per_page=2>; rel="next"'
                    },
                )
            if len(branch_pages_fetched) == 2:
                # Simulate transient upstream 502 on first attempt at page 2!
                return httpx.Response(502, json={"message": "Bad gateway"})
            return httpx.Response(
                200,
                json=[{"name": "develop", "commit": {"sha": "bbb222"}, "protected": False}],
            )
        return httpx.Response(404, json={})

    user_gh_id = 8002
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    worker_service = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        repo_client=GitHubRepositoryClient(settings=settings, http_client=http_client),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=http_client),
    )

    first_result = worker_service.process_next_pending_job(worker_id="worker-a")
    assert first_result is not None
    assert first_result.status == "pending"
    assert first_result.retry_count == 1
    assert first_result.next_retry_at is not None

    # Metadata completed cleanly & branch page 1 already persisted before failure on page 2.
    assert metadata_calls == 1
    assert docker_db_session.execute(select(func.count()).select_from(RepositoryBranch)).scalar_one() == 1
    cp_branches = docker_db_session.execute(
        select(RepositorySyncCheckpoint).where(
            RepositorySyncCheckpoint.repository_id == repo.id,
            RepositorySyncCheckpoint.artifact_type == "branches",
        )
    ).scalar_one()
    assert cp_branches.next_page == 2
    assert cp_branches.in_progress_job_id == job.id

    # Pretend worker-b claims job and crashes leaving an expired heartbeat -> stale recovery reclaims it!
    job_row = job_repo.get_job_by_id(job.id)
    assert job_row is not None
    job_row.status = "running"
    job_row.worker_id = "crashed-worker"
    job_row.claim_token = uuid.uuid4()
    job_row.last_heartbeat_at = now - timedelta(seconds=120)
    docker_db_session.commit()

    # Now run worker_service.process_next_pending_job -> recovers stale job & completes from page 2!
    second_result = worker_service.process_next_pending_job(worker_id="worker-recovery")
    assert second_result is not None
    assert second_result.status == "completed"
    assert second_result.progress_percent == 100
    assert second_result.retry_count == 2
    # Metadata was NOT re-fetched because its checkpoint was marked completed for this job!
    assert metadata_calls == 1
    # Branches fetched page 1 once (initial), failed page 2 once, resumed directly at page 2!
    assert branch_pages_fetched == ["1", "2", "2"]
    assert docker_db_session.execute(select(func.count()).select_from(RepositoryBranch)).scalar_one() == 2
    assert json.loads(json.dumps(second_result.requested_artifacts)) == ["metadata", "branches"]
