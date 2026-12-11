# Phase 3.4 — GitHub Repository Artifact Synchronization Engine Implementation Report

**Project:** Intelligent Software Project Analysis & Decision Support System (ISPA)  
**Date:** 2026-12-05  
**Phase:** Phase 3.4 — GitHub Repository Artifact Synchronization Engine  

---

## 1. Initial Project Inspection Findings

- Inspected the existing backend package layout, Phase 3.1 architecture report, Phase 3.3 repository discovery report, `backend/app/core/config.py`, `backend/requirements.txt`, `docker-compose.yml`, Alembic history (`850ceab3c8b7`, `bb2a9901b698`), SQLAlchemy models (`User`, `GitHubAccount`, `GitHubConnection`, `RepositoryInstallation`, `Repository`, `RepositoryInstallationRepository`, `RepositoryMembership`), and frontend `Repositories.jsx` + `ConnectedRepositoriesSection.jsx`.
- **Verified Gaps Before Implementation:**
  1. **No Worker Infrastructure or Message Broker:** Only PostgreSQL, Neo4j, ChromaDB, Backend (FastAPI), and Frontend (Vite) existed in `docker-compose.yml`—no Redis/Celery broker and no background worker process.
  2. **No Sync Job or Engineering Artifact Tables:** Migration `bb2a9901b698` created discovery/membership tables only (`repositories` did not contain `repository_sync_jobs`, `repository_sync_checkpoints`, `repository_artifact_sync_statuses`, or branches/labels/milestones/issues/pull requests).
  3. **GitHub App Private Key Missing in Local `.env`:** `GITHUB_APP_ID`, `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET`, and `GITHUB_TOKEN_ENCRYPTION_KEYS` were configured, whereas `GITHUB_APP_PRIVATE_KEY` was unset. Meanwhile `PyJWT>=2.10.0` and `cryptography>=44.0.0` were already installed in `backend/requirements.txt`.
  4. **Missing Historical Sync Policy Config:** `Settings` lacked configurable lookback window, max historical record caps, page sizes, worker poll/heartbeat intervals, stale lease timeout, and retry backoff limits.

---

## 2. Architecture Decisions

