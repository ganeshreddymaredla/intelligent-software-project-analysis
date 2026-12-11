# Phase 2.3 — Backend Authentication API Implementation Report

**Project:** Intelligent Software Project Analysis & Decision Support System  
**Date:** 2026-12-04  
**Phase:** Phase 2.3 — Backend Authentication API Implementation  

---

## 1. Objective

Implement the complete backend authentication API on top of the Phase 2.1 architecture and Phase 2.2 `User` model, Alembic migration, Argon2id password utility, and HS256 JWT utility:
- Registration, login, logout, current authenticated user (`/me`), and CSRF bootstrap (`/csrf`) endpoints
- `HttpOnly` cookie JWT transport + double-submit CSRF & Origin validation
- Thread-safe, per-process sliding-window in-memory rate limiting
- `get_current_active_user` dependency for protected routes
- Comprehensive API, CSRF, rate-limit, and regression tests

---

## 2. Initial Inspection Findings

- Verified `ispa-backend`, `ispa-postgres`, `ispa-neo4j`, `ispa-chromadb`, and `ispa-frontend` running `healthy`.
- Verified Docker Alembic revision at `be409f9f12fb (head)`, `User` model active, `argon2-cffi` (`25.1.0`) and `PyJWT` (`2.15.1`) installed in `ispa-backend`, and `/api/v1/health` + `/api/v1/health/database` returning HTTP `200`.
- Identified that `main.py` CORS `allow_headers` needed `X-CSRF-Token` added, and local `.env` `JWT_SECRET` was empty prior to Phase 2.3 runtime verification.

---

## 3. Final Backend Architecture

Preserved **API Router -> Service -> Repository -> Database**:
- `app/api/v1/router.py` mounts `/api/v1/auth/*` (`endpoints/auth.py`) alongside `/api/v1/health*`.
- `app/api/dependencies/auth.py` provides `get_auth_service` and `get_current_active_user`.
- `app/services/auth_service.py` enforces business rules (`register_user`, `authenticate_user`, `get_current_user`, `update_last_login`).
- `app/repositories/user_repository.py` isolates SQLAlchemy 2.x queries (`get_by_email`, `get_by_id`, `create_user`, `update_last_login`).
- `app/core/security/` isolates `password.py` (Argon2id), `jwt.py` (HS256), `csrf.py`, and `cookies.py`; `app/core/rate_limit.py` isolates sliding-window rate limiting.

---

## 4. Files Created

- `backend/app/repositories/user_repository.py`
- `backend/app/schemas/user.py`
- `backend/app/schemas/auth.py`
- `backend/app/services/auth_service.py`
- `backend/app/core/security/csrf.py`
- `backend/app/core/security/cookies.py`
- `backend/app/core/rate_limit.py`
- `backend/app/api/dependencies/__init__.py`
- `backend/app/api/dependencies/auth.py`
- `backend/app/api/v1/endpoints/auth.py`
- `backend/tests/test_auth_api.py`
- `backend/tests/test_rate_limit.py`
- `docs/PHASE_2_3_BACKEND_AUTHENTICATION_API_REPORT.md` (this report)

---

## 5. Files Modified

- `backend/app/core/config.py` — Added `AUTH_COOKIE_NAME`, `AUTH_COOKIE_SECURE` (`auth_cookie_secure` forcing `True` in `production`), `AUTH_COOKIE_SAMESITE`, `AUTH_COOKIE_PATH`, `CSRF_COOKIE_NAME`, `CSRF_HEADER_NAME`, `CSRF_COOKIE_PATH`, `AUTH_RATE_LIMIT_*`, `TRUST_PROXY_HEADERS`, and `TRUSTED_PROXY_IPS`.
- `backend/app/core/exceptions.py` — Added optional `headers` on `AppException` (for `WWW-Authenticate` / `Retry-After`) and used `jsonable_encoder(exc.errors())` in `handle_validation_exception`.
- `backend/app/core/security/__init__.py` — Exported CSRF helpers alongside password and JWT utilities.
- `backend/app/api/v1/router.py` — Mounted `auth.router` under `/auth`.
- `backend/app/main.py` — Added `settings.CSRF_HEADER_NAME` (`X-CSRF-Token`) to CORS `allow_headers`.
- `.env.example`, `backend/.env.example`, and `docker-compose.yml` — Added safe auth cookie, CSRF, rate-limit, and proxy configuration placeholders/defaults.
- Local `.env` (gitignored) — Populated `JWT_SECRET` using `secrets.token_urlsafe(48)` (value never logged or committed).

