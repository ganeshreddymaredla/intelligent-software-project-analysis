# Phase 2.2.1 — Docker Runtime Rebuild & Database Cleanup Validation Report

**Project:** Intelligent Software Project Analysis & Decision Support System  
**Date:** 2026-12-04  
**Phase:** Phase 2.2.1 — Docker Runtime Rebuild & Database Cleanup Validation  

---

## 1. Objective

Resolve the two outstanding items from Phase 2.2:
1. Investigate and resolve the Docker backend image rebuild failure (`tls: failed to verify certificate: x509: certificate signed by unknown authority` on `auth.docker.io`) and verify the updated `argon2-cffi` / `PyJWT` dependencies and `be409f9f12fb` migration inside Docker.
2. Investigate the accidental empty `alembic_version` table on Host PostgreSQL 18 (`5432`) and safely remove it only if every safety condition is confirmed.

---

## 2. Initial Environment Inspection

- **Docker Backend Container:** `ispa-backend` (previously running image `sha256:7137b5abf97e`, `Up (healthy)` on port `8000`)
- **Docker PostgreSQL Container:** `ispa-postgres` (`postgres:16-alpine`, `Up (healthy)`, host port `5433` -> container port `5432`, database `software_intelligence_db`)
- **Host PostgreSQL Instance:** `PostgreSQL 18.4` (`postgresql-x64-18` service, port `5432`, database `software_intelligence_db`)
- **Docker Compose & Dockerfile:** Inspected `docker-compose.yml`, `docker/backend.Dockerfile`, `backend/requirements.txt`, `.env.example`, `backend/.env.example`, `backend/app/core/config.py`, `backend/alembic/versions/be409f9f12fb_create_users_table.py`, and `backend/app/core/security/`.
- **Initial Docker Alembic Revision:** `be409f9f12fb`.

---

## 3. Docker Hub TLS Failure Investigation

1. **Docker daemon status:** `Docker version 29.10.1`, `Docker Compose version v5.8.1`, BuildKit `v0.35.1` (`desktop-linux` builder running); `docker info` showed `HTTPProxy=http.docker.internal:3128` and `HTTPSProxy=http.docker.internal:3128`.
2. **Host & Container TLS checks:**
   - Direct Python SSL connection to `auth.docker.io:443` succeeded cleanly (`issuer: Let's Encrypt, commonName: YE1`), and `httpx.get('https://auth.docker.io/token')` returned `200`.
   - Inside `ispa-backend` (`PROXY_ENV: {}`), direct SSL connection to `auth.docker.io:443` also succeeded (`Let's Encrypt / YE1`).
3. **Windows & Shell Proxy Inspection:**
   - `netsh winhttp show proxy`: Direct access (no WinHTTP proxy); `Internet Settings`: `ProxyEnable = 0`.
   - Shell environment check (`os.environ`): **`{'HTTPS_PROXY': 'http://127.0.0.1:53529', 'HTTP_PROXY': 'http://127.0.0.1:53529'}`** injected by the IDE/agent shell environment.

---

## 4. Root Cause Identified

The agent PTY session injected `HTTP_PROXY=http://127.0.0.1:53529` and `HTTPS_PROXY=http://127.0.0.1:53529` into child command environments. When `docker compose build backend` ran inside that shell, Docker/BuildKit routed `https://auth.docker.io/token` requests through that local proxy, whose proxy certificate was not trusted by BuildKit (`x509: certificate signed by unknown authority`). Neither system certificates nor TLS settings needed to be weakened; clearing the process-scoped `HTTP_PROXY`/`HTTPS_PROXY` variables allowed BuildKit to connect directly with full TLS verification.

---

## 5. Rebuild Result

- First attempt without proxy env vars hit a transient `ReadTimeoutError` downloading a PyPI wheel (`files.pythonhosted.org`).
- Second attempt (`Remove-Item Env:HTTP_PROXY,Env:HTTPS_PROXY,Env:http_proxy,Env:https_proxy; docker compose build backend; docker compose up -d backend`):
  - **SUCCEEDED** (exit code `0`).
  - Built image `intelligent-software-project-analysis-backend:latest` (`sha256:1812a698e29df014034b3ba58898bc270f92ee3614e04e5ec161dd4f50617adc`).
  - Recreated and started `ispa-backend`, which reached `Up (healthy)` status.

---

## 6. Backend Image Identity and Dependency Verification

- **`docker inspect ispa-backend --format "CONTAINER_IMAGE={{.Image}}"`:**
  - `sha256:1812a698e29df014034b3ba58898bc270f92ee3614e04e5ec161dd4f50617adc` (matches newly built image, replacing prior `7137b5abf97e`).
- **In-container Python verification (`docker compose exec -T backend python -c ...`):**
  - `argon2-cffi`: `25.1.0`
  - `PyJWT`: `2.15.1`
  - Imported `app.core.security.password` (`hash_password`, `verify_password`), `app.core.security.jwt` (`create_access_token`, `decode_access_token`), and `app.models.user` (`User`, `__tablename__ = "users"`).
- **In-container Alembic check (`docker compose exec -T backend alembic current`):**
  - `be409f9f12fb (head)`.

---

## 7. Runtime Health Results

- `GET http://localhost:8000/api/v1/health` → **HTTP 200** `{"status":"healthy","service":"intelligent-software-project-analysis"}`
- `GET http://localhost:8000/api/v1/health/database` → **HTTP 200** `{"status":"healthy","database":"connected"}`

---

## 8. Docker PostgreSQL Migration Verification

