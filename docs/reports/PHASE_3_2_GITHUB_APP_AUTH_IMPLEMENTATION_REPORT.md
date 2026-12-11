# Phase 3.2 — GitHub App Authorization & Secure Token Management Implementation Report

**Project:** Intelligent Software Project Analysis & Decision Support System  
**Date:** 2026-12-04  
**Phase:** Phase 3.2 — GitHub App Authorization & Secure Token Management  

---

## 1. Initial Project Inspection Findings

- **Backend Foundation Inspected:**
  - Confirmed `backend/app/main.py` CORS previously permitted only `GET`, `POST`, and `OPTIONS`; `DELETE` was required for `DELETE /api/v1/integrations/github/disconnect`.
  - Confirmed `backend/app/core/config.py`, `.env.example`, `backend/.env.example`, and `docker-compose.yml` only had placeholder `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, and `GITHUB_ACCESS_TOKEN`, lacking GitHub App OAuth settings and versioned encryption keyring configuration.
  - Confirmed `backend/app/api/dependencies/auth.py` (`get_current_active_user`) and `backend/app/core/security/csrf.py` (`require_csrf`) could be reused directly without duplicating application authentication.
  - Confirmed `backend/requirements.txt` lacked a symmetric authenticated-encryption dependency (`cryptography`).
- **Frontend Foundation Inspected:**
  - Confirmed `frontend/src/context/AuthContext.jsx` managed in-memory CSRF tokens (`csrfTokenRef`) cleanly and `frontend/src/pages/Repositories.jsx` was a placeholder ready for the minimal GitHub connection card while keeping `Card.jsx` (`title`, `description`, `subtitle`), `Badge.jsx`, `Button.jsx`, `Loading.jsx`, and `ErrorMessage.jsx` intact.
- **Database State Inspected:**
  - Confirmed Alembic head was `be409f9f12fb` (`users` table only) and `backend/alembic/env.py` imports `app.models` automatically.

---

## 2. GitHub App Authorization Architecture

Implemented the GitHub App Web Application Flow strictly decoupled from future repository/installation synchronization:

1. **Authorization Initiation (`GET /api/v1/integrations/github/connect`):**
   - Requires an authenticated active application user (`Depends(get_current_active_user)`).
   - Validates GitHub App configuration and encryption keyring (`validate_github_app_config`).
   - Generates a high-entropy `state` (`secrets.token_urlsafe(32)` -> SHA-256 hex `state_hash` persisted in PostgreSQL) and PKCE pair (`S256` `code_challenge`, AES-256-GCM encrypted `code_verifier` stored in `github_oauth_states` with `GITHUB_OAUTH_STATE_EXPIRE_MINUTES=10` TTL).
   - Redirects (`302 Found`, `Cache-Control: no-store`) to `https://github.com/login/oauth/authorize` with `client_id`, `redirect_uri`, `state`, `code_challenge`, `code_challenge_method=S256`, and `scope=offline_access` (requesting expiring access + refresh tokens per GitHub App user-access documentation without substituting traditional OAuth repository scopes).
2. **Authorization Callback (`GET /api/v1/integrations/github/callback`):**
   - Validates authenticated application user, state existence, initiating `user_id` ownership, expiration, and single-use atomic consumption (`UPDATE ... WHERE consumed_at IS NULL AND expires_at > now`).
   - Handles provider error / denial (`?error=access_denied`) after state validation/consumption by redirecting safely (`302`) to allow-listed `GITHUB_APP_FRONTEND_FAILURE_URL?reason=access_denied` without exchanging codes.
   - Exchanges authorization `code` + decrypted PKCE `code_verifier` server-side via `POST https://github.com/login/oauth/access_token`, retrieves stable numeric `id` and `login` via `GET https://api.github.com/user`, enforces cross-user conflict checks, encrypts access & refresh tokens with AES-256-GCM, persists PostgreSQL records, and redirects (`302`) to `GITHUB_APP_FRONTEND_SUCCESS_URL` with zero tokens in URLs or logs.

