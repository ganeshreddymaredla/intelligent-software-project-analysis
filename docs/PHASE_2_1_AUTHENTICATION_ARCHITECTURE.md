# Phase 2.1 — Authentication Architecture & PostgreSQL Database Design

**Project:** Intelligent Software Project Analysis & Decision Support System  
**Phase:** 2.1 — Authentication Architecture & Database Design  
**Status:** Design Specification Only (No authentication code, endpoints, UI screens, or database tables are implemented in Phase 2.1)

---

## 1. Authentication Requirements

The planned authentication subsystem establishes verified user identity for all future software-intelligence workflows (GitHub ingestion, repository analysis, RAG queries, and decision support).

### 1.1 User Registration
- **Inputs:**
  - `name` (display/full name, required)
  - `email` (unique account identifier, required)
  - `password` (minimum 8 characters, 12+ recommended; all characters including special characters permitted; maximum 128 characters to prevent denial-of-service hashing overhead)
  - `confirm_password` (**frontend validation only** — must match `password` before submission; not persisted or required by the backend contract)
- **System-generated attributes:**
  - `id` (server-generated UUIDv4)
  - `status` (defaults to `active`)
  - `created_at` and `updated_at` (server-generated UTC timestamps)

### 1.2 User Login
- **Inputs:** `email` and `password`
- **Behavior:** Normalize email, verify password hash against stored Argon2id digest, confirm account status allows login, record `last_login_at`, and issue an authenticated session/token response.

### 1.3 Account Identity
Each user record maintains:
- Unique user ID (`id`, UUID)
- Unique normalized email address (`email`)
- User name (`name`)
- Memory-hard password hash (`password_hash`)
- Account status (`status`)
- Created timestamp (`created_at`)
- Updated timestamp (`updated_at`)
- Last login timestamp (`last_login_at`, nullable until first successful login)

### 1.4 Account Status
Supported lifecycle states:
- `active` — Default state upon registration; permitted to authenticate and access authorized endpoints.
- `inactive` — Account deactivated or awaiting administrative/lifecycle activation; authentication rejected.
- `suspended` — Account restricted due to security or policy action; authentication rejected.

> **Note:** Account-status management endpoints and administrative workflows are deferred to future phases.

---

## 2. Architecture Overview

The planned authentication subsystem extends the existing Phase 1 layered architecture without altering its separation of concerns:

- **Backend (`backend/app/`):** Continues the existing `API Router -> Service -> Repository -> Database` pipeline backed by `Settings` (`app/core/config.py`), centralized logging (`app/core/logging.py`), centralized exception handlers (`app/core/exceptions.py`), and the single SQLAlchemy `Base` and `get_db()` dependency (`app/database/base.py`, `app/database/session.py`).
- **Frontend (`frontend/src/`):** Extends `AppContext`/`AppRoutes` (`src/routes/AppRoutes.jsx`), `MainLayout` (`src/layouts/MainLayout.jsx`), `Header` (`src/layouts/Header.jsx`), and `apiConfig.js` (`src/services/apiConfig.js`) with authentication state, route guards, and dedicated public auth screens.

---

## 3. Planned Backend Component Structure

*(All items below are planned for Phase 2.2+ and are **not** implemented in Phase 2.1.)*