---

## 6. Dependencies Added

- **None.** Reused existing `fastapi`, `pydantic`, `sqlalchemy`, `psycopg`, `argon2-cffi`, `PyJWT`, `pytest`, and `httpx`.

---

## 7. Repository Implementation (`UserRepository`)

- Uses existing `Session` and `User` model without creating extra database engines.
- `get_by_email` normalizes via `normalize_email` and queries `func.lower(User.email) == normalized_email`.
- `create_user` commits and refreshes on success; catches `IntegrityError` -> rolls back session cleanly and raises `DuplicateEmailError`; catches `SQLAlchemyError` -> rolls back and raises `RepositoryError`.
- `update_last_login` updates `last_login_at` in UTC and commits/refreshes safely.

---

## 8. Authentication Service Implementation (`AuthService`)

- `register_user`: Normalizes email, checks duplicate (`409 Conflict` via `EmailAlreadyExistsException`, plus concurrency-safe `DuplicateEmailError` catch), hashes with Argon2id, persists active user (`status="active"`), and creates HS256 JWT.
- `authenticate_user`: Normalizes email, looks up user, performs dummy Argon2id verification on missing email for timing parity (`401` `"Invalid email or password."`), checks password (`401` on mismatch), rejects `inactive`/`suspended` (`403` `"Account is unavailable."` without leaking status), updates `last_login_at`, and creates JWT.
- `get_current_user`: Fetches user by UUID and enforces `status == "active"`.

---

## 9. API Endpoint Details

| Method & Path | Protection / Dependencies | Success Response | Error Codes |
| --- | --- | --- | --- |
| `GET /api/v1/auth/csrf` | Safe GET | `200` `{"csrf_token": "..."}` + CSRF cookie | — |
| `POST /api/v1/auth/register` | `require_csrf`, `rate_limit_register` | `201` `AuthResponse` + `HttpOnly` `access_token` cookie | `403`, `409`, `422`, `429` |
| `POST /api/v1/auth/login` | `require_csrf`, `rate_limit_login` | `200` `AuthResponse` + `HttpOnly` `access_token` cookie | `401`, `403`, `422`, `429` |
| `GET /api/v1/auth/me` | `get_current_active_user` | `200` `UserResponse` | `401`, `403` |
| `POST /api/v1/auth/logout` | `require_csrf` | `200` `{"message": "Logged out successfully."}` + clears auth & CSRF cookies | `403` |

All auth responses include `Cache-Control: no-store` and `Pragma: no-cache`, and all 5 endpoints are documented in FastAPI Swagger UI (`/docs`, `/openapi.json`).

---

## 10. Cookie Configuration

- **Auth cookie (`access_token`):** `httponly=True`, `secure=True` when `APP_ENV=production` (dev HTTP configurable via `AUTH_COOKIE_SECURE=false`), `samesite="lax"`, `path="/api/v1"`, `max_age=JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60`.
- **CSRF cookie (`csrf_token`):** `httponly=False`, matching `secure`, `samesite`, `path="/api/v1"`, `max_age`.
- **Logout:** Deletes both cookies using identical `path`, `secure`, `httponly`, and `samesite` attributes.

---

## 11. CSRF Implementation (`app/core/security/csrf.py`)

- `generate_csrf_token()` uses `secrets.token_urlsafe(32)`.
- `require_csrf` skips `GET`/`HEAD`/`OPTIONS`, validates `Origin` (or `Referer` fallback) against `settings.cors_origins`, requires both `csrf_token` cookie and `X-CSRF-Token` header, and compares via `secrets.compare_digest`.
- **Frontend integration pattern (Phase 2.4):** Call `GET /api/v1/auth/csrf` with `credentials: 'include'`, store the returned `csrf_token` in React memory (not `localStorage`), and send it in `X-CSRF-Token` on `POST /auth/register`, `POST /auth/login`, and `POST /auth/logout`.

---

## 12. Rate-Limiting Implementation (`app/core/rate_limit.py`)

- Thread-safe (`threading.Lock`) `SlidingWindowRateLimiter` using `time.monotonic` (with injectable clock for tests) and periodic pruning of expired entries.
- Defaults: `5` requests per `60` seconds per `(endpoint_key, client_ip)` on both login (`auth:login`) and registration (`auth:register`), returning `429 Too Many Requests` with `Retry-After`.
- Ignores `X-Forwarded-For` unless `TRUST_PROXY_HEADERS=True` AND `request.client.host` is in `TRUSTED_PROXY_IPS`.
- **Scaling note:** In-memory tracking is per application process; horizontal multi-instance scaling will require a shared store such as Redis in a future phase.

