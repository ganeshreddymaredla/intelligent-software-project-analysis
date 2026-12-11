# Phase 2.1 — Authentication Design Validation Report

**Project:** Intelligent Software Project Analysis & Decision Support System  
**Date:** 2026-12-04  
**Phase:** Phase 2.1 — Authentication Architecture & Database Design  

---

## 1. Existing Architecture Inspected

Before authoring the Phase 2.1 design, the following project artifacts were inspected:

- **Validation Baseline:** `docs/PHASE_1_6_FOUNDATION_VALIDATION_REPORT.md`
- **Backend Architecture:**
  - `backend/app/main.py` (FastAPI app factory, CORS, security headers middleware, exception handlers, `/api/v1` mount)
  - `backend/app/api/v1/router.py` (currently mounts only `health.router`)
  - `backend/app/core/config.py` (already prepares `JWT_SECRET`, `JWT_ALGORITHM="HS256"`, `JWT_ACCESS_TOKEN_EXPIRE_MINUTES=30`, `FRONTEND_URL`, `BACKEND_URL`)
  - `backend/app/database/base.py`, `backend/app/database/session.py`, `backend/app/models/base.py` (centralized `Base(DeclarativeBase)` and `get_db()`)
  - `backend/alembic.ini` and `backend/alembic/env.py` (`target_metadata = Base.metadata`, dynamic `resolved_database_url`)
- **Frontend Architecture:**
  - `frontend/src/routes/AppRoutes.jsx` (9 placeholder module routes + `NotFound`)
  - `frontend/src/layouts/MainLayout.jsx` & `frontend/src/layouts/Header.jsx` (existing layout and profile/settings header placeholders)
  - `frontend/src/context/AppContext.jsx` (sidebar/drawer UI state)
  - `frontend/src/services/apiConfig.js` (`VITE_API_BASE_URL`)
- **Database State:** Verified `Base.metadata.tables` count is `0`, `backend/alembic/versions/` contains only `.gitkeep`, and PostgreSQL `public` schema contains `0` tables.

---

## 2. Key Design Decisions

1. **Layered Backend Extension:** Preserve the existing `API Router -> Service -> Repository -> Database` pattern by adding `endpoints/auth.py`, `services/auth_service.py`, `repositories/user_repository.py`, `models/user.py`, `schemas/auth.py`, `schemas/user.py`, `core/security/password.py`, `core/security/jwt.py`, and `api/dependencies/auth.py` in upcoming Phase 2 implementation prompts.
2. **PostgreSQL `users` Schema:** Use UUID primary keys, `VARCHAR(150)` name, normalized lowercase `VARCHAR(255)` email with both `UNIQUE (email)` and `CREATE UNIQUE INDEX ix_users_email_lower ON users (LOWER(email))`, Argon2id `password_hash`, `status` constrained via CHECK to `('active', 'inactive', 'suspended')`, and timezone-aware UTC `TIMESTAMP WITH TIME ZONE` columns (`created_at`, `updated_at`, nullable `last_login_at`).
3. **Password & Token Security:**
   - Hash passwords with **Argon2id**; allow 8–128 characters including special characters; keep `confirm_password` strictly frontend-only.
   - Pin JWT verification algorithm to `HS256` from server config and explicitly reject `"none"`.
   - Protect against account enumeration via uniform `401` login error messages (`"Invalid email or password."`) and dummy Argon2id verification on missing emails.
   - Recommend `HttpOnly`, `Secure`, `SameSite=Lax` `__Host-` cookie transport paired with CSRF protection (avoiding `localStorage`/`sessionStorage` token storage).
4. **Alembic Migration Continuity:** Reuse the existing `backend/alembic/env.py` setup unchanged; introduce `users` via a single `alembic revision --autogenerate -m "create_users_table"` step in Phase 2.2 with an explicit `downgrade()` rollback path.
5. **Frontend Auth Structure:** Plan dedicated `Login.jsx`, `Register.jsx`, `AuthContext.jsx`, `ProtectedRoute.jsx`, and `apiClient.js` using existing light-theme primitives (`Card`, `Input`, `Button`, `ErrorMessage`, `Loading`).

---

## 3. Files Created or Modified

### Created
- `docs/PHASE_2_1_AUTHENTICATION_ARCHITECTURE.md` — Full authentication architecture, schema, constraints/indexes, security design, API contracts, 5 Mermaid diagrams, extensibility notes, and migration/implementation roadmap.
- `docs/PHASE_2_1_AUTHENTICATION_DESIGN_VALIDATION_REPORT.md` — This validation report.

### Modified
- None — No backend code, frontend code, Dockerfiles, Compose configs, or environment templates were modified.

---

## 4. Validation Performed

| Check | Command / Method | Result |
| --- | --- | --- |
| SQLAlchemy metadata inspection | `python -c "from app.database.base import Base; import app.models; print('BASE_TABLES:', len(Base.metadata.tables))"` | **PASSED** (`BASE_TABLES: 0`) |
| Docker PostgreSQL schema check | `docker compose exec -T postgres psql -U postgres -d software_intelligence_db -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public';"` | **PASSED** (`0` tables) |
| Alembic versions directory check | `Get-ChildItem backend\alembic\versions` | **PASSED** (only `.gitkeep`, no migrations generated) |
| Backend test suite regression | `.\backend\.venv\Scripts\python.exe -m pytest backend\tests -v --rootdir=backend -c backend\pytest.ini` | **PASSED** (`11 passed, 0 failed` in `3.61s`, including `test_alembic_configuration_loads_base_metadata` and `test_live_postgresql_select_1_and_health_endpoint`) |
| Architecture & contract completeness review | Manual audit against Phase 2.1 Sections 2–9 | **PASSED** (all 12 architecture sections and 5 Mermaid diagrams verified present) |

---

## 5. Dependencies Added

- **None.** No packages were added to `backend/requirements.txt` or `frontend/package.json`.

---

## 6. Database Changes

- **None.** Both host PostgreSQL 18 (`software_intelligence_db`) and Docker PostgreSQL (`ispa-postgres`) remain untouched with `0` domain tables and `0` Alembic revisions.

---

## 7. Unresolved Design Decisions (To Finalize Before Phase 2.2/2.3)

1. **Registration Duplicate-Email Policy:** Decide whether `POST /api/v1/auth/register` returns `409 Conflict` directly for better developer UX or uses a uniform non-enumerating response (once email verification is enabled).
2. **Auth Transport Choice in Phase 2.2:** Confirm primary reliance on `HttpOnly; Secure; SameSite=Lax` cookies (`__Host-` prefix in HTTPS + CSRF Double Submit / Synchronizer Token) versus keeping short-lived access tokens strictly in React memory with an `HttpOnly` refresh cookie.
3. **Rate-Limiting Store:** Decide between single-instance in-memory sliding-window rate limiting for early Phase 2 versus introducing Redis if multi-worker horizontal scaling is targeted early.
4. **Account Activation Flow:** Confirm whether newly registered `active` accounts require email verification before accessing analysis endpoints in Phase 2 or remain immediately active until email infrastructure is added.

---

## 8. Confirmation of Strict Scope Compliance

- **Confirmed:** Zero authentication functionality was implemented in Phase 2.1. No login, registration, JWT generation, Argon2id hashing, auth middleware, frontend auth screens, `users` table, or Alembic migrations were created.