---

## 3. Database Schema & Migration Details

- **Alembic Migration:** `backend/alembic/versions/850ceab3c8b7_create_github_auth_tables.py` (`Revises: be409f9f12fb`, current head `850ceab3c8b7`).
- **ORM Models (`backend/app/models/github.py`, exported via `backend/app/models/__init__.py`):**
  1. `github_oauth_states`: UUID PK, `user_id` (`FK -> users.id ON DELETE CASCADE`), `state_hash` (`UNIQUE`), `pkce_verifier_encrypted`, `encryption_key_version`, `expires_at`, `consumed_at`, `created_at`.
  2. `github_accounts`: UUID PK, `github_user_id` (`BIGINT UNIQUE`), `login` (functional lowercase index), `display_name`, `avatar_url`, `html_url`, `account_type` (`CHECK IN ('User', 'Organization', 'Bot')`), `created_at`, `updated_at`.
  3. `github_connections`: UUID PK, `user_id` (`FK -> users.id ON DELETE CASCADE`), `github_account_id` (`FK -> github_accounts.id ON DELETE RESTRICT`), `encrypted_access_token`, `encrypted_refresh_token`, `access_token_expires_at`, `refresh_token_expires_at`, `encryption_key_version`, `token_type`, `granted_scope`, `status` (`CHECK IN ('active', 'reauth_required', 'disconnected')`), `last_refreshed_at`, `last_verified_at`, `last_error_at`, `last_error_code`, `last_error_message`, `disconnected_at`, `created_at`, `updated_at`.
     - Check constraint `ck_github_connections_token_present_when_linked`: requires `encrypted_access_token IS NOT NULL` whenever `status != 'disconnected'`.
     - Partial unique index `ix_github_connections_one_linked_per_user`: enforces at most one non-disconnected GitHub connection per application `user_id`.
     - Partial unique index `ix_github_connections_one_linked_per_account`: prevents another application user from linking a `github_account_id` currently linked elsewhere.
- **No repository or artifact tables were created** (deferred to Phase 3.3+).

---

## 4. Backend API Endpoints

Mounted under `/api/v1/integrations/github` (`backend/app/api/v1/endpoints/github.py`):

| Method & Route | Auth / Security | Behavior & Response |
| --- | --- | --- |
| `GET /api/v1/integrations/github/connect` | `get_current_active_user` | Validates GitHub App config, stores user-bound hashed state + encrypted PKCE verifier, returns `302` to GitHub authorize URL (`Cache-Control: no-store`). |
| `GET /api/v1/integrations/github/callback` | `get_current_active_user` + single-use `state` | Validates user-bound single-use state, handles denial (`302` failure URL) or exchanges code + PKCE verifier, fetches GitHub `/user`, encrypts tokens, returns `302` success URL. |
| `GET /api/v1/integrations/github/status` | `get_current_active_user` | Returns `GitHubConnectionStatusResponse` (`connected`, `status`, `reauthorization_required`, safe `account` metadata, expiry/refresh timestamps, safe error codes/messages). Zero tokens returned. |
| `DELETE /api/v1/integrations/github/disconnect` | `get_current_active_user` + `require_csrf` | Attempts best-effort upstream revocation (`DELETE /applications/{client_id}/token`), clears `encrypted_access_token`/`encrypted_refresh_token`, marks `disconnected`, clears user's pending `github_oauth_states`, returns `GitHubDisconnectResponse`. |

---

## 5. Encryption & Key-Rotation Implementation