---

## 13. CORS and Origin Configuration

- `CORSMiddleware` configured with explicit `allow_origins=settings.cors_origins` (default `["http://localhost:5173"]`, no `*`), `allow_credentials=True`, `allow_methods=["GET", "POST", "OPTIONS"]`, `allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"]`.
- Expected local development origins: Frontend `http://localhost:5173`, Backend `http://localhost:8000`.

---

## 14. Database Transaction Behavior

- Integration tests used savepoint-wrapped transactions against Docker PostgreSQL (`ispa-postgres` on `5433`) rolled back after each test.
- Verified `SELECT count(*) FROM users;` = `0` after all test runs (development database remains clean).

---

## 15. Security Decisions and Protections

- Argon2id hashing (`$argon2id$`) with unique per-user salts; `confirm_password` validated in Pydantic and never persisted.
- HS256 JWT delivered solely via `HttpOnly` cookie, never in JSON bodies or logs.
- Dummy Argon2id check on unknown login email + uniform `401` message mitigates timing and account enumeration.
- Zero secrets logged or exposed in HTTP responses or `UserResponse`.

---

## 16. Test Cases and Results

- **`test_auth_api.py` (17/17 PASSED):** Registration (`201`, Argon2id, `409` case-insensitive duplicate, `422` validation), Login (`200`, `last_login_at`, generic `401`, `403` inactive/suspended), `/me` (`200`, `401` missing/invalid/expired/unknown, `403` inactive/suspended), Logout (`200` cookie clearing, `403` missing/bad CSRF), CSRF/Origin rejection (`403`), and production `Secure` cookie enforcement.
- **`test_rate_limit.py` (3/3 PASSED):** Sliding-window limits, `429` + `Retry-After`, independent endpoint buckets, deterministic clock expiration, `ThreadPoolExecutor` thread safety, and endpoint rate-limit integration.

---

## 17. Full Regression Results

Executed `.\.venv\Scripts\python.exe -m pytest -v` inside `backend/`:
- **45 passed, 0 failed** in `19.17s` (1 `StarletteDeprecationWarning` on `httpx`):
  - `test_auth_api.py`: 17/17 PASSED
  - `test_rate_limit.py`: 3/3 PASSED
  - `test_foundation.py`: 11/11 PASSED
  - `test_security_jwt.py`: 7/7 PASSED
  - `test_security_password.py`: 4/4 PASSED
  - `test_user_model.py`: 3/3 PASSED

---

## 18. Docker Runtime Validation

Recreated `ispa-backend` (`docker compose up -d backend`, status `Up (healthy)`):
- `GET http://localhost:8000/api/v1/health` → `200`
- `GET http://localhost:8000/api/v1/health/database` → `200`
- `GET http://localhost:8000/docs` → `200`
- `GET http://localhost:8000/openapi.json` → lists `['/api/v1/auth/csrf', '/api/v1/auth/login', '/api/v1/auth/logout', '/api/v1/auth/me', '/api/v1/auth/register']`
- `GET http://localhost:8000/api/v1/auth/csrf` → `200` (`csrf_token` cookie set)
- `GET http://localhost:8000/api/v1/auth/me` (unauthenticated) → `401`
- `POST http://localhost:8000/api/v1/auth/login` (without CSRF) → `403`
- `POST http://localhost:8000/api/v1/auth/login` (with CSRF, unknown email) → `401`
- `POST http://localhost:8000/api/v1/auth/logout` (with CSRF) → `200`
- `SELECT count(*) FROM users;` → `0`

---

## 19. Known Limitations

1. In-memory rate limiting tracks state per process; multi-worker/multi-instance scaling in future phases will require Redis.
2. No token revocation blocklist / refresh-token rotation exists yet (`logout` clears cookies; short-lived 30-minute JWTs remain stateless until expiration).

---

## 20. Confirmation of No Frontend Authentication Implementation

- **Confirmed:** Zero files in `frontend/` were created, modified, or deleted during Phase 2.3.

---

## 21. Recommendation for Phase 2.4

Proceed to **Phase 2.4 — Frontend Authentication UI & Route Protection** (`AuthContext`, `Login.jsx`, `Register.jsx`, `ProtectedRoute`, CSRF bootstrap + `X-CSRF-Token` + `credentials: 'include'` API client, and logout handling in `Header.jsx`).
