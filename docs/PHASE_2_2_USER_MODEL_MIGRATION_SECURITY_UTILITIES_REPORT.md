# Phase 2.2 — User Model, Database Migration & Security Utilities Report

**Project:** Intelligent Software Project Analysis & Decision Support System  
**Date:** 2026-12-04  
**Phase:** Phase 2.2 — User Model, Database Migration & Security Utilities  

---

## 1. Phase Objective

Implement the foundational authentication components specified in the approved Phase 2.1 architecture:
1. `User` SQLAlchemy 2.x database model integrated with the existing declarative `Base`.
2. Alembic migration creating the `users` table against the Docker development PostgreSQL database (`ispa-postgres`).
3. Argon2id password hashing and verification utilities.
4. HS256 JWT access-token creation and verification utilities.
5. Automated unit, database-constraint, security-utility, and regression tests.

---

## 2. Initial Project Inspection Findings

- Inspected `backend/app/core/config.py`, `backend/app/database/base.py`, `backend/app/database/session.py`, `backend/app/models/__init__.py`, `backend/app/models/base.py`, `backend/requirements.txt`, `backend/alembic.ini`, `backend/alembic/env.py`, `docker-compose.yml`, and existing tests.
- Confirmed the project uses `backend/app/database/base.py` and `backend/app/database/session.py` (rather than `app/db/`).
- Verified running container database target from `ispa-backend`: `postgres:5432` (`software_intelligence_db`), backed by `ispa-postgres` (`PostgreSQL 16.16 on x86_64-pc-linux-musl`, mapped to host port `5433`), distinct from Host PostgreSQL (`PostgreSQL 18.4` on port `5432`).

---

## 3. Files Created

- `backend/app/models/user.py` — `User(Base)` ORM model, `ALLOWED_USER_STATUSES`, and `normalize_email()`.
- `backend/app/core/security/__init__.py` — Security utility package exports.
- `backend/app/core/security/password.py` — Argon2id `hash_password()` and `verify_password()`.
- `backend/app/core/security/jwt.py` — HS256 `create_access_token()`, `decode_access_token()`, and `TokenError` / `ExpiredTokenError` / `InvalidTokenError` / `JWTConfigurationError`.
- `backend/alembic/versions/be409f9f12fb_create_users_table.py` — Alembic migration creating `users` and its constraints/indexes.
- `backend/tests/test_user_model.py` — User model metadata, email normalization, and Docker PostgreSQL constraint tests.
- `backend/tests/test_security_password.py` — Argon2id password hashing/verification tests.
- `backend/tests/test_security_jwt.py` — JWT creation, decoding, expiration, algorithm, secret, and claim validation tests.
- `docs/PHASE_2_2_USER_MODEL_MIGRATION_SECURITY_UTILITIES_REPORT.md` — This report.

---

## 4. Files Modified

- `backend/requirements.txt` — Added `argon2-cffi>=23.1.0,<26.0.0` and `PyJWT>=2.10.0,<3.0.0`.
- `backend/app/models/__init__.py` — Exported `User`, `ALLOWED_USER_STATUSES`, and `normalize_email` alongside `Base` so `alembic/env.py` discovers `users`.
- `backend/app/core/config.py` — Added `MIN_JWT_SECRET_BYTES = 32`, `JWT_ALGORITHM == "HS256"` validator, `JWT_ACCESS_TOKEN_EXPIRE_MINUTES > 0` validator, and `require_jwt_secret()`.
- `.env.example` & `backend/.env.example` — Added safe `JWT_SECRET` placeholder guidance (minimum 32 bytes / 256 bits).
- `backend/tests/test_foundation.py` — Updated two Phase 1 metadata assertions (`len(Base.metadata.tables) == 0`) to verify `"users" in Base.metadata.tables` following the legitimate addition of `User` on `Base`.

---

## 5. Dependencies Added

- `argon2-cffi>=23.1.0,<26.0.0` (installed `argon2-cffi-25.1.0`, `argon2-cffi-bindings-26.2.0`, `cffi-2.1.1`, `pycparser-3.12`)
- `PyJWT>=2.10.0,<3.0.0` (installed `PyJWT-2.15.1`)

---

## 6. User Model Design (`backend/app/models/user.py`)

