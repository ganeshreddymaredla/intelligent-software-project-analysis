# Phase 3.4.1 — GitHub Artifact Access-Denied Diagnostic Report

**Project:** Intelligent Software Project Analysis & Decision Support System (ISPA)  
**Date:** 2026-12-05  
**Target Repository Investigated:** `Ganeshreddy0610/new-project` (`github_repo_id = 754962503`, `private`)  

---

## 1. Root Cause Summary

The `403 Forbidden` failures on **Branches**, **Labels**, **Milestones**, **Issues**, and **Pull requests** were caused by **insufficient GitHub App repository permissions granted on the GitHub App and its installation** (`github_installation_id = 189287371`), **NOT** by incorrect API URLs, invalid HTTP headers, token mismatch, or broken per-user scoping.

Specifically, the active installation (`3e14a6e6-5d6f-4fbe-9e02-7df1a2a77af2`, `account_login = Ganeshreddy0610`) currently holds only:

```json
{"metadata": "read"}
```

Because **Repository Metadata (Read-only)** permits `GET /repos/{owner}/{repo}`, the `metadata` stage succeeded (`200 OK`, `1` item synced). Every other artifact endpoint requires additional repository permissions (`contents=read`, `issues=read`, `pull_requests=read`), causing GitHub to reject them with HTTP `403 Forbidden` (`"Resource not accessible by integration"`).

---

## 2. Diagnostic Checklist Verification (Section 2 Findings)

| Question | Observed Finding |
| --- | --- |
| 1. Credential type used | GitHub App **user-to-server OAuth access token** (`ghu_` prefix, `granted_scope: offline_access`) via `GitHubTokenService.get_valid_access_token`. |
| 2. User OAuth token vs Installation token | User OAuth token fallback (`_JobCredentialProvider` saw `GITHUB_APP_PRIVATE_KEY` unset -> `has_github_app_signing_credentials = False`). |
| 3. Correct GitHub installation? | **Yes.** `GET /user/installations` returned `github_installation_id = 189287371` (`Ganeshreddy0610`, `status = 'active'`). |
| 4. Scoped to intended repository? | **Yes.** `GET /user/installations/189287371/repositories` returned `Ganeshreddy0610/new-project` (`754962503`, `repository_selection = 'selected'`), and `GET /repos/Ganeshreddy0610/new-project` returned `200 OK`. |
| 5. Does GitHub App have required permissions? | **No.** Installation `permissions` record is strictly `{"metadata": "read"}`. Missing `contents: read`, `issues: read`, and `pull_requests: read`. |
| 6. Has the installation approved those permissions? | **No.** Even after adding permissions in GitHub App settings, the GitHub account owner must approve/accept the updated permissions on installation `189287371`. |
| 7. API endpoints & HTTP methods correct? | **Yes.** All 6 REST routes match GitHub REST API v3 (`/repos/{owner}/{repo}`, `/branches`, `/labels`, `/milestones`, `/issues`, `/pulls`). |
| 8. Actual 403 or mistranslated error? | Genuine HTTP `403 Forbidden` (`"Resource not accessible by integration"`). Updated `GitHubArtifactSyncClient` to also surface GitHub's safe `x-accepted-github-permissions` header detail in error summaries. |

---

## 3. Evidence from PostgreSQL State, Worker Logs, & Live GitHub Responses

### PostgreSQL State (`ispa-postgres`)
- `repository_installations`: `github_installation_id = 189287371`, `account_login = 'Ganeshreddy0610'`, `account_type = 'User'`, `repository_selection = 'selected'`, `status = 'active'`, `permissions = {"metadata": "read"}`.
- `github_connections`: `status = 'active'`, `token_type = 'bearer'`, `granted_scope = 'offline_access'`, `encryption_key_version = 'v1'`.
- `repository_sync_jobs`: Job `71e2f311-a2a6-4e2b-b9a7-da3286f19739` ended `partially_completed` (`stages_completed = 1`).
- `repository_artifact_sync_statuses`: `metadata = completed (1)`, while `branches`, `labels`, `milestones`, `issues`, and `pull_requests` recorded `PERMISSION_DENIED`.

