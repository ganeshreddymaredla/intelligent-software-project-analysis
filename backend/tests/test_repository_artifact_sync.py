import base64
from datetime import datetime, timedelta, timezone
import json
import os

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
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
    RepositoryBranch,
    RepositoryIssue,
    RepositoryLabel,
    RepositoryMilestone,
    RepositoryPullRequest,
)
from app.models.github import GitHubAccount, GitHubConnection
from app.models.repository import (
    Repository,
    RepositoryInstallation,
    RepositoryMembership,
)
from app.models.user import User
from app.repositories.sync_job_repository import SyncJobRepository
from app.services.sync_worker_service import SyncWorkerService

TEST_JWT_SECRET = "phase-3-4-artifacts-test-jwt-secret-32b!"
KEY_V1 = base64.urlsafe_b64encode(bytes([62] * 32)).decode("ascii")


def _generate_ephemeral_rsa_pem() -> str:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return pem_bytes.decode("utf-8")


def _build_test_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "APP_ENV": "testing",
        "JWT_SECRET": TEST_JWT_SECRET,
        "GITHUB_APP_CLIENT_ID": "Iv1.testphase34art",
        "GITHUB_APP_CLIENT_SECRET": "test-phase34-art-secret",
        "GITHUB_APP_ID": "340002",
        "GITHUB_TOKEN_ENCRYPTION_KEYS": f"v1={KEY_V1}",
        "GITHUB_TOKEN_ACTIVE_KEY_VERSION": "v1",
        "GITHUB_API_MAX_RETRIES": 0,
        "GITHUB_API_TIMEOUT_SECONDS": 5.0,
        "SYNC_HISTORY_LOOKBACK_DAYS": 30,
        "SYNC_HISTORY_MAX_RECORDS_PER_ARTIFACT": 2,
        "SYNC_PAGE_SIZE": 2,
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


