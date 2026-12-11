# Phase 3.3 — GitHub Repository Discovery & Per-User Access Isolation Implementation Report

**Project:** Intelligent Software Project Analysis & Decision Support System  
**Date:** 2026-12-05  
**Phase:** Phase 3.3 — GitHub Repository Discovery & Per-User Access Isolation  

---

## 1. Initial Inspection Findings & Architecture Mismatches Resolved

- Inspected Phase 3.1 architecture design, Phase 3.2 implementation report, existing models (`users`, `github_accounts`, `github_connections`, `github_oauth_states`), `GitHubTokenService`, `GitHubOAuthService`, `apiClient.js`, `AuthContext.jsx`, `Repositories.jsx`, and Alembic revision `850ceab3c8b7`.
- **Discrepancies Identified & Aligned:**
  1. **Route Conventions:** Phase 3.1 drafted `/api/v1/github/*`; Phase 3.2 standardized `/api/v1/integrations/github/*`. Phase 3.3 preserves `/api/v1/integrations/github/*` for installation/repository discovery and exposes `/api/v1/repositories/*` for membership management.
  2. **GitHub App Installation Support & Slug:** Phase 3.2 `Settings` (`backend/app/core/config.py`) lacked `GITHUB_APP_SLUG`, `GITHUB_API_TIMEOUT_SECONDS`, and `GITHUB_API_MAX_RETRIES`. Added `GITHUB_APP_SLUG` (validated `[A-Za-z0-9-]+`) to build `https://github.com/apps/{slug}/installations/new` cleanly (falling back to `https://github.com/settings/installations` when unset).
  3. **Schema Refinement (`repository_installations` & `repository_installation_repositories`):** Added `repository_installations` and `repository_installation_repositories` join table alongside `repositories` and `repository_memberships`, adding `owner_github_id`, `owner_type`, `language`, `is_disabled`, and `last_metadata_refresh_at` per Phase 3.3 specifications.

---

## 2. GitHub API Endpoints Used

Using the authenticated user's decrypted GitHub App user access token (`Authorization: Bearer ...`, `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`) via `GitHubRepositoryClient` (`backend/app/integrations/github/repository_client.py`):
- `GET /user/installations` — Lists GitHub App installations accessible to the authenticated user (`id`, `account`, `repository_selection`, `permissions`, `suspended_at`), following origin-validated `Link rel="next"` headers.
- `GET /user/installations/{installation_id}/repositories` — Lists repositories explicitly accessible to that installation and user (`id`, `name`, `full_name`, `description`, `html_url`, `owner`, `private`, `visibility`, `default_branch`, `language`, `archived`, `disabled`, `fork`, `stargazers_count`, `forks_count`, `open_issues_count`), supporting pagination (`page`, `per_page`, `Link rel="next"`), `Retry-After` / `X-RateLimit-Reset` handling, and bounded retries for transient `502`/`503`/`504` failures only.
- Installation access tokens (`POST /app/installations/{id}/access_tokens`) were intentionally **not** implemented in Phase 3.3 (user access token covers discovery cleanly; background artifact sync workers in Phase 3.4+ may evaluate installation tokens separately).

---

## 3. Installation & Repository Discovery Workflows

1. **Installation Discovery (`RepositoryDiscoveryService.list_installations`):**
   - Calls `GitHubTokenService.get_valid_access_token(user.id)` (refreshing expired/near-expiry user tokens automatically under PostgreSQL `FOR UPDATE` row lock, plus a single forced refresh retry on upstream `401`).
   - Fetches `/user/installations`, upserts `repository_installations`, and returns `{ installed, installations, total_count, install_url }` so the frontend clearly renders either active/suspended installations or an installation-required guidance banner linking to GitHub.
2. **Repository Discovery (`RepositoryDiscoveryService.list_installation_repositories`):**
   - Verifies live via `/user/installations` that `installation_id` is accessible to the user (failing closed with `404` otherwise, and `403` if suspended).
   - Fetches paginated `/user/installations/{installation_id}/repositories`, upserts canonical `repositories` rows and `repository_installation_repositories` accessibility flags (marking removed repos `is_accessible=False` when complete list fits), and annotates `already_connected` strictly against **this user's** active `repository_memberships` without auto-connecting anything.