| Component | Planned Location | Responsibility |
| --- | --- | --- |
| **Auth API Router** | `backend/app/api/v1/endpoints/auth.py` | Exposes `/api/v1/auth/*` routes, parses validated Pydantic schemas, delegates all business rules to `AuthService`, sets/clears auth cookies if cookie transport is enabled. Mounted into `backend/app/api/v1/router.py`. |
| **Auth Service** | `backend/app/services/auth_service.py` | Coordinates email normalization, registration uniqueness checks, constant-time password verification, account status checks, `last_login_at` updates, and JWT issuance. |
| **User Repository** | `backend/app/repositories/user_repository.py` | Encapsulates parameterized SQLAlchemy 2.x queries against `users` (`get_by_id`, `get_by_email`, `create_user`, `update_last_login`). |
| **User Database Model** | `backend/app/models/user.py` | SQLAlchemy 2.x ORM model inheriting from `app.database.base.Base` (re-exported via `app/models/__init__.py` for Alembic discovery). |
| **Password Utility** | `backend/app/core/security/password.py` | Argon2id password hashing and verification wrapper (`argon2-cffi` / `pwdlib`), plus password strength checks. |
| **JWT Utility** | `backend/app/core/security/jwt.py` | Access-token creation and verification using a pinned server-side algorithm (`HS256`), strict `exp`/`sub`/`iat` validation, and explicit rejection of `alg: "none"`. |
| **Auth Dependency** | `backend/app/api/dependencies/auth.py` | Reusable FastAPI `Depends(get_current_user)` and `Depends(get_current_active_user)` resolving the authenticated `User` from the request credential and failing closed (HTTP 401/403) on invalid, expired, or inactive accounts. |
| **Auth & User Schemas** | `backend/app/schemas/auth.py`, `backend/app/schemas/user.py` | Pydantic v2 request/response DTOs (`RegisterRequest`, `LoginRequest`, `UserResponse`, `AuthResponse`, `TokenPayload`). Never expose `password_hash`. |
| **Centralized Config** | `backend/app/core/config.py` | Reuses existing `JWT_SECRET`, `JWT_ALGORITHM`, and `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` settings, adding future cookie/rate-limit/CORS credential settings as needed. |

### Component Interaction Flow
1. `auth.py` router receives an HTTP request and validates payload structure with Pydantic schemas.
2. FastAPI injects `Session` via `get_db()` and constructs `AuthService(user_repository=UserRepository(db), settings=settings)`.
3. `AuthService` calls `password.py` / `jwt.py` utilities and `UserRepository` for persistence.
4. For protected routes in future modules, `Depends(get_current_active_user)` validates the JWT and queries `UserRepository` before the route handler executes.
5. `exceptions.py` translates domain authentication errors (`InvalidCredentialsException`, `EmailAlreadyRegisteredException`, `InactiveAccountException`) into safe JSON responses without leaking internal state.

---

## 4. Planned Frontend Component Structure

*(All items below are planned for future frontend auth phases and are **not** implemented in Phase 2.1.)*

| Component | Planned Location | Responsibility |
| --- | --- | --- |
| **Login Page** | `frontend/src/pages/Login.jsx` | Email/password form reusing `Card`, `Input`, `Button`, and `ErrorMessage`; client-side validation and submission to `POST /api/v1/auth/login`. |
| **Register Page** | `frontend/src/pages/Register.jsx` | Registration form (`name`, `email`, `password`, `confirm_password` frontend check) reusing common UI primitives; submits `{ name, email, password }` to `POST /api/v1/auth/register`. |
| **Auth Context / State** | `frontend/src/context/AuthContext.jsx` | Holds in-memory `user`, `isAuthenticated`, `isLoading`, `login()`, `register()`, and `logout()`. Rehydrates session on mount via `GET /api/v1/auth/me`. |
| **Protected Route Guard** | `frontend/src/routes/ProtectedRoute.jsx` | Wraps `MainLayout` routes in `AppRoutes.jsx`; renders `Loading` while session state resolves and redirects unauthenticated users to `/login`. |
| **API Client / Token Handling** | `frontend/src/services/apiClient.js` | Extends `API_CONFIG.baseUrl` (`src/services/apiConfig.js`) with `credentials: 'include'` (for HttpOnly cookies) and CSRF header attachment for state-changing requests, avoiding `localStorage`/`sessionStorage`. |
| **Logout Handling** | `Header.jsx` + `AuthContext.jsx` | User profile menu action calls `POST /api/v1/auth/logout`, clears in-memory React auth state, and redirects cleanly to `/login` to flush cached component state. |

