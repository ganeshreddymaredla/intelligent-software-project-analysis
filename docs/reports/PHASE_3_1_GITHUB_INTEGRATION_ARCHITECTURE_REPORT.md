# Phase 3.1 — GitHub Repository Integration Architecture & Database Design

**Project:** Intelligent Software Project Analysis & Decision Support System  
**Date:** 2026-12-04  
**Phase:** Phase 3.1 — GitHub Integration Architecture & Database Design  
**Status:** Design Specification Only — No source code, database tables, migrations, packages, Neo4j nodes, or ChromaDB collections were modified or created.

> **Labeling Convention Used Throughout This Report**  
> - **[CONFIRMED FACT]**: Directly observed in inspected repository files or verified in official GitHub documentation.  
> - **[RECOMMENDATION]**: Proposed architectural, schema, security, or UI design choice for Phase 3.2+.  
> - **[ASSUMPTION]**: Explicit baseline condition assumed until user approval or downstream configuration is finalized.

---

## 1. Inspection Summary

Inspected the complete codebase and environment prior to authoring this design:

- **Backend Application (`backend/app/`):**
  - `main.py` — FastAPI factory (`create_app`), `CORSMiddleware` (`allow_origins=settings.cors_origins`, `allow_credentials=True`, `allow_methods=["GET", "POST", "OPTIONS"]`, `allow_headers=["Authorization", "Content-Type", settings.CSRF_HEADER_NAME]`), security headers middleware, centralized exception handlers (`exceptions.py`), `/api/v1` router mount.
  - `api/v1/router.py` — Mounts `health.router` and `auth.router` (`/auth`).
  - `api/dependencies/auth.py` — Synchronous `get_auth_service` and `get_current_active_user` reading `HttpOnly` JWT cookie (`AUTH_COOKIE_NAME`) and querying PostgreSQL via `UserRepository`.
  - `core/config.py` — Pydantic `Settings` already containing reserved GitHub placeholders (`GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GITHUB_ACCESS_TOKEN` alias `GITHUB_TOKEN`), Neo4j placeholders (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`), ChromaDB placeholders (`CHROMA_HOST`, `CHROMA_PORT`), and strict `JWT_SECRET` / cookie / CSRF / rate-limit settings.
  - `database/base.py` & `database/session.py` — Single SQLAlchemy 2.x declarative `Base`, lazy `_engine` (`pool_pre_ping=True`, `pool_size=5`, `max_overflow=10`), `SessionLocal()`, and `get_db()`.
  - `models/__init__.py` & `models/user.py` — Only `User` ORM model registered (`users` table via Alembic revision `be409f9f12fb_create_users_table.py`).
  - `integrations/github/` — Contains placeholder `README.md` and `__init__.py` reserving the package for rate-limit-aware GitHub REST & OAuth integration.
  - `backend/requirements.txt` — Includes `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `sqlalchemy`, `psycopg[binary]`, `alembic`, `python-dotenv`, `argon2-cffi`, `PyJWT`, `pytest`, and `httpx`.
- **Frontend Application (`frontend/src/`):**
  - `App.jsx` & `routes/AppRoutes.jsx` — Wraps `<AppRoutes />` in `<AppProvider>` and `<AuthProvider>`; public `/login` & `/register`; `<ProtectedRoute />` wrapping `<MainLayout />` and 9 module routes (`/`, `/repositories`, `/issues`, `/pull-requests`, `/commits`, `/ai-assistant`, `/knowledge-graph`, `/impact-analysis`, `/decision-support`).
  - `services/apiClient.js` & `context/AuthContext.jsx` — Centralized `fetch` client with `credentials: 'include'`, CSRF bootstrap + `X-CSRF-Token`, in-memory `csrfTokenRef`, zero `localStorage`/`sessionStorage` token storage.
  - `pages/Repositories.jsx`, `Issues.jsx`, `PullRequests.jsx`, `Commits.jsx` — Currently reuse `PlaceholderPage` with `PageHeader`, `Card`, `EmptyState`, and `Badge`.
- **Infrastructure & AI Placeholders:**
  - `docker-compose.yml` — Healthy services `ispa-postgres` (`postgres:16-alpine`, `5433->5432`), `ispa-neo4j` (`neo4j:5-community`, `7474`, `7687`), `ispa-chromadb` (`chromadb/chroma:latest`, `8001->8000`), `ispa-backend` (`8000`), and `ispa-frontend` (`5173`).
  - `ai/` (`agents/`, `embeddings/`, `knowledge_graph/`, `preprocessing/`, `rag/`, `similarity/`) — Placeholder packages only (`README.md` + `__init__.py`).

---

## 2. Existing Architecture Assessment & Discrepancies

### Strengths Confirmed
1. **Clean Layered Backend:** `API Router -> Service -> Repository -> Database` is consistently enforced across health and authentication modules and extends naturally to `app/integrations/github/`.
2. **Database & Migration Continuity:** `backend/alembic/env.py` imports `Base` and `app.models` automatically, ensuring future SQLAlchemy models generate clean Alembic migrations onto the same schema.
3. **Authentication Foundation:** `Depends(get_current_active_user)` and double-submit CSRF (`Depends(require_csrf)`) are production-ready building blocks for protecting GitHub OAuth initiation, repository selection, and sync triggers.

### Inconsistencies & Gaps Between Current State and Phase 3 Requirements

| Area | Current Observed State **[CONFIRMED FACT]** | Gap / Architectural Implication **[RECOMMENDATION]** |
| --- | --- | --- |
| **CORS HTTP Methods** | `backend/app/main.py` allows only `GET`, `POST`, `OPTIONS`. | Future account disconnect or repository removal endpoints using `DELETE` or `PATCH` will fail browser CORS preflight unless `allow_methods` is extended (`GET`, `POST`, `PATCH`, `DELETE`, `OPTIONS`) or `POST` actions are used consistently. Recommend extending CORS methods carefully in Phase 3.2+. |
| **GitHub Config Settings** | `config.py`, `.env.example`, and `docker-compose.yml` only define `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, and `GITHUB_ACCESS_TOKEN`. | Missing `GITHUB_OAUTH_REDIRECT_URI`, `GITHUB_OAUTH_SCOPES`, `GITHUB_API_BASE_URL`, `GITHUB_TOKEN_ENCRYPTION_KEY`, `GITHUB_TOKEN_ENCRYPTION_KEY_VERSION`, and `GITHUB_WEBHOOK_SECRET`. Also note `GITHUB_ACCESS_TOKEN` reflects static single-token usage, whereas multi-user OAuth requires per-user encrypted storage in PostgreSQL. |
| **Encryption Dependency** | `backend/requirements.txt` contains `argon2-cffi` and `PyJWT`, but no symmetric AEAD encryption library. | Phase 3.2 will need `cryptography` (for AES-256-GCM or Fernet key-versioned token encryption) added via dependency approval before storing OAuth tokens. |
| **Sync Execution Model** | Current FastAPI endpoints and SQLAlchemy sessions (`Session`) are synchronous. | Multi-page repository artifact ingestion cannot block HTTP request threads; manual sync endpoints should enqueue/start background work (`202 Accepted` + job ID) using short-lived `SessionLocal()` batches and decoupled sync workers in Phase 3.4+. |
| **Stale Phase Labels in Docs/UI** | `docs/architecture.md`, `docs/technology-stack.md`, and `frontend/src/utils/navigation.js` (`APP_INFO.phase = 'Phase 1 Foundation'`) predate completed Phase 2 auth. | Minor documentation/cosmetic drift; do not modify outside authorized phases (update `APP_INFO` when updating frontend UI in Phase 3.5). |

---

## 3. GitHub API Research and References

### Confirmed GitHub API Behavior **[CONFIRMED FACT]**

1. **OAuth Web Application Flow:**
   - Redirect user to `https://github.com/login/oauth/authorize` with `client_id`, `redirect_uri`, space-delimited `scope`, and unguessable `state`.
   - Exchange temporary `code` on server via `POST https://github.com/login/oauth/access_token` (`Accept: application/json`) using `client_id`, `client_secret`, `code`, and `redirect_uri`.
   - Generating/refreshing OAuth user access tokens enforces a dedicated limit (2,000 token requests/hour).
   - Official docs: [Authorizing OAuth apps](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps)
2. **OAuth Scopes & Token Expiration:**
   - `read:user`: Read-only access to user profile details.
   - `repo`: Full access to public and private repositories (including issues, PRs, commits, statuses, and repository hooks). GitHub OAuth Apps do not offer a narrower read-only private-repository scope than `repo` (only `public_repo` restricts access to public repositories).
   - Opt-in Expiring OAuth Tokens: Requesting `offline_access` (when configured/enabled on the OAuth App) issues an **8-hour** access token and a **6-month** refresh token (`POST https://github.com/login/oauth/access_token` with `grant_type=refresh_token`); standard OAuth App tokens otherwise remain active until manually revoked.
   - Official docs: [Scopes for OAuth apps](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps)
3. **REST API vs. GraphQL API:**
   - **REST API v3:** Authenticated requests allow **5,000 requests/hour** per user/token (`X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` in UTC epoch seconds). Supports `Link` header pagination (`rel="next"`, `rel="prev"`, `rel="first"`, `rel="last"`; `per_page` default `30`, max `100`), `since` ISO-8601 filtering on issues/comments/commits, and **conditional requests via `ETag` / `If-None-Match`** returning `304 Not Modified` (which **do not count** against the primary hourly rate limit).
   - **REST Issues Nuance:** `GET /repos/{owner}/{repo}/issues` returns **both** issues and pull requests (distinguishable via the `pull_request` object key, while `GET /repos/{owner}/{repo}/pulls` is required for PR-specific IDs and merge/branch details).
   - **GraphQL API v4:** Enforces **5,000 points/hour**, uses Relay cursor pagination (`pageInfo { endCursor hasNextPage }`), and lacks native HTTP `ETag`/`304` conditional caching.
   - Official docs: [Rate limits for the REST API](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api), [Using pagination in the REST API](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api), [Best practices for using the REST API](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api), [REST API Issues](https://docs.github.com/en/rest/issues/issues), [Resource limitations for GraphQL](https://docs.github.com/en/graphql/overview/rate-limits-and-query-limits-for-the-graphql-api)
4. **Secondary Rate Limits:**
   - Burst concurrency (>100 concurrent requests), CPU/point spikes, or rapid mutations trigger `403` / `429`. GitHub requires respecting `Retry-After` first, then `X-RateLimit-Reset` if `X-RateLimit-Remaining == 0`, otherwise waiting at least 60 seconds with exponential backoff and serial queuing.
5. **Webhooks & Signature Security:**
   - Signed via `X-Hub-Signature-256` (`sha256=<hex>`) HMAC-SHA256 over the **raw unparsed HTTP body**; deduplicated via `X-GitHub-Delivery` UUID; webhook receivers must respond within **10 seconds**.
   - Official docs: [Validating webhook deliveries](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries), [Best practices for using webhooks](https://docs.github.com/en/webhooks/using-webhooks/best-practices-for-using-webhooks)

### Architectural Recommendation: REST First + Optional GraphQL Later **[RECOMMENDATION]**
- Use **GitHub REST API v3** over `httpx` in Phase 3 for all discovery and artifact ingestion: `ETag`/`If-None-Match` conditional checks dramatically conserve user rate limits on incremental syncs, `Link` pagination is uniform across all 10 artifact types, and per-artifact sync jobs stay modular.
- Reserve **GraphQL v4** for a later optimization phase if deep PR + review + nested comment batching creates REST request-count bottlenecks.
- Start with **manual + incremental cursor synchronization** in Phase 3.3–3.5; defer **webhooks** to Phase 3.6 once a public TLS ingress URL exists and core sync idempotency is proven.

---

## 4. OAuth Architecture

### End-to-End Connection Flow **[RECOMMENDATION]**

```mermaid
sequenceDiagram
    autonumber
    participant Browser as React Frontend
    participant API as FastAPI Backend
    participant DB as PostgreSQL
    participant GH as GitHub OAuth and REST API

    Browser->>API: POST /api/v1/github/oauth/start (HttpOnly JWT Cookie + X-CSRF-Token)
    API->>API: Verify get_current_active_user + require_csrf
    API->>DB: Store hashed state nonce + PKCE verifier (expires in 10 min, bound to user.id)
    API-->>Browser: 200 { authorization_url: "https://github.com/login/oauth/authorize?..." }
    Browser->>GH: Full-page navigation to GitHub authorize URL
    GH-->>Browser: Redirect to /api/v1/github/oauth/callback?code=...&state=... (or ?error=access_denied)
    Browser->>API: GET /api/v1/github/oauth/callback (with HttpOnly JWT Cookie)
    API->>DB: Atomically validate & consume single-use state bound to current user.id
    API->>GH: POST https://github.com/login/oauth/access_token (client_id, client_secret, code, code_verifier)
    GH-->>API: { access_token, scope, token_type, [refresh_token, expires_in] }
    API->>GH: GET https://api.github.com/user (Bearer access_token)
    GH-->>API: { id, login, name, avatar_url, html_url, type }
    API->>API: Encrypt token(s) via AES-256-GCM (GITHUB_TOKEN_ENCRYPTION_KEY)
    API->>DB: Upsert github_accounts + github_connections (status='active')
    API-->>Browser: 302 Redirect -> FRONTEND_URL/repositories?github=connected (tokens never in URL/JSON)
```

### Critical Security Rules for OAuth **[RECOMMENDATION]**
1. **Strict State-to-User Binding:** Store `sha256(state)` + `code_verifier` + `user_id` + `expires_at` (`10` minutes TTL) in `github_oauth_states`, consumed atomically (`UPDATE ... WHERE consumed_at IS NULL`) only if `current_user.id == state_row.user_id`. Prevents Login CSRF / account-linking fixation attacks.
2. **Scope Strategy:** Request `read:user repo` (plus `offline_access` if expiring OAuth tokens are enabled on the GitHub OAuth App). Offer an optional `"public-only"` connect mode (`read:user public_repo`) later if users prefer not to grant private repository access.
3. **Token Storage Isolation:** Never send `access_token` or `refresh_token` in JSON responses, query params, JWT claims, cookies, or logs. Keep `GITHUB_TOKEN_ENCRYPTION_KEY` strictly separate from `JWT_SECRET`.
4. **Refresh & Reauthorization:** When GitHub returns `401 Unauthorized` on an API call or `token_expires_at` approaches:
   - If a valid encrypted `refresh_token` exists, refresh once with `grant_type=refresh_token` under a per-connection lock and rotate encrypted tokens.
   - Otherwise, transition `github_connections.status` to `'expired'` or `'revoked'` and prompt the user in the UI to re-authorize GitHub.
5. **Callback Redirect Safety:** Always redirect `/oauth/callback` to an allow-listed `settings.FRONTEND_URL/repositories` status query (`?github=connected` or `?github=error&reason=...`), never using unvalidated `redirect_to` URLs.

---

## 5. PostgreSQL Database Design

All tables inherit from `app.database.base.Base` (`backend/app/database/base.py`), use `UUID` (`UUID(as_uuid=True)`) primary keys for application-owned records, preserve GitHub numeric IDs as `BIGINT`, use `DateTime(timezone=True)` (`TIMESTAMPTZ`) UTC timestamps, and enforce tenant isolation.

### 5.1 Design Trade-Off: Artifact Representation **[RECOMMENDATION]**

| Approach | Pros | Cons | Verdict |
| --- | --- | --- | --- |
| **Separate Normalized Artifact Tables** *(Issues, PRs, Commits, Reviews, Comments, Releases, Branches, Labels, Milestones, Docs)* | Strong relational typing & FK integrity (`pr_reviews -> pull_requests`), native B-tree/composite indexes for fast filtering (`state`, `author`, `updated_at`), clean mapping to Neo4j nodes and Pydantic schemas, zero sparse-null clutter. | More Alembic tables initially (10–12 focused tables). | **RECOMMENDED** — Best fit for SQLAlchemy 2.x, typed UI views (`/issues`, `/pull-requests`, `/commits`), Neo4j graph projection, and incremental phase rollout. |
| **Single Shared Polymorphic `artifacts` + JSONB Table** | Fewer tables upfront. | Weak FK enforcement across artifact types, noisy JSONB indexing, clumsy Graph/UI querying for commit files vs PR reviews. | **Not recommended** for primary relational storage; use constrained JSONB only for raw secondary attributes (`metadata_json`) if needed. |

### 5.2 Account, Connection, Repository & Sync Tables

#### 1. `github_oauth_states` (Short-Lived OAuth Anti-CSRF Store)
| Column | Type | Nullable | Constraints / Indexes |
| --- | --- | --- | --- |
| `id` | `UUID` | NOT NULL | PK (`pk_github_oauth_states`) |
| `user_id` | `UUID` | NOT NULL | FK -> `users.id` (`ON DELETE CASCADE`), Index `ix_github_oauth_states_user_id` |
| `state_hash` | `VARCHAR(64)` | NOT NULL | Unique (`uq_github_oauth_states_state_hash`) |
| `pkce_verifier_encrypted` | `TEXT` | NOT NULL | Encrypted verifier for `S256` PKCE |
| `requested_scopes` | `VARCHAR(255)` | NOT NULL | Requested scope string |
| `expires_at` | `TIMESTAMPTZ` | NOT NULL | Index `ix_github_oauth_states_expires_at` |
| `consumed_at` | `TIMESTAMPTZ` | NULL | Single-use enforcement |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |

#### 2. `github_accounts` (Canonical External GitHub Profile Cache)
| Column | Type | Nullable | Constraints / Indexes |
| --- | --- | --- | --- |
| `id` | `UUID` | NOT NULL | PK (`pk_github_accounts`) |
| `github_user_id` | `BIGINT` | NOT NULL | Unique (`uq_github_accounts_github_user_id`) |
| `login` | `VARCHAR(100)` | NOT NULL | Index `ix_github_accounts_login_lower` on `LOWER(login)` |
| `display_name` | `VARCHAR(255)` | NULL | |
| `email` | `VARCHAR(255)` | NULL | Public/verified profile email if returned |
| `avatar_url` | `VARCHAR(512)` | NULL | |
| `html_url` | `VARCHAR(512)` | NOT NULL | |
| `account_type` | `VARCHAR(30)` | NOT NULL | CHECK (`account_type IN ('User', 'Organization', 'Bot')`) |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |

#### 3. `github_connections` (Per-User Encrypted OAuth Credential Link)
| Column | Type | Nullable | Constraints / Indexes |
| --- | --- | --- | --- |
| `id` | `UUID` | NOT NULL | PK (`pk_github_connections`) |
| `user_id` | `UUID` | NOT NULL | FK -> `users.id` (`ON DELETE CASCADE`) |
| `github_account_id` | `UUID` | NOT NULL | FK -> `github_accounts.id` (`ON DELETE RESTRICT`) |
| `encrypted_access_token` | `TEXT` | NOT NULL | AEAD ciphertext (never plaintext); updated/cleared on disconnect |
| `encrypted_refresh_token` | `TEXT` | NULL | Optional AEAD ciphertext if expiring OAuth tokens used |
| `token_key_version` | `SMALLINT` | NOT NULL | Default `1`, CHECK (`token_key_version > 0`) |
| `token_type` | `VARCHAR(30)` | NOT NULL | Default `'bearer'` |
| `scopes` | `VARCHAR(500)` | NOT NULL | Space/comma normalized granted scopes |
| `token_expires_at` | `TIMESTAMPTZ` | NULL | |
| `refresh_token_expires_at` | `TIMESTAMPTZ` | NULL | |
| `status` | `VARCHAR(30)` | NOT NULL | Default `'active'`, CHECK (`status IN ('active', 'expired', 'revoked', 'disconnected')`), Index `ix_github_connections_status` |
| `last_verified_at` | `TIMESTAMPTZ` | NULL | |
| `disconnected_at` | `TIMESTAMPTZ` | NULL | |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |

- **Constraints:** `UNIQUE (user_id, github_account_id)` (`uq_github_connections_user_account`); partial unique index `ix_github_connections_one_active_per_user` on `(user_id) WHERE status = 'active'` (supports one active connection per app user initially while preserving history or allowing multi-account expansion later).

#### 4. `repositories` (Synced Repository Metadata)
| Column | Type | Nullable | Constraints / Indexes |
| --- | --- | --- | --- |
| `id` | `UUID` | NOT NULL | PK (`pk_repositories`) |
| `github_repo_id` | `BIGINT` | NOT NULL | Unique (`uq_repositories_github_repo_id`) |
| `node_id` | `VARCHAR(100)` | NULL | GitHub GraphQL global node ID |
| `owner_login` | `VARCHAR(100)` | NOT NULL | |
| `name` | `VARCHAR(200)` | NOT NULL | |
| `full_name` | `VARCHAR(305)` | NOT NULL | Unique case-insensitive index `ix_repositories_full_name_lower` on `LOWER(full_name)` |
| `description` | `TEXT` | NULL | |
| `visibility` | `VARCHAR(20)` | NOT NULL | CHECK (`visibility IN ('public', 'private', 'internal')`) |
| `is_private` | `BOOLEAN` | NOT NULL | Default `false` |
| `default_branch` | `VARCHAR(255)` | NOT NULL | Default `'main'` |
| `primary_language` | `VARCHAR(100)` | NULL | |
| `html_url` | `VARCHAR(512)` | NOT NULL | |
| `is_archived` | `BOOLEAN` | NOT NULL | Default `false` |
| `is_fork` | `BOOLEAN` | NOT NULL | Default `false` |
| `stargazers_count` | `INTEGER` | NOT NULL | Default `0`, CHECK (`stargazers_count >= 0`) |
| `forks_count` | `INTEGER` | NOT NULL | Default `0`, CHECK (`forks_count >= 0`) |
| `open_issues_count` | `INTEGER` | NOT NULL | Default `0`, CHECK (`open_issues_count >= 0`) |
| `sync_status` | `VARCHAR(30)` | NOT NULL | Default `'pending'`, CHECK (`sync_status IN ('pending', 'syncing', 'synced', 'partial_failed', 'failed')`), Index `ix_repositories_sync_status` |
| `last_synced_at` | `TIMESTAMPTZ` | NULL | Last successful full/incremental sync timestamp |
| `github_created_at` | `TIMESTAMPTZ` | NOT NULL | Original GitHub repo creation timestamp |
| `github_updated_at` | `TIMESTAMPTZ` | NOT NULL | Original GitHub `updated_at` |
| `github_pushed_at` | `TIMESTAMPTZ` | NULL | Original GitHub `pushed_at` |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |

#### 5. `repository_memberships` (Tenant Isolation & Access Control Boundary)
| Column | Type | Nullable | Constraints / Indexes |
| --- | --- | --- | --- |
| `id` | `UUID` | NOT NULL | PK (`pk_repository_memberships`) |
| `user_id` | `UUID` | NOT NULL | FK -> `users.id` (`ON DELETE CASCADE`), Index `ix_repo_memberships_user_id` |
| `repository_id` | `UUID` | NOT NULL | FK -> `repositories.id` (`ON DELETE CASCADE`), Index `ix_repo_memberships_repo_id` |
| `github_connection_id` | `UUID` | NULL | FK -> `github_connections.id` (`ON DELETE SET NULL`) |
| `access_role` | `VARCHAR(30)` | NOT NULL | Default `'owner'`, CHECK (`access_role IN ('owner', 'admin', 'write', 'read')`) |
| `is_active` | `BOOLEAN` | NOT NULL | Default `true` (revoked immediately if user disconnects or loses GitHub access) |
| `verified_at` | `TIMESTAMPTZ` | NOT NULL | Last verified against GitHub `/repos/{owner}/{repo}` |
| `disconnected_at` | `TIMESTAMPTZ` | NULL | |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |

- **Unique Constraint:** `UNIQUE (user_id, repository_id)` (`uq_repository_memberships_user_repo`) prevents duplicate repository connections for the same user. Every backend repository/artifact query MUST filter by `(user_id = current_user.id AND is_active = true)` joined on `repository_memberships` so private repository data is never visible to unauthorized users.

#### 6. `repository_sync_jobs`
| Column | Type | Nullable | Constraints / Indexes |
| --- | --- | --- | --- |
| `id` | `UUID` | NOT NULL | PK (`pk_repository_sync_jobs`) |
| `repository_id` | `UUID` | NOT NULL | FK -> `repositories.id` (`ON DELETE CASCADE`), Index `ix_sync_jobs_repo_created` `(repository_id, created_at DESC)` |
| `triggered_by_user_id` | `UUID` | NULL | FK -> `users.id` (`ON DELETE SET NULL`) |
| `github_connection_id` | `UUID` | NULL | FK -> `github_connections.id` (`ON DELETE SET NULL`) |
| `sync_mode` | `VARCHAR(30)` | NOT NULL | CHECK (`sync_mode IN ('initial', 'incremental', 'manual', 'webhook')`) |
| `status` | `VARCHAR(30)` | NOT NULL | Default `'queued'`, CHECK (`status IN ('queued', 'running', 'completed', 'partial_failed', 'failed', 'cancelled')`), Index `ix_sync_jobs_status` |
| `requested_artifacts` | `JSONB` | NOT NULL | List of enabled artifact keys for this run |
| `attempt_count` | `SMALLINT` | NOT NULL | Default `0`, CHECK (`attempt_count >= 0`) |
| `max_attempts` | `SMALLINT` | NOT NULL | Default `3`, CHECK (`max_attempts >= 1`) |
| `next_retry_at` | `TIMESTAMPTZ` | NULL | Exponential backoff / rate-limit retry time |
| `rate_limit_remaining` | `INTEGER` | NULL | Last observed `X-RateLimit-Remaining` |
| `rate_limit_reset_at` | `TIMESTAMPTZ` | NULL | UTC `X-RateLimit-Reset` if throttled |
| `items_fetched` | `INTEGER` | NOT NULL | Default `0`, CHECK (`items_fetched >= 0`) |
| `items_upserted` | `INTEGER` | NOT NULL | Default `0`, CHECK (`items_upserted >= 0`) |
| `error_code` | `VARCHAR(60)` | NULL | Safe error category (e.g., `RATE_LIMITED`, `TOKEN_REVOKED`, `UPSTREAM_5XX`) |
| `error_message_safe` | `VARCHAR(500)` | NULL | Sanitized failure summary (no tokens/headers) |
| `started_at` | `TIMESTAMPTZ` | NULL | |
| `completed_at` | `TIMESTAMPTZ` | NULL | |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |

- **Concurrency Guard:** Partial unique index `ix_sync_jobs_one_active_per_repo` on `(repository_id) WHERE status IN ('queued', 'running')` ensures at most one active sync job per repository at a time.

#### 7. `repository_sync_cursors`
| Column | Type | Nullable | Constraints / Indexes |
| --- | --- | --- | --- |
| `id` | `UUID` | NOT NULL | PK (`pk_repository_sync_cursors`) |
| `repository_id` | `UUID` | NOT NULL | FK -> `repositories.id` (`ON DELETE CASCADE`) |
| `artifact_type` | `VARCHAR(40)` | NOT NULL | CHECK (`artifact_type IN ('metadata','branches','labels','milestones','issues','pull_requests','pr_reviews','comments','commits','releases','docs')`) |
| `scope_key` | `VARCHAR(255)` | NOT NULL | Default `''` (e.g., branch name for commits, or `''` for repo-wide endpoints) |
| `last_etag` | `VARCHAR(255)` | NULL | Stored `ETag` for `If-None-Match` (`304 Not Modified`) |
| `last_since_at` | `TIMESTAMPTZ` | NULL | Watermark for `?since=` incremental sync |
| `last_commit_sha` | `VARCHAR(64)` | NULL | Last head SHA processed on branch |
| `resume_page` | `INTEGER` | NULL | Page number for interrupted partial resume |
| `last_cursor_token` | `VARCHAR(255)` | NULL | Optional GraphQL `endCursor` |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |

- **Unique Constraint:** `UNIQUE (repository_id, artifact_type, scope_key)` (`uq_sync_cursors_repo_artifact_scope`).

#### 8. `repository_artifact_sync_status`
| Column | Type | Nullable | Constraints / Indexes |
| --- | --- | --- | --- |
| `id` | `UUID` | NOT NULL | PK (`pk_repo_artifact_sync_status`) |
| `repository_id` | `UUID` | NOT NULL | FK -> `repositories.id` (`ON DELETE CASCADE`) |
| `artifact_type` | `VARCHAR(40)` | NOT NULL | CHECK (same allowed artifact enum) |
| `is_enabled` | `BOOLEAN` | NOT NULL | Default `true` (allows incremental phase activation per artifact type) |
| `status` | `VARCHAR(30)` | NOT NULL | Default `'pending'`, CHECK (`status IN ('pending','syncing','synced','failed','disabled')`) |
| `last_sync_job_id` | `UUID` | NULL | FK -> `repository_sync_jobs.id` (`ON DELETE SET NULL`) |
| `last_success_at` | `TIMESTAMPTZ` | NULL | |
| `last_attempt_at` | `TIMESTAMPTZ` | NULL | |
| `synced_count` | `INTEGER` | NOT NULL | Default `0`, CHECK (`synced_count >= 0`) |
| `last_error_safe` | `VARCHAR(500)` | NULL | |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | Default `now()` |

- **Unique Constraint:** `UNIQUE (repository_id, artifact_type)` (`uq_artifact_sync_status_repo_type`).

---

### 5.3 Engineering Artifact Tables **[RECOMMENDATION]**

All artifact tables use `id UUID PK`, `repository_id UUID NOT NULL REFERENCES repositories(id) ON DELETE CASCADE`, preserve GitHub numeric IDs (`BIGINT`) or SHAs, include `created_at`/`updated_at` (`TIMESTAMPTZ`), and use `(repository_id, <external_id>)` unique constraints for idempotent upserts.

| Table | Key Columns & Types | Unique / Check Constraints & Indexes |
| --- | --- | --- |
| **`github_contributors`** | `id` UUID PK, `github_user_id` BIGINT NULL (nullable for unlinked Git commit emails), `login` VARCHAR(100) NULL, `display_name` VARCHAR(255) NULL, `email_hash` VARCHAR(64) NULL (privacy-preserving SHA-256 of commit email; avoid raw email exposure unless authorized), `avatar_url` VARCHAR(512) NULL, `html_url` VARCHAR(512) NULL, `contributor_type` VARCHAR(20) NOT NULL, `created_at`, `updated_at` | `UNIQUE (github_user_id)` (partial where NOT NULL), `CHECK (contributor_type IN ('User','Bot','Organization','GitAuthor'))`, `ix_contributors_login_lower` |
| **`repository_branches`** | `id` UUID PK, `repository_id` UUID FK, `name` VARCHAR(255) NOT NULL, `head_sha` VARCHAR(64) NOT NULL, `is_default` BOOLEAN NOT NULL DEFAULT false, `is_protected` BOOLEAN NOT NULL DEFAULT false, `created_at`, `updated_at` | `UNIQUE (repository_id, name)` (`uq_branches_repo_name`) |
| **`repository_labels`** | `id` UUID PK, `repository_id` UUID FK, `github_label_id` BIGINT NOT NULL, `name` VARCHAR(150) NOT NULL, `color` VARCHAR(16) NOT NULL, `description` TEXT NULL, `created_at`, `updated_at` | `UNIQUE (repository_id, github_label_id)` (`uq_labels_repo_gh_id`), `UNIQUE (repository_id, name)` |
| **`repository_milestones`** | `id` UUID PK, `repository_id` UUID FK, `github_milestone_id` BIGINT NOT NULL, `number` INTEGER NOT NULL, `title` VARCHAR(255) NOT NULL, `description` TEXT NULL, `state` VARCHAR(20) NOT NULL, `due_on` TIMESTAMPTZ NULL, `closed_at` TIMESTAMPTZ NULL, `github_created_at` TIMESTAMPTZ NOT NULL, `github_updated_at` TIMESTAMPTZ NOT NULL, `created_at`, `updated_at` | `UNIQUE (repository_id, github_milestone_id)`, `UNIQUE (repository_id, number)`, `CHECK (state IN ('open','closed'))` |
| **`repository_issues`** | `id` UUID PK, `repository_id` UUID FK, `github_issue_id` BIGINT NOT NULL, `number` INTEGER NOT NULL, `title` VARCHAR(500) NOT NULL, `body` TEXT NULL, `state` VARCHAR(20) NOT NULL, `state_reason` VARCHAR(40) NULL, `author_contributor_id` UUID NULL FK -> `github_contributors.id`, `milestone_id` UUID NULL FK -> `repository_milestones.id` (`ON DELETE SET NULL`), `comments_count` INTEGER NOT NULL DEFAULT 0, `html_url` VARCHAR(512) NOT NULL, `content_hash` VARCHAR(64) NOT NULL, `closed_at` TIMESTAMPTZ NULL, `github_created_at` TIMESTAMPTZ NOT NULL, `github_updated_at` TIMESTAMPTZ NOT NULL, `created_at`, `updated_at` | `UNIQUE (repository_id, github_issue_id)`, `UNIQUE (repository_id, number)`, `CHECK (state IN ('open','closed'))`, `ix_issues_repo_state_updated (repository_id, state, github_updated_at DESC)`. Plus join table `repository_issue_labels(issue_id FK CASCADE, label_id FK CASCADE, PK(issue_id, label_id))` |
| **`repository_pull_requests`** | `id` UUID PK, `repository_id` UUID FK, `github_pr_id` BIGINT NOT NULL, `github_issue_id` BIGINT NULL (cross-reference from Issues API), `number` INTEGER NOT NULL, `title` VARCHAR(500) NOT NULL, `body` TEXT NULL, `state` VARCHAR(20) NOT NULL, `is_draft` BOOLEAN NOT NULL DEFAULT false, `is_merged` BOOLEAN NOT NULL DEFAULT false, `merged_at` TIMESTAMPTZ NULL, `closed_at` TIMESTAMPTZ NULL, `head_ref` VARCHAR(255) NOT NULL, `head_sha` VARCHAR(64) NOT NULL, `base_ref` VARCHAR(255) NOT NULL, `merge_commit_sha` VARCHAR(64) NULL, `author_contributor_id` UUID NULL FK, `milestone_id` UUID NULL FK (`ON DELETE SET NULL`), `additions` INTEGER NULL, `deletions` INTEGER NULL, `changed_files` INTEGER NULL, `html_url` VARCHAR(512) NOT NULL, `content_hash` VARCHAR(64) NOT NULL, `github_created_at` TIMESTAMPTZ NOT NULL, `github_updated_at` TIMESTAMPTZ NOT NULL, `created_at`, `updated_at` | `UNIQUE (repository_id, github_pr_id)`, `UNIQUE (repository_id, number)`, `CHECK (state IN ('open','closed'))`, `ix_prs_repo_state_updated (repository_id, state, github_updated_at DESC)`. Plus join table `repository_pr_labels(pr_id FK CASCADE, label_id FK CASCADE, PK(pr_id, label_id))` |
| **`repository_pr_reviews`** | `id` UUID PK, `repository_id` UUID FK, `pull_request_id` UUID NOT NULL FK -> `repository_pull_requests.id` (`ON DELETE CASCADE`), `github_review_id` BIGINT NOT NULL, `reviewer_contributor_id` UUID NULL FK, `state` VARCHAR(30) NOT NULL, `body` TEXT NULL, `commit_sha` VARCHAR(64) NULL, `html_url` VARCHAR(512) NOT NULL, `content_hash` VARCHAR(64) NOT NULL, `submitted_at` TIMESTAMPTZ NULL, `created_at`, `updated_at` | `UNIQUE (repository_id, github_review_id)`, `CHECK (state IN ('APPROVED','CHANGES_REQUESTED','COMMENTED','DISMISSED','PENDING'))`, `ix_pr_reviews_pr_id` |
| **`repository_comments`** | `id` UUID PK, `repository_id` UUID FK, `github_comment_id` BIGINT NOT NULL, `comment_scope` VARCHAR(30) NOT NULL, `issue_id` UUID NULL FK -> `repository_issues.id` (`ON DELETE CASCADE`), `pull_request_id` UUID NULL FK -> `repository_pull_requests.id` (`ON DELETE CASCADE`), `pr_review_id` UUID NULL FK -> `repository_pr_reviews.id` (`ON DELETE CASCADE`), `author_contributor_id` UUID NULL FK, `body` TEXT NOT NULL, `file_path` VARCHAR(1024) NULL (for review comments), `diff_line` INTEGER NULL, `html_url` VARCHAR(512) NOT NULL, `content_hash` VARCHAR(64) NOT NULL, `github_created_at` TIMESTAMPTZ NOT NULL, `github_updated_at` TIMESTAMPTZ NOT NULL, `created_at`, `updated_at` | `UNIQUE (repository_id, comment_scope, github_comment_id)`, `CHECK (comment_scope IN ('issue_comment','pr_review_comment','commit_comment'))`, CHECK enforcing parent FK consistency, `ix_comments_issue_id`, `ix_comments_pr_id` |
| **`repository_commits`** | `id` UUID PK, `repository_id` UUID FK, `sha` VARCHAR(64) NOT NULL, `message` TEXT NOT NULL, `author_contributor_id` UUID NULL FK, `committer_contributor_id` UUID NULL FK, `authored_at` TIMESTAMPTZ NOT NULL, `committed_at` TIMESTAMPTZ NOT NULL, `parent_shas` JSONB NOT NULL DEFAULT '[]', `additions` INTEGER NULL, `deletions` INTEGER NULL, `changed_files` INTEGER NULL, `html_url` VARCHAR(512) NOT NULL, `content_hash` VARCHAR(64) NOT NULL, `created_at`, `updated_at` | `UNIQUE (repository_id, sha)` (`uq_commits_repo_sha`), `ix_commits_repo_committed_at (repository_id, committed_at DESC)` |
| **`repository_commit_files`** | `id` UUID PK, `repository_id` UUID FK, `commit_id` UUID NOT NULL FK -> `repository_commits.id` (`ON DELETE CASCADE`), `file_path` VARCHAR(1024) NOT NULL, `previous_path` VARCHAR(1024) NULL, `change_status` VARCHAR(20) NOT NULL, `additions` INTEGER NOT NULL DEFAULT 0, `deletions` INTEGER NOT NULL DEFAULT 0, `created_at` | `UNIQUE (commit_id, file_path)`, `CHECK (change_status IN ('added','modified','removed','renamed','copied'))`, `ix_commit_files_repo_path` |
| **`repository_releases`** | `id` UUID PK, `repository_id` UUID FK, `github_release_id` BIGINT NOT NULL, `tag_name` VARCHAR(255) NOT NULL, `target_commitish` VARCHAR(255) NULL, `name` VARCHAR(255) NULL, `body` TEXT NULL, `is_draft` BOOLEAN NOT NULL DEFAULT false, `is_prerelease` BOOLEAN NOT NULL DEFAULT false, `author_contributor_id` UUID NULL FK, `html_url` VARCHAR(512) NOT NULL, `published_at` TIMESTAMPTZ NULL, `github_created_at` TIMESTAMPTZ NOT NULL, `created_at`, `updated_at` | `UNIQUE (repository_id, github_release_id)`, `UNIQUE (repository_id, tag_name)` |
| **`repository_documents`** | `id` UUID PK, `repository_id` UUID FK, `file_path` VARCHAR(1024) NOT NULL, `doc_type` VARCHAR(40) NOT NULL, `blob_sha` VARCHAR(64) NOT NULL, `title` VARCHAR(500) NULL, `content_text` TEXT NOT NULL, `byte_size` INTEGER NOT NULL, `content_hash` VARCHAR(64) NOT NULL, `html_url` VARCHAR(512) NOT NULL, `last_synced_at` TIMESTAMPTZ NOT NULL, `created_at`, `updated_at` | `UNIQUE (repository_id, file_path)` (`uq_documents_repo_path`), `CHECK (doc_type IN ('readme','architecture','contributing','changelog','adr','other'))`, `CHECK (byte_size >= 0)` |

### 5.4 Deletion & Cascading Policy **[RECOMMENDATION]**
- Deleting a `User` cascades to `github_oauth_states`, `github_connections`, and `repository_memberships` (`ON DELETE CASCADE`), and sets `triggered_by_user_id = NULL` on audit/sync history (`ON DELETE SET NULL`).
- Disconnecting a GitHub account sets `github_connections.status = 'disconnected'`, wipes `encrypted_access_token` / `encrypted_refresh_token` (`""` / `NULL`), and marks dependent `repository_memberships.is_active = false`.
- Removing a connected repository (`DELETE /api/v1/repositories/{id}`): marks the requesting user's `repository_memberships` inactive; if **zero** active `repository_memberships` remain for that `repositories.id` (always true for private repositories with one owner), deletes the `repositories` row (`ON DELETE CASCADE` deletes all child artifacts, sync jobs, cursors, and triggers async Neo4j + ChromaDB cleanup).

---

## 6. Mermaid ER Diagram **[RECOMMENDATION]**

```mermaid
erDiagram
    USERS ||--o{ GITHUB_OAUTH_STATES : initiates
    USERS ||--o{ GITHUB_CONNECTIONS : owns
    GITHUB_ACCOUNTS ||--o{ GITHUB_CONNECTIONS : linked_via
    USERS ||--o{ REPOSITORY_MEMBERSHIPS : accesses
    REPOSITORIES ||--o{ REPOSITORY_MEMBERSHIPS : accessed_through
    GITHUB_CONNECTIONS ||--o{ REPOSITORY_MEMBERSHIPS : authorizes

    REPOSITORIES ||--o{ REPOSITORY_SYNC_JOBS : schedules
    REPOSITORIES ||--o{ REPOSITORY_SYNC_CURSORS : tracks_cursor
    REPOSITORIES ||--o{ REPOSITORY_ARTIFACT_SYNC_STATUS : tracks_module

    REPOSITORIES ||--o{ REPOSITORY_BRANCHES : contains
    REPOSITORIES ||--o{ REPOSITORY_LABELS : defines
    REPOSITORIES ||--o{ REPOSITORY_MILESTONES : plans
    REPOSITORIES ||--o{ REPOSITORY_ISSUES : tracks
    REPOSITORIES ||--o{ REPOSITORY_PULL_REQUESTS : tracks
    REPOSITORIES ||--o{ REPOSITORY_COMMITS : contains
    REPOSITORIES ||--o{ REPOSITORY_RELEASES : publishes
    REPOSITORIES ||--o{ REPOSITORY_DOCUMENTS : stores

    REPOSITORY_PULL_REQUESTS ||--o{ REPOSITORY_PR_REVIEWS : receives
    REPOSITORY_ISSUES ||--o{ REPOSITORY_COMMENTS : discusses
    REPOSITORY_PULL_REQUESTS ||--o{ REPOSITORY_COMMENTS : discusses
    REPOSITORY_PR_REVIEWS ||--o{ REPOSITORY_COMMENTS : annotates
    REPOSITORY_COMMITS ||--o{ REPOSITORY_COMMIT_FILES : modifies

    GITHUB_CONTRIBUTORS ||--o{ REPOSITORY_ISSUES : authors
    GITHUB_CONTRIBUTORS ||--o{ REPOSITORY_PULL_REQUESTS : authors
    GITHUB_CONTRIBUTORS ||--o{ REPOSITORY_COMMITS : authors
    GITHUB_CONTRIBUTORS ||--o{ REPOSITORY_PR_REVIEWS : reviews
    GITHUB_CONTRIBUTORS ||--o{ REPOSITORY_COMMENTS : writes

    USERS {
        uuid id PK
        string email
        string status
    }
    GITHUB_ACCOUNTS {
        uuid id PK
        bigint github_user_id UK
        string login
    }
    GITHUB_CONNECTIONS {
        uuid id PK
        uuid user_id FK
        uuid github_account_id FK
        text encrypted_access_token
        string status
    }
    REPOSITORIES {
        uuid id PK
        bigint github_repo_id UK
        string full_name
        string visibility
        string sync_status
    }
    REPOSITORY_MEMBERSHIPS {
        uuid id PK
        uuid user_id FK
        uuid repository_id FK
        uuid github_connection_id FK
        boolean is_active
    }
    REPOSITORY_SYNC_JOBS {
        uuid id PK
        uuid repository_id FK
        string sync_mode
        string status
    }
    REPOSITORY_SYNC_CURSORS {
        uuid id PK
        uuid repository_id FK
        string artifact_type
        string last_etag
        timestamptz last_since_at
    }
    REPOSITORY_ARTIFACT_SYNC_STATUS {
        uuid id PK
        uuid repository_id FK
        string artifact_type
        string status
        boolean is_enabled
    }
```

---

## 7. Neo4j Knowledge Graph Design **[RECOMMENDATION]**

All Neo4j nodes carry `pg_id` (PostgreSQL UUID string) and `repository_id` (partition key for tenant-scoped Cypher queries and clean per-repository deletion: `MATCH (n {repository_id: $repo_id}) DETACH DELETE n`).

### 7.1 Node Labels & Key Properties
- `:Repository` (`pg_id`, `github_repo_id`, `full_name`, `visibility`, `default_branch`, `primary_language`)
- `:Developer` (`pg_id` -> `github_contributors.id`, `github_user_id`, `login`, `display_name`) — global contributor node scoped via edge relationships to repositories
- `:Issue` (`pg_id`, `repository_id`, `github_issue_id`, `number`, `title`, `state`)
- `:PullRequest` (`pg_id`, `repository_id`, `github_pr_id`, `number`, `title`, `state`, `is_merged`)
- `:Commit` (`pg_id`, `repository_id`, `sha`, `message_summary`, `committed_at`)
- `:Review` (`pg_id`, `repository_id`, `github_review_id`, `state`, `submitted_at`)
- `:File` (`key: "{repository_id}:{file_path}"`, `repository_id`, `path`, `extension`)
- `:Component` (`key: "{repository_id}:{component_path}"`, `repository_id`, `name`, `path_prefix` — module/directory derived during code/structural analysis)
- `:Release` (`pg_id`, `repository_id`, `github_release_id`, `tag_name`, `published_at`)

### 7.2 Relationship Catalog

| Relationship | Direction | Source Artifact | What It Represents | Derivation Source |
| --- | --- | --- | --- | --- |
| **`CONTRIBUTED_TO`** | `(:Developer)-[:CONTRIBUTED_TO]->(:Repository)` | `repository_commits`, `repository_issues`, `repository_pull_requests` | Developer authored commits, PRs, or issues in repo (carries `commit_count`, `pr_count`). | **Direct from GitHub data** |
| **`CREATED`** | `(:Developer)-[:CREATED]->(:Issue \| :PullRequest \| :Commit \| :Release)` | Issue/PR/Commit/Release author FK | Authorship link between a developer and created engineering artifact. | **Direct from GitHub data** |
| **`REVIEWED`** | `(:Developer)-[:REVIEWED]->(:PullRequest)` & `(:Developer)-[:CREATED]->(:Review)-[:BELONGS_TO]->(:PullRequest)` | `repository_pr_reviews` | Code review participation and verdict (`APPROVED`, `CHANGES_REQUESTED`, `COMMENTED`). | **Direct from GitHub data** |
| **`MODIFIES`** | `(:Commit)-[:MODIFIES {change_status, additions, deletions}]->(:File)` | `repository_commit_files` | Tracks which commit changed which repository file path. | **Direct from GitHub data** |
| **`BELONGS_TO`** | `(:Issue \| :PullRequest \| :Commit \| :Release \| :File)-[:BELONGS_TO]->(:Repository)` & `(:File)-[:BELONGS_TO]->(:Component)` | Relational `repository_id` FKs & folder paths | Ownership containment for scoped traversal and file-to-component grouping. | Repo edge: **Direct**; Component edge: **Later directory/module analysis** |
| **`FIXES`** | `(:PullRequest \| :Commit)-[:FIXES]->(:Issue)` | PR/Commit body (`Closes #123`, `Fixes #45`) or GitHub timeline API | Closing/resolution link between change artifacts and tracked issues. | Regex keyword parsing on **GitHub data** + Timeline API confirmation |
| **`REFERENCES`** | `(:Issue \| :PullRequest \| :Commit \| :Comment)-[:REFERENCES]->(:Issue \| :PullRequest \| :Commit)` | Markdown cross-references (`#123`, commit SHAs) | Explicit artifact citations across discussions and commits. | Lightweight parser over **GitHub data** |
| **`DEPENDS_ON`** | `(:Component)-[:DEPENDS_ON]->(:Component)` & `(:Issue)-[:DEPENDS_ON]->(:Issue)` | Import/AST parsing + NLP blocker extraction | Technical module dependencies or blocking issue dependencies. | **Requires later Phase 4+ AST / NLP analysis** |
| **`RELATED_TO`** | `(:Issue \| :PullRequest \| :Document)-[:RELATED_TO {score}]->(:Issue \| :PullRequest \| :Document)` | SBERT / ChromaDB similarity threshold | Semantic similarity links discovered across tickets, PRs, and docs. | **Requires later Phase 4+ Embedding analysis** |

### 7.3 PostgreSQL -> Neo4j Projection Pipeline
- PostgreSQL remains the **canonical source of truth**.
- After PostgreSQL upsert commits succeed, a future Phase 4 projection projector runs idempotent parameterized `UNWIND ... MERGE` Cypher batches keyed by `(pg_id)` / `(repository_id, sha)` with `neo4j_synced_at` checkpoints. Deleting a repository executes `MATCH (n {repository_id: $repo_id}) DETACH DELETE n`.

---

## 8. ChromaDB Semantic-Search Design **[RECOMMENDATION]**

### 8.1 Searchable Sources & Document Identity
- **Candidate Text Sources:**
  1. `issue` (`title + "\n\n" + body`)
  2. `pull_request` (`title + "\n\n" + body`)
  3. `commit` (`message` + optional changed file path summary)
  4. `pr_review` (`state + ": " + body`, skipping empty approvals)
  5. `comment` (`body`, carrying parent `issue_id` or `pull_request_id`)
  6. `document` (README & Markdown docs split into structural sections)
- **Deterministic Document ID:** `"{repository_id}:{artifact_type}:{postgres_uuid}:chunk_{chunk_index}"` (enables deterministic idempotent upsert and selective deletion).

### 8.2 Collection & Metadata Schema (Strict Tenant Isolation)
- Use per-embedding-model-space collection naming (e.g., `github_artifacts_v1`) containing required metadata fields:
  - `repository_id` (UUID string — mandatory filter)
  - `artifact_type` (`issue` | `pull_request` | `commit` | `pr_review` | `comment` | `document`)
  - `postgres_id` (UUID string linking back to PostgreSQL row for live citation hydration)
  - `external_number_or_sha` (string, e.g., `"42"` or `"a1b2c3d"`)
  - `is_private` (boolean)
  - `author_login` (string)
  - `updated_at_epoch` (integer UTC seconds for recency filtering)
  - `content_hash` (SHA-256 hex of normalized chunk text to skip re-embedding unchanged items)
  - `chunk_index`, `chunk_total` (integers)
- **User Isolation Enforcement:** Every RAG / similarity backend query first resolves `allowed_repo_ids = SELECT repository_id FROM repository_memberships WHERE user_id = :current_user_id AND is_active = true`, then enforces ChromaDB `where={"repository_id": {"$in": allowed_repo_ids}}` (never querying ChromaDB without user-authorized `repository_id` filtering!).

### 8.3 Chunking & Embedding Model Abstraction
- **Chunking Strategy:** Short items (`commit`, compact `issue`/`comment` <= 1,500 chars) remain 1 chunk with title context prepended; long `issue`, `pull_request`, and Markdown `document` texts split on Markdown headings/paragraphs (`~1,200–1,800` chars with `~150–200` char overlap) so context survives chunk boundaries.
- **Model Abstraction (`ai/embeddings/`):** Define a provider interface `EmbeddingProvider` exposing `model_name`, `dimension`, and `embed_documents(texts) -> list[list[float]]`. Do **not** couple PostgreSQL tables to a specific vector dimension yet; record `(embedding_model_id, embedding_version, content_hash)` in indexing state so switching models in Phase 4 triggers a clean background re-index without breaking Phase 3 PostgreSQL sync.
- **Update & Deletion Lifecycle:**
  - On incremental PostgreSQL upsert: compare `content_hash`; only re-embed artifacts whose `content_hash` changed, deleting stale `chunk_*` suffixes when chunk counts shrink.
  - On repository removal (`DELETE` cascade): purge `collection.delete(where={"repository_id": repo_id})`.

---

## 9. Backend Architecture & Proposed API Contracts **[RECOMMENDATION]**

### 9.1 Module Layout (Extending Existing Layered Architecture)
- `backend/app/integrations/github/`
  - `oauth_client.py` — Authorize URL builder, PKCE helper, code-to-token exchange, token refresh.
  - `rest_client.py` — `httpx` client handling bearer auth, `ETag`/`If-None-Match`, `Link` header pagination, `X-RateLimit-*`, and `Retry-After` backoff.
  - `crypto.py` — AEAD encryption/decryption wrapper for `GITHUB_TOKEN_ENCRYPTION_KEY`.
  - `mappers.py` — Maps raw GitHub JSON responses into clean internal DTOs without leaking sensitive headers.
- `backend/app/models/` — `github.py` / `repository.py` / `artifacts.py` registered in `models/__init__.py`.
- `backend/app/repositories/` — `github_connection_repository.py`, `repository_repo.py`, `sync_job_repository.py`, `artifact_repository.py`.
- `backend/app/services/` — `github_oauth_service.py`, `repository_service.py`, `github_sync_service.py`.
- `backend/app/api/v1/endpoints/` — `github.py` (`/api/v1/github/...`) and `repositories.py` (`/api/v1/repositories/...`) mounted in `api/v1/router.py`.

### 9.2 Proposed API Endpoints

All authenticated endpoints require `Depends(get_current_active_user)` (`HttpOnly` JWT cookie) and all state-changing endpoints require `Depends(require_csrf)` (`X-CSRF-Token` + Origin check), except the browser OAuth redirect callback (`GET /oauth/callback`) which uses `get_current_active_user` + database-bound single-use cryptographic `state`.

| # | Capability | Method & Proposed Route | Auth / CSRF | Request Fields | Response (`2xx`) | Expected Error Cases |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | **Connect GitHub Account** | `POST /api/v1/github/oauth/start` | `get_current_active_user` + `require_csrf` | `{ visibility_scope?: "all" \| "public_only" }` | `200`: `{ authorization_url, expires_at }` | `401` unauthenticated, `403` CSRF/inactive, `503` OAuth client credentials unconfigured |
| 2 | **OAuth Callback** | `GET /api/v1/github/oauth/callback` | `get_current_active_user` + single-use `state` | Query: `code`, `state` (or `error`, `error_description`) | `302` redirect to `FRONTEND_URL/repositories?github=connected` (sets zero tokens in URL) | `401` session missing -> redirect `/login`; `400/403` state mismatch/expired -> redirect `?github=error&reason=invalid_state`; `502` GitHub token exchange failure -> `?github=error&reason=oauth_exchange_failed` |
| 3 | **Get Connected GitHub Account** | `GET /api/v1/github/account` | `get_current_active_user` | None | `200`: `{ connected: bool, account: { id, login, display_name, avatar_url, html_url, scopes, status, last_verified_at } \| null }` | `401` unauthenticated, `403` inactive app user |
| 4 | **Disconnect GitHub Account** | `POST /api/v1/github/account/disconnect` *(or `DELETE /api/v1/github/account` once CORS allows `DELETE`)* | `get_current_active_user` + `require_csrf` | `{ revoke_upstream?: bool }` | `200`: `{ message, disconnected_at, deactivated_repositories_count }` (tokens wiped) | `401`, `403` CSRF, `404` no active GitHub connection |
| 5 | **List Accessible Repositories** | `GET /api/v1/github/repositories/available` | `get_current_active_user` | Query: `page=1`, `per_page=30`, `visibility=all\|public\|private`, `q=""` | `200`: `{ items: [{ github_repo_id, full_name, owner_login, name, description, visibility, is_private, default_branch, primary_language, html_url, already_connected }], page, per_page, has_next }` | `401`, `409/412` GitHub account not connected or token expired/revoked, `429` GitHub rate limit, `502` GitHub upstream error |
| 6 | **Connect a Repository** | `POST /api/v1/repositories` | `get_current_active_user` + `require_csrf` | `{ github_repo_id: int, enabled_artifacts?: string[], auto_initial_sync?: bool }` | `201`: `{ repository: {...}, membership: {...}, initial_sync_job: {...} \| null }` | `401`, `403` CSRF or no GitHub access to repo, `404` repo not found on GitHub, `409` already connected for current user, `422` validation error, `412` missing GitHub connection |
| 7 | **List Connected Repositories** | `GET /api/v1/repositories` | `get_current_active_user` | Query: `page=1`, `per_page=20`, `sync_status?`, `visibility?`, `q?` | `200`: `{ items: [...], total, page, per_page }` (filtered strictly via `repository_memberships.user_id == current_user.id AND is_active = true`) | `401`, `403` |
| 8 | **Get Repository Details** | `GET /api/v1/repositories/{repository_id}` | `get_current_active_user` | Path: `repository_id (UUID)` | `200`: `{ repository: {...}, membership: {...}, artifact_statuses: [...], latest_sync_job: {...} \| null }` | `401`, `403/404` not connected or membership inactive (uniform `404` recommended to avoid private repo existence leaks) |
| 9 | **Trigger Synchronization** | `POST /api/v1/repositories/{repository_id}/sync` | `get_current_active_user` + `require_csrf` | `{ mode: "incremental" \| "full", artifact_types?: string[] }` | `202`: `{ job: { id, repository_id, sync_mode, status, created_at } }` | `401`, `403` CSRF, `404` repo membership missing, `409` sync job already `queued`/`running`, `412` GitHub connection revoked/expired, `429` rate limit |
| 10 | **Get Synchronization Status** | `GET /api/v1/repositories/{repository_id}/sync/status` | `get_current_active_user` | Path: `repository_id (UUID)`, Query: `history_limit=10` | `200`: `{ repository_sync_status, last_synced_at, active_job, recent_jobs: [...], artifact_statuses: [...], cursors: [...] }` | `401`, `403/404` missing membership |

---

## 10. Frontend Architecture **[RECOMMENDATION]**

All screens stay inside the authenticated `<MainLayout />` using existing light-theme Tailwind tokens (`--color-bg`, `--color-surface`, `--color-border`) and shared components (`PageHeader`, `Card`, `Badge`, `Button`, `Input`, `Loading`, `ErrorMessage`, `EmptyState`) — JavaScript/JSX only.

### Navigation Placement & Screens
- Keep primary route `/repositories` in `frontend/src/utils/navigation.js` (`Sidebar.jsx`), upgrading `Repositories.jsx` from `PlaceholderPage` into the GitHub Integration & Repository Workspace hub, plus sub-route `/repositories/:repositoryId` for detailed repository inspection and sync history:
  1. **GitHub Account Connection Card (top of `/repositories`):**
     - *Disconnected:* Shows GitHub integration overview + `"Connect GitHub Account"` button (`POST /api/v1/github/oauth/start` -> `window.location.assign(authorization_url)`).
     - *Connected:* Displays GitHub avatar, `@login`, scope summary (`repo` / `public_repo`), `"Active"` `Badge`, and `"Disconnect"` action with confirmation modal.
     - *Expired / Revoked:* Warning banner prompting `"Reconnect GitHub"`.
  2. **Repository Discovery & Selection Drawer/Modal (`"Add Repository"`):**
     - Paginated/searchable list from `GET /api/v1/github/repositories/available` showing owner/name, description, default branch, language, **`Public` / `Private` visibility Badge** (e.g. Lock icon for Private), and `"Already Connected"` disabled indicator vs selectable checkbox/action + optional artifact-type checklist (`Issues`, `Pull Requests`, `Commits`, `Releases`, etc.).
  3. **Connected Repositories Grid/Table (`/repositories`):**
     - Filterable by search & sync status; each item displays `owner/name`, description, visibility badge (`Private` / `Public`), primary language, `last_synced_at`, sync status badge (`Synced`, `Syncing`, `Partial Failure`, `Failed`, `Pending`), quick `"Sync Now"` button, and `"View Details"` link.
  4. **Repository Details & Synchronization History (`/repositories/:repositoryId`):**
     - Repository metadata header, quick counts/links to filtered `/issues`, `/pull-requests`, `/commits` views, **Artifact Sync Status Table** (showing enabled modules, item counts, last success, and safe error details), **Sync Controls** (`Incremental Sync` / `Full Re-sync`), and **Sync Job History** timeline showing mode, duration, counts fetched/upserted, and retry/rate-limit banners.
- **Required UI States Across All Views:**
  - *Loading:* Skeleton/spinner via `Loading.jsx` during `/github/account`, discovery fetch, and active polling (e.g., 3–5s interval only while a sync job is `queued`/`running`).
  - *Empty:* Explicit empty states (`EmptyState.jsx`) for `"No GitHub account connected"` vs `"GitHub connected, no repositories selected yet"` vs `"No matching repositories"`.
  - *Authorization & Error States:* Handle OAuth `?github=error&reason=...` callback banners cleanly, handle HTTP `401` via `AuthContext`, show actionable inline banners (`ErrorMessage.jsx`) for `409` duplicate repository, `412` expired GitHub token, and `429` rate limit with countdown hint.

---

## 11. Security, Privacy & Reliability Analysis **[RECOMMENDATION]**

| Threat / Risk | Mitigation Strategy | Target Implementation Phase |
| --- | --- | --- |
| **OAuth CSRF / Account Fixation** | Unguessable high-entropy `state` stored hashed in `github_oauth_states` bound to `user_id` + single-use atomic consumption + PKCE (`S256`). | Phase 3.2 (Mandatory) |
| **Token Encryption & Key Management** | Encrypt access/refresh tokens at rest with AES-256-GCM / Fernet using dedicated `GITHUB_TOKEN_ENCRYPTION_KEY` + `token_key_version` column for key rotation; never reuse `JWT_SECRET`. | Phase 3.2 (Mandatory) |
| **Cross-User Repository Access & Private Repo Exposure** | Every repository/artifact query requires `JOIN repository_memberships ON ... WHERE user_id = current_user.id AND is_active = true`; return uniform `404` on unauthorized access; verify live GitHub read permission before attaching a private `github_repo_id`. | Phase 3.3 (Mandatory) |
| **Token Exposure via Frontend / Logs** | Tokens never serialized to Pydantic response schemas or JS state; strip `Authorization` / `code` / `token` fields in logger filters; store only `sha256` email hashes for unlinked Git committers. | Phase 3.2–3.4 (Mandatory) |
| **Token Revocation & Expiration** | Catch GitHub `401`, mark `github_connections.status = 'revoked'`/`'expired'`, attempt single refresh if `refresh_token` present, halt sync safely, prompt user re-auth. | Phase 3.2 & 3.4 |
| **User Disconnection & Deletion** | Wipe encrypted tokens on disconnect, deactivate user's `repository_memberships`, cascade-delete orphaned repositories (or immediately for solo private repos) + schedule vector/graph cleanup. | Phase 3.2 & 3.3 |
| **GitHub Primary & Secondary Rate Limits** | Track `X-RateLimit-Remaining`/`Reset`, use `ETag`/`If-None-Match` (`304` free checks), respect `Retry-After` on `403`/`429`, queue sync requests serially per token with exponential backoff. | Phase 3.4 (Mandatory) |
| **Partial Synchronization Failures** | Commit relational batches per artifact type inside short transactions, advance `repository_sync_cursors` only for completed pages/items, record `partial_failed` + per-artifact status cleanly. | Phase 3.4 (Mandatory) |
| **Webhook Signature Forgery (`X-Hub-Signature-256`)** | Compute HMAC-SHA256 over raw unparsed request bytes with `GITHUB_WEBHOOK_SECRET` and compare with `hmac.compare_digest`. | Phase 3.6 (Deferred Webhook Phase) |
| **Duplicate Webhook Delivery (`X-GitHub-Delivery`)** | Store processed `X-GitHub-Delivery` UUIDs with unique constraint + idempotent artifact upserts (`(repository_id, github_id)`). | Phase 3.6 (Deferred Webhook Phase) |
| **Audit Logging & Retention** | Log structured events (`oauth_connected`, `oauth_disconnected`, `repo_connected`, `sync_triggered`, `sync_failed`) with `user_id`, `repository_id`, timestamp — zero secrets/tokens. Purge expired `github_oauth_states` periodically. | Phase 3.2–3.4 (Mandatory); Retention job Phase 3.6 |

---

## 12. Synchronization Design **[RECOMMENDATION]**

1. **Initial Import:** Triggered optionally upon repository connection (`POST /api/v1/repositories`) or manually (`POST /sync`). Imports repository metadata, branches, labels, milestones first, then enabled heavy artifacts (`issues`, `pull_requests`, `commits`) in bounded paginated batches (`per_page=100`, parsing `Link` header `rel="next"`).
2. **Incremental Synchronization:** Reads `repository_sync_cursors`:
   - Passes `If-None-Match: <last_etag>` (zero primary quota on `304 Not Modified`).
   - Passes `?since=<last_since_at>` on issues/comments endpoints.
   - Stops commit pagination when encountering previously persisted commit `sha` / `last_commit_sha`.
3. **Deduplication & Idempotency:** All PostgreSQL writes execute deterministic upserts keyed by `(repository_id, github_*_id)` or `(repository_id, sha)`.
4. **Resilience & Retries:** Partial failures mark only the failing `repository_artifact_sync_status` row as `failed` while keeping completed artifact types `synced`; `repository_sync_jobs` records `attempt_count`, `next_retry_at`, and sanitized `error_code` (`RATE_LIMITED`, `TOKEN_REVOKED`, `UPSTREAM_5XX`) without losing cursor progress.

---

## 13. Future Implementation Phases (Incremental Roadmap) **[RECOMMENDATION]**

| Phase | Scope | Dependencies | Expected Modules / Files | Database / Migration Changes | Required Verification / Completion Criteria |
| --- | --- | --- | --- | --- | --- |
| **Phase 3.2** | GitHub OAuth Web Flow, AEAD Token Crypto, Account Status & Disconnect | Approved `cryptography` dep (`scan_dependencies`), `.env` OAuth keys, CORS method update | `integrations/github/{crypto.py,oauth_client.py}`, `services/github_oauth_service.py`, `repositories/github_connection_repository.py`, `api/v1/endpoints/github.py`, `schemas/github.py` | Alembic migration: `github_oauth_states`, `github_accounts`, `github_connections` | Unit tests for AEAD encryption + key rotation, mocked OAuth state/callback/refresh/disconnect API tests, regression pytest pass. |
| **Phase 3.3** | Repository Discovery, Selection, Memberships & Access Isolation | Phase 3.2 | `integrations/github/rest_client.py`, `services/repository_service.py`, `repositories/repository_repo.py`, `api/v1/endpoints/repositories.py`, `schemas/repository.py` | Alembic migration: `repositories`, `repository_memberships` | Cross-user isolation tests (User B cannot access User A's private repo), duplicate prevention (`409`), mocked GitHub `/user/repos` pagination tests. |
| **Phase 3.4** | Sync Engine Core & Initial Artifacts (Metadata, Branches, Labels, Milestones, Issues, PRs) | Phase 3.3 | `services/github_sync_service.py`, `integrations/github/mappers.py`, `repositories/{sync_job_repository.py,artifact_repository.py}` | Alembic migration: `repository_sync_jobs`, `repository_sync_cursors`, `repository_artifact_sync_status`, `github_contributors`, `repository_branches`, `repository_labels`, `repository_milestones`, `repository_issues`, `repository_pull_requests` (+ label join tables) | Mocked ETag `304`, `Link` pagination, `403`/`429` `Retry-After` handling, cursor resume, and Postgres idempotent upsert tests. |
| **Phase 3.5** | Extended Artifacts (Commits, Files, Reviews, Comments, Releases, Docs) & Frontend Repository Hub | Phase 3.4 | Backend extended mappers/repositories + `frontend/src/pages/{Repositories.jsx,RepositoryDetail.jsx}`, `services/githubApi.js`, `components/github/*` | Alembic migration: `repository_commits`, `repository_commit_files`, `repository_pr_reviews`, `repository_comments`, `repository_releases`, `repository_documents` | Backend artifact tests + Vitest UI tests (Connect GitHub, discovery modal, visibility badges, sync status, empty/error states) + `vite build`. |
| **Phase 3.6** | Webhooks (`X-Hub-Signature-256`, `X-GitHub-Delivery`) & Dedicated Queue Worker | Phase 3.5 + public webhook endpoint | `api/v1/endpoints/webhooks.py`, webhook delivery table/service, optional worker queue | Alembic migration: `github_webhook_deliveries` | HMAC verification, timing-safe comparison, duplicate delivery idempotency tests. |
| **Phase 4+** | Neo4j Knowledge Graph Projector & ChromaDB SBERT Embedding Pipeline | Phase 3.5 | `ai/knowledge_graph/*`, `ai/embeddings/*`, Neo4j/Chroma sync projectors | Optional sync watermark columns/tables | Isolated repo graph `MERGE`/`DETACH DELETE` & tenant-filtered Chroma retrieval tests. |

---

## 14. Risks, Assumptions & Unresolved Decisions

### Key Risks
1. **Broad OAuth `repo` Scope:** GitHub OAuth Apps grant full `repo` access when private repositories are included. Switching to a GitHub App later offers granular read-only permissions (`issues:read`, `pull_requests:read`, `contents:read`).
2. **Large Monorepo / History Ingestion:** Repositories with >10,000 commits or PR comments can quickly exhaust a single user's 5,000 req/hr quota unless bounded/windowed sync limits (e.g., configurable commit lookback or max pages per sync) are enforced.
3. **In-Process vs. Worker Sync Execution:** Running initial syncs inside FastAPI process threads risks job interruption on container restarts; Phase 3.4+ should either make sync jobs fully resumable from `repository_sync_cursors` or adopt a dedicated worker process.

### Explicit Assumptions **[ASSUMPTION]**
1. Initial Phase 3 targets **GitHub.com (`https://api.github.com`)** via an **OAuth App** (not GitHub Enterprise Server or GitHub App installations yet).
2. Each application user links **at most one active GitHub account** at a time (expandable by dropping the partial unique index later).
3. Artifacts are persisted in PostgreSQL first (Phase 3.4–3.5) before Neo4j and ChromaDB indexing pipelines run (Phase 4+).

### Decisions Requiring User Approval Before Phase 3.2
1. **OAuth App vs. GitHub App:** Confirm starting with a GitHub **OAuth App** (`read:user`, `repo` / optional `public_repo`) or whether to register a **GitHub App** for read-only granular private repo permissions.
2. **Expiring OAuth Tokens (`offline_access`):** Confirm whether expiring OAuth access/refresh tokens (`8h` / `6m`) will be enabled on the GitHub OAuth App.
3. **Sync Execution Runtime:** Confirm whether Phase 3.4 begins with FastAPI in-process resumable background jobs (persisted state in `repository_sync_jobs` / `repository_sync_cursors`) before adding a separate Celery/RQ/Redis worker later.
4. **Initial Repository History Bounds:** Confirm default initial sync bounds (e.g., all open issues/PRs + recent N months of closed issues/PRs/commits vs full history).
5. **Private Repository Sharing Policy:** Confirm strict single-user visibility for private repositories (even if two app users both have GitHub access, require both to verify live GitHub membership individually before viewing synced private repo artifacts).

---

## 15. Strict Compliance & Modification Confirmation

- **Confirmed:** Zero source files in `backend/`, `frontend/`, `ai/`, or `docker/` were modified.
- **Confirmed:** Zero packages were installed (`backend/requirements.txt` and `frontend/package.json` unchanged).
- **Confirmed:** Zero database tables or Alembic migrations were created or applied.
- **Confirmed:** Zero live GitHub OAuth calls, Neo4j node/edge writes, or ChromaDB insertions were performed.
- **Confirmed:** Only deliverable [PHASE_3_1_GITHUB_INTEGRATION_ARCHITECTURE_REPORT.md](file:///g:/Software%20Intelligence/intelligent-software-project-analysis/docs/reports/PHASE_3_1_GITHUB_INTEGRATION_ARCHITECTURE_REPORT.md) was created.