Implemented in `backend/app/integrations/github/crypto.py` (`VersionedTokenCipher`) and `backend/app/core/config.py`:
- **Algorithm:** `AESGCM` (`cryptography`) using strict 256-bit (32-byte) keys decoded from `GITHUB_TOKEN_ENCRYPTION_KEYS` (`version=base64key` or JSON mapping `{ "version": "base64key" }`).
- **Nonce & Tag:** Generates a fresh 12-byte random nonce (`os.urandom(12)`) per encryption call and verifies the 128-bit GCM authentication tag on decryption with version-bound AAD (`github-token:v:<key_version>`).
- **No Default Keys:** Missing or malformed keys fail closed (`503` `TokenEncryptionConfigError`); zero fallback keys exist in source code.
- **Key Rotation Procedure:**
  1. Add new key version alongside existing keys in `GITHUB_TOKEN_ENCRYPTION_KEYS` (e.g., `v1=<old>,v2=<new>`) while keeping older versions in the map.
  2. Set `GITHUB_TOKEN_ACTIVE_KEY_VERSION=v2` so all new OAuth encryptions and token refreshes write `encryption_key_version='v2'`.
  3. Call `GitHubTokenService.rotate_encryption_keys()` (either globally or per user) to re-encrypt legacy `v1` ciphertext rows to `v2`.
  4. Once `SELECT count(*) FROM github_connections WHERE encryption_key_version = 'v1' AND status != 'disconnected'` reaches `0` (and expired `github_oauth_states` using `v1` are purged), safely remove `v1` from `GITHUB_TOKEN_ENCRYPTION_KEYS`.

---

## 6. Token Refresh Behavior