---

## 5. Planned `users` Table Schema (PostgreSQL + SQLAlchemy 2.x)

The `users` table inherits from the existing `Base(DeclarativeBase)` in `backend/app/database/base.py`.

| Column | PostgreSQL Type | Nullable | Default | Constraints / Notes |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | `NOT NULL` | Application/DB UUIDv4 (`uuid.uuid4` + optional `gen_random_uuid()`) | Primary key (`pk_users`) |
| `name` | `VARCHAR(150)` | `NOT NULL` | — | Trimmed user display name |
| `email` | `VARCHAR(255)` | `NOT NULL` | — | Normalized lowercase email; unique (`uq_users_email`, `ix_users_email_lower`) |
| `password_hash` | `VARCHAR` (`TEXT`) | `NOT NULL` | — | Argon2id encoded hash string; plaintext passwords are never stored |
| `status` | `VARCHAR(20)` | `NOT NULL` | `'active'` | Constrained to `('active', 'inactive', 'suspended')` via CHECK constraint |
| `created_at` | `TIMESTAMP WITH TIME ZONE` | `NOT NULL` | `NOW()` (UTC) | Server default `func.now()` |
| `updated_at` | `TIMESTAMP WITH TIME ZONE` | `NOT NULL` | `NOW()` (UTC) | Server default `func.now()`, updated on row modification (`onupdate=func.now()`) |
| `last_login_at` | `TIMESTAMP WITH TIME ZONE` | `NULL` | `NULL` | Updated only upon successful authentication |

### Timezone Handling
- All timestamp columns (`created_at`, `updated_at`, `last_login_at`) use PostgreSQL `TIMESTAMP WITH TIME ZONE` (`DateTime(timezone=True)` in SQLAlchemy 2.x).
- Application writes always pass timezone-aware UTC datetimes (`datetime.now(timezone.utc)`), and PostgreSQL stores instants normalized to UTC.
- API responses serialize timestamps in ISO-8601 UTC format (e.g., `2026-12-04T06:30:00Z`).

### SQLAlchemy 2.x Reference Specification (Design Only — Not Created)
```python
class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'active'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
```

---

## 6. Database Constraints and Indexes

| Name | Kind | Definition | Purpose |
| --- | --- | --- | --- |
| `pk_users` | Primary Key | `PRIMARY KEY (id)` | Unique surrogate row identity |
| `uq_users_email` | Unique Constraint | `UNIQUE (email)` | Exact-match uniqueness on normalized email |
| `ix_users_email_lower` | Unique Functional Index | `CREATE UNIQUE INDEX ix_users_email_lower ON users (LOWER(email))` | Guarantees case-insensitive email uniqueness at the database level |
| `ck_users_status` | Check Constraint | `CHECK (status IN ('active', 'inactive', 'suspended'))` | Prevents invalid account states |
| `ix_users_status` | B-Tree Index | `INDEX (status)` | Supports efficient filtering by account status |
| `ix_users_created_at` | B-Tree Index | `INDEX (created_at)` | Supports chronological auditing and reporting |

---

## 7. Authentication Security Design

