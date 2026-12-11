import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
import threading
import time
from urllib.parse import parse_qs, urlsplit
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from app.api.dependencies.github import get_github_oauth_client
from app.core.config import Settings, get_settings
from app.core.security.csrf import generate_csrf_token
from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.database.session import get_db
from app.integrations.github.crypto import VersionedTokenCipher
from app.integrations.github.oauth_client import (
    GitHubRefreshInvalidError,
    GitHubTokenBundle,
    GitHubUserIdentity,
    hash_oauth_state,
)
from app.main import create_app
from app.models.github import GitHubAccount, GitHubConnection, GitHubOAuthState
from app.models.user import User
from app.repositories.github_repository import GitHubRepository
from app.services.github_token_service import (
    GitHubReauthorizationRequiredError,
    GitHubTokenService,
)

TEST_JWT_SECRET = "phase-3-2-github-oauth-test-jwt-secret-32-bytes!"
TRUSTED_ORIGIN = "http://localhost:5173"
KEY_V1 = base64.urlsafe_b64encode(bytes([31] * 32)).decode("ascii")
KEY_V2 = base64.urlsafe_b64encode(bytes([42] * 32)).decode("ascii")


def _build_github_test_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "APP_ENV": "testing",
        "FRONTEND_URL": TRUSTED_ORIGIN,
        "BACKEND_URL": "http://localhost:8000",
        "JWT_SECRET": TEST_JWT_SECRET,
        "JWT_ALGORITHM": "HS256",
        "JWT_ACCESS_TOKEN_EXPIRE_MINUTES": 30,
        "AUTH_COOKIE_SECURE": False,
        "GITHUB_APP_CLIENT_ID": "Iv1.testclientid123",
        "GITHUB_APP_CLIENT_SECRET": "test-github-client-secret-value",
        "GITHUB_APP_ID": "987654",
        "GITHUB_APP_CALLBACK_URL": "http://localhost:8000/api/v1/integrations/github/callback",
        "GITHUB_TOKEN_ENCRYPTION_KEYS": f"v1={KEY_V1},v2={KEY_V2}",
        "GITHUB_TOKEN_ACTIVE_KEY_VERSION": "v1",
        "GITHUB_APP_FRONTEND_SUCCESS_URL": "http://localhost:5173/repositories?github=connected",
        "GITHUB_APP_FRONTEND_FAILURE_URL": "http://localhost:5173/repositories?github=error",
        "GITHUB_OAUTH_STATE_EXPIRE_MINUTES": 10,
        "GITHUB_TOKEN_REFRESH_LEEWAY_SECONDS": 300,
    }
    defaults.update(overrides)
    return Settings(**defaults)


class FakeGitHubOAuthClient:
    """In-memory mock replacing live GitHub HTTP calls in tests."""

    def __init__(self) -> None:
        self.exchange_calls: list[dict] = []
        self.refresh_calls: list[str] = []
        self.revoked_tokens: list[str] = []
        self.identity = GitHubUserIdentity(
            github_user_id=777001,
            login="octo-architect",
            display_name="Octo Architect",
            avatar_url="https://avatars.githubusercontent.com/u/777001",
            html_url="https://github.com/octo-architect",
            account_type="User",
        )
        self.next_token_bundle = GitHubTokenBundle(
            access_token="ghu_initial_access_token_abc123",
            token_type="bearer",
            scope="offline_access",
            refresh_token="ghr_initial_refresh_token_xyz789",
            access_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=8),
            refresh_token_expires_at=datetime.now(timezone.utc) + timedelta(days=180),
        )
        self.next_refresh_bundle: GitHubTokenBundle | None = None
        self.refresh_error: Exception | None = None
        self.refresh_delay_seconds: float = 0.0
        self.lock = threading.Lock()

    def exchange_code(self, *, code: str, code_verifier: str) -> GitHubTokenBundle:
        self.exchange_calls.append({"code": code, "code_verifier": code_verifier})
        return self.next_token_bundle

    def get_authenticated_user(self, *, access_token: str) -> GitHubUserIdentity:
        return self.identity

    def refresh_access_token(self, *, refresh_token: str) -> GitHubTokenBundle:
        if self.refresh_delay_seconds > 0:
            time.sleep(self.refresh_delay_seconds)
        with self.lock:
            self.refresh_calls.append(refresh_token)
            if self.refresh_error is not None:
                raise self.refresh_error
            if self.next_refresh_bundle is not None:
                return self.next_refresh_bundle
            return GitHubTokenBundle(
                access_token="ghu_rotated_access_token_456",
                token_type="bearer",
                scope="offline_access",
                refresh_token="ghr_rotated_refresh_token_999",
                access_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=8),
                refresh_token_expires_at=datetime.now(timezone.utc) + timedelta(days=180),
            )

    def revoke_user_token(self, *, access_token: str) -> bool:
        self.revoked_tokens.append(access_token)
        return True