def _seed_env(db: Session, settings: Settings, *, gh_user_id: int = 9001, login: str = "art-owner"):
    now = datetime.now(timezone.utc)
    user = User(
        name=login,
        email=f"{login}@example.com",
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
    enc_access = cipher.encrypt(f"ghu_user_tok_{gh_user_id}")
    enc_refresh = cipher.encrypt(f"ghr_user_tok_{gh_user_id}", key_version=enc_access.key_version)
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
        github_installation_id=77001,
        github_account_id=gh_user_id,
        account_login=login,
        account_type="User",
        repository_selection="selected",
        status="active",
    )
    db.add(inst)
    db.flush()

    repo = Repository(
        github_repo_id=66001,
        name="analysis-platform",
        full_name=f"{login}/analysis-platform",
        html_url=f"https://github.com/{login}/analysis-platform",
        owner_github_id=gh_user_id,
        owner_login=login,
        owner_type="User",
        visibility="public",
        is_private=False,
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


def test_full_artifact_sync_pr_issue_separation_installation_token_and_idempotency(
    docker_db_session: Session,
):
    pem_key = _generate_ephemeral_rsa_pem()
    settings = _build_test_settings(GITHUB_APP_PRIVATE_KEY=pem_key)
    user, conn, inst, repo = _seed_env(docker_db_session, settings)

    now = datetime.now(timezone.utc)
    recent_iso = (now - timedelta(days=3)).isoformat().replace("+00:00", "Z")
    stale_iso = (now - timedelta(days=120)).isoformat().replace("+00:00", "Z")

    installation_token_minted = []
    artifact_auth_headers = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/user/installations":
            return httpx.Response(
                200,
                json={
                    "installations": [
                        {
                            "id": inst.github_installation_id,
                            "account": {"id": 9001, "login": "art-owner", "type": "User"},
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
                            "name": "analysis-platform",
                            "full_name": repo.full_name,
                            "html_url": repo.html_url,
                            "owner": {"id": 9001, "login": "art-owner", "type": "User"},
                            "private": False,
                            "visibility": "public",
                            "default_branch": "main",
                        }
                    ],
                },
            )
        if path == f"/app/installations/{inst.github_installation_id}/access_tokens":
            body = json.loads(request.content.decode("utf-8"))
            installation_token_minted.append(body)
            return httpx.Response(
                201,
                json={
                    "token": "ghs_installation_scoped_token_123",
                    "expires_at": (now + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
                },
            )

        if path.startswith(f"/repos/{repo.full_name}"):
            artifact_auth_headers.append(request.headers.get("authorization"))

        if path == f"/repos/{repo.full_name}":
            return httpx.Response(
                200,
                json={
                    "id": repo.github_repo_id,
                    "name": "analysis-platform",
                    "full_name": repo.full_name,
                    "description": "Updated from sync",
                    "html_url": repo.html_url,
                    "owner": {"id": 9001, "login": "art-owner", "type": "User"},
                    "private": False,
                    "visibility": "public",
                    "default_branch": "main",
                    "stargazers_count": 77,
                },
            )
        if path == f"/repos/{repo.full_name}/branches":
            page = request.url.params.get("page", "1")
            if page == "1":
                return httpx.Response(
                    200,
                    json=[
                        {"name": "main", "commit": {"sha": "sha_main"}, "protected": True},
                        {"name": "feat-a", "commit": {"sha": "sha_fa"}, "protected": False},
                    ],
                    # Untrusted cross-origin Link URL MUST be safely ignored by parser!
                    headers={"Link": '<https://evil.example.com/steal-token>; rel="next"'},
                )
            return httpx.Response(200, json=[])
        if path == f"/repos/{repo.full_name}/labels":
            return httpx.Response(
                200,
                json=[{"id": 1001, "name": "bug", "color": "d73a4a", "default": True}],
            )
        if path == f"/repos/{repo.full_name}/milestones":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 2001,
                        "number": 1,
                        "title": "v1.0",
                        "state": "open",
                        "open_issues": 1,
                        "closed_issues": 0,
                        "html_url": f"{repo.html_url}/milestone/1",
                        "created_at": recent_iso,
                        "updated_at": recent_iso,
                    }
                ],
            )
        if path == f"/repos/{repo.full_name}/issues":
            state = request.url.params.get("state")
            if state == "open":
                # Contains ONE real open issue AND ONE Pull Request item -> PR must be excluded!
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": 3001,
                            "number": 10,
                            "title": "Genuine open issue",
                            "state": "open",
                            "comments": 2,
                            "html_url": f"{repo.html_url}/issues/10",
                            "labels": [{"id": 1001, "name": "bug"}],
                            "milestone": {"id": 2001},
                            "user": {"id": 9001, "login": "art-owner", "type": "User"},
                            "assignees": [{"login": "art-owner"}],
                            "created_at": recent_iso,
                            "updated_at": recent_iso,
                        },
                        {
                            "id": 4001,
                            "number": 11,
                            "title": "Open PR disguised in /issues",
                            "state": "open",
                            "html_url": f"{repo.html_url}/pull/11",
                            "pull_request": {"url": f"https://api.github.com/repos/{repo.full_name}/pulls/11"},
                            "created_at": recent_iso,
                            "updated_at": recent_iso,
                        },
                    ],
                )
            # Closed issues: 1 recent + 1 older than 30-day lookback window -> only recent ingested!
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 3002,
                        "number": 12,
                        "title": "Recent closed issue",
                        "state": "closed",
                        "html_url": f"{repo.html_url}/issues/12",
                        "created_at": recent_iso,
                        "updated_at": recent_iso,
                        "closed_at": recent_iso,
                    },
                    {
                        "id": 3003,
                        "number": 9,
                        "title": "Old closed issue outside lookback window",
                        "state": "closed",
                        "html_url": f"{repo.html_url}/issues/9",
                        "created_at": stale_iso,
                        "updated_at": stale_iso,
                        "closed_at": stale_iso,
                    },
                ],
            )
        if path == f"/repos/{repo.full_name}/pulls":
            state = request.url.params.get("state")
            if state == "open":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": 4001,
                            "number": 11,
                            "title": "Feature PR #11",
                            "state": "open",
                            "draft": False,
                            "head": {"ref": "feat-a", "sha": "sha_fa"},
                            "base": {"ref": "main", "sha": "sha_main"},
                            "labels": [{"id": 1001, "name": "bug"}],
                            "milestone": {"id": 2001},
                            "html_url": f"{repo.html_url}/pull/11",
                            "created_at": recent_iso,
                            "updated_at": recent_iso,
                        }
                    ],
                )
            # Closed PRs: 3 recent PRs, capped cleanly by max_records=2; plus 1 stale PR ignored!
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 4002,
                        "number": 13,
                        "title": "Merged PR #13",
                        "state": "closed",
                        "merged_at": recent_iso,
                        "closed_at": recent_iso,
                        "head": {"ref": "fix-1", "sha": "s1"},
                        "base": {"ref": "main", "sha": "m1"},
                        "html_url": f"{repo.html_url}/pull/13",
                        "created_at": recent_iso,
                        "updated_at": recent_iso,
                    },
                    {
                        "id": 4003,
                        "number": 14,
                        "title": "Merged PR #14",
                        "state": "closed",
                        "merged_at": recent_iso,
                        "closed_at": recent_iso,
                        "head": {"ref": "fix-2", "sha": "s2"},
                        "base": {"ref": "main", "sha": "m1"},
                        "html_url": f"{repo.html_url}/pull/14",
                        "created_at": recent_iso,
                        "updated_at": recent_iso,
                    },
                    {
                        "id": 4004,
                        "number": 15,
                        "title": "Closed PR #15 exceeding max_records",
                        "state": "closed",
                        "closed_at": recent_iso,
                        "head": {"ref": "fix-3", "sha": "s3"},
                        "base": {"ref": "main", "sha": "m1"},
                        "html_url": f"{repo.html_url}/pull/15",
                        "created_at": recent_iso,
                        "updated_at": recent_iso,
                    },
                ],
            )
        return httpx.Response(404, json={})

    job_repo = SyncJobRepository(docker_db_session)
    job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="manual",
        requested_artifacts=["metadata", "branches", "labels", "milestones", "issues", "pull_requests"],
        history_window_days=30,
        history_max_records=2,
        max_retries=1,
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

    finished = worker.process_next_pending_job(worker_id="w-art")
    assert finished is not None
    assert finished.status == "completed"
    assert finished.progress_percent == 100

    # Verify installation token scoped to repository_ids was minted & used!
    assert installation_token_minted == [{"repository_ids": [repo.github_repo_id]}]
    assert all(hdr == "Bearer ghs_installation_scoped_token_123" for hdr in artifact_auth_headers)

    # Verify artifacts & strict PR/Issue separation!
    assert (
        docker_db_session.execute(
            select(func.count()).select_from(RepositoryBranch).where(RepositoryBranch.repository_id == repo.id)
        ).scalar_one()
        == 2
    )
    assert (
        docker_db_session.execute(
            select(func.count()).select_from(RepositoryLabel).where(RepositoryLabel.repository_id == repo.id)
        ).scalar_one()
        == 1
    )
    assert (
        docker_db_session.execute(
            select(func.count()).select_from(RepositoryMilestone).where(RepositoryMilestone.repository_id == repo.id)
        ).scalar_one()
        == 1
    )

    issues = list(
        docker_db_session.execute(
            select(RepositoryIssue).where(RepositoryIssue.repository_id == repo.id)
        ).scalars().all()
    )
    assert {i.number for i in issues} == {10, 12}  # Issue 11 (PR) excluded & issue 9 (stale) excluded!

    prs = list(
        docker_db_session.execute(
            select(RepositoryPullRequest).where(RepositoryPullRequest.repository_id == repo.id)
        ).scalars().all()
    )
    assert {p.number for p in prs} == {11, 13, 14}  # Open PR #11 + 2 capped closed PRs!

    # Second run verifies idempotent upserts without duplicates!
    job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="incremental",
        requested_artifacts=["metadata", "branches", "labels", "milestones", "issues", "pull_requests"],
        history_window_days=30,
        history_max_records=2,
        max_retries=1,
        now=datetime.now(timezone.utc),
    )
    docker_db_session.commit()
    second = worker.process_next_pending_job(worker_id="w-art-2")
    assert second is not None and second.status == "completed"
    assert (
        docker_db_session.execute(
            select(func.count()).select_from(RepositoryIssue).where(RepositoryIssue.repository_id == repo.id)
        ).scalar_one()
        == 2
    )
    assert (
        docker_db_session.execute(
            select(func.count()).select_from(RepositoryPullRequest).where(RepositoryPullRequest.repository_id == repo.id)
        ).scalar_one()
        == 3
    )