| Security Area | Design Decision |
| --- | --- |
| **Password Hashing** | Use **Argon2id** (memory-hard KDF with unique per-user cryptographic salts). Baseline parameters aligned with OWASP recommendations (e.g., memory >= 19 MiB–64 MiB, iterations >= 2, parallelism >= 1). Password policy: minimum 8 characters (12+ recommended), up to 128 characters, permitting all printable/special characters without arbitrary composition restrictions. |
| **JWT Access-Token Strategy** | Signed JWT access tokens containing `sub` (user UUID), `iat`, `exp`, `jti` (unique token ID), and `type: "access"`. Verification **must** pin the expected algorithm (`settings.JWT_ALGORITHM = "HS256"`) and explicitly reject `"none"` or unverified header algorithm switching. |
| **Access-Token Expiration** | Short-lived access tokens controlled by `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` (default `30` minutes, configurable down to `15` minutes for stricter deployments). Every protected request must validate `exp` and `iat`. |
| **Refresh-Token Strategy (Future)** | Future phase will introduce opaque cryptographically random refresh tokens (`secrets.token_urlsafe`) stored as SHA-256 hashes in a `refresh_tokens` table with rotation on use, reuse detection (revoking token family on replay), and revocation on logout/deactivation. |
| **Secret Management** | `JWT_SECRET` is loaded strictly from environment variables (or KMS/secret manager in production). No hardcoded fallback literals in code; production startup must fail closed if `JWT_SECRET` is missing or below 256 bits of entropy. |
| **Email Normalization** | All emails are trimmed and lowercased (`email.strip().lower()`) before lookup, registration, and storage, backed by the database `LOWER(email)` unique index. |
| **Login Error Handling & Enumeration Protection** | Failed logins (unknown email, wrong password, or non-active status) return a uniform generic `401 Unauthorized` message (`"Invalid email or password."`). When an email does not exist, execute a dummy Argon2id verification against a precomputed hash to keep response latency consistent and mitigate timing-based user enumeration. |
| **Registration Enumeration Considerations** | Rate-limit registration by IP and apply uniform validation timing; return generic conflict/status handling according to product UX policy without exposing internal database errors. |
| **Brute-Force & Rate Limiting** | Apply rate limiting (e.g., sliding-window per IP + email key) on `POST /api/v1/auth/login` and `POST /api/v1/auth/register` (returning `429 Too Many Requests` with `Retry-After`) before database/hashing work where possible. |
| **Frontend Token Storage & CSRF** | **Do not store JWTs or session tokens in `localStorage` or `sessionStorage`** (mitigates XSS token exfiltration). Recommended transport: server-set `HttpOnly`, `Secure` (HTTPS), `SameSite=Lax` cookies prefixed with `__Host-` in production HTTPS (`__Host-access_token`), paired with CSRF protection (Double Submit Cookie or Synchronizer Token) on all state-changing routes (`POST /auth/logout`, etc.). An acceptable alternative if Bearer headers are ever required is holding short-lived access tokens strictly in React memory paired with an `HttpOnly` refresh cookie. |
| **Production Transport & Caching** | Enforce HTTPS (TLS 1.2+) in production so `Secure` cookies and credentials are encrypted in transit; return `Cache-Control: no-store` on all `/api/v1/auth/*` responses; maintain strict CORS (`allow_credentials=True` with explicit `FRONTEND_URL` allowlist, never `*`). |

---

## 8. Planned API Contracts (Design Specifications Only)

Base prefix: `/api/v1` (preserving existing `GET /api/v1/health` and `GET /api/v1/health/database`).

### 8.1 `POST /api/v1/auth/register`
- **Authentication:** Public (rate-limited).
- **Request Body (`application/json`):**
  ```json
  {
    "name": "Ada Lovelace",
    "email": "ada@example.com",
    "password": "correct-horse-battery-staple"
  }
  ```
- **Validation Rules:**
  - `name`: non-empty trimmed string, 1–150 characters.
  - `email`: valid email syntax, normalized to lowercase, max 255 characters.
  - `password`: 8–128 characters.
- **Success Response (`201 Created`):**
  ```json
  {
    "user": {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "name": "Ada Lovelace",
      "email": "ada@example.com",
      "status": "active",
      "created_at": "2026-12-04T06:30:00Z"
    }
  }
  ```
- **Status Codes:**
  - `201 Created` — Account created.
  - `409 Conflict` — Email already registered (or uniform anti-enumeration policy if adopted).
  - `422 Unprocessable Entity` — Schema validation failure.
  - `429 Too Many Requests` — Rate limit exceeded.
  - `503 Service Unavailable` — Database unavailable.