def _get_docker_postgres_url() -> URL | None:
    get_settings.cache_clear()
    base_settings = get_settings()
    if not base_settings.DB_PASSWORD:
        return None
    return URL.create(
        drivername="postgresql+psycopg",
        username=base_settings.DB_USER,
        password=base_settings.DB_PASSWORD,
        host="localhost",
        port=int(os.getenv("DOCKER_DB_PORT", "5433")),
        database=base_settings.DB_NAME,
    )


@pytest.fixture
def docker_db_session():
    docker_url = _get_docker_postgres_url()
    if docker_url is None:
        pytest.skip("DB_PASSWORD not configured; skipping PostgreSQL GitHub OAuth tests.")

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
def github_client_env(docker_db_session):
    test_settings = _build_github_test_settings()
    fake_github = FakeGitHubOAuthClient()
    app = create_app()

    def override_db():
        yield docker_db_session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_github_oauth_client] = lambda: fake_github

    with TestClient(app) as client:
        yield client, docker_db_session, test_settings, fake_github

    app.dependency_overrides.clear()


def _create_user_and_login(
    client: TestClient,
    db: Session,
    settings: Settings,
    *,
    email_prefix: str = "ghuser",
) -> User:
    user = User(
        name=f"User {email_prefix}",
        email=f"{email_prefix}_{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("StrongPassword!2026"),
        status="active",
    )
    db.add(user)
    db.flush()
    jwt_token = create_access_token(subject=user.id, settings=settings)
    client.cookies.set(settings.AUTH_COOKIE_NAME, jwt_token)
    return user


