import base64
from datetime import datetime, timedelta, timezone
import json
import os
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.api.dependencies.github import (
    get_github_oauth_client,
    get_github_repository_client,
)
from app.core.config import Settings, get_settings
from app.core.security.csrf import generate_csrf_token
from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.database.session import get_db
from app.integrations.github.crypto import VersionedTokenCipher
from app.integrations.github.oauth_client import GitHubTokenBundle
from app.integrations.github.repository_client import GitHubRepositoryClient
from app.main import create_app
from app.models.github import GitHubAccount, GitHubConnection
from app.models.repository import (
    Repository,
    RepositoryInstallation,
    RepositoryInstallationRepository,
    RepositoryMembership,
)
from app.models.user import User

TEST_JWT_SECRET = "phase-3-3-repository-discovery-test-jwt-secret-32b!"
TRUSTED_ORIGIN = "http://localhost:5173"
KEY_V1 = base64.urlsafe_b64encode(bytes([55] * 32)).decode("ascii")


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
        "GITHUB_APP_CLIENT_ID": "Iv1.testphase33client",
        "GITHUB_APP_CLIENT_SECRET": "test-phase33-client-secret",
        "GITHUB_APP_ID": "333444",
        "GITHUB_APP_SLUG": "ispa-test-app",
        "GITHUB_APP_CALLBACK_URL": "http://localhost:8000/api/v1/integrations/github/callback",
        "GITHUB_TOKEN_ENCRYPTION_KEYS": f"v1={KEY_V1}",
        "GITHUB_TOKEN_ACTIVE_KEY_VERSION": "v1",
        "GITHUB_APP_FRONTEND_SUCCESS_URL": "http://localhost:5173/repositories?github=connected",
        "GITHUB_APP_FRONTEND_FAILURE_URL": "http://localhost:5173/repositories?github=error",
        "GITHUB_API_MAX_RETRIES": 1,
        "GITHUB_API_TIMEOUT_SECONDS": 5.0,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _sample_repo(
    repo_id: int,
    name: str,
    owner_login: str = "octo-org",
    owner_id: int = 1001,
    visibility: str = "public",
    is_private: bool = False,
    archived: bool = False,
    disabled: bool = False,
    default_branch: str = "main",
    description: str = "Sample software project",
) -> dict:
    return {
        "id": repo_id,
        "node_id": f"R_kgDO{repo_id}",
        "name": name,
        "full_name": f"{owner_login}/{name}",
        "description": description,
        "html_url": f"https://github.com/{owner_login}/{name}",
        "owner": {
            "id": owner_id,
            "login": owner_login,
            "type": "Organization" if owner_id >= 2000 else "User",
        },
        "private": is_private,
        "visibility": visibility,
        "default_branch": default_branch,
        "language": "Python",
        "archived": archived,
        "disabled": disabled,
        "fork": False,
        "stargazers_count": 12,
        "forks_count": 3,
        "open_issues_count": 4,
        "created_at": "2026-01-10T10:00:00Z",
        "updated_at": "2026-12-01T12:00:00Z",
        "pushed_at": "2026-12-04T09:00:00Z",
    }


def _sample_installation(
    inst_id: int,
    login: str,
    account_id: int,
    account_type: str = "User",
    selection: str = "selected",
    suspended_at: str | None = None,
) -> dict:
    return {
        "id": inst_id,
        "account": {
            "id": account_id,
            "login": login,
            "type": account_type,
            "avatar_url": f"https://avatars.githubusercontent.com/u/{account_id}",
        },
        "html_url": f"https://github.com/settings/installations/{inst_id}",
        "repository_selection": selection,
        "permissions": {"metadata": "read", "issues": "read", "pull_requests": "read"},
        "suspended_at": suspended_at,
    }


class MockGitHubRouter:
    """Routes mocked GitHub REST requests keyed cleanly by Bearer token & URL/page."""

    def __init__(self) -> None:
        self.handler = None

    def transport(self) -> httpx.MockTransport:
        def _dispatch(request: httpx.Request) -> httpx.Response:
            assert self.handler is not None
            return self.handler(request)

        return httpx.MockTransport(_dispatch)