### 8.2 `POST /api/v1/auth/login`
- **Authentication:** Public (rate-limited).
- **Request Body (`application/json`):**
  ```json
  {
    "email": "ada@example.com",
    "password": "correct-horse-battery-staple"
  }
  ```
- **Success Response (`200 OK`):**
  - Sets `HttpOnly`, `Secure` (in HTTPS), `SameSite=Lax` session cookie (`__Host-access_token` in production) and `Cache-Control: no-store`.
  ```json
  {
    "authenticated": true,
    "token_type": "cookie",
    "expires_in": 1800,
    "user": {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "name": "Ada Lovelace",
      "email": "ada@example.com",
      "status": "active",
      "last_login_at": "2026-12-04T06:31:00Z"
    }
  }
  ```
- **Status Codes:**
  - `200 OK` — Authentication succeeded.
  - `401 Unauthorized` — Generic `"Invalid email or password."` (covers unknown email, bad password, or non-active status).
  - `422 Unprocessable Entity` — Malformed email or missing fields.
  - `429 Too Many Requests` — Brute-force rate limit triggered.

### 8.3 `GET /api/v1/auth/me`
- **Authentication:** Required (`Depends(get_current_active_user)`).
- **Request Body:** None.
- **Success Response (`200 OK`, `Cache-Control: no-store`):**
  ```json
  {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "name": "Ada Lovelace",
    "email": "ada@example.com",
    "status": "active",
    "created_at": "2026-12-04T06:30:00Z",
    "updated_at": "2026-12-04T06:31:00Z",
    "last_login_at": "2026-12-04T06:31:00Z"
  }
  ```
- **Status Codes:**
  - `200 OK` — Valid authenticated active user.
  - `401 Unauthorized` — Missing, expired, or invalid token/cookie.
  - `403 Forbidden` — User exists but account status is `inactive` or `suspended`.

### 8.4 `POST /api/v1/auth/logout`
- **Authentication:** Required (plus CSRF validation when using cookie transport).
- **Request Body:** None.
- **Success Response (`200 OK`, `Cache-Control: no-store`):**
  - Clears auth cookie(s) with `Max-Age=0`; in future refresh-token/revocation phases, revokes the refresh token family or records `jti` revocation.
  ```json
  {
    "authenticated": false,
    "message": "Logged out successfully."
  }
  ```
- **Status Codes:**
  - `200 OK` — Session cleared.
  - `401 Unauthorized` — Missing or invalid session.
  - `403 Forbidden` — Missing or invalid CSRF token.

---

## 9. Planned Authentication Flow & Architecture Diagrams

*(The diagrams below depict the planned Phase 2.2+ design; none of these flows exist yet in Phase 2.1.)*

### 9.1 Planned Registration Flow
```mermaid
sequenceDiagram
    actor User
    participant FE as "React Frontend"
    participant API as "FastAPI Auth Router"
    participant Svc as "AuthService"
    participant Sec as "Argon2id Utility"
    participant Repo as "UserRepository"
    participant DB as "PostgreSQL (users)"

    User->>FE: Submit name, email, password, confirm_password
    FE->>FE: Validate password == confirm_password
    FE->>API: POST /api/v1/auth/register
    API->>Svc: register(name, email, password)
    Svc->>Svc: Normalize email (strip + lower)
    Svc->>Repo: get_by_email(normalized_email)
    Repo->>DB: SELECT ... WHERE LOWER(email) = $1
    DB-->>Repo: None
    Svc->>Sec: hash_password(password)
    Sec-->>Svc: Argon2id password_hash
    Svc->>Repo: create_user(id, name, email, password_hash, status='active')
    Repo->>DB: INSERT INTO users (...)
    DB-->>Repo: User row
    Repo-->>Svc: User model
    Svc-->>API: UserResponse (no password_hash)
    API-->>FE: 201 Created
```