- Inherits from `app.database.base.Base`.
- Columns:
  - `id`: `UUID(as_uuid=True)`, primary key, default `uuid.uuid4`
  - `name`: `String(150)`, not null
  - `email`: `String(255)`, not null (normalized via `@validates("email")` -> `strip().lower()`)
  - `password_hash`: `Text`, not null
  - `status`: `String(20)`, not null, default/server_default `'active'`
  - `created_at`: `DateTime(timezone=True)`, not null, UTC default + `func.now()`
  - `updated_at`: `DateTime(timezone=True)`, not null, UTC default + `func.now()` + `onupdate`
  - `last_login_at`: `DateTime(timezone=True)`, nullable
- `__repr__` omits `password_hash`.

---

## 7. Database Constraints and Indexes

Verified in Docker PostgreSQL (`\d users`):
- Primary key: `users_pkey` (`id`)
- Unique constraint: `uq_users_email` (`email`)
- Case-insensitive functional unique index: `ix_users_email_lower` (`UNIQUE, btree (lower(email::text))`)
- Check constraint: `ck_users_status` (`status IN ('active', 'inactive', 'suspended')`)
- Indexes: `ix_users_status` (`status`), `ix_users_created_at` (`created_at`)

---

## 8. Migration Revision and Execution Result

- **Revision ID:** `be409f9f12fb` (`create_users_table`, `down_revision = None`)
- **Command Executed:** Verified `PostgreSQL 16.16` on `localhost:5433`, then ran `alembic upgrade head` and `alembic current` against `localhost:5433/software_intelligence_db`.
- **Result:**
  - `Running upgrade  -> be409f9f12fb, create_users_table`
  - `be409f9f12fb (head)`
  - `SELECT version_num FROM alembic_version;` -> `be409f9f12fb`
  - `SELECT count(*) FROM users;` -> `0` (no sample or test rows persisted)

---

## 9. Verified Database Target

- **Migrated Target (Docker PostgreSQL):** `localhost:5433` (`ispa-postgres` container `postgres:5432`), `PostgreSQL 16.16 on x86_64-pc-linux-musl`, database `software_intelligence_db`.
- **Host PostgreSQL 18 (`localhost:5432`):** Verified `PostgreSQL 18.4 on x86_64-windows` does **not** have a `users` table (`HOST_PG_TABLES: ['alembic_version']` — Alembic touched an empty `alembic_version` table during initial `--autogenerate` comparison before `upgrade`, and no schema migration was executed against host `5432`).

---

## 10. Argon2id Implementation Details (`backend/app/core/security/password.py`)

- Configured `argon2.PasswordHasher` explicitly with `type=Type.ID` (**Argon2id**), `time_cost=3`, `memory_cost=65536` (64 MiB), `parallelism=4`, `hash_len=32`, and `salt_len=16` (automatic unique per-password random salt).
- `hash_password(password)` rejects empty/non-string input and returns an encoded `$argon2id$...` hash.
- `verify_password(plain_password, password_hash)` catches `VerifyMismatchError`, `InvalidHashError`, and `VerificationError` and returns `False` safely without logging secrets or crashing.

---

## 11. JWT Implementation Details (`backend/app/core/security/jwt.py`)

- Algorithm pinned strictly to `HS256` (`ALLOWED_JWT_ALGORITHM = "HS256"`).
- `create_access_token` requires a valid UUID `subject` and `JWT_SECRET` (>= 32 bytes / 256 bits) and sets `sub`, `iat`, `exp`, `jti` (UUIDv4), and `type: "access"`.
- `decode_access_token` inspects the unverified header first to reject `"none"` or any non-`HS256` algorithm, decodes with `algorithms=["HS256"]` and `require=["sub", "iat", "exp", "jti", "type"]`, verifies `type == "access"`, UUID `sub`, non-empty `jti`, and raises `ExpiredTokenError` or `InvalidTokenError` on failure.

---

## 12. Configuration Changes (`backend/app/core/config.py`)

- Validated `JWT_ALGORITHM == "HS256"` and `JWT_ACCESS_TOKEN_EXPIRE_MINUTES > 0` via Pydantic `@field_validator`.
- Added `require_jwt_secret()` enforcing at least 32 bytes (256 bits) when token operations run, while allowing app startup and non-auth routes (`/api/v1/health`) to operate without `JWT_SECRET` in isolation.