3. **Explicit Repository Connection (`RepositoryDiscoveryService.connect_repositories`):**
   - Re-verifies user's active GitHub connection, live installation ownership/non-suspended state, and full paginated membership of every selected `github_repo_id` inside that installation (rejecting missing/disabled/unauthorized repos with `403`/`404` before writing any memberships).
   - Idempotently creates or reactivates `repository_memberships` for `current_user.id` inside a single DB transaction.

---

## 4. Database Schema & Migration Details

- **Alembic Migration:** `backend/alembic/versions/bb2a9901b698_create_repository_discovery_tables.py` (`Revises: 850ceab3c8b7`, head `bb2a9901b698`).
- **Tables Created (`backend/app/models/repository.py`, exported via `backend/app/models/__init__.py`):**
  1. `repositories`: UUID PK, `github_repo_id` (`BIGINT UNIQUE`), `node_id`, `name`, `full_name` (lowercase index), `description`, `html_url`, `owner_github_id`, `owner_login`, `owner_type` (`CHECK`), `visibility` (`CHECK IN ('public','private','internal')`), `is_private`, `default_branch`, `language`, `is_archived`, `is_disabled`, `is_fork`, counts (`>= 0` CHECKs), GitHub timestamps, `last_metadata_refresh_at`, `created_at`, `updated_at`.
  2. `repository_installations`: UUID PK, `github_installation_id` (`BIGINT UNIQUE`), `github_account_id`, `account_login`, `account_type` (`CHECK IN ('User','Organization')`), `account_avatar_url`, `html_url`, `repository_selection` (`CHECK IN ('all','selected')`), `status` (`CHECK IN ('active','suspended','removed')`), `permissions` (`JSONB`), `suspended_at`, `last_verified_at`, timestamps.
  3. `repository_installation_repositories`: UUID PK, `installation_id` (`FK CASCADE`), `repository_id` (`FK CASCADE`), `is_accessible`, `last_seen_at`, `UNIQUE (installation_id, repository_id)`.
  4. `repository_memberships`: UUID PK, `user_id` (`FK -> users.id CASCADE`), `repository_id` (`FK -> repositories.id CASCADE`), `github_connection_id` (`FK -> github_connections.id SET NULL`), `installation_id` (`FK -> repository_installations.id SET NULL`), `status` (`CHECK IN ('active','disconnected','revoked')`), `connected_at`, `last_verified_at`, `disconnected_at`, `UNIQUE (user_id, repository_id)`, and partial unique index `ix_repository_memberships_active_user_repo`.

---

## 5. Membership, Authorization & Strict Per-User Isolation Design

- **Centralized Boundary:** `RepositoryAuthorizationService` (`backend/app/services/repository_authorization_service.py`) and FastAPI dependency `require_repository_membership` (`backend/app/api/dependencies/repository_auth.py`).
- Every repository-scoped route (`GET /repositories/{repository_id}`, `DELETE /repositories/{repository_id}/disconnect`, and all future Phase 3.4+ endpoints) delegates authorization to `require_repository_membership`, which queries `repository_memberships` strictly for `(user_id == current_user.id AND repository_id == repository_id AND status == 'active')`.
- Unauthorized UUIDs, guessed IDs, other users' private repos, and even public repos without the current user's own active membership uniformly return **HTTP `404` (`"Repository not found."`)** so no cross-user metadata or existence leaks.
- **Disconnect Semantics (`RepositoryRepository.disconnect_membership`):** Deactivates only the caller's membership; preserves canonical `repositories` when other users retain active memberships, and cleans up orphaned canonical `repositories` when active membership count reaches `0`.

---

## 6. Final Backend API Routes

All routes require `Depends(get_current_active_user)` (`HttpOnly` JWT cookie); state-changing routes also require `Depends(require_csrf)` (`X-CSRF-Token` + `Origin`):

| Method & Route | Description |
| --- | --- |
| `GET /api/v1/integrations/github/installations` | List installations accessible to the user's connected GitHub token + `install_url`. |
| `GET /api/v1/integrations/github/installations/{installation_id}/repositories` | Validate user access to `installation_id` and return paginated discovered repositories (`page`, `per_page`). |
| `POST /api/v1/repositories/connect` | Validate installation & selected `github_repo_ids` live via GitHub and create user-isolated memberships (`201`). |
| `GET /api/v1/repositories` | List only repositories belonging to the authenticated user's active memberships. |
| `GET /api/v1/repositories/{repository_id}` | Return details strictly if current user holds active membership (`404` otherwise). |
| `DELETE /api/v1/repositories/{repository_id}/disconnect` | Remove only current user's active membership (`200`), keeping shared canonical repos intact for other active members. |