def test_empty_repository_rate_limit_timeout_partial_permission_and_revoked_creds(
    docker_db_session: Session,
):
    settings = _build_test_settings(SYNC_JOB_MAX_RETRIES=1, SYNC_RETRY_BASE_DELAY_SECONDS=20)
    user, conn, inst, repo = _seed_env(docker_db_session, settings, gh_user_id=9002, login="edge-owner")
    job_repo = SyncJobRepository(docker_db_session)
    now = datetime.now(timezone.utc)

    # 1. Empty repository completes cleanly at 100% with 0 issues/PRs/branches.
    def empty_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/user/installations":
            return httpx.Response(200, json={"installations": [{"id": inst.github_installation_id, "account": {"id": 9002, "login": "edge-owner", "type": "User"}}]})
        if path == f"/user/installations/{inst.github_installation_id}/repositories":
            return httpx.Response(200, json={"total_count": 1, "repositories": [{"id": repo.github_repo_id, "name": "analysis-platform", "full_name": repo.full_name, "html_url": repo.html_url, "owner": {"id": 9002, "login": "edge-owner", "type": "User"}, "private": False, "visibility": "public", "default_branch": "main"}]})
        if path == f"/repos/{repo.full_name}":
            return httpx.Response(200, json={"id": repo.github_repo_id, "name": "analysis-platform", "full_name": repo.full_name, "html_url": repo.html_url, "owner": {"id": 9002, "login": "edge-owner", "type": "User"}, "private": False, "visibility": "public", "default_branch": "main"})
        return httpx.Response(200, json=[])

    job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="manual",
        requested_artifacts=["metadata", "branches", "labels", "milestones", "issues", "pull_requests"],
        history_window_days=90,
        history_max_records=100,
        max_retries=1,
        now=now,
    )
    docker_db_session.commit()

    http_empty = httpx.Client(transport=httpx.MockTransport(empty_handler))
    res_empty = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        repo_client=GitHubRepositoryClient(settings=settings, http_client=http_empty),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=http_empty),
    ).process_next_pending_job(worker_id="w-empty")
    assert res_empty is not None and res_empty.status == "completed" and res_empty.items_processed == 0

    # 2. Rate limit (429 + Retry-After: 45) schedules backoff retry cleanly.
    def rl_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/repos/{repo.full_name}/branches":
            return httpx.Response(429, headers={"Retry-After": "45"}, json={"message": "rate limit"})
        return empty_handler(request)

    rl_job = job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="manual",
        requested_artifacts=["metadata", "branches"],
        history_window_days=90,
        history_max_records=100,
        max_retries=2,
        now=now,
    )
    docker_db_session.commit()
    http_rl = httpx.Client(transport=httpx.MockTransport(rl_handler))
    res_rl = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        repo_client=GitHubRepositoryClient(settings=settings, http_client=http_rl),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=http_rl),
    ).process_next_pending_job(worker_id="w-rl")
    assert res_rl is not None
    assert res_rl.status == "pending"
    assert res_rl.error_code == "RATE_LIMITED"
    assert res_rl.next_retry_at is not None
    assert (res_rl.next_retry_at - res_rl.updated_at).total_seconds() >= 40
    # Clear pending retry job for next subcase.
    docker_db_session.execute(text("DELETE FROM repository_sync_jobs WHERE id = :jid"), {"jid": rl_job.id})
    docker_db_session.commit()

    # 3a. Network timeout schedules exponential backoff retry cleanly.
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/repos/{repo.full_name}/branches":
            raise httpx.ReadTimeout("Simulated GitHub API read timeout", request=request)
        return empty_handler(request)

    to_job = job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="manual",
        requested_artifacts=["metadata", "branches"],
        history_window_days=90,
        history_max_records=100,
        max_retries=2,
        now=now,
    )
    docker_db_session.commit()
    http_to = httpx.Client(transport=httpx.MockTransport(timeout_handler))
    res_to = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        repo_client=GitHubRepositoryClient(settings=settings, http_client=http_to),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=http_to),
    ).process_next_pending_job(worker_id="w-timeout")
    assert res_to is not None
    assert res_to.status == "pending"
    assert res_to.error_code == "UPSTREAM_ERROR"
    assert res_to.retry_count == 1
    docker_db_session.execute(text("DELETE FROM repository_sync_jobs WHERE id = :jid"), {"jid": to_job.id})
    docker_db_session.commit()

    # 3b. 403 partial permission finishes partially_completed when prior stages succeeded.
    def timeout_then_perm_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/repos/{repo.full_name}/pulls":
            return httpx.Response(
                403,
                headers={"x-accepted-github-permissions": "pull_requests=read"},
                json={"message": "Resource not accessible by integration"},
            )
        return empty_handler(request)

    job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="manual",
        requested_artifacts=["metadata", "pull_requests"],
        history_window_days=90,
        history_max_records=100,
        max_retries=1,
        now=now,
    )
    docker_db_session.commit()
    http_perm = httpx.Client(transport=httpx.MockTransport(timeout_then_perm_handler))
    res_perm = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        repo_client=GitHubRepositoryClient(settings=settings, http_client=http_perm),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=http_perm),
    ).process_next_pending_job(worker_id="w-perm")
    assert res_perm is not None
    assert res_perm.status == "partially_completed"
    assert res_perm.stages_completed == 1
    assert "pull_requests=read" in (res_perm.error_summary or "")

    # 4. Revoked / 401 credential with invalid refresh stops safely as cancelled (`AUTHORIZATION_REVOKED`).
    def revoked_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/login/oauth/access_token":
            return httpx.Response(401, json={"error": "bad_refresh_token"})
        return httpx.Response(401, json={"message": "Bad credentials"})

    job_repo.enqueue_job(
        repository_id=repo.id,
        initiating_user_id=user.id,
        github_connection_id=conn.id,
        installation_id=inst.id,
        job_type="manual",
        requested_artifacts=["metadata"],
        history_window_days=90,
        history_max_records=100,
        max_retries=1,
        now=now,
    )
    docker_db_session.commit()
    http_revoked = httpx.Client(transport=httpx.MockTransport(revoked_handler))
    res_rev = SyncWorkerService(
        db=docker_db_session,
        settings=settings,
        oauth_client=GitHubOAuthClient(settings=settings, http_client=http_revoked),
        repo_client=GitHubRepositoryClient(settings=settings, http_client=http_revoked),
        sync_client=GitHubArtifactSyncClient(settings=settings, http_client=http_revoked),
    ).process_next_pending_job(worker_id="w-rev")
    assert res_rev is not None
    assert res_rev.status == "cancelled"
    assert res_rev.error_code == "AUTHORIZATION_REVOKED"