Implemented in `backend/app/services/github_token_service.py` (`GitHubTokenService`):
- Detects expired or near-expiry access tokens using `access_token_expires_at <= now + GITHUB_TOKEN_REFRESH_LEEWAY_SECONDS` (populated from GitHub's returned `expires_in`).
- Uses PostgreSQL row-level locking (`SELECT ... FOR UPDATE`) and **re-checks expiry & status after acquiring the lock** so concurrent requests reuse newly rotated tokens instead of triggering duplicate refresh calls.
- Handles refresh-token rotation cleanly by encrypting and saving both the new `access_token` and rotated `refresh_token` plus provider-returned expiration timestamps.
- Marks the connection `reauth_required`, wipes stale `encrypted_refresh_token`, and persists safe error metadata (`REFRESH_TOKEN_EXPIRED` / `REFRESH_TOKEN_INVALID`) when the refresh token is missing, locally expired, or rejected by GitHub (`bad_refresh_token` / `invalid_grant` / `400` / `401` / `403`), refusing subsequent refresh loops until reauthorization.

---

## 7. Frontend Changes

Implemented minimal UI integration strictly within the existing React/JSX/Tailwind architecture (`frontend/src/`):
- `frontend/src/services/apiClient.js`: Added `getGitHubConnectUrl`, `getGitHubStatusRequest`, and `disconnectGitHubRequest` (`credentials: 'include'` + `X-CSRF-Token` on `DELETE`).
- `frontend/src/context/AuthContext.jsx`: Exposed existing `executeWithCsrf` helper via `useAuth()` for CSRF-protected disconnect actions without creating duplicate token refs.
- `frontend/src/components/github/GitHubConnectionCard.jsx`: Displays GitHub connection status badges (`Not Connected`, `Connected`, `Reauthorization Required`), connected `@login` and GitHub account ID (validating `https://` profile URLs), token expiry summary, loading/success/error/callback-param banners, `Connect GitHub` / `Reconnect GitHub` redirect action, and CSRF-protected `Disconnect GitHub` action.
- `frontend/src/pages/Repositories.jsx`: Renders `<GitHubConnectionCard />` cleanly alongside the Phase 3.3+ repository discovery placeholder.

---

## 8. Security Controls Verified

- Application JWT cookie authentication required on all 4 `/integrations/github/*` endpoints.
- OAuth `state` stored solely as SHA-256 hash (`state_hash`), bound to `user_id`, short-lived (`10` min), and atomically single-use consumed.
- PKCE uses `S256`; verifier encrypted at rest with AES-256-GCM.
- Redirect URLs (`GITHUB_APP_FRONTEND_SUCCESS_URL`, `GITHUB_APP_FRONTEND_FAILURE_URL`) validated against `settings.cors_origins` allow-list to block open redirects.
- CSRF enforcement intact (`DELETE /disconnect` requires `require_csrf` + valid `Origin` + `CORSMiddleware` `DELETE` allow-list).
- Cross-user `state` theft blocked (`403`); hijacking an already-linked `github_user_id` blocked (`409` + PostgreSQL partial unique index).
- Zero secrets/tokens in JSON responses, logs, URLs, `localStorage`, `sessionStorage`, cookies, or React state.

---

## 9. Files Created and Modified

### Created
- `backend/app/integrations/github/crypto.py`
- `backend/app/integrations/github/oauth_client.py`
- `backend/app/models/github.py`
- `backend/alembic/versions/850ceab3c8b7_create_github_auth_tables.py`
- `backend/app/schemas/github.py`
- `backend/app/repositories/github_repository.py`
- `backend/app/services/github_token_service.py`
- `backend/app/services/github_oauth_service.py`
- `backend/app/api/dependencies/github.py`
- `backend/app/api/v1/endpoints/github.py`
- `backend/tests/test_github_crypto.py`
- `backend/tests/test_github_oauth.py`
- `frontend/src/components/github/GitHubConnectionCard.jsx`
- `frontend/src/tests/githubConnection.test.jsx`
- `docs/reports/PHASE_3_2_GITHUB_APP_AUTH_IMPLEMENTATION_REPORT.md` (this report)

### Modified
- `backend/requirements.txt` (`cryptography>=44.0.0,<47.0.0`)
- `backend/app/core/config.py` (added GitHub App config settings, key-ring parser, URL/config validation)
- `backend/app/main.py` (added `"DELETE"` to CORS `allow_methods`)
- `backend/app/models/__init__.py` (exported `GitHubAccount`, `GitHubConnection`, `GitHubOAuthState`)
- `backend/app/api/v1/router.py` (mounted `github.router` at `/integrations/github`)
- `.env.example`, `backend/.env.example`, `docker-compose.yml` (safe placeholders/passthroughs)
- `frontend/src/services/apiClient.js`, `frontend/src/context/AuthContext.jsx`, `frontend/src/pages/Repositories.jsx`

---

## 10. Dependencies Added

- Backend: `cryptography>=44.0.0,<47.0.0` (installed `cryptography-46.0.7` in `backend/.venv` and rebuilt `ispa-backend` Docker image).
- Frontend: **None.**

---

## 11. Tests Executed & Exact Results

### Automated Backend Tests (Docker PostgreSQL 16 + Mocked GitHub HTTP Client)
Executed `.\.venv\Scripts\python.exe -m pytest -v` in `backend/`:
- **Result:** **`57 passed, 0 failed`** (`1` `StarletteDeprecationWarning` on `httpx`) in `47.07s`.
  - `tests/test_github_crypto.py` (`4/4` PASSED): Encrypt/decrypt round-trip + unique nonces, wrong key + tampered tag rejection, multi-key-version compatibility + re-encryption (`v1` -> `v2`), missing keys fail closed.
  - `tests/test_github_oauth.py` (`8/8` PASSED): Unauthenticated rejection (`401`), connect redirect + hashed state + PKCE `S256` + `offline_access` + token exchange + identity retrieval + encrypted DB storage + replay rejection, invalid/expired/missing-code/authorization-denial handling, cross-user state & account-hijack prevention (`403`/`409`), CSRF-enforced disconnect + provider revocation + credential wipe + reconnect, refresh rotation + revoked refresh token `reauth_required` halt, local expired refresh token + DB key rotation, and real 2-thread PostgreSQL `SELECT ... FOR UPDATE` concurrent refresh protection.
  - Phase 1–2 regressions (`test_auth_api.py` `17/17`, `test_foundation.py` `11/11`, `test_rate_limit.py` `3/3`, `test_security_jwt.py` `7/7`, `test_security_password.py` `4/4`, `test_user_model.py` `3/3`): all PASSED.

### Automated Frontend Tests & Build (`jsdom` + Mocked `fetch`)
Executed in `frontend/`:
- `npm test` (`vitest run`): `Test Files 2 passed (2)`, **`15 passed (15)`**, `0 failed` in `34.37s` (`githubConnection.test.jsx` `3/3` + `auth.test.jsx` `12/12`).
- `npm run build` (`vite build`): Exit code `0`, `✓ 1678 modules transformed.`, `✓ built in 23.59s` (`dist/assets/index-DI-4jtj8.js 315.68 kB`).
- Hygiene/Security Scan: `TS_COUNT=0` (zero `.ts`/`.tsx` files), `FB_COUNT=0` (zero Firebase references), `SEC_COUNT=0` (zero `localStorage`/`sessionStorage`/`document.cookie`/`dangerouslySetInnerHTML`/`innerHTML`/`eval(` outside tests).

---

## 12. Docker Verification

- Rebuilt and restarted `ispa-backend` (`intelligent-software-project-analysis-backend`, image `sha256:8e498b87...` containing `cryptography-46.0.7`).
- Confirmed all 5 services healthy via `docker compose ps`: `ispa-backend`, `ispa-chromadb`, `ispa-frontend`, `ispa-neo4j`, `ispa-postgres`.
- Confirmed `docker compose exec -T backend alembic current` → `850ceab3c8b7 (head)` and `\dt` lists `alembic_version`, `github_accounts`, `github_connections`, `github_oauth_states`, `users`.
- Verified live HTTP endpoints:
  - `GET http://localhost:8000/api/v1/health` → `200`
  - `GET http://localhost:8000/api/v1/health/database` → `200`
  - `GET http://localhost:5173/repositories` → `200`
  - `GET http://localhost:8000/openapi.json` → lists `/api/v1/integrations/github/{connect,callback,status,disconnect}`
  - `GET /integrations/github/connect` & `/status` (unauthenticated) → `401`
  - `OPTIONS /integrations/github/disconnect` (`Origin: http://localhost:5173`, `Access-Control-Request-Method: DELETE`) → `200`, `Access-Control-Allow-Methods: GET, POST, DELETE, OPTIONS`

---

## 13. Known Limitations & Unresolved Verification

1. **Real GitHub App Live Authorization Not Tested:** All OAuth/refresh tests mocked GitHub HTTP responses. Live end-to-end redirect to `github.com` and token issuance require your configured GitHub App credentials in local `.env` and manual browser testing.
2. **Real Desktop Browser Check Pending:** Automated browser UI tests ran in `jsdom` with mocked `fetch`; live Chrome manual testing is pending until real GitHub App credentials are added to `.env`.
3. **Scope Boundary:** Repository discovery, installation access tokens, artifact sync, webhooks, Neo4j nodes, and ChromaDB embeddings remain unimplemented for Phases 3.3+.

---

## 14. Manual GitHub App Setup & Verification Steps Required

1. On GitHub (`Settings -> Developer settings -> GitHub Apps -> New GitHub App`):
   - Set **Callback URL** to: `http://localhost:8000/api/v1/integrations/github/callback`
   - Ensure **Expire user authorization tokens** is enabled (aligning with `offline_access` + refresh rotation).
   - Generate a **Client secret**.
2. Populate your gitignored root `.env` file (never commit `.env`):
   - `GITHUB_APP_CLIENT_ID=<your-client-id>`
   - `GITHUB_APP_CLIENT_SECRET=<your-client-secret>`
   - `GITHUB_APP_ID=<your-app-id>`
   - Generate an encryption key: `python -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"`
   - Set `GITHUB_TOKEN_ENCRYPTION_KEYS=v1=<generated-base64-key>` and `GITHUB_TOKEN_ACTIVE_KEY_VERSION=v1`.
3. Recreate `ispa-backend` (`docker compose up -d backend`) so container picks up the new `.env` values.
4. Log in at `http://localhost:5173`, navigate to `/repositories`, click **Connect GitHub**, authorize the GitHub App on GitHub.com, confirm redirect back showing `@<your-login>`, refresh page to verify status persists, and test **Disconnect GitHub**.