### 9.2 Planned Login Flow
```mermaid
sequenceDiagram
    actor User
    participant FE as "React Frontend"
    participant API as "FastAPI Auth Router"
    participant Svc as "AuthService"
    participant Sec as "Argon2id + JWT Utils"
    participant Repo as "UserRepository"
    participant DB as "PostgreSQL (users)"

    User->>FE: Submit email and password
    FE->>API: POST /api/v1/auth/login
    API->>Svc: authenticate(email, password)
    Svc->>Svc: Normalize email
    Svc->>Repo: get_by_email(normalized_email)
    Repo->>DB: SELECT ... WHERE LOWER(email) = $1
    alt User not found
        Svc->>Sec: Dummy Argon2id verify (timing protection)
        Svc-->>API: InvalidCredentialsException
        API-->>FE: 401 Unauthorized (generic message)
    else User found
        Svc->>Sec: verify_password(password, user.password_hash)
        alt Password mismatch or status != active
            Svc-->>API: InvalidCredentialsException
            API-->>FE: 401 Unauthorized (generic message)
        else Valid credentials and active status
            Svc->>Repo: update_last_login(user.id, utc_now)
            Repo->>DB: UPDATE users SET last_login_at = $1
            Svc->>Sec: create_access_token(sub=user.id, exp=...)
            Sec-->>Svc: Signed JWT
            Svc-->>API: Auth result + UserResponse
            API-->>FE: 200 OK + Set-Cookie (HttpOnly, Secure, SameSite=Lax)
        end
    end
```

### 9.3 Planned Protected API Request Flow
```mermaid
sequenceDiagram
    participant FE as "React Frontend"
    participant Dep as "get_current_active_user"
    participant JWT as "JWT Utility"
    participant Repo as "UserRepository"
    participant DB as "PostgreSQL"
    participant Route as "Protected Endpoint"

    FE->>Dep: Request + HttpOnly Cookie (and CSRF header on mutations)
    Dep->>JWT: decode_access_token(token, alg='HS256')
    alt Missing, expired, or invalid JWT
        Dep-->>FE: 401 Unauthorized
    else Valid JWT payload
        Dep->>Repo: get_by_id(sub)
        Repo->>DB: SELECT ... FROM users WHERE id = $1
        alt User missing or status != active
            Dep-->>FE: 401 / 403 Forbidden
        else Active User
            Dep-->>Route: Inject current_user
            Route-->>FE: 200 OK (Authorized Response)
        end
    end
```

### 9.4 Planned Authentication Backend Component Architecture
```mermaid
flowchart TD
    Router["Auth Router (/api/v1/auth)"] --> Schemas["Auth & User Schemas"]
    Router --> Service["AuthService"]
    Dep["Auth Dependency (get_current_active_user)"] --> JWTUtil["JWT Utility (HS256)"]
    Dep --> Repo["UserRepository"]
    Service --> PassUtil["Password Utility (Argon2id)"]
    Service --> JWTUtil
    Service --> Repo
    Service --> Config["Settings (config.py)"]
    Repo --> Model["User ORM Model (models/user.py)"]
    Model --> Base["SQLAlchemy Base (database/base.py)"]
    Repo --> Session["get_db() Session (database/session.py)"]
    Session --> PG["PostgreSQL (software_intelligence_db)"]
```