class FakeOAuthRefreshClient:
    """Minimal mock OAuth client verifying token refresh integration during discovery."""

    def __init__(self) -> None:
        self.refresh_calls: list[str] = []
        self.new_access_token = "ghu_fresh_after_refresh"

    def refresh_access_token(self, *, refresh_token: str) -> GitHubTokenBundle:
        self.refresh_calls.append(refresh_token)
        return GitHubTokenBundle(
            access_token=self.new_access_token,
            token_type="bearer",
            scope="offline_access",
            refresh_token="ghr_rotated_new_token",
            access_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=8),
            refresh_token_expires_at=datetime.now(timezone.utc) + timedelta(days=180),
        )


@pytest.fixture
def docker_db_session():
    get_settings.cache_clear()
    base_settings = get_settings()
    if not base_settings.DB_PASSWORD:
        pytest.skip("DB_PASSWORD not configured; skipping PostgreSQL Phase 3.3 tests.")

    docker_url = URL.create(
        drivername="postgresql+psycopg",
        username=base_settings.DB_USER,
        password=base_settings.DB_PASSWORD,
        host="localhost",
        port=int(os.getenv("DOCKER_DB_PORT", "5433")),
        database=base_settings.DB_NAME,
    )
    engine = create_engine(docker_url, future=True)
    try:
        with engine.connect() as conn:
            outer_tx = conn.begin()
            try:
                ver = conn.execute(text("SELECT version()")).scalar_one()
                if "PostgreSQL 16." not in ver:
                    pytest.skip("Docker PostgreSQL 16 container not reachable on port 5433.")
                session = Session(bind=conn, join_transaction_mode="create_savepoint")
                try:
                    yield session
                finally:
                    session.close()
            finally:
                outer_tx.rollback()
    finally:
        engine.dispose()
        get_settings.cache_clear()


@pytest.fixture
def repo_test_env(docker_db_session):
    settings = _build_test_settings()
    mock_router = MockGitHubRouter()
    mock_http_client = httpx.Client(transport=mock_router.transport(), timeout=5.0)
    fake_oauth = FakeOAuthRefreshClient()
    app = create_app()

    def override_db():
        yield docker_db_session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_github_oauth_client] = lambda: fake_oauth
    app.dependency_overrides[get_github_repository_client] = lambda: GitHubRepositoryClient(
        settings=settings,
        http_client=mock_http_client,
    )

    with TestClient(app) as client:
        yield client, docker_db_session, settings, mock_router, fake_oauth

    mock_http_client.close()
    app.dependency_overrides.clear()


def _create_user_with_github(
    db: Session,
    settings: Settings,
    *,
    prefix: str,
    github_user_id: int,
    login: str,
    access_token: str,
    expires_delta: timedelta = timedelta(hours=8),
) -> User:
    user = User(
        name=f"User {prefix}",
        email=f"{prefix}_{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("StrongPass!2026"),
        status="active",
    )
    db.add(user)
    db.flush()

    gh_account = GitHubAccount(
        github_user_id=github_user_id,
        login=login,
        html_url=f"https://github.com/{login}",
        account_type="User",
    )
    db.add(gh_account)
    db.flush()

    cipher = VersionedTokenCipher.from_settings(settings)
    enc_acc = cipher.encrypt(access_token)
    enc_ref = cipher.encrypt(f"ghr_{prefix}_refresh", key_version=enc_acc.key_version)
    db.add(
        GitHubConnection(
            user_id=user.id,
            github_account_id=gh_account.id,
            encrypted_access_token=enc_acc.ciphertext,
            encrypted_refresh_token=enc_ref.ciphertext,
            access_token_expires_at=datetime.now(timezone.utc) + expires_delta,
            refresh_token_expires_at=datetime.now(timezone.utc) + timedelta(days=180),
            encryption_key_version=enc_acc.key_version,
            status="active",
        )
    )
    db.flush()
    return user