---

## 13. Test Cases and Results

Executed `.\.venv\Scripts\python.exe -m pytest -v` inside `backend/`:
- **`test_user_model.py` (3/3 PASSED):**
  - `test_user_model_metadata_and_defaults`
  - `test_normalize_email_validation`
  - `test_user_model_database_constraints_on_docker_postgres` (ran against Docker PostgreSQL `5433` inside a rolled-back transaction verifying UUID generation, `'active'` default, valid statuses, `ck_users_status` `IntegrityError`, and case-insensitive `LOWER(email)` `IntegrityError`)
- **`test_security_password.py` (4/4 PASSED):**
  - `test_hash_password_produces_argon2id_salted_hashes`
  - `test_verify_password_succeeds_for_match_and_fails_for_mismatch`
  - `test_verify_password_handles_invalid_hashes_safely`
  - `test_hash_password_rejects_empty_input`
- **`test_security_jwt.py` (7/7 PASSED):**
  - `test_create_and_decode_access_token_succeeds`
  - `test_expired_token_is_rejected`
  - `test_invalid_or_malformed_token_is_rejected`
  - `test_wrong_signing_secret_is_rejected`
  - `test_wrong_and_none_algorithms_are_rejected`
  - `test_missing_required_claim_or_wrong_token_type_is_rejected`
  - `test_missing_or_weak_jwt_secret_fails_closed`

---

## 14. Regression Test Results

- **`test_foundation.py` (11/11 PASSED):** All existing foundation tests passed alongside the 14 new Phase 2.2 tests.
- **Total Suite:** **25 passed, 0 failed** in `4.87s` (1 `StarletteDeprecationWarning` on `httpx`).
- **Live Docker Backend Check:** `GET http://localhost:8000/api/v1/health` (`200`), `GET http://localhost:8000/api/v1/health/database` (`200`).

---

## 15. Security Considerations

- Plaintext passwords and password hashes are never logged or exposed in `User.__repr__`.
- JWT secret entropy (>= 256 bits) and HS256 algorithm pinning prevent `"none"` algorithm attacks and weak-key signing.
- `JWT_SECRET` has no hardcoded fallback in source code.

---

## 16. Known Limitations

1. `docker compose build backend` failed on this host with `Post "https://auth.docker.io/token": tls: failed to verify certificate: x509: certificate signed by unknown authority`, so `argon2-cffi`, `PyJWT`, and the `be409f9f12fb` migration file are installed in `backend/.venv` and on disk, while the currently running `ispa-backend` container image still reflects the pre-Phase-2.2 `requirements.txt` until rebuilt on a Docker Hub-accessible network.
2. During initial `alembic revision --autogenerate` (before `upgrade`), PowerShell clearing `$env:DATABASE_URL = ""` allowed `pydantic-settings` to read `DATABASE_URL` from root `.env` (`5432`), creating an empty `alembic_version` table on host PostgreSQL 18 (`users` was **not** created on host `5432`). All actual migrations (`upgrade head`) ran strictly against Docker PostgreSQL (`5433`).

---

## 17. Out-of-Scope Confirmation

Confirmed **not** implemented in Phase 2.2:
- Registration, login, logout, or `/auth/me` API endpoints
- `AuthService`, `UserRepository`, auth dependencies, or auth middleware
- Cookie setting/clearing or CSRF middleware
- Rate limiting or Redis
- Frontend login/registration UI or protected routes
- Refresh tokens, email verification, password reset, RBAC, or GitHub OAuth

---

## 18. Recommendation for Phase 2.3

Implement Phase 2.3 following the confirmed design decisions:
- **Duplicate email:** `HTTP 409 Conflict`
- **Authentication transport:** `HttpOnly` cookie (`Secure` in production, `SameSite=Lax`) + CSRF protection for state-changing requests
- **Rate-limit storage:** In-memory sliding-window limiter initially
- **Account activation:** `active` immediately after registration
- Rebuild the `backend` Docker image (`docker compose build backend && docker compose up -d backend`) once Docker Hub TLS access is available so `argon2-cffi` and `PyJWT` are present inside the container before testing `/api/v1/auth/*` in Docker.