---

## 7. Frontend Changes

Implemented cleanly inside existing React/JSX/Tailwind UI architecture:
- `frontend/src/services/apiClient.js`: Added `getGitHubInstallationsRequest`, `getInstallationRepositoriesRequest`, `connectRepositoriesRequest`, `getConnectedRepositoriesRequest`, and `disconnectRepositoryRequest` (`credentials: 'include'` + `X-CSRF-Token`).
- `frontend/src/components/github/GitHubConnectionCard.jsx`: Added `onStatusChange` callback so `/repositories` automatically reloads installations upon GitHub connection/disconnection.
- `frontend/src/components/github/InstallationDiscoverySection.jsx`: Displays installations (account login, User/Org type, Active/Suspended badge, repository selection mode, count), installation-required empty state linking to GitHub (`Install GitHub App` + `Refresh Installations`), search filter, visibility/archived badges, pagination controls, checkbox selection with count/select-all/clear, and CSRF-protected `Connect Selected`.
- `frontend/src/components/github/ConnectedRepositoriesSection.jsx`: Lists strictly the signed-in user's connected repositories with visibility/connection status badges, default branch, last verified timestamp, external GitHub link, and per-row CSRF-protected `Disconnect`.
- `frontend/src/pages/Repositories.jsx`: Integrates `GitHubConnectionCard`, `InstallationDiscoverySection`, and `ConnectedRepositoriesSection`.

---

## 8. Files Created and Modified

### Created
- `backend/app/models/repository.py`
- `backend/alembic/versions/bb2a9901b698_create_repository_discovery_tables.py`
- `backend/app/integrations/github/repository_client.py`
- `backend/app/schemas/repository.py`
- `backend/app/repositories/repository_repository.py`
- `backend/app/services/repository_authorization_service.py`
- `backend/app/services/repository_discovery_service.py`
- `backend/app/services/repository_service.py`
- `backend/app/api/dependencies/repository_auth.py`
- `backend/app/api/v1/endpoints/repositories.py`
- `backend/tests/test_repository_discovery.py`
- `frontend/src/components/github/InstallationDiscoverySection.jsx`# PHASE 3.4 — GITHUB REPOSITORY ARTIFACT SYNCHRONIZATION ENGINE

## ROLE

Act as a senior backend architect and implementation engineer. Implement Phase 3.4 of the existing Intelligent Software Project Analysis & Decision Support System (ISPA).

This is an implementation task, not a fresh-project task. You must work inside the existing repository and preserve all approved architecture, conventions, security controls, and completed phases.

---

## 1. FIRST: INSPECT THE EXISTING PROJECT

Before modifying anything:

1. Inspect the complete backend directory structure.
2. Inspect the existing GitHub integration implementation from Phases 3.2 and 3.3.
3. Inspect the existing:
   - GitHub API client and token services
   - GitHub account and connection models
   - Repository, installation, and membership models
   - Repository authorization service and dependencies
   - SQLAlchemy models and repository pattern
   - Alembic migration history
   - FastAPI routers, services, repositories, and schemas
   - Docker Compose configuration
   - Existing backend tests
4. Read the previous Phase 3.3 implementation report.
5. Identify the actual implementation and compare it with the proposed scope below.

Do not recreate existing functionality. Reuse existing components wherever possible.

If an essential capability is missing, document the gap and implement it only if it falls within this phase.

**Important:** Do not assume that installation-token generation, private-key configuration, or worker infrastructure already exists. Verify the actual implementation first.

---

## 2. PHASE OBJECTIVE

Build a reliable GitHub repository artifact synchronization system.

The system must:

- Create persistent synchronization jobs.
- Execute synchronization independently of HTTP request processing.
- Collect repository artifacts from GitHub.
- Store synchronized artifacts in PostgreSQL.
- Support pagination and resumable synchronization.
- Handle GitHub API rate limits and transient failures.
- Prevent duplicate records.
- Enforce strict per-user repository authorization.
- Allow users to inspect synchronization status and history.

PostgreSQL must remain the source of truth.

---

## 3. STRICT SCOPE

Implement only the following functionality.

### A. Persistent synchronization job infrastructure

Create the necessary database models for:

- Repository sync jobs
- Sync cursors/checkpoints
- Per-artifact synchronization status

A sync job should support fields such as:

