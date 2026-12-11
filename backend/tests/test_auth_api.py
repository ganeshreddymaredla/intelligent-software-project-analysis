import os
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rate_limit import reset_rate_limiter
from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.database.session import get_db
from app.main import create_app
from app.models.user import User

TEST_JWT_SECRET = "phase-2-3-auth-api-test-secret-minimum-32-bytes!"
TRUSTED_ORIGIN = "http://localhost:5173"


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
        "AUTH_RATE_LIMIT_LOGIN_MAX_REQUESTS": 20,
        "AUTH_RATE_LIMIT_REGISTER_MAX_REQUESTS": 20,
    }
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.fixture
def docker_db_session():
    """Provide an isolated savepoint-backed session on Docker PostgreSQL that always rolls back."""
    get_settings.cache_clear()
    base_settings = get_settings()
    if not base_settings.DB_PASSWORD:
        pytest.skip("DB_PASSWORD not configured; skipping PostgreSQL auth API integration test.")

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
def auth_client(docker_db_session):
    """Create a FastAPI TestClient wired to the rolled-back Docker DB session and test settings."""
    reset_rate_limiter()
    test_settings = _build_test_settings()
    app = create_app()

    def override_get_db():
        yield docker_db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    with TestClient(app) as client:
        yield client, docker_db_session, test_settings

    app.dependency_overrides.clear()
    reset_rate_limiter()


def _bootstrap_csrf(client: TestClient) -> str:
    resp = client.get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    token = resp.json()["csrf_token"]
    assert token
    assert client.cookies.get("csrf_token") == token
    assert client.cookies.get("access_token") is None
    return token


# ==============================================================================
# A. Registration Tests
# ==============================================================================


def test_register_success_sets_httponly_cookie_and_hashes_password(auth_client):
    client, db, _ = auth_client
    csrf = _bootstrap_csrf(client)
    email = f"NewUser_{uuid.uuid4().hex[:8]}@Example.COM"
    raw_password = "Strong-Password!2026"

    resp = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Ada Lovelace",
            "email": email,
            "password": raw_password,
            "confirm_password": raw_password,
        },
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )

    assert resp.status_code == 201
    assert resp.headers.get("cache-control") == "no-store"
    body = resp.json()
    assert body["message"] == "Registration successful."
    assert body["user"]["email"] == email.lower()
    assert body["user"]["name"] == "Ada Lovelace"
    assert body["user"]["status"] == "active"
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]
    assert "access_token" not in body
    assert "token" not in body

    set_cookie_header = resp.headers.get("set-cookie", "").lower()
    assert "access_token=" in set_cookie_header
    assert "httponly" in set_cookie_header
    assert "path=/api/v1" in set_cookie_header

    db_user = db.execute(select(User).where(User.email == email.lower())).scalar_one()
    assert db_user.password_hash != raw_password
    assert db_user.password_hash.startswith("$argon2id$")
    assert db_user.status == "active"


def test_register_duplicate_email_case_insensitive_returns_409(auth_client):
    client, _, _ = auth_client
    csrf = _bootstrap_csrf(client)
    base_email = f"dup_{uuid.uuid4().hex[:8]}@example.com"

    first = client.post(
        "/api/v1/auth/register",
        json={
            "name": "First User",
            "email": base_email,
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )
    assert first.status_code == 201

    second = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Second User",
            "email": base_email.upper(),
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )
    assert second.status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {
            "name": "Mismatch User",
            "email": "mismatch@example.com",
            "password": "Password123!",
            "confirm_password": "DifferentPassword123!",
        },
        {
            "name": "Invalid Email",
            "email": "not-an-email",
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
        {
            "name": "   ",
            "email": "emptyname@example.com",
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
        {
            "name": "Short Password",
            "email": "shortpw@example.com",
            "password": "short",
            "confirm_password": "short",
        },
    ],
)
def test_register_invalid_payloads_rejected_with_422(auth_client, payload):
    client, _, _ = auth_client
    csrf = _bootstrap_csrf(client)
    resp = client.post(
        "/api/v1/auth/register",
        json=payload,
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )
    assert resp.status_code == 422


