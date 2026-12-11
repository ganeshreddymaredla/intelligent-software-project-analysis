from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.core.rate_limit import (
    RateLimitExceededException,
    SlidingWindowRateLimiter,
    get_rate_limiter,
    reset_rate_limiter,
)
from app.core.security.csrf import generate_csrf_token
from app.main import create_app


class MutableClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_sliding_window_rate_limiter_allows_blocks_and_expires():
    clock = MutableClock(100.0)
    limiter = SlidingWindowRateLimiter(clock=clock)

    for _ in range(3):
        limiter.check(endpoint_key="auth:login", client_ip="127.0.0.1", max_requests=3, window_seconds=60)

    with pytest.raises(RateLimitExceededException) as exc_info:
        limiter.check(endpoint_key="auth:login", client_ip="127.0.0.1", max_requests=3, window_seconds=60)
    assert exc_info.value.status_code == 429
    assert int(exc_info.value.headers["Retry-After"]) == 60

    # Independent endpoint bucket remains allowed
    limiter.check(endpoint_key="auth:register", client_ip="127.0.0.1", max_requests=3, window_seconds=60)

    # Advance past window -> requests permitted again
    clock.advance(61.0)
    limiter.check(endpoint_key="auth:login", client_ip="127.0.0.1", max_requests=3, window_seconds=60)


def test_sliding_window_rate_limiter_is_thread_safe():
    clock = MutableClock(500.0)
    limiter = SlidingWindowRateLimiter(clock=clock)
    limit = 10

    def attempt(_i: int) -> bool:
        try:
            limiter.check(
                endpoint_key="auth:login",
                client_ip="10.0.0.1",
                max_requests=limit,
                window_seconds=60,
            )
            return True
        except RateLimitExceededException:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(25)))

    assert results.count(True) == limit
    assert results.count(False) == 15


def test_auth_endpoints_enforce_rate_limits_and_retry_after():
    reset_rate_limiter()
    clock = MutableClock(1000.0)
    limiter = get_rate_limiter()
    limiter.set_clock(clock)

    test_settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        FRONTEND_URL="http://localhost:5173",
        JWT_SECRET="rate-limit-test-secret-minimum-32-bytes-0001!",
        AUTH_COOKIE_SECURE=False,
        AUTH_RATE_LIMIT_LOGIN_MAX_REQUESTS=2,
        AUTH_RATE_LIMIT_LOGIN_WINDOW_SECONDS=60,
        AUTH_RATE_LIMIT_REGISTER_MAX_REQUESTS=2,
        AUTH_RATE_LIMIT_REGISTER_WINDOW_SECONDS=60,
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings

    # Also confirm CSRF passes before rate limiter blocks invalid login attempts (no DB write needed for invalid JSON/missing DB if we mock DB)
    from datetime import datetime, timezone
    import uuid
    from app.database.session import get_db
    from unittest.mock import MagicMock

    def _populate_user_defaults(obj):
        if getattr(obj, "id", None) is None:
            obj.id = uuid.uuid4()
        if getattr(obj, "created_at", None) is None:
            obj.created_at = datetime.now(timezone.utc)

    mock_db = MagicMock()
    mock_db.execute.return_value.scalar_one_or_none.return_value = None
    mock_db.refresh.side_effect = _populate_user_defaults
    app.dependency_overrides[get_db] = lambda: mock_db

    try:
        with TestClient(app) as client:
            csrf = generate_csrf_token()
            client.cookies.set("csrf_token", csrf)

            # 2 login attempts allowed -> 401
            for _ in range(2):
                r = client.post(
                    "/api/v1/auth/login",
                    json={"email": "nobody@example.com", "password": "wrongpassword"},
                    headers={"X-CSRF-Token": csrf, "Origin": "http://localhost:5173"},
                )
                assert r.status_code == 401

            # 3rd login attempt -> 429 with Retry-After
            blocked = client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@example.com", "password": "wrongpassword"},
                headers={"X-CSRF-Token": csrf, "Origin": "http://localhost:5173"},
            )
            assert blocked.status_code == 429
            assert "retry-after" in blocked.headers

            # Register bucket is independent -> still allowed
            reg_ok = client.post(
                "/api/v1/auth/register",
                json={
                    "name": "Rate User",
                    "email": "rate@example.com",
                    "password": "Password123!",
                    "confirm_password": "Password123!",
                },
                headers={"X-CSRF-Token": csrf, "Origin": "http://localhost:5173"},
            )
            assert reg_ok.status_code == 201

            # Advance clock past 60s window -> login allowed again
            clock.advance(61.0)
            after_window = client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@example.com", "password": "wrongpassword"},
                headers={"X-CSRF-Token": csrf, "Origin": "http://localhost:5173"},
            )
            assert after_window.status_code == 401
    finally:
        app.dependency_overrides.clear()
        import time
        limiter.set_clock(time.monotonic)
        reset_rate_limiter()