- UUID
- Repository ID
- Initiating user ID
- GitHub connection ID
- Installation ID, where applicable
- Job type
- Status
- Started timestamp
- Completed timestamp
- Last heartbeat
- Retry count
- Error summary
- Created and updated timestamps

Use appropriate foreign keys, indexes, constraints, and relationships.

Supported job statuses:

- pending
- running
- completed
- partially_completed
- failed
- cancelled

Use valid state transitions. Prevent multiple workers from executing the same job concurrently.

### B. Background worker

Implement a dedicated background worker for synchronization.

Requirements:

- HTTP endpoints must enqueue jobs rather than perform full synchronization.
- The worker must retrieve pending jobs from PostgreSQL.
- Use safe job claiming and transaction handling.
- Prevent duplicate job execution.
- Support stale-job recovery.
- Update job heartbeat and progress.
- Retry transient failures using bounded exponential backoff.
- Preserve failed jobs and error information.
- Allow interrupted jobs to resume from saved checkpoints.

Inspect existing infrastructure before choosing the implementation.

If no message broker exists, prefer a PostgreSQL-backed polling worker rather than introducing Redis or another infrastructure dependency without justification.

The worker must run independently from the FastAPI request process and must be included in Docker Compose if the existing architecture supports it.

### C. GitHub authentication for synchronization

Inspect the existing GitHub App authentication and token implementation.

Choose the appropriate credential mechanism for repository synchronization:

- Prefer installation access tokens when supported by the existing GitHub App configuration and permissions.
- Reuse existing token-management functionality where appropriate.
- Never expose GitHub tokens to the frontend.
- Never store plaintext access or refresh tokens.
- Never log tokens, private keys, or authorization headers.

Every job must be bound to the initiating user's active repository membership and relevant GitHub connection.

Before execution, revalidate:

1. The initiating user still exists and is active.
2. The user's GitHub connection remains valid.
3. The repository membership remains active.
4. The installation remains accessible and active.
5. The repository is still accessible through the authorized GitHub installation.

If authorization has been revoked, stop the job safely and record an appropriate status.

Do not let an installation-level credential bypass application-level user authorization.

If the required GitHub App credentials or permissions are missing, do not invent them or weaken security. Document the blocker and provide the exact configuration required.

### D. Initial artifact synchronization

Implement synchronization for the following artifact categories:

1. Repository metadata
2. Branches
3. Labels
4. Milestones
5. Issues
6. Pull requests

Use the existing Phase 3.1 architecture and current database conventions.

For each artifact, persist relevant GitHub identifiers, repository relationships, metadata, timestamps, state, and source URLs where applicable.

Use appropriate PostgreSQL types and indexes.

Important issue/PR handling:

- GitHub's issues endpoint can return both issues and pull requests.
- Do not store pull-request records as ordinary issues.
- Detect pull-request records and exclude them from issue ingestion.
- Synchronize pull requests through their appropriate GitHub API endpoint.
- Preserve the original GitHub numeric IDs and repository association.
- Use idempotent upserts to avoid duplicates.

Do not implement comments, reviews, commit synchronization, releases, discussions, documentation ingestion, or AI processing in this phase.

### E. Historical synchronization policy

Use a configurable synchronization policy.

Default behavior:

- Synchronize all currently open issues.
- Synchronize all currently open pull requests.
- Synchronize historical closed issues and pull requests within a configurable history window.
- Support a configurable maximum historical lookback and/or record limit.
- Persist checkpoints so subsequent runs do not unnecessarily download the entire history again.

Do not hardcode the history limit in business logic.

Document the default configuration and make it adjustable through environment configuration.

### F. Pagination and GitHub API reliability

Implement:

- Complete pagination support.
- Safe handling of GitHub Link headers.
- API timeout handling.
- Rate-limit detection.
- Respect for Retry-After and rate-limit reset information.
- Bounded retries for transient server errors.
- Checkpoint persistence after successfully processed pages or batches.
- Clear handling of permanent errors and permission failures.

Never retry indefinitely.

Never construct pagination URLs from untrusted origins. Preserve the existing origin-validation protections from Phase 3.3.

### G. Synchronization API endpoints

Follow the existing API naming conventions.

Implement endpoints equivalent to:

- `POST /api/v1/repositories/{repository_id}/sync`
  - Enqueue a synchronization job.
- `GET /api/v1/repositories/{repository_id}/sync/status`
  - Return the latest synchronization status.