### 9.5 Planned Database Relationship Structure (Current + Future Extensibility)
```mermaid
erDiagram
    USERS {
        uuid id PK
        varchar name
        varchar email UK
        varchar password_hash
        varchar status
        timestamptz created_at
        timestamptz updated_at
        timestamptz last_login_at
    }
    REFRESH_TOKENS_FUTURE["REFRESH_TOKENS (Future)"] {
        uuid id PK
        uuid user_id FK
        varchar token_hash UK
        timestamptz expires_at
        timestamptz revoked_at
    }
    PASSWORD_RESET_TOKENS_FUTURE["PASSWORD_RESET_TOKENS (Future)"] {
        uuid id PK
        uuid user_id FK
        varchar token_hash UK
        timestamptz expires_at
        timestamptz used_at
    }
    OAUTH_ACCOUNTS_FUTURE["OAUTH_ACCOUNTS (Future GitHub Link)"] {
        uuid id PK
        uuid user_id FK
        varchar provider
        varchar provider_user_id
    }
    USER_ROLES_FUTURE["ROLES (Future RBAC)"] {
        uuid id PK
        varchar name UK
    }

    USERS ||--o{ REFRESH_TOKENS_FUTURE : "may own (future)"
    USERS ||--o{ PASSWORD_RESET_TOKENS_FUTURE : "may request (future)"
    USERS ||--o{ OAUTH_ACCOUNTS_FUTURE : "may link (future)"
    USERS }o--o{ USER_ROLES_FUTURE : "may hold (future)"
```

---

## 10. Future Extensibility

The `users` table and layered service design allow additive evolution without breaking changes:
- **Password Reset:** Add a `password_reset_tokens` table referencing `users.id` storing hashed single-use expiring tokens (`token_hash`, `expires_at`, `used_at`).
- **Email Verification:** Add `email_verified_at` (nullable `TIMESTAMPTZ`) to `users` and an `email_verification_tokens` table referencing `users.id`.
- **Refresh Tokens:** Add a `refresh_tokens` table referencing `users.id` (`token_hash`, `family_id`, `expires_at`, `revoked_at`) enabling rotation and revocation on logout.
- **User Roles & Permissions (RBAC):** Add `roles`, `permissions`, `user_roles`, and `role_permissions` tables referencing `users.id`, enforced via a `require_roles(...)` dependency wrapping `get_current_active_user`.
- **GitHub Account Linking:** Add an `oauth_accounts` / `github_connections` table referencing `users.id` (`provider`, `provider_account_id`, encrypted/KMS-protected token reference) keeping OAuth credentials decoupled from core `users`.

---

## 11. Database Migration Strategy (Alembic)

Existing Alembic setup (`backend/alembic.ini` and `backend/alembic/env.py`) already imports `Base` from `app.database.base`, imports `app.models`, sets `target_metadata = Base.metadata`, and loads `get_settings().resolved_database_url` dynamically.

When implementing `users` in the next phase:
1. Define `User(Base)` in `backend/app/models/user.py` and import `User` inside `backend/app/models/__init__.py`.
2. Generate the revision:
   ```powershell
   alembic revision --autogenerate -m "create_users_table"
   ```
3. Inspect the generated `upgrade()` and `downgrade()` functions to verify:
   - `pk_users`, `uq_users_email`, `ix_users_email_lower`, `ck_users_status`, `ix_users_status`, and `ix_users_created_at` are explicitly present.
   - `downgrade()` cleanly drops all indexes, constraints, and the `users` table in reverse order.
4. Apply the migration in target environments (`alembic upgrade head`) and roll back safely if needed (`alembic downgrade -1`).
5. **Phase 2.1 constraint:** No migration file is generated or executed now; `backend/alembic/versions/` remains empty (`.gitkeep` only).

---

## 12. Planned Implementation Sequence for Upcoming Phase 2 Prompts

1. **Phase 2.2 — User Model, Migration & Security Utilities:** Implement `User` model, generate/apply `create_users_table` Alembic migration, add Argon2id password utility, JWT utility, and unit tests.
2. **Phase 2.3 — Auth API Endpoints & Dependency Layer:** Implement `UserRepository`, `AuthService`, Pydantic auth/user schemas, `/api/v1/auth/*` endpoints, `get_current_active_user`, rate limiting, and API integration tests.
3. **Phase 2.4 — Frontend Authentication UI & Route Protection:** Implement `AuthContext`, `Login.jsx`, `Register.jsx`, `ProtectedRoute`, logout integration in `Header.jsx`, and end-to-end verification.