- **PostgreSQL-Backed Polling Worker:** Implemented a standalone polling worker (`app.worker.sync_worker`) backed by PostgreSQL (`SELECT ... FOR UPDATE SKIP LOCKED` + partial unique active-job index) instead of adding Redis/Celery, matching Section 3B guidance and keeping PostgreSQL as the single source of truth.
- **Installation Token Preference + Verified User Token Fallback:** Added RS256 GitHub App JWT + `POST /app/installations/{installation_id}/access_tokens` (scoped with `{"repository_ids": [github_repo_id]}`) when `GITHUB_APP_ID` and `GITHUB_APP_PRIVATE_KEY` are configured, with automatic fallback to the initiating user's verified/refreshed OAuth access token via `GitHubTokenService` when `GITHUB_APP_PRIVATE_KEY` is unconfigured.
- **No New External Python Dependencies:** Reused installed `PyJWT`, `cryptography`, `httpx`, `sqlalchemy`, `psycopg`, `fastapi`, `pydantic`, `react`, `lucide-react`, and `vitest`.
- **Docker Compose Worker Topology:** Added `ispa-worker` sharing the `intelligent-software-project-analysis-backend` image with `./backend/app:/app/app` mount and `/tmp/worker_heartbeat` Docker healthcheck (`Note`: added explicit `image: intelligent-software-project-analysis-backend` and `./backend/alembic:/app/alembic` volume mount in `docker-compose.yml` because Docker Hub metadata pulls fail in this environment's corporate TLS proxy when invoking `compose build` against remote `python:3.12-slim`).

---

## 3. Worker Design & Job Lifecycle

- **Entrypoint:** `backend/app/worker/sync_worker.py` (`python -m app.worker.sync_worker`) runs independently from FastAPI in the `ispa-worker` container, handles `SIGTERM`/`SIGINT` cleanly, writes a `/tmp/worker_heartbeat` timestamp on every poll iteration, and executes each iteration in its own short-lived `SessionLocal()`.
- **Job Statuses & Valid State Transitions (`VALID_SYNC_JOB_TRANSITIONS` in `backend/app/models/sync.py`):**
  - `pending` -> `running`, `cancelled`, `failed`
  - `running` -> `pending` (transient backoff retry / stale lease recovery), `completed`, `partially_completed`, `failed`, `cancelled`
  - Terminal states (`completed`, `partially_completed`, `failed`, `cancelled`) reject all further transitions via `_validate_transition`.
- **Concurrency Guard & Claiming (`SyncJobRepository`):**
  - Partial unique index `ix_sync_jobs_one_active_per_repo` guarantees at most one `pending` or `running` job per repository at the PostgreSQL level.
  - `claim_next_pending_job` uses `SELECT ... FROM repository_sync_jobs WHERE status = 'pending' AND (next_retry_at IS NULL OR next_retry_at <= now) ORDER BY created_at ASC FOR UPDATE SKIP LOCKED LIMIT 1`, sets `status='running'`, assigns `worker_id` and a UUID `claim_token` fencing token, and commits before execution begins.
  - Every heartbeat, progress update, and terminal transition filters by `(id == job_id AND status == 'running' AND claim_token == expected_claim_token)`.

---

## 4. Database Models & Migration Details

- **Alembic Migration:** `backend/alembic/versions/64013c659224_create_sync_and_artifact_tables.py` (`Revises: bb2a9901b698`, head `64013c659224`), fully reversible via `downgrade()`.
- **Job & Tracking Tables (`backend/app/models/sync.py`):**
  - `repository_sync_jobs`: UUID PK, `repository_id` (`ON DELETE CASCADE`), `initiating_user_id` (`ON DELETE SET NULL`), `github_connection_id` (`ON DELETE SET NULL`), `installation_id` (`ON DELETE SET NULL`), `job_type`, `status`, `requested_artifacts` (`JSONB`), `current_stage`, `stages_total`, `stages_completed`, `progress_percent`, `items_processed`, `history_window_days`, `history_max_records`, `worker_id`, `claim_token`, `retry_count`, `max_retries`, `next_retry_at`, `started_at`, `completed_at`, `last_heartbeat_at`, `error_code`, `error_summary`, timestamps, `ix_sync_jobs_one_active_per_repo`, `ix_sync_jobs_repo_user_created`, `ix_sync_jobs_status_retry`.
  - `repository_sync_checkpoints`: UUID PK, `repository_id`, `artifact_type`, `scope_key`, `last_sync_job_id`, `in_progress_job_id`, `completed_job_id`, `next_page`, `next_url`, `last_etag`, `watermark_updated_at`, `last_seen_github_id`, `processed_count`, `UNIQUE (repository_id, artifact_type, scope_key)`.
  - `repository_artifact_sync_statuses`: UUID PK, `repository_id`, `artifact_type`, `status`, `last_sync_job_id`, `items_synced`, `last_started_at`, `last_completed_at`, `last_success_at`, `error_code`, `error_summary`, `UNIQUE (repository_id, artifact_type)`.
- **Engineering Artifact Tables (`backend/app/models/artifacts.py`):**
  - `repository_branches` (`UNIQUE (repository_id, name)`)
  - `repository_labels` (`UNIQUE (repository_id, github_label_id)`)
  - `repository_milestones` (`UNIQUE (repository_id, github_milestone_id)`, `UNIQUE (repository_id, number)`)
  - `repository_issues` (`UNIQUE (repository_id, github_issue_id)`, `UNIQUE (repository_id, number)`, `ix_repository_issues_repo_state_updated`)
  - `repository_issue_labels` (`PK (issue_id, label_id)`)
  - `repository_pull_requests` (`UNIQUE (repository_id, github_pr_id)`, `UNIQUE (repository_id, number)`, `ix_repository_prs_repo_state_updated`)
  - `repository_pr_labels` (`PK (pull_request_id, label_id)`)

---

## 5. GitHub API Endpoints Used

Implemented in `GitHubArtifactSyncClient` (`backend/app/integrations/github/sync_client.py`) using `Accept: application/vnd.github+json` and `X-GitHub-Api-Version: 2022-11-28`:
- `GET /user/installations` & `GET /user/installations/{installation_id}/repositories` (via `GitHubRepositoryClient`) — pre-sync live authorization check.
- `POST /app/installations/{installation_id}/access_tokens` — scoped installation access token generation when `GITHUB_APP_PRIVATE_KEY` is configured.
- `GET /repos/{owner}/{repo}` — repository metadata refresh.
- `GET /repos/{owner}/{repo}/branches` — paginated branches.
- `GET /repos/{owner}/{repo}/labels` — paginated labels.
- `GET /repos/{owner}/{repo}/milestones?state=all&sort=updated&direction=desc` — paginated milestones.
- `GET /repos/{owner}/{repo}/issues` — open issues (`state=open`) and recent closed issues (`state=closed`, `sort=updated`, `direction=desc`, `since=...`), excluding any item containing `pull_request`.
- `GET /repos/{owner}/{repo}/pulls` — open PRs (`state=open`) and recent closed PRs (`state=closed`, `sort=updated`, `direction=desc`).

---

## 6. Authentication & Token Strategy

1. Every job validates `User` (`status='active'`), `GitHubConnection` (`status='active'`), `RepositoryMembership` (`status='active'`), and `RepositoryInstallation` (`status='active'`) in PostgreSQL, plus live installation/repository authorization via the initiating user's OAuth token before starting artifact sync.
2. When `GITHUB_APP_ID` and `GITHUB_APP_PRIVATE_KEY` are configured, `_JobCredentialProvider` signs a 9-minute RS256 JWT and mints an ephemeral `repository_ids`-scoped installation access token kept strictly in process memory.
3. **Configuration Note / Blocker Documented:** Local `.env` has `GITHUB_APP_ID` set but `GITHUB_APP_PRIVATE_KEY` unset; until a GitHub App PEM private key is added to `.env`, sync uses the user's verified OAuth access token via `GitHubTokenService` fallback. Tokens/keys are never logged, stored in plaintext, or returned in API responses.
4. For live GitHub synchronization of all 6 artifact categories, the GitHub App installation must grant Read-only permissions for **Metadata**, **Contents** (branches), **Issues** (issues, labels, milestones), and **Pull requests**.

---

## 7. Artifact Synchronization Behavior

- Ordered deterministic stages: `metadata` -> `branches` -> `labels` -> `milestones` -> `issues` -> `pull_requests` (so labels and milestones exist in PostgreSQL before issue/PR relational links are persisted).
- **Issue/PR Separation:** `is_pull_request_issue_item()` explicitly rejects any `/issues` payload item with a `pull_request` key/object; pull requests are ingested solely from `/pulls` into `repository_pull_requests`.
- **Idempotency:** All artifact tables use PostgreSQL `INSERT ... ON CONFLICT DO UPDATE` (`SyncArtifactRepository`) keyed by canonical repository + GitHub identifier.
- **Configurable Historical Window:** Controlled by environment variables in `Settings`:
  - `SYNC_HISTORY_LOOKBACK_DAYS=90`
  - `SYNC_HISTORY_MAX_RECORDS_PER_ARTIFACT=500`
  - `SYNC_PAGE_SIZE=100`
  - `SYNC_MAX_PAGES_PER_STAGE=100`
  All open issues and open PRs sync regardless of age; closed issues and closed PRs stop at `max(now - lookback_days, prior_watermark)` or `SYNC_HISTORY_MAX_RECORDS_PER_ARTIFACT`.

---

## 8. Pagination & Checkpoint Strategy

- Extracts `Link rel="next"` URLs solely when same-origin with `Settings.GITHUB_API_BASE_URL` via `parse_next_link_url` and `_validate_target_url`; cross-origin pagination URLs are discarded cleanly.
- After every page of artifacts, upserts rows, saves `RepositorySyncCheckpoint` (`next_page`, validated `next_url`, `processed_count`, `in_progress_job_id` or `completed_job_id`, and `watermark_updated_at`), and updates job heartbeat/progress in a single database commit.
- On resumption, stages already marked `completed_job_id == job.id` are skipped, and interrupted stages resume directly from `next_url`/`next_page`.

---

## 9. Retry & Recovery Behavior

- **Stale Lease Recovery:** `recover_stale_jobs` inspects `running` jobs whose `last_heartbeat_at` exceeds `SYNC_JOB_STALE_TIMEOUT_SECONDS` (default `120s`), requeuing up to `max_retries` (default `3`) or marking `failed` (`STALE_WORKER_TIMEOUT`).
- **Rate Limits & Transient Errors:** Respects `Retry-After` / `X-RateLimit-Reset` on `429`/`403` rate-limit responses and uses bounded exponential backoff (`SYNC_RETRY_BASE_DELAY_SECONDS=15`, `SYNC_RETRY_MAX_DELAY_SECONDS=300`) for timeouts and `502`/`503`/`504` failures up to `max_retries`.
- **Permanent / Partial Failures:** Missing per-artifact permissions (`403`) record `PERMISSION_DENIED` on that artifact status and yield `partially_completed` if other stages succeeded; authorization/token revocation stops the job cleanly with `cancelled` (`AUTHORIZATION_REVOKED`).

---

## 10. Authorization & Isolation Implementation

- All 4 new endpoints enforce `Depends(get_current_active_user)` and `Depends(require_repository_membership)` (returning uniform `404 Repository not found.` when unauthorized), with `POST /sync` also requiring `Depends(require_csrf)`.
- All job/status/history queries in `SyncJobRepository` and `RepositorySyncService` additionally filter strictly by `initiating_user_id == current_user.id` and `repository_id == repo.id`, preventing cross-user job inspection even when two users independently connect the same canonical public repository.
- `SyncWorkerService` revalidates DB authorization (`User`, `GitHubConnection`, `RepositoryMembership`, `RepositoryInstallation`) and live GitHub access before starting and again before paginated artifact stages.

---

## 11. API Endpoint Details

| Method & Route | Auth / CSRF | Response | Purpose |
| --- | --- | --- | --- |
| `POST /api/v1/repositories/{repository_id}/sync` | JWT Cookie + CSRF + Membership | `202 Accepted` (`409` if active job exists, `404` if unauthorized) | Enqueues persistent background sync job. |
| `GET /api/v1/repositories/{repository_id}/sync/status` | JWT Cookie + Membership | `200 OK` (`404` if unauthorized) | Returns caller-scoped latest sync state, active job progress, last sync timestamp, and per-artifact statuses. |
| `GET /api/v1/repositories/{repository_id}/sync/jobs` | JWT Cookie + Membership | `200 OK` (`404` if unauthorized) | Returns paginated caller-scoped sync job history (`page`, `per_page`). |
| `GET /api/v1/repositories/{repository_id}/sync/jobs/{job_id}` | JWT Cookie + Membership | `200 OK` (`404` if unauthorized or owned by another user) | Returns detailed sync job status and progress. |

---

## 12. Frontend Changes

- Updated [apiClient.js](file:///g:/Software%20Intelligence/intelligent-software-project-analysis/frontend/src/services/apiClient.js) with `triggerRepositorySyncRequest`, `getRepositorySyncStatusRequest`, `getRepositorySyncJobsRequest`, and `getRepositorySyncJobDetailRequest`.
- Added [RepositorySyncPanel.jsx](file:///g:/Software%20Intelligence/intelligent-software-project-analysis/frontend/src/components/github/RepositorySyncPanel.jsx) (`SyncStatusBadge`, `SyncProgressAndError`, and expandable `RepositorySyncPanel`).
- Upgraded [ConnectedRepositoriesSection.jsx](file:///g:/Software%20Intelligence/intelligent-software-project-analysis/frontend/src/components/github/ConnectedRepositoriesSection.jsx) on `/repositories` with **Sync Now** (CSRF-protected, disabled while pending/running to prevent duplicate submissions), status badges, last successful sync timestamp, live progress bar + stage polling (2.5s while active), inline error banners, and **Sync History** job/artifact breakdown.

---

## 13. Files Created & Modified

### Created
- `backend/app/models/sync.py`
- `backend/app/models/artifacts.py`
- `backend/alembic/versions/64013c659224_create_sync_and_artifact_tables.py`
- `backend/app/integrations/github/sync_client.py`
- `backend/app/repositories/sync_job_repository.py`
- `backend/app/repositories/sync_artifact_repository.py`
- `backend/app/schemas/sync.py`
- `backend/app/services/repository_sync_service.py`
- `backend/app/services/sync_worker_service.py`
- `backend/app/worker/__init__.py`
- `backend/app/worker/sync_worker.py`
- `backend/tests/test_repository_sync_jobs.py`
- `backend/tests/test_repository_artifact_sync.py`
- `backend/tests/test_repository_sync_isolation.py`
- `frontend/src/components/github/RepositorySyncPanel.jsx`
- `frontend/src/tests/repositorySync.test.jsx`
- `docs/reports/PHASE_3_4_ARTIFACT_SYNCHRONIZATION_IMPLEMENTATION_REPORT.md`

### Modified
- `backend/app/core/config.py`
- `backend/app/models/__init__.py`
- `backend/app/schemas/repository.py`
- `backend/app/services/repository_discovery_service.py`
- `backend/app/services/repository_service.py`
- `backend/app/api/dependencies/github.py`
- `backend/app/api/v1/endpoints/repositories.py`
- `frontend/src/services/apiClient.js`
- `frontend/src/components/github/ConnectedRepositoriesSection.jsx`
- `.env.example`, `backend/.env.example`, `docker-compose.yml`

---

## 14. Automated Test Results

*(Note: Automated backend & frontend tests use mocked GitHub HTTP responses (`httpx.MockTransport` / mocked `fetch`), running real SQL transactions/savepoints against Docker PostgreSQL 16.)*

- **Backend Full Suite (`pytest -v`):** **`67 passed, 0 failed`** (`1` `StarletteDeprecationWarning` on `httpx`) in `40.55s`:
  - `tests/test_repository_sync_jobs.py` (`2/2`): job enqueue, `409` duplicate prevention, `FOR UPDATE SKIP LOCKED` concurrent worker claiming, lease fencing, status transitions, stale-job recovery, and checkpoint page-2 resumption.
  - `tests/test_repository_artifact_sync.py` (`2/2`): metadata/branches/labels/milestones/issues/PRs sync, issue vs PR separation, ephemeral RS256 App JWT installation token minting, cross-origin `Link` rejection, historical lookback/limit caps, idempotent upserts, empty repo, `429 Retry-After`, `ReadTimeout` backoff, partial `403`, and `401` revocation.
  - `tests/test_repository_sync_isolation.py` (`1/1`): strict two-user isolation across private & shared public repos, membership removal, and mid-run revocation stopping cleanly.
  - Phases 1, 2, 3.2, and 3.3 regressions (`62/62`): all PASSED.
- **Frontend Tests, Build & Hygiene (`npm test` & `npm run build`):**
  - `npm test` (`vitest run`): `Test Files 4 passed (4)`, **`19 passed (19)`** (`repositorySync.test.jsx` `2/2`, `auth.test.jsx` `12/12`, `githubConnection.test.jsx` `3/3`, `repositoryDiscovery.test.jsx` `2/2`).
  - `npm run build` (`vite build`): Exit code `0`, `✓ 1681 modules transformed.`, `✓ built in 14.82s` (`dist/assets/index-ZvoPPKbM.js 345.05 kB`).
  - Frontend hygiene checks: `TS_COUNT=0`, `FB_COUNT=0`, `SEC_COUNT=0`.

---

## 15. Docker Validation Results

- Confirmed all **6** Docker services healthy via `docker compose ps`: `ispa-postgres`, `ispa-neo4j`, `ispa-chromadb`, `ispa-backend`, `ispa-worker`, and `ispa-frontend`.
- Confirmed `docker compose exec -T backend alembic current` -> `64013c659224 (head)`.
- Confirmed `docker compose exec -T worker python -c "from app.database.session import verify_database_connection; ..."` -> `WORKER_DB: 1`, and worker logs show `Repository synchronization worker started`.
- Confirmed `psql \dt` lists all 19 tables.
- Confirmed live cross-container verification (`verify_docker_sync.py`):
  - `GET /api/v1/health` (`200`), `/api/v1/health/database` (`200`), `/openapi.json` exposes all 4 sync routes, unauthenticated `/sync/status` returns `401`, frontend modules return `200`.
  - Authenticated `POST /api/v1/repositories/{id}/sync` on `ispa-backend` returned `202` and `ispa-worker` immediately claimed and updated the job (`started_at` and `last_heartbeat_at` persisted in PostgreSQL); synthetic verification rows were cleaned up afterwards.

---

## 16. Known Limitations & Unresolved Issues

1. **Live GitHub.com Artifact Sync Not Executed Automatically:** Automated tests and Docker cross-container enqueue validation used controlled/mocked GitHub payloads rather than a live GitHub.com repository sync run.
2. **GitHub App Private Key (`GITHUB_APP_PRIVATE_KEY`) Currently Unset in Local `.env`:** Installation access token minting (`POST /app/installations/{id}/access_tokens`) is implemented and verified with an ephemeral RSA key in tests, while live `.env` relies on the OAuth user token fallback until `GITHUB_APP_PRIVATE_KEY` is configured.
3. **Docker Hub TLS Proxy Constraint During Remote Build:** `docker compose build` hits `x509: certificate signed by unknown authority` contacting `auth.docker.io` in this host environment; resolved cleanly for local runtime using existing `intelligent-software-project-analysis-backend` image + `./backend/app` and `./backend/alembic` bind mounts.

---

## 17. Manual Verification Instructions

1. *(Optional, for installation-token mode)* Generate and download a Private Key (`.pem`) in your GitHub App settings on GitHub, set `GITHUB_APP_PRIVATE_KEY` (and ensure `GITHUB_APP_ID` matches) in root `.env`, verify your GitHub App grants Read-only permissions for **Metadata**, **Contents**, **Issues**, and **Pull requests**, and run `docker compose up -d --no-build backend worker`.
2. Open http://localhost:5173, sign in, navigate to `/repositories`, connect your GitHub account, select a repository installation, and connect a repository you own/access.
3. Click **Sync Now** next to the connected repository, observe queued/running progress updates and button lock, wait for completion (`Synced`), and click **Sync History** to inspect per-artifact counts and job history.
4. *(Optional)* Inspect ingested PostgreSQL records in `repository_branches`, `repository_labels`, `repository_milestones`, `repository_issues`, and `repository_pull_requests`.