- `GET /api/v1/repositories/{repository_id}/sync/jobs`
  - Return paginated synchronization history.
- `GET /api/v1/repositories/{repository_id}/sync/jobs/{job_id}`
  - Return detailed job status and progress.

Requirements:

- Require authentication.
- Enforce repository membership on every endpoint.
- Return 404 for repositories or jobs that the caller is not authorized to access.
- Do not reveal another user's repository or job information.
- Validate job ownership and repository association.
- Do not expose credentials or sensitive internal exception details.

### H. Frontend integration

Make only the changes needed to support repository synchronization.

On the existing Repositories page:

- Add a Sync action for connected repositories.
- Display synchronization status.
- Display last successful synchronization time.
- Display progress when available.
- Display a useful error state when synchronization fails.
- Allow users to inspect recent synchronization jobs.
- Prevent duplicate clicks or duplicate job submissions while a job is active.

Follow the existing UI design system and React architecture.

Use JavaScript and JSX only.

Do not introduce TypeScript or TSX.

---

## 4. DATABASE AND MIGRATIONS

Use the existing SQLAlchemy 2.x model and repository conventions.

Create an Alembic migration for all new tables and indexes.

Requirements:

- Do not modify previously approved migrations.
- Preserve existing data.
- Use foreign keys and appropriate delete behavior.
- Add unique constraints for GitHub artifact identifiers within the appropriate repository scope.
- Ensure migrations are reversible where practical.
- Verify the migration against the Docker PostgreSQL database.
- Verify Alembic reports the expected head revision.

Do not modify or reset the host PostgreSQL database.

Do not drop existing tables or volumes.

---

## 5. SECURITY REQUIREMENTS

The following are mandatory:

1. Enforce per-user repository membership on every API request.
2. Revalidate authorization when a worker starts a job.
3. Revalidate authorization during long-running jobs where appropriate.
4. Prevent cross-user job access.
5. Never expose GitHub credentials to the frontend.
6. Never log credentials or authorization headers.
7. Validate all GitHub API pagination destinations.
8. Use parameterized database operations through the existing SQLAlchemy architecture.
9. Do not trust frontend-provided user IDs, installation IDs, or repository ownership claims.
10. Do not allow a user to request synchronization for a repository they have not independently connected.

Preserve all authentication and CSRF protections from Phase 2.

---

## 6. TESTING REQUIREMENTS

Create meaningful automated tests.

### Job infrastructure

- Job creation
- Job claiming
- Concurrent worker protection
- Valid status transitions
- Retry handling
- Stale-job recovery
- Checkpoint persistence
- Interrupted-job resumption

### Artifact synchronization

- Repository metadata synchronization
- Branch synchronization
- Label synchronization
- Milestone synchronization
- Issue synchronization
- Pull-request synchronization
- Issue/PR separation
- Pagination
- Idempotent upserts
- Historical window configuration
- Empty repository handling

### GitHub API reliability

- Rate-limit response
- Retry-After handling
- Server errors
- Network timeout
- Invalid pagination origin
- Permission denied
- Expired or revoked credentials

### Authorization and isolation

Test at least two application users.

Verify:

- User A cannot enqueue a sync job for User B's repository.
- User A cannot inspect User B's sync job.
- User A cannot access User B's sync history.
- Removing a membership prevents further synchronization.
- A running job stops safely when its authorization is revoked.
- One user's membership removal does not affect another user's independent membership.

Use mocked GitHub API responses for automated tests. Do not depend on live GitHub API calls for the test suite.

---

## 7. DOCKER AND RUNTIME VALIDATION

Verify the implementation in the existing Docker environment.

Expected services must remain healthy:

- PostgreSQL
- Neo4j
- ChromaDB
- Backend
- Frontend

Add the worker service if required by the chosen architecture.

Verify:

- Backend starts successfully.
- Worker starts successfully.
- Worker can access PostgreSQL.
- Backend can enqueue a job.
- Worker can claim and process a mocked or controlled job.
- Job status and progress are persisted.
- Frontend builds successfully.
- Existing authentication and repository discovery remain functional.

Do not perform destructive database or volume operations.

---

## 8. STRICTLY PROHIBITED IN THIS PHASE

Do not implement:

- GitHub webhooks
- Commit synchronization
- Commit comments
- Issue comments
- Pull-request reviews
- Review comments
- Release synchronization
- GitHub Discussions
- Neo4j graph ingestion
- ChromaDB vector ingestion
- Embedding generation
- Sentence-BERT
- RAG
- AI agents
- LLM integration
- Repository impact analysis
- Code analysis
- Developer performance analytics
- New authentication mechanisms

These belong to later phases.

Do not refactor unrelated modules.

Do not change the approved Phase 2 authentication architecture.

Do not weaken repository isolation to simplify synchronization.

---

## 9. DOCUMENTATION AND IMPLEMENTATION REPORT

Create:

`docs/reports/PHASE_3_4_ARTIFACT_SYNCHRONIZATION_IMPLEMENTATION_REPORT.md`

The report must include:

1. Initial project inspection findings.
2. Architecture decisions.
3. Worker design and job lifecycle.
4. Database models and migration details.
5. GitHub API endpoints used.
6. Authentication/token strategy.
7. Artifact synchronization behavior.
8. Pagination and checkpoint strategy.
9. Retry and recovery behavior.
10. Authorization and isolation implementation.
11. API endpoint details.
12. Frontend changes.
13. Files created and modified.
14. Automated test results.
15. Docker validation results.
16. Known limitations and unresolved issues.
17. Manual verification instructions.

Clearly distinguish verified results from untested assumptions.

Do not claim live GitHub synchronization succeeded unless it was actually tested against GitHub.

---

## 10. COMPLETION CRITERIA

Phase 3.4 is complete only when:

- Database migration succeeds.
- Persistent job infrastructure works.
- Worker runs independently.
- Job execution is protected against duplicate processing.
- Repository artifacts synchronize correctly.
- Issue and pull-request records are separated.
- Pagination and checkpoints work.
- Retry and recovery behavior works.
- Per-user authorization is enforced.
- Backend and frontend tests pass.
- Existing Phase 2 and Phase 3.3 functionality remains intact.
- Docker services are healthy.
- Implementation report is generated.

If any requirement cannot be completed, document it honestly. Do not mark the phase fully complete.

---

## 11. FINAL INSTRUCTION

Work only on Phase 3.4.

Follow this sequence:

1. Inspect.
2. Identify gaps and implementation dependencies.
3. Implement the scoped functionality.
4. Add database migrations.
5. Add automated tests.
6. Run backend and frontend validation.
7. Validate Docker runtime.
8. Generate the implementation report.

Do not start Phase 3.5.

Do not make unrelated changes.

After completing the phase, stop and wait for my review. Do not continue automatically.
- `frontend/src/components/github/ConnectedRepositoriesSection.jsx`
- `frontend/src/tests/repositoryDiscovery.test.jsx`
- `docs/reports/PHASE_3_3_REPOSITORY_DISCOVERY_IMPLEMENTATION_REPORT.md` (this report)

### Modified
- `backend/app/core/config.py` (`GITHUB_APP_SLUG`, `github_app_install_url`, `GITHUB_API_TIMEOUT_SECONDS`, `GITHUB_API_MAX_RETRIES`)
- `backend/app/models/__init__.py` (exported repository/installation models)
- `backend/app/api/dependencies/github.py` (discovery & repository service providers)
- `backend/app/api/v1/endpoints/github.py` (`/installations` and `/installations/{id}/repositories`)
- `backend/app/api/v1/router.py` (mounted `repositories.router` at `/repositories`)
- `.env.example`, `backend/.env.example`, `docker-compose.yml` (`GITHUB_APP_SLUG`)
- `frontend/src/services/apiClient.js`, `frontend/src/components/github/GitHubConnectionCard.jsx`, `frontend/src/pages/Repositories.jsx`

---

## 9. Dependencies Added

- **None.** Reused existing `httpx`, `sqlalchemy`, `pydantic`, `fastapi`, `cryptography`, `react`, `lucide-react`, `vitest`, and `@testing-library/react`.

---

## 10. Automated Tests & Build Results

*(Note: Backend & frontend automated tests use mocked GitHub HTTP responses (`httpx.MockTransport` / mocked `fetch`), while Docker PostgreSQL 16 runs real SQL constraints and transactions.)*

