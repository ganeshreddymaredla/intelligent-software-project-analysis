from collections import deque
import math
import threading
import time
from typing import Callable

from fastapi import Depends, Request

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException


class RateLimitExceededException(AppException):
    """Raised when a client exceeds the configured sliding-window request limit."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(
            message="Too many requests. Please try again later.",
            status_code=429,
            headers={"Retry-After": str(max(1, retry_after))},
        )


class SlidingWindowRateLimiter:
    """Thread-safe, per-process sliding-window rate limiter using a monotonic clock."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._windows: dict[tuple[str, str], deque[float]] = {}
        self._last_prune: float = 0.0

    def set_clock(self, clock: Callable[[], float]) -> None:
        """Replace the clock callable (primarily for deterministic unit testing)."""
        with self._lock:
            self._clock = clock

    def reset(self) -> None:
        """Clear all tracked request timestamps."""
        with self._lock:
            self._windows.clear()
            self._last_prune = 0.0

    def _prune_stale_keys(self, now: float, window_seconds: int) -> None:
        stale_keys = [
            key
            for key, timestamps in self._windows.items()
            if not timestamps or timestamps[-1] <= now - window_seconds
        ]
        for key in stale_keys:
            del self._windows[key]
        self._last_prune = now

    def check(
        self,
        *,
        endpoint_key: str,
        client_ip: str,
        max_requests: int,
        window_seconds: int,
    ) -> None:
        """Record an attempt or raise RateLimitExceededException if limit is exceeded."""
        with self._lock:
            now = self._clock()
            cutoff = now - window_seconds

            if (now - self._last_prune) >= window_seconds or len(self._windows) > 1024:
                self._prune_stale_keys(now, window_seconds)

            key = (endpoint_key, client_ip)
            timestamps = self._windows.get(key)
            if timestamps is None:
                timestamps = deque()
                self._windows[key] = timestamps

            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= max_requests:
                retry_after = max(1, math.ceil(timestamps[0] + window_seconds - now))
                raise RateLimitExceededException(retry_after=retry_after)

            timestamps.append(now)


_rate_limiter = SlidingWindowRateLimiter()


def get_rate_limiter() -> SlidingWindowRateLimiter:
    """Return the process-wide sliding-window rate limiter instance."""
    return _rate_limiter


def reset_rate_limiter() -> None:
    """Clear all rate-limit tracking state (useful in tests)."""
    _rate_limiter.reset()


def get_client_ip(request: Request, settings: Settings) -> str:
    """Extract client IP safely without trusting arbitrary forwarded headers."""
    direct_ip = request.client.host if request.client and request.client.host else "unknown"
    if settings.TRUST_PROXY_HEADERS and direct_ip in settings.trusted_proxy_ip_set:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            candidate = forwarded_for.split(",")[0].strip()
            if candidate:
                return candidate
    return direct_ip


def rate_limit_login(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """FastAPI dependency enforcing the login sliding-window rate limit."""
    client_ip = get_client_ip(request, settings)
    _rate_limiter.check(
        endpoint_key="auth:login",
        client_ip=client_ip,
        max_requests=settings.AUTH_RATE_LIMIT_LOGIN_MAX_REQUESTS,
        window_seconds=settings.AUTH_RATE_LIMIT_LOGIN_WINDOW_SECONDS,
    )


def rate_limit_register(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """FastAPI dependency enforcing the registration sliding-window rate limit."""
    client_ip = get_client_ip(request, settings)
    _rate_limiter.check(
        endpoint_key="auth:register",
        client_ip=client_ip,
        max_requests=settings.AUTH_RATE_LIMIT_REGISTER_MAX_REQUESTS,
        window_seconds=settings.AUTH_RATE_LIMIT_REGISTER_WINDOW_SECONDS,
    )