def _csrf_headers(client: TestClient, settings: Settings) -> dict[str, str]:
    csrf = generate_csrf_token()
    client.cookies.set(settings.CSRF_COOKIE_NAME, csrf)
    return {"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN}


def test_unauthenticated_github_endpoints_rejected(github_client_env):
    client, _, settings, _ = github_client_env

    assert client.get("/api/v1/integrations/github/connect", follow_redirects=False).status_code == 401
    assert (
        client.get(
            "/api/v1/integrations/github/callback?code=abc&state=xyz",
            follow_redirects=False,
        ).status_code
        == 401
    )
    assert client.get("/api/v1/integrations/github/status").status_code == 401
    assert (
        client.delete(
            "/api/v1/integrations/github/disconnect",
            headers=_csrf_headers(client, settings),
        ).status_code
        == 401
    )


def test_connect_and_successful_callback_pkce_identity_and_encrypted_storage(github_client_env):
    client, db, settings, fake_github = github_client_env
    user = _create_user_and_login(client, db, settings)

    # 1. Start authorization
    start_resp = client.get("/api/v1/integrations/github/connect", follow_redirects=False)
    assert start_resp.status_code == 302
    assert start_resp.headers.get("cache-control") == "no-store"

    location = start_resp.headers["location"]
    parsed = urlsplit(location)
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == settings.GITHUB_OAUTH_AUTHORIZE_URL
    query = parse_qs(parsed.query)
    assert query["client_id"] == [settings.GITHUB_APP_CLIENT_ID]
    assert query["redirect_uri"] == [settings.GITHUB_APP_CALLBACK_URL]
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == ["offline_access"]
    raw_state = query["state"][0]

    # Only SHA-256 hash of state and encrypted PKCE verifier are persisted
    state_row = db.execute(
        select(GitHubOAuthState).where(GitHubOAuthState.user_id == user.id)
    ).scalar_one()
    assert state_row.state_hash == hash_oauth_state(raw_state)
    assert state_row.state_hash != raw_state
    assert state_row.consumed_at is None

    # 2. Handle callback
    cb_resp = client.get(
        f"/api/v1/integrations/github/callback?code=oauth_code_123&state={raw_state}",
        follow_redirects=False,
    )
    assert cb_resp.status_code == 302
    assert cb_resp.headers["location"] == settings.GITHUB_APP_FRONTEND_SUCCESS_URL
    assert "access_token" not in cb_resp.headers["location"]
    assert "refresh_token" not in cb_resp.headers["location"]

    # PKCE verifier sent to GitHub exchange endpoint
    assert len(fake_github.exchange_calls) == 1
    assert fake_github.exchange_calls[0]["code"] == "oauth_code_123"
    assert len(fake_github.exchange_calls[0]["code_verifier"]) >= 43

    # State is now single-use consumed
    db.refresh(state_row)
    assert state_row.consumed_at is not None

    # Reusing the same state fails closed
    replay_resp = client.get(
        f"/api/v1/integrations/github/callback?code=oauth_code_123&state={raw_state}",
        follow_redirects=False,
    )
    assert replay_resp.status_code == 400

    # GitHub identity and encrypted tokens persisted cleanly
    account = db.execute(
        select(GitHubAccount).where(GitHubAccount.github_user_id == 777001)
    ).scalar_one()
    assert account.login == "octo-architect"

    conn = db.execute(
        select(GitHubConnection).where(GitHubConnection.user_id == user.id)
    ).scalar_one()
    assert conn.status == "active"
    assert conn.encryption_key_version == "v1"
    assert conn.encrypted_access_token != fake_github.next_token_bundle.access_token
    assert conn.encrypted_refresh_token != fake_github.next_token_bundle.refresh_token

    cipher = VersionedTokenCipher.from_settings(settings)
    assert cipher.decrypt(conn.encrypted_access_token, conn.encryption_key_version) == "ghu_initial_access_token_abc123"
    assert cipher.decrypt(conn.encrypted_refresh_token, conn.encryption_key_version) == "ghr_initial_refresh_token_xyz789"

    # Status endpoint returns safe metadata without exposing secrets/tokens
    status_resp = client.get("/api/v1/integrations/github/status")
    assert status_resp.status_code == 200
    body = status_resp.json()
    assert body["connected"] is True
    assert body["status"] == "active"
    assert body["reauthorization_required"] is False
    assert body["account"]["github_user_id"] == 777001
    assert body["account"]["login"] == "octo-architect"
    serialized = str(body)
    assert "ghu_" not in serialized
    assert "ghr_" not in serialized
    assert settings.GITHUB_APP_CLIENT_SECRET not in serialized


def test_callback_rejects_invalid_expired_missing_code_and_denial(github_client_env):
    client, db, settings, fake_github = github_client_env
    user = _create_user_and_login(client, db, settings)

    # Invalid state
    bad_state = client.get(
        "/api/v1/integrations/github/callback?code=abc&state=nonexistent_state",
        follow_redirects=False,
    )
    assert bad_state.status_code == 400

    # Expired state
    cipher = VersionedTokenCipher.from_settings(settings)
    enc_ver = cipher.encrypt("verifier_secret_value_for_expired_test_1234567890")
    expired_raw = "expired_state_value"
    db.add(
        GitHubOAuthState(
            user_id=user.id,
            state_hash=hash_oauth_state(expired_raw),
            pkce_verifier_encrypted=enc_ver.ciphertext,
            encryption_key_version=enc_ver.key_version,
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
    )
    db.flush()

    exp_resp = client.get(
        f"/api/v1/integrations/github/callback?code=abc&state={expired_raw}",
        follow_redirects=False,
    )
    assert exp_resp.status_code == 400

    # Invalid callback (missing code & no error param) with valid state
    start = client.get("/api/v1/integrations/github/connect", follow_redirects=False)
    valid_state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    missing_code = client.get(
        f"/api/v1/integrations/github/callback?state={valid_state}",
        follow_redirects=False,
    )
    assert missing_code.status_code == 400

    # Provider authorization denial with valid state redirects safely without exchanging tokens
    start2 = client.get("/api/v1/integrations/github/connect", follow_redirects=False)
    deny_state = parse_qs(urlsplit(start2.headers["location"]).query)["state"][0]
    deny_resp = client.get(
        f"/api/v1/integrations/github/callback?error=access_denied&state={deny_state}",
        follow_redirects=False,
    )
    assert deny_resp.status_code == 302
    assert "reason=access_denied" in deny_resp.headers["location"]
    assert len(fake_github.exchange_calls) == 0


def test_cross_user_state_binding_and_account_hijack_prevention(github_client_env):
    client, db, settings, _ = github_client_env

    # User A initiates authorization
    user_a = _create_user_and_login(client, db, settings, email_prefix="usera")
    start_a = client.get("/api/v1/integrations/github/connect", follow_redirects=False)
    state_a = parse_qs(urlsplit(start_a.headers["location"]).query)["state"][0]

    # User B logs in and attempts to use User A's OAuth state -> 403
    user_b = _create_user_and_login(client, db, settings, email_prefix="userb")
    cross_state = client.get(
        f"/api/v1/integrations/github/callback?code=code_x&state={state_a}",
        follow_redirects=False,
    )
    assert cross_state.status_code == 403

    # Log back in as User A and finish connecting GitHub account 777001
    client.cookies.set(settings.AUTH_COOKIE_NAME, create_access_token(subject=user_a.id, settings=settings))
    done_a = client.get(
        f"/api/v1/integrations/github/callback?code=code_a&state={state_a}",
        follow_redirects=False,
    )
    assert done_a.status_code == 302

    # User B initiates their own flow, but GitHub returns the same github_user_id (777001) -> 409 Conflict
    client.cookies.set(settings.AUTH_COOKIE_NAME, create_access_token(subject=user_b.id, settings=settings))
    start_b = client.get("/api/v1/integrations/github/connect", follow_redirects=False)
    state_b = parse_qs(urlsplit(start_b.headers["location"]).query)["state"][0]
    hijack_resp = client.get(
        f"/api/v1/integrations/github/callback?code=code_b&state={state_b}",
        follow_redirects=False,
    )
    assert hijack_resp.status_code == 409

    # User B status shows disconnected and User B disconnect does not touch User A
    assert client.get("/api/v1/integrations/github/status").json()["connected"] is False
    disc_b = client.delete(
        "/api/v1/integrations/github/disconnect",
        headers=_csrf_headers(client, settings),
    )
    assert disc_b.status_code == 200

    client.cookies.set(settings.AUTH_COOKIE_NAME, create_access_token(subject=user_a.id, settings=settings))
    assert client.get("/api/v1/integrations/github/status").json()["connected"] is True


def test_disconnect_revokes_and_clears_credentials_and_pending_states(github_client_env):
    client, db, settings, fake_github = github_client_env
    user = _create_user_and_login(client, db, settings)

    # Complete connection
    start = client.get("/api/v1/integrations/github/connect", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    assert client.get(
        f"/api/v1/integrations/github/callback?code=code_dc&state={state}",
        follow_redirects=False,
    ).status_code == 302

    # Also leave a pending unconsumed state for the user
    assert client.get("/api/v1/integrations/github/connect", follow_redirects=False).status_code == 302

    # CSRF is enforced on DELETE disconnect
    no_csrf = client.delete(
        "/api/v1/integrations/github/disconnect",
        headers={"Origin": TRUSTED_ORIGIN},
    )
    assert no_csrf.status_code == 403

    disc = client.delete(
        "/api/v1/integrations/github/disconnect",
        headers=_csrf_headers(client, settings),
    )
    assert disc.status_code == 200
    payload = disc.json()
    assert payload["connected"] is False
    assert payload["status"] == "disconnected"
    assert payload["provider_revoked"] is True
    assert fake_github.revoked_tokens == ["ghu_initial_access_token_abc123"]

    conn = db.execute(select(GitHubConnection).where(GitHubConnection.user_id == user.id)).scalar_one()
    assert conn.status == "disconnected"
    assert conn.encrypted_access_token is None
    assert conn.encrypted_refresh_token is None

    pending_states = db.execute(
        select(GitHubOAuthState).where(GitHubOAuthState.user_id == user.id)
    ).scalars().all()
    assert pending_states == []

    # Re-connecting the same user afterward works cleanly
    start_re = client.get("/api/v1/integrations/github/connect", follow_redirects=False)
    state_re = parse_qs(urlsplit(start_re.headers["location"]).query)["state"][0]
    assert client.get(
        f"/api/v1/integrations/github/callback?code=code_re&state={state_re}",
        follow_redirects=False,
    ).status_code == 302
    assert client.get("/api/v1/integrations/github/status").json()["connected"] is True


def test_token_refresh_rotation_and_expired_refresh_token_handling(github_client_env):
    client, db, settings, fake_github = github_client_env
    user = _create_user_and_login(client, db, settings)

    # Connect user
    start = client.get("/api/v1/integrations/github/connect", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    assert client.get(
        f"/api/v1/integrations/github/callback?code=code_rf&state={state}",
        follow_redirects=False,
    ).status_code == 302

    # Force access token near expiry within leeway
    conn = db.execute(select(GitHubConnection).where(GitHubConnection.user_id == user.id)).scalar_one()
    conn.access_token_expires_at = datetime.now(timezone.utc) + timedelta(seconds=60)
    db.flush()

    token_service = GitHubTokenService(
        db=db,
        repository=GitHubRepository(db),
        oauth_client=fake_github,
        settings=settings,
    )

    new_token = token_service.get_valid_access_token(user.id)
    assert new_token == "ghu_rotated_access_token_456"
    assert fake_github.refresh_calls == ["ghr_initial_refresh_token_xyz789"]

    db.refresh(conn)
    cipher = VersionedTokenCipher.from_settings(settings)
    assert cipher.decrypt(conn.encrypted_refresh_token, conn.encryption_key_version) == "ghr_rotated_refresh_token_999"
    assert conn.last_refreshed_at is not None

    # Next: simulate invalid/revoked refresh token -> marks reauth_required and blocks repeat calls
    conn.access_token_expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
    db.flush()
    fake_github.refresh_error = GitHubRefreshInvalidError()

    with pytest.raises(GitHubReauthorizationRequiredError):
        token_service.get_valid_access_token(user.id)

    db.refresh(conn)
    assert conn.status == "reauth_required"
    assert conn.encrypted_refresh_token is None
    assert conn.last_error_code == "REFRESH_TOKEN_INVALID"

    # Subsequent calls do NOT hit GitHub refresh endpoint again
    calls_before = len(fake_github.refresh_calls)
    with pytest.raises(GitHubReauthorizationRequiredError):
        token_service.get_valid_access_token(user.id)
    assert len(fake_github.refresh_calls) == calls_before

    # Status reports reauthorization_required=True cleanly
    status_body = client.get("/api/v1/integrations/github/status").json()
    assert status_body["connected"] is False
    assert status_body["status"] == "reauth_required"
    assert status_body["reauthorization_required"] is True


def test_local_expired_refresh_token_and_db_key_rotation(github_client_env):
    client, db, settings, fake_github = github_client_env
    user = _create_user_and_login(client, db, settings, email_prefix="rot")

    start = client.get("/api/v1/integrations/github/connect", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    assert client.get(
        f"/api/v1/integrations/github/callback?code=code_rot&state={state}",
        follow_redirects=False,
    ).status_code == 302

    conn = db.execute(select(GitHubConnection).where(GitHubConnection.user_id == user.id)).scalar_one()
    assert conn.encryption_key_version == "v1"

    # Rotate active key version from v1 -> v2 on persisted DB rows
    rotated_settings = _build_github_test_settings(GITHUB_TOKEN_ACTIVE_KEY_VERSION="v2")
    rot_service = GitHubTokenService(
        db=db,
        repository=GitHubRepository(db),
        oauth_client=fake_github,
        settings=rotated_settings,
    )
    assert rot_service.rotate_encryption_keys(user_id=user.id) == 1
    db.refresh(conn)
    assert conn.encryption_key_version == "v2"
    assert rot_service.get_valid_access_token(user.id) == "ghu_initial_access_token_abc123"

    # Force both access and refresh tokens expired locally -> fails closed without calling GitHub
    conn.access_token_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    conn.refresh_token_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db.flush()

    calls_before = len(fake_github.refresh_calls)
    with pytest.raises(GitHubReauthorizationRequiredError):
        rot_service.get_valid_access_token(user.id)
    assert len(fake_github.refresh_calls) == calls_before
    db.refresh(conn)
    assert conn.status == "reauth_required"
    assert conn.last_error_code == "REFRESH_TOKEN_EXPIRED"


def test_concurrent_token_refresh_protection_with_postgres_row_locks():
    docker_url = _get_docker_postgres_url()
    if docker_url is None:
        pytest.skip("DB_PASSWORD not configured; skipping concurrent PostgreSQL lock test.")

    engine = create_engine(docker_url, future=True)
    SessionMaker = sessionmaker(bind=engine, autocommit=False, autoflush=False, class_=Session)
    settings = _build_github_test_settings()
    cipher = VersionedTokenCipher.from_settings(settings)

    test_user_id = uuid.uuid4()
    test_account_id = uuid.uuid4()
    test_conn_id = uuid.uuid4()
    fake_github = FakeGitHubOAuthClient()
    fake_github.refresh_delay_seconds = 0.25

    with SessionMaker() as setup_db:
        try:
            ver = setup_db.execute(text("SELECT version()")).scalar_one()
            if "PostgreSQL 16." not in ver:
                pytest.skip("Docker PostgreSQL 16 not available on 5433.")
        except Exception:
            pytest.skip("Docker PostgreSQL not reachable on 5433.")

        setup_db.add(
            User(
                id=test_user_id,
                name="Concurrent Refresh Tester",
                email=f"concurrent_{uuid.uuid4().hex[:8]}@example.com",
                password_hash=hash_password("ConcurrentPass!2026"),
                status="active",
            )
        )
        setup_db.add(
            GitHubAccount(
                id=test_account_id,
                github_user_id=900000000 + (uuid.uuid4().int % 100000),
                login=f"concurrent_{uuid.uuid4().hex[:6]}",
                html_url="https://github.com/concurrent",
                account_type="User",
            )
        )
        setup_db.flush()

        enc_acc = cipher.encrypt("ghu_stale_token")
        enc_ref = cipher.encrypt("ghr_concurrent_refresh_token", key_version=enc_acc.key_version)
        setup_db.add(
            GitHubConnection(
                id=test_conn_id,
                user_id=test_user_id,
                github_account_id=test_account_id,
                encrypted_access_token=enc_acc.ciphertext,
                encrypted_refresh_token=enc_ref.ciphertext,
                access_token_expires_at=datetime.now(timezone.utc) - timedelta(seconds=30),
                refresh_token_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
                encryption_key_version=enc_acc.key_version,
                status="active",
            )
        )
        setup_db.commit()

    try:
        barrier = threading.Barrier(2)

        def worker() -> str:
            with SessionMaker() as db_sess:
                service = GitHubTokenService(
                    db=db_sess,
                    repository=GitHubRepository(db_sess),
                    oauth_client=fake_github,
                    settings=settings,
                    cipher=cipher,
                )
                barrier.wait(timeout=5)
                return service.get_valid_access_token(test_user_id)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker), pool.submit(worker)]
            results = [f.result(timeout=10) for f in futures]

        assert results == ["ghu_rotated_access_token_456", "ghu_rotated_access_token_456"]
        # Row lock + post-lock expiry recheck prevented duplicate GitHub refresh calls
        assert len(fake_github.refresh_calls) == 1
    finally:
        with SessionMaker() as cleanup_db:
            user_row = cleanup_db.get(User, test_user_id)
            if user_row is not None:
                cleanup_db.delete(user_row)
                cleanup_db.flush()
            acc_row = cleanup_db.get(GitHubAccount, test_account_id)
            if acc_row is not None:
                cleanup_db.delete(acc_row)
            cleanup_db.commit()
        engine.dispose()
        get_settings.cache_clear()