# ==============================================================================
# B. Login Tests
# ==============================================================================


def test_login_success_updates_last_login_and_sets_cookie(auth_client):
    client, db, _ = auth_client
    csrf = _bootstrap_csrf(client)
    email = f"login_{uuid.uuid4().hex[:8]}@example.com"
    password = "LoginPass!2026"

    user = User(name="Login User", email=email, password_hash=hash_password(password), status="active")
    db.add(user)
    db.flush()
    assert user.last_login_at is None

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": f"  {email.upper()} ", "password": password},
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )

    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    body = resp.json()
    assert body["message"] == "Login successful."
    assert body["user"]["email"] == email
    assert "access_token" not in body
    assert "password_hash" not in body["user"]
    assert "access_token=" in resp.headers.get("set-cookie", "").lower()

    db.refresh(user)
    assert user.last_login_at is not None


def test_login_invalid_password_and_unknown_email_return_generic_401(auth_client):
    client, db, _ = auth_client
    csrf = _bootstrap_csrf(client)
    email = f"known_{uuid.uuid4().hex[:8]}@example.com"
    db.add(User(name="Known User", email=email, password_hash=hash_password("CorrectPass123!"), status="active"))
    db.flush()

    bad_pw_resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "WrongPassword123!"},
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )
    unknown_resp = client.post(
        "/api/v1/auth/login",
        json={"email": f"unknown_{uuid.uuid4().hex[:8]}@example.com", "password": "WrongPassword123!"},
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )

    assert bad_pw_resp.status_code == 401
    assert unknown_resp.status_code == 401
    assert bad_pw_resp.json() == unknown_resp.json() == {"detail": "Invalid email or password."}


@pytest.mark.parametrize("status_value", ["inactive", "suspended"])
def test_login_rejects_inactive_and_suspended_accounts(auth_client, status_value):
    client, db, _ = auth_client
    csrf = _bootstrap_csrf(client)
    email = f"{status_value}_{uuid.uuid4().hex[:8]}@example.com"
    password = "ValidPassword!2026"
    db.add(User(name="Blocked User", email=email, password_hash=hash_password(password), status=status_value))
    db.flush()

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )
    assert resp.status_code == 403
    assert resp.json() == {"detail": "Account is unavailable."}
    assert "access_token=" not in resp.headers.get("set-cookie", "").lower()


# ==============================================================================
# C. Current-User (/api/v1/auth/me) Tests
# ==============================================================================


def test_me_returns_current_active_user_without_password_hash(auth_client):
    client, _, _ = auth_client
    csrf = _bootstrap_csrf(client)
    email = f"me_{uuid.uuid4().hex[:8]}@example.com"

    reg = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Current User",
            "email": email,
            "password": "MyPassword!2026",
            "confirm_password": "MyPassword!2026",
        },
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )
    assert reg.status_code == 201

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.headers.get("cache-control") == "no-store"
    data = me.json()
    assert data["email"] == email
    assert data["name"] == "Current User"
    assert data["status"] == "active"
    assert "password_hash" not in data
    assert "password" not in data


def test_me_rejects_missing_invalid_expired_and_unknown_user_tokens(auth_client):
    client, _, settings = auth_client

    # Missing cookie
    missing = client.get("/api/v1/auth/me")
    assert missing.status_code == 401
    assert missing.headers.get("www-authenticate") == "Bearer"

    # Invalid JWT
    client.cookies.set("access_token", "invalid.jwt.token")
    invalid = client.get("/api/v1/auth/me")
    assert invalid.status_code == 401

    # Expired JWT
    expired = create_access_token(
        subject=uuid.uuid4(),
        settings=settings,
        expires_delta=timedelta(seconds=-10),
    )
    client.cookies.set("access_token", expired)
    exp_resp = client.get("/api/v1/auth/me")
    assert exp_resp.status_code == 401

    # Valid JWT for unknown UUID
    unknown = create_access_token(subject=uuid.uuid4(), settings=settings)
    client.cookies.set("access_token", unknown)
    unk_resp = client.get("/api/v1/auth/me")
    assert unk_resp.status_code == 401