### Worker Logs (`ispa-worker` at `2026-12-05T08:51:29Z–08:51:35Z`)
- `GET https://api.github.com/user/installations?per_page=100` -> `200 OK`
- `GET https://api.github.com/user/installations/189287371/repositories?page=1&per_page=100` -> `200 OK`
- `GET https://api.github.com/repos/Ganeshreddy0610/new-project` -> `200 OK`
- `GET https://api.github.com/repos/Ganeshreddy0610/new-project/branches?page=1&per_page=100` -> `403 Forbidden`
- `GET https://api.github.com/repos/Ganeshreddy0610/new-project/labels?page=1&per_page=100` -> `403 Forbidden`
- `GET https://api.github.com/repos/Ganeshreddy0610/new-project/milestones?...` -> `403 Forbidden`
- `GET https://api.github.com/repos/Ganeshreddy0610/new-project/issues?...` -> `403 Forbidden`
- `GET https://api.github.com/repos/Ganeshreddy0610/new-project/pulls?...` -> `403 Forbidden`

### Safe Live GitHub Probe Response Headers (Zero Credentials Logged)
Probed inside `ispa-worker` using `Ganeshreddy0610`'s active `ghu_` token:
- `/repos/Ganeshreddy0610/new-project`: `200`, `x-accepted-github-permissions: metadata=read`
- `/branches`: `403`, `"Resource not accessible by integration"`, `x-accepted-github-permissions: contents=read`
- `/labels`: `403`, `"Resource not accessible by integration"`, `x-accepted-github-permissions: issues=read; pull_requests=read`
- `/milestones?state=all`: `403`, `"Resource not accessible by integration"`, `x-accepted-github-permissions: issues=read; pull_requests=read`
- `/issues?state=open`: `403`, `"Resource not accessible by integration"`, `x-accepted-github-permissions: issues=read`
- `/pulls?state=open`: `403`, `"Resource not accessible by integration"`, `x-accepted-github-permissions: pull_requests=read`

---

## 4. Credential Strategy Assessment (User OAuth Token vs Installation Token)

- **Important GitHub Permission Rule:** For a GitHub App, **both** user-to-server tokens (`ghu_...`) and installation access tokens (`ghs_...`) are strictly bounded by the permissions granted on the GitHub App installation. Enabling `GITHUB_APP_PRIVATE_KEY` alone **will not** resolve `403 Forbidden` until the GitHub App permissions listed below are granted and approved on the installation.
- **When `GITHUB_APP_PRIVATE_KEY` is unset (current `.env` state):** `_JobCredentialProvider` uses `GitHubTokenService` (auto-refreshed `ghu_` user access token). Once the installation permissions are updated, all 6 artifact endpoints work with this token as long as the user token remains valid/refreshable.
- **When `GITHUB_APP_PRIVATE_KEY` is configured (recommended for production background workers):**
  - `_JobCredentialProvider` signs a short-lived RS256 App JWT (`iss = GITHUB_APP_ID`, 9-minute TTL via `PyJWT`) and calls `POST /app/installations/{installation_id}/access_tokens` with `{"repository_ids": [repo.github_repo_id]}` to mint an ephemeral single-repository installation token (`ghs_...`) in memory only.
  - Pre-sync and mid-run per-user authorization checks still run via PostgreSQL memberships and the user's OAuth token, so installation tokens cannot bypass per-user isolation.
  - Because `docker-compose.yml` / `.env` passes environment variables line-by-line, configure `GITHUB_APP_PRIVATE_KEY` in `.env` as a single line with `\n` escapes:
    ```dotenv
    GITHUB_APP_PRIVATE_KEY="-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n-----END RSA PRIVATE KEY-----"
    ```
    (`Settings.normalized_github_app_private_key` automatically converts `\\n` back to PEM newlines.)