### Backend Tests (`.\.venv\Scripts\python.exe -m pytest -v`)
- **Result:** **`62 passed, 0 failed`** (`1` `StarletteDeprecationWarning` on `httpx`) in `140.45s`:
  - `tests/test_repository_discovery.py`: **`5/5` PASSED** (covering all required installation discovery, repository discovery, metadata update/removal, idempotent connection, suspended installation, expired token auto-refresh, `429` rate limit, `502` failure, and full two-user strict isolation checks).
  - Phase 1, Phase 2 & Phase 3.2 regressions (`test_auth_api.py` `17/17`, `test_foundation.py` `11/11`, `test_github_crypto.py` `4/4`, `test_github_oauth.py` `8/8`, `test_rate_limit.py` `3/3`, `test_security_jwt.py` `7/7`, `test_security_password.py` `4/4`, `test_user_model.py` `3/3`): all PASSED.

### Frontend Tests & Build (`npm test` & `npm run build` in `frontend/`)
- `npm test` (`vitest run`): `Test Files 3 passed (3)`, **`17 passed (17)`**, `0 failed` in `42.87s` (`auth.test.jsx` `12/12`, `githubConnection.test.jsx` `3/3`, `repositoryDiscovery.test.jsx` `2/2`).
- `npm run build` (`vite build`): Exit code `0`, `✓ 1680 modules transformed.`, `✓ built in 25.28s` (`dist/assets/index-nOqbEXqR.js 333.46 kB`).
- Hygiene/Security Scans (`frontend/src`): `TS_COUNT=0`, `FB_COUNT=0`, `SEC_COUNT=0`.

---

## 11. Docker Verification

- Rebuilt `ispa-backend` with Alembic revision `bb2a9901b698`, recreated `ispa-backend`, restarted `ispa-frontend`.
- Verified `docker compose exec -T backend alembic current` → `bb2a9901b698 (head)`.
- Verified `psql \dt` lists all 9 tables (`alembic_version`, `github_accounts`, `github_connections`, `github_oauth_states`, `repositories`, `repository_installation_repositories`, `repository_installations`, `repository_memberships`, `users`).
- Confirmed all 5 Docker services `(healthy)` via `docker compose ps`.
- Verified live HTTP responses:
  - `GET http://localhost:8000/api/v1/health` → `200`, `/health/database` → `200`
  - `GET http://localhost:5173/src/pages/Repositories.jsx` → `200` serving `InstallationDiscoverySection` & `ConnectedRepositoriesSection`
  - `GET http://localhost:8000/openapi.json` → exposes all 6 Phase 3.3 installation & repository routes
  - Unauthenticated requests to `/api/v1/integrations/github/installations`, `/api/v1/repositories`, `/api/v1/repositories/{uuid}` → `401`

---

## 12. Security Verification & Strict Per-User Isolation Confirmation

- **Strict Per-User Isolation Status:** **PASSED** (verified by automated two-user PostgreSQL integration tests in `test_repository_discovery.py`):
  - User A cannot see User B's connected repositories in `GET /api/v1/repositories`.
  - User A receives uniform `404` when querying `GET /api/v1/repositories/{uuid}` or `DELETE /api/v1/repositories/{uuid}/disconnect` for User B's private **or** public repository UUID without User A's own active membership.
  - Passing GitHub numeric IDs instead of UUID rejects cleanly (`422`); trying to connect an unauthorized repo or another user's installation ID fails closed (`403` / `404`).
  - Removing one user's membership leaves another independently authorized user's membership and shared canonical `repositories` record untouched.
- Zero access tokens, refresh tokens, client secrets, or encryption keys stored in `repositories` / `repository_installations`, returned in JSON, logged, or placed in frontend storage (`localStorage`/`sessionStorage`/`document.cookie`).

---

## 13. Known Limitations & Manual GitHub Setup Required

1. **Live GitHub.com Discovery Not Executed Automatically:** Automated tests used mocked GitHub REST payloads. Live testing against real GitHub App installations requires your GitHub App installation and browser click-through.
2. **GitHub App Permissions & Slug Required Manually:**
   - Ensure your GitHub App on GitHub has at least **Repository -> Metadata (Read-only)** enabled (and optionally Issues/Pull requests/Contents read permissions ready for Phase 3.4+), and is **installed** on your GitHub account or test organization.
   - Optionally add `GITHUB_APP_SLUG=<your-github-app-url-slug>` to your local gitignored `.env` (and run `docker compose up -d backend`) so the **Install GitHub App** link goes directly to `https://github.com/apps/<slug>/installations/new`.
3. **Exclusions Respected:** No issues, pull requests, commits, reviews, comments, releases, webhooks, background workers, Neo4j nodes, or ChromaDB vectors were implemented in Phase 3.3.