Verified directly inside `ispa-postgres` (`docker compose exec -T postgres psql -U postgres -d software_intelligence_db`):
- **PostgreSQL version:** `PostgreSQL 16.16 on x86_64-pc-linux-musl`
- **Database:** `software_intelligence_db`
- **Table `public.users` columns:** `id` (`uuid`, not null), `name` (`varchar(150)`, not null), `email` (`varchar(255)`, not null), `password_hash` (`text`, not null), `status` (`varchar(20)`, not null, default `'active'`), `created_at` (`timestamptz`, not null, default `now()`), `updated_at` (`timestamptz`, not null, default `now()`), `last_login_at` (`timestamptz`, nullable).
- **Constraints & Indexes:**
  - `users_pkey` (`PRIMARY KEY (id)`)
  - `uq_users_email` (`UNIQUE (email)`)
  - `ix_users_email_lower` (`UNIQUE, btree (lower(email::text))`)
  - `ck_users_status` (`CHECK (status IN ('active', 'inactive', 'suspended'))`)
  - `ix_users_status` (`btree (status)`)
  - `ix_users_created_at` (`btree (created_at)`)
- **Alembic revision (`SELECT version_num FROM alembic_version;`):** `be409f9f12fb`
- **Users row count (`SELECT count(*) FROM users;`):** `0`

---

## 9. Host PostgreSQL Cleanup Investigation

Inspected Host PostgreSQL on `localhost:5432` before making any change:
- `inet_server_port()`: `5432`
- `current_database()`: `software_intelligence_db`
- `version()`: `PostgreSQL 18.4 on x86_64-windows` (confirmed NOT Docker `16.16`)
- `information_schema.tables` (`public`): `['alembic_version']`
- `alembic_version` schema: `[('version_num', 'character varying')]`
- `SELECT * FROM alembic_version`: `[]` (0 rows)
- `pg_stat_activity`: `[('', 'active')]` (no other application or migration process connected)

---

## 10. Cleanup Action Taken

- **Safely Removed:** Because every safety condition was positively verified (`PostgreSQL 18.4` on port `5432`, database `software_intelligence_db`, `alembic_version` empty with `0` rows, no active dependent processes), `DROP TABLE public.alembic_version` was executed in an asserted transaction on Host PostgreSQL `5432`.

---

## 11. Before-and-After Database Verification

| Database Target | Before Cleanup / Rebuild | After Cleanup / Rebuild |
| --- | --- | --- |
| **Host PostgreSQL 18 (`5432`)** | `public` tables: `['alembic_version']` (`0` rows) | `public` tables: `[]` (`0` tables, clean) |
| **Docker PostgreSQL 16 (`5433` / `ispa-postgres`)** | `users` (`0` rows) + `alembic_version` (`be409f9f12fb`) | `users` (`0` rows) + `alembic_version` (`be409f9f12fb`) — untouched |

---

## 12. Password Utility Smoke-Test Results (Inside `ispa-backend`)

Executed isolated Python check inside `ispa-backend` with a temporary test password (no DB writes):
- `hash_password(...)` produced `$argon2id$`-prefixed salted hash.
- `verify_password(matching, hash)` returned `True`.
- `verify_password('WrongPass', hash)` returned `False`.
- Output: `PASSWORD_SMOKE=OK prefix=$argon2id$`.

---

## 13. JWT Utility Smoke-Test Results (Inside `ispa-backend`)

Executed isolated Python check inside `ispa-backend` with an isolated temporary test secret (never real `JWT_SECRET`, and full tokens were never printed):
- `create_access_token` + `decode_access_token` succeeded with expected UUID `sub`, `type == 'access'`, and all claims `['exp', 'iat', 'jti', 'sub', 'type']`.
- Expired token (`expires_delta=timedelta(seconds=-5)`) raised `ExpiredTokenError`.
- Unsigned `alg='none'` token raised `InvalidTokenError`.
- Output: `JWT_SMOKE=OK claims=['exp', 'iat', 'jti', 'sub', 'type']`.

---

## 14. Regression Test Results

- **Local Backend Pytest Suite (`.\.venv\Scripts\python.exe -m pytest -v`):**
  - **25 passed, 0 failed** in `5.07s` (1 `StarletteDeprecationWarning` on `httpx`):
    - `test_foundation.py`: 11/11 PASSED
    - `test_security_jwt.py`: 7/7 PASSED
    - `test_security_password.py`: 4/4 PASSED
    - `test_user_model.py`: 3/3 PASSED (including rolled-back constraint tests on Docker PostgreSQL `5433`)
- **Frontend:** Untouched (`ispa-frontend` remains `Up (healthy)`).

---

## 15. Files Changed

- **Created:** `docs/PHASE_2_2_1_DOCKER_RUNTIME_AND_DATABASE_CLEANUP_REPORT.md` (this report).
- **Modified:** None — no source files, Dockerfiles, Compose configs, migrations, or tests were modified in Phase 2.2.1.

---

## 16. Remaining Limitations

- Full `pytest` inside `ispa-backend` was not executed directly because `.dockerignore` intentionally excludes `backend/tests/` from the runtime container image; in-container verification was instead performed via targeted dependency import checks, Alembic checks, and isolated Python smoke tests, alongside the full 25-test suite on the host `.venv`.
- In agent shell sessions that inject `HTTP_PROXY`/`HTTPS_PROXY=http://127.0.0.1:53529`, `docker compose build` must unset those shell proxy variables to reach Docker Hub directly (normal user terminals outside the IDE PTY are unaffected).

---

## 17. Final Readiness Recommendation for Phase 2.3

**READY FOR PHASE 2.3** — The Docker backend image is rebuilt with `argon2-cffi` (`25.1.0`) and `PyJWT` (`2.15.1`), `ispa-backend` is running `healthy` with Alembic at `be409f9f12fb (head)`, Docker PostgreSQL `users` schema and constraints are verified, Host PostgreSQL 18 (`5432`) is clean (`[]`), and all 25 backend tests pass.