---

## 5. Exact Required GitHub App & Configuration Changes

### A. Required GitHub App Repository Permissions (on GitHub.com)
1. Go to **GitHub -> Settings -> Developer settings -> GitHub Apps -> [Your App] -> Permissions & events -> Repository permissions**:
   - **Contents:** `Read-only` (required for `/branches`)
   - **Issues:** `Read-only` (required for `/issues`, `/labels`, `/milestones`)
   - **Metadata:** `Read-only` (already granted; required for `/repos/{owner}/{repo}`)
   - **Pull requests:** `Read-only` (required for `/pulls`, `/labels`, `/milestones`)
2. Save changes on the GitHub App settings page.
3. Open **GitHub -> Settings -> Applications -> Installed GitHub Apps -> Configure** (or visit `https://github.com/settings/installations/189287371`) and click **Review request -> Accept new permissions** so installation `189287371` receives the updated permissions!
4. Refresh installations in ISPA (`/repositories` -> **Refresh Installations**) so `repository_installations.permissions` updates from `{"metadata": "read"}` to include `contents`, `issues`, and `pull_requests`.

### B. Optional Installation-Token Mode Configuration (Recommended)
1. In GitHub App settings, generate/download a **Private key (`.pem`)**.
2. Set `GITHUB_APP_PRIVATE_KEY` in root `.env` (using `\n`-escaped single line format shown above; `GITHUB_APP_ID` is already set).
3. Recreate backend & worker containers:
   ```powershell
   docker compose up -d --no-build backend worker
   ```

---

## 6. Code Change Implemented

Kept changes strictly minimal per Section 4:
- Modified [sync_client.py](file:///g:/Software%20Intelligence/intelligent-software-project-analysis/backend/app/integrations/github/sync_client.py) (`_format_permission_denied_message`) so HTTP `403` errors safely include the sanitized `x-accepted-github-permissions` header hint (e.g., `Required GitHub App permission(s): contents=read.`), exposing zero tokens or sensitive headers.
- Updated [test_repository_artifact_sync.py](file:///g:/Software%20Intelligence/intelligent-software-project-analysis/backend/tests/test_repository_artifact_sync.py) to assert the `403` required-permission hint is preserved on partial sync failures.

### Files Modified
- `backend/app/integrations/github/sync_client.py`
- `backend/tests/test_repository_artifact_sync.py`
- `docs/reports/PHASE_3_4_1_GITHUB_ARTIFACT_ACCESS_DIAGNOSTIC_REPORT.md` (created)

---

## 7. Tests & Validation Performed

- **Backend Test Suite (`pytest -v`):** **`67 passed, 0 failed`** (`1` `StarletteDeprecationWarning`) in `42.19s` using mocked GitHub transport against Docker PostgreSQL 16 (covering metadata, branches, labels, milestones, issues, PRs, 401/403 handling, ephemeral RS256 App JWT installation token flow, and strict two-user isolation).
- **Worker Container Restart:** Restarted `ispa-worker` (`docker compose restart worker`) cleanly so the updated `403` error formatter is active immediately.

---

## 8. Remaining Blockers

- **External User Action Required on GitHub:** Because GitHub App permission edits and installation permission acceptance live inside your GitHub account settings on github.com, live artifact synchronization of `branches`, `labels`, `milestones`, `issues`, and `pull_requests` for `Ganeshreddy0610/new-project` remains blocked until you add `Contents`, `Issues`, and `Pull requests` (**Read-only**) on your GitHub App and accept the permission update on installation `189287371`.
- **Live Full Sync Pending Re-test:** Once those GitHub permissions are approved, re-run **Sync Now** on `/repositories` for `Ganeshreddy0610/new-project` to confirm all 6 stages complete (`completed`).