def _login_as(client: TestClient, user: User, settings: Settings) -> dict[str, str]:
    jwt_token = create_access_token(subject=user.id, settings=settings)
    client.cookies.set(settings.AUTH_COOKIE_NAME, jwt_token)
    csrf = generate_csrf_token()
    client.cookies.set(settings.CSRF_COOKIE_NAME, csrf)
    return {"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN}


# ==============================================================================
# A. Installation Discovery Tests
# ==============================================================================


def test_unauthenticated_discovery_and_repository_routes_rejected(repo_test_env):
    client, _, settings, _, _ = repo_test_env
    csrf = generate_csrf_token()
    client.cookies.set(settings.CSRF_COOKIE_NAME, csrf)
    headers = {"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN}

    assert client.get("/api/v1/integrations/github/installations").status_code == 401
    assert client.get("/api/v1/integrations/github/installations/11/repositories").status_code == 401
    assert (
        client.post(
            "/api/v1/repositories/connect",
            json={"github_installation_id": 11, "github_repo_ids": [101]},
            headers=headers,
        ).status_code
        == 401
    )
    assert client.get("/api/v1/repositories").status_code == 401
    assert client.get(f"/api/v1/repositories/{uuid.uuid4()}").status_code == 401
    assert client.delete(f"/api/v1/repositories/{uuid.uuid4()}/disconnect", headers=headers).status_code == 401


def test_installation_discovery_pagination_empty_suspended_and_missing_connection(repo_test_env):
    client, db, settings, mock_router, _ = repo_test_env

    # 1. Missing GitHub connection -> 412
    no_gh_user = User(
        name="No GitHub",
        email=f"nogh_{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("StrongPass!2026"),
        status="active",
    )
    db.add(no_gh_user)
    db.flush()
    _login_as(client, no_gh_user, settings)
    assert client.get("/api/v1/integrations/github/installations").status_code == 412

    # 2. User with empty installations -> installed=False + install_url
    user = _create_user_with_github(
        db,
        settings,
        prefix="inst",
        github_user_id=5001,
        login="inst-user",
        access_token="ghu_inst_token",
    )
    _login_as(client, user, settings)

    mode = {"case": "empty"}

    def handler(request: httpx.Request) -> httpx.Response:
        if mode["case"] == "empty" and request.url.path == "/user/installations":
            return httpx.Response(200, json={"total_count": 0, "installations": []})
        if mode["case"] == "paginated" and request.url.path == "/user/installations":
            page = request.url.params.get("page", "1")
            if page == "2":
                return httpx.Response(
                    200,
                    json={
                        "total_count": 2,
                        "installations": [
                            _sample_installation(2002, "acme-org", 8002, account_type="Organization", selection="all")
                        ],
                    },
                )
            return httpx.Response(
                200,
                headers={"Link": '<https://api.github.com/user/installations?page=2&per_page=100>; rel="next"'},
                json={
                    "total_count": 2,
                    "installations": [
                        _sample_installation(2001, "inst-user", 5001, account_type="User", selection="selected")
                    ],
                },
            )
        if mode["case"] == "suspended" and request.url.path == "/user/installations":
            return httpx.Response(
                200,
                json={
                    "total_count": 1,
                    "installations": [
                        _sample_installation(
                            2009,
                            "suspended-org",
                            8009,
                            account_type="Organization",
                            suspended_at="2026-12-01T00:00:00Z",
                        )
                    ],
                },
            )
        return httpx.Response(404, json={"message": "Not Found"})

    mock_router.handler = handler

    empty_resp = client.get("/api/v1/integrations/github/installations")
    assert empty_resp.status_code == 200
    assert empty_resp.json()["installed"] is False
    assert empty_resp.json()["installations"] == []
    assert empty_resp.json()["install_url"] == "https://github.com/apps/ispa-test-app/installations/new"

    # 3. Multiple installations across 2 pages
    mode["case"] = "paginated"
    multi_resp = client.get("/api/v1/integrations/github/installations")
    assert multi_resp.status_code == 200
    data = multi_resp.json()
    assert data["installed"] is True
    assert data["total_count"] == 2
    assert [i["github_installation_id"] for i in data["installations"]] == [2001, 2002]
    assert data["installations"][1]["account_type"] == "Organization"
    assert data["installations"][1]["repository_selection"] == "all"

    # 4. Suspended installation rejects repository discovery with 403
    mode["case"] = "suspended"
    susp_list = client.get("/api/v1/integrations/github/installations")
    assert susp_list.json()["installations"][0]["status"] == "suspended"
    susp_repos = client.get("/api/v1/integrations/github/installations/2009/repositories")
    assert susp_repos.status_code == 403


def test_expired_token_refresh_rate_limit_and_api_failure_handling(repo_test_env):
    client, db, settings, mock_router, fake_oauth = repo_test_env
    user = _create_user_with_github(
        db,
        settings,
        prefix="exp",
        github_user_id=5010,
        login="exp-user",
        access_token="ghu_expired_access",
        expires_delta=timedelta(seconds=-30),
    )
    _login_as(client, user, settings)

    scenario = {"mode": "refresh_ok"}

    def handler(request: httpx.Request) -> httpx.Response:
        if scenario["mode"] == "refresh_ok":
            # Confirm GitHub received freshly refreshed token, not expired token
            assert request.headers["authorization"] == f"Bearer {fake_oauth.new_access_token}"
            return httpx.Response(
                200,
                json={"total_count": 1, "installations": [_sample_installation(3001, "exp-user", 5010)]},
            )
        if scenario["mode"] == "rate_limit":
            return httpx.Response(
                429,
                headers={"Retry-After": "45"},
                json={"message": "API rate limit exceeded"},
            )
        return httpx.Response(503, json={"message": "Service Unavailable"})

    mock_router.handler = handler

    refreshed_resp = client.get("/api/v1/integrations/github/installations")
    assert refreshed_resp.status_code == 200
    assert len(fake_oauth.refresh_calls) == 1

    scenario["mode"] = "rate_limit"
    rl_resp = client.get("/api/v1/integrations/github/installations")
    assert rl_resp.status_code == 429
    assert rl_resp.headers.get("retry-after") == "45"

    scenario["mode"] = "upstream_fail"
    fail_resp = client.get("/api/v1/integrations/github/installations")
    assert fail_resp.status_code == 502


# ==============================================================================
# B. Repository Discovery, Connection & Strict Per-User Access Isolation Tests
# ==============================================================================


def test_repository_discovery_pagination_visibility_updates_and_partial_failure(repo_test_env):
    client, db, settings, mock_router, _ = repo_test_env
    user = _create_user_with_github(
        db,
        settings,
        prefix="disc",
        github_user_id=5020,
        login="disc-user",
        access_token="ghu_disc_token",
    )
    _login_as(client, user, settings)

    state = {"phase": "page_initial"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/user/installations":
            return httpx.Response(
                200,
                json={"total_count": 1, "installations": [_sample_installation(4001, "disc-org", 8020, "Organization")]},
            )
        if request.url.path == "/user/installations/4001/repositories":
            page = request.url.params.get("page", "1")
            if state["phase"] == "partial_fail":
                return httpx.Response(500, json={"message": "Internal GitHub error"})
            if state["phase"] == "removed_repo":
                # Repo 102 removed from installation; Repo 101 metadata updated
                return httpx.Response(
                    200,
                    json={
                        "total_count": 1,
                        "repositories": [
                            _sample_repo(101, "public-core", "disc-org", 8020, "public", False, default_branch="develop", description="Updated desc")
                        ],
                    },
                )
            if page == "2":
                return httpx.Response(
                    200,
                    json={
                        "total_count": 3,
                        "repositories": [
                            _sample_repo(103, "internal-platform", "disc-org", 8020, "internal", True, archived=True),
                        ],
                    },
                )
            return httpx.Response(
                200,
                headers={"Link": '<https://api.github.com/user/installations/4001/repositories?page=2&per_page=2>; rel="next"'},
                json={
                    "total_count": 3,
                    "repositories": [
                        _sample_repo(101, "public-core", "disc-org", 8020, "public", False),
                        _sample_repo(102, "private-secrets", "disc-org", 8020, "private", True),
                    ],
                },
            )
        return httpx.Response(404, json={"message": "Not found"})

    mock_router.handler = handler

    p1 = client.get("/api/v1/integrations/github/installations/4001/repositories?page=1&per_page=2")
    assert p1.status_code == 200
    b1 = p1.json()
    assert b1["total_count"] == 3
    assert b1["has_next"] is True
    assert [r["visibility"] for r in b1["repositories"]] == ["public", "private"]
    # Discovery MUST NOT auto-connect repositories
    assert client.get("/api/v1/repositories").json()["total"] == 0

    p2 = client.get("/api/v1/integrations/github/installations/4001/repositories?page=2&per_page=2")
    assert p2.status_code == 200
    assert p2.json()["has_next"] is False
    assert p2.json()["repositories"][0]["visibility"] == "internal"
    assert p2.json()["repositories"][0]["is_archived"] is True

    # Metadata update + removed repository tracking without duplicating canonical repository rows
    state["phase"] = "removed_repo"
    upd = client.get("/api/v1/integrations/github/installations/4001/repositories?page=1&per_page=30")
    assert upd.status_code == 200
    assert upd.json()["repositories"][0]["default_branch"] == "develop"

    repo_101 = db.execute(select(Repository).where(Repository.github_repo_id == 101)).scalar_one()
    assert repo_101.description == "Updated desc"
    repo_102 = db.execute(select(Repository).where(Repository.github_repo_id == 102)).scalar_one()
    link_102 = db.execute(
        select(RepositoryInstallationRepository).where(
            RepositoryInstallationRepository.repository_id == repo_102.id
        )
    ).scalar_one()
    assert link_102.is_accessible is False

    # Partial failure leaves existing persisted records intact
    state["phase"] = "partial_fail"
    fail = client.get("/api/v1/integrations/github/installations/4001/repositories?page=1&per_page=30")
    assert fail.status_code == 502
    assert db.execute(select(Repository).where(Repository.github_repo_id == 101)).scalar_one().description == "Updated desc"


def test_repository_connection_dedup_disconnect_and_strict_two_user_isolation(repo_test_env):
    client, db, settings, mock_router, _ = repo_test_env

    user_a = _create_user_with_github(
        db,
        settings,
        prefix="alice",
        github_user_id=6001,
        login="alice-dev",
        access_token="ghu_alice_token",
    )
    user_b = _create_user_with_github(
        db,
        settings,
        prefix="bob",
        github_user_id=6002,
        login="bob-dev",
        access_token="ghu_bob_token",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization", "")
        if auth == "Bearer ghu_alice_token":
            if request.url.path == "/user/installations":
                return httpx.Response(
                    200,
                    json={
                        "total_count": 2,
                        "installations": [
                            _sample_installation(7001, "alice-dev", 6001, "User"),
                            _sample_installation(7000, "shared-org", 9000, "Organization"),
                        ],
                    },
                )
            if request.url.path == "/user/installations/7001/repositories":
                return httpx.Response(
                    200,
                    json={
                        "total_count": 2,
                        "repositories": [
                            _sample_repo(8801, "alice-private-vault", "alice-dev", 6001, "private", True),
                            _sample_repo(8802, "alice-public-cli", "alice-dev", 6001, "public", False),
                        ],
                    },
                )
            if request.url.path == "/user/installations/7000/repositories":
                return httpx.Response(
                    200,
                    json={
                        "total_count": 1,
                        "repositories": [
                            _sample_repo(8803, "shared-team-repo", "shared-org", 9000, "private", True),
                        ],
                    },
                )
        if auth == "Bearer ghu_bob_token":
            if request.url.path == "/user/installations":
                return httpx.Response(
                    200,
                    json={
                        "total_count": 2,
                        "installations": [
                            _sample_installation(7002, "bob-dev", 6002, "User"),
                            _sample_installation(7000, "shared-org", 9000, "Organization"),
                        ],
                    },
                )
            if request.url.path == "/user/installations/7002/repositories":
                return httpx.Response(
                    200,
                    json={
                        "total_count": 1,
                        "repositories": [
                            _sample_repo(8901, "bob-private-service", "bob-dev", 6002, "private", True),
                        ],
                    },
                )
            if request.url.path == "/user/installations/7000/repositories":
                return httpx.Response(
                    200,
                    json={
                        "total_count": 1,
                        "repositories": [
                            _sample_repo(8803, "shared-team-repo", "shared-org", 9000, "private", True),
                        ],
                    },
                )
        return httpx.Response(404, json={"message": "Not Found"})

    mock_router.handler = handler

    # --- Alice connects 2 private/public repos under installation 7001 + shared repo 8803 ---
    headers_a = _login_as(client, user_a, settings)
    conn_a = client.post(
        "/api/v1/repositories/connect",
        json={"github_installation_id": 7001, "github_repo_ids": [8801, 8802]},
        headers=headers_a,
    )
    assert conn_a.status_code == 201
    assert conn_a.json()["connected_count"] == 2

    # Duplicate connect is idempotent
    dup_a = client.post(
        "/api/v1/repositories/connect",
        json={"github_installation_id": 7001, "github_repo_ids": [8801, 8801]},
        headers=headers_a,
    )
    assert dup_a.status_code == 201
    assert dup_a.json()["connected_count"] == 0
    assert dup_a.json()["already_connected_count"] == 1

    # Connecting ungranted/inaccessible repository under installation fails closed (403)
    bad_repo_connect = client.post(
        "/api/v1/repositories/connect",
        json={"github_installation_id": 7001, "github_repo_ids": [8901]},
        headers=headers_a,
    )
    assert bad_repo_connect.status_code == 403

    # Alice also connects shared org repo 8803
    assert (
        client.post(
            "/api/v1/repositories/connect",
            json={"github_installation_id": 7000, "github_repo_ids": [8803]},
            headers=headers_a,
        ).status_code
        == 201
    )

    alice_list = client.get("/api/v1/repositories").json()
    assert alice_list["total"] == 3
    alice_repo_ids = {r["github_repo_id"]: r["id"] for r in alice_list["repositories"]}

    # --- Bob connects his own private repo (8901) + independently authorizes shared repo (8803) ---
    headers_b = _login_as(client, user_b, settings)

    # Bob CANNOT access Alice's installation (7001) -> 404
    assert client.get("/api/v1/integrations/github/installations/7001/repositories").status_code == 404
    assert (
        client.post(
            "/api/v1/repositories/connect",
            json={"github_installation_id": 7001, "github_repo_ids": [8801]},
            headers=headers_b,
        ).status_code
        == 404
    )

    # Bob connects his private repo (8901) and shared repo (8803)
    assert (
        client.post(
            "/api/v1/repositories/connect",
            json={"github_installation_id": 7002, "github_repo_ids": [8901]},
            headers=headers_b,
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/repositories/connect",
            json={"github_installation_id": 7000, "github_repo_ids": [8803]},
            headers=headers_b,
        ).status_code
        == 201
    )

    # Bob's list ONLY shows Bob's repos (8803, 8901), NEVER Alice's 8801 (private) or 8802 (public)
    bob_list = client.get("/api/v1/repositories").json()
    assert bob_list["total"] == 2
    bob_gh_ids = {r["github_repo_id"] for r in bob_list["repositories"]}
    assert bob_gh_ids == {8803, 8901}

    # Verify only ONE canonical Repository row exists in PostgreSQL for 8803, with 2 separate memberships
    shared_repo = db.execute(select(Repository).where(Repository.github_repo_id == 8803)).scalar_one()
    shared_memberships = db.execute(
        select(RepositoryMembership).where(RepositoryMembership.repository_id == shared_repo.id)
    ).scalars().all()
    assert len(shared_memberships) == 2

    # Bob CANNOT inspect Alice's private UUID (8801) OR public UUID (8802) OR GitHub numeric ID -> 404 / 422
    assert client.get(f"/api/v1/repositories/{alice_repo_ids[8801]}").status_code == 404
    assert client.get(f"/api/v1/repositories/{alice_repo_ids[8802]}").status_code == 404
    assert client.get("/api/v1/repositories/8801").status_code == 422

    # Bob CANNOT disconnect Alice's repository UUID -> 404, Alice stays connected
    assert (
        client.delete(
            f"/api/v1/repositories/{alice_repo_ids[8801]}/disconnect",
            headers=headers_b,
        ).status_code
        == 404
    )

    # Bob disconnects shared repo 8803 -> canonical repo 8803 & Alice's membership remain intact!
    disc_b = client.delete(
        f"/api/v1/repositories/{shared_repo.id}/disconnect",
        headers=headers_b,
    )
    assert disc_b.status_code == 200
    assert db.execute(select(Repository).where(Repository.github_repo_id == 8803)).scalar_one_or_none() is not None

    # Switch back to Alice -> Alice still sees all 3 repos including 8803!
    headers_a = _login_as(client, user_a, settings)
    assert client.get(f"/api/v1/repositories/{shared_repo.id}").status_code == 200
    assert client.get("/api/v1/repositories").json()["total"] == 3

    # Alice disconnects her solo private repo 8801 -> orphaned canonical repo cleaned up from DB
    disc_a_priv = client.delete(
        f"/api/v1/repositories/{alice_repo_ids[8801]}/disconnect",
        headers=headers_a,
    )
    assert disc_a_priv.status_code == 200
    assert db.execute(select(Repository).where(Repository.github_repo_id == 8801)).scalar_one_or_none() is None