@pytest.mark.parametrize("status_value", ["inactive", "suspended"])
def test_me_rejects_inactive_or_suspended_user(auth_client, status_value):
    client, db, settings = auth_client
    user = User(
        name="Blocked Me",
        email=f"me_{status_value}_{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("Password!2026"),
        status=status_value,
    )
    db.add(user)
    db.flush()

    token = create_access_token(subject=user.id, settings=settings)
    client.cookies.set("access_token", token)
    resp = client.get("/api/v1/auth/me")
    assert resp.status_code == 403


# ==============================================================================
# D. Logout Tests
# ==============================================================================


def test_logout_clears_auth_and_csrf_cookies_and_requires_csrf(auth_client):
    client, _, _ = auth_client
    csrf = _bootstrap_csrf(client)
    email = f"logout_{uuid.uuid4().hex[:8]}@example.com"

    reg = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Logout User",
            "email": email,
            "password": "LogoutPass!2026",
            "confirm_password": "LogoutPass!2026",
        },
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )
    assert reg.status_code == 201
    assert client.get("/api/v1/auth/me").status_code == 200

    # Missing or invalid CSRF on logout must fail
    assert client.post("/api/v1/auth/logout", headers={"Origin": TRUSTED_ORIGIN}).status_code == 403
    assert (
        client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": "wrong-csrf-token", "Origin": TRUSTED_ORIGIN},
        ).status_code
        == 403
    )

    # Valid CSRF logout clears both cookies
    logout_resp = client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )
    assert logout_resp.status_code == 200
    assert logout_resp.json() == {"message": "Logged out successfully."}
    set_cookies = " | ".join(logout_resp.headers.get_list("set-cookie")).lower()
    assert "access_token=" in set_cookies
    assert "csrf_token=" in set_cookies
    assert "max-age=0" in set_cookies
    assert client.get("/api/v1/auth/me").status_code == 401


# ==============================================================================
# E. CSRF & Origin Protection Tests
# ==============================================================================


def test_csrf_validation_rejects_missing_mismatched_and_untrusted_origin(auth_client):
    client, _, _ = auth_client
    csrf = _bootstrap_csrf(client)
    payload = {
        "name": "CSRF User",
        "email": f"csrf_{uuid.uuid4().hex[:8]}@example.com",
        "password": "Password!2026",
        "confirm_password": "Password!2026",
    }

    # Missing X-CSRF-Token header
    no_header = client.post("/api/v1/auth/register", json=payload, headers={"Origin": TRUSTED_ORIGIN})
    assert no_header.status_code == 403

    # Mismatched header vs cookie
    mismatch = client.post(
        "/api/v1/auth/register",
        json=payload,
        headers={"X-CSRF-Token": "mismatched-token", "Origin": TRUSTED_ORIGIN},
    )
    assert mismatch.status_code == 403

    # Untrusted Origin
    bad_origin = client.post(
        "/api/v1/auth/register",
        json=payload,
        headers={"X-CSRF-Token": csrf, "Origin": "https://untrusted.example.com"},
    )
    assert bad_origin.status_code == 403

    # Missing CSRF cookie (even with header)
    client.cookies.delete("csrf_token")
    no_cookie = client.post(
        "/api/v1/auth/register",
        json=payload,
        headers={"X-CSRF-Token": csrf, "Origin": TRUSTED_ORIGIN},
    )
    assert no_cookie.status_code == 403

    # Safe GET requests are never blocked
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/auth/csrf").status_code == 200


def test_production_mode_forces_secure_cookies():
    prod_settings = _build_test_settings(APP_ENV="production", AUTH_COOKIE_SECURE=False)
    assert prod_settings.auth_cookie_secure is True
