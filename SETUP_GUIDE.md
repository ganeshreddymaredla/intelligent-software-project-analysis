# Project Setup Guide — Intelligent Software Project Analysis & Decision Support System (ISPA)

This guide covers everything required to set up, configure, run, verify, and operate **ISPA** from scratch—including **external accounts**, **GitHub App creation & permissions**, **cryptographic keys**, **environment variables**, **Docker & local development**, **PostgreSQL/Alembic migrations**, **application onboarding**, **automated tests**, and **troubleshooting**.

> **Security Rule:** Never commit `.env`, `.env.docker`, `.pem` private key files, client secrets, or encryption keys to Git. Both `.env` and `.env.docker` are ignored by `.gitignore`.

---

## 1. System Overview & Ports

Currently implemented through **Phase 3.5.2** (Foundation, Auth/CSRF, GitHub App OAuth + Encrypted Token Management, Repository Discovery & Per-User Isolation, Background Artifact Sync Engine, Extended Artifacts + Repository Hub, and Comment DB Integrity):

| Service | Container Name | Host Port | Purpose | Status |
| --- | --- | --- | --- | --- |
| **Frontend (React + Vite)** | `ispa-frontend` | `5173` (`http://localhost:5173`) | Web UI, Auth screens, GitHub integration, Repository Hub | Active |
| **Backend API (FastAPI)** | `ispa-backend` | `8000` (`http://localhost:8000`) | REST API (`/api/v1`), JWT cookies + CSRF, Swagger (`/docs`) | Active |
| **Sync Worker (Python)** | `ispa-worker` | None (background poller) | Polls `repository_sync_jobs`, syncs GitHub artifacts to PostgreSQL | Active |
| **PostgreSQL 16** | `ispa-postgres` | `5433` -> `5432` | Authoritative relational store (25 tables, Alembic `c597d25e51c1`) | Active |
| **Neo4j 5 Community** | `ispa-neo4j` | `7474` (HTTP), `7687` (Bolt) | Knowledge Graph engine | Provisioned / Reserved (Phase 4+) |
| **ChromaDB** | `ispa-chromadb` | `8001` -> `8000` | Vector store for embeddings & RAG | Provisioned / Reserved (Phase 4+) |

> **Port Separation Note:** Docker Compose maps PostgreSQL to host port **`5433`** (`DOCKER_DB_PORT=5433`) so it does not collide with any PostgreSQL installation already running on port **`5432`** on your host machine.

---

## 2. Software Prerequisites

Install the following before setting up the project:

1. **Docker Desktop** (with **Docker Compose v2**) — recommended way to run the full stack (`postgres`, `neo4j`, `chromadb`, `backend`, `worker`, `frontend`).
2. **Git** — for cloning and version control.
3. **Python `3.11+`** (`3.12` in Docker; `backend/requirements.txt` uses `FastAPI`, `SQLAlchemy 2.x`, `psycopg 3`, `Alembic`, `PyJWT`, `cryptography`, `argon2-cffi`, `httpx`, `pytest`) — required if running the backend or `pytest` directly on your host.
4. **Node.js `20+` and npm** (`22-alpine` in Docker) — required if running `npm run dev`, `npm test`, or `npm run build` directly on your host.
5. **PostgreSQL `16+`** *(Optional)* — only required if you choose to run the backend locally against a host PostgreSQL on port `5432` instead of Docker PostgreSQL on `5433`.

---

## 3. Accounts & External Resources to Create

To use the full application locally, you need the following accounts and credentials:

### A. GitHub Account + Custom GitHub App (Required for GitHub Integration)

ISPA uses a **GitHub App** (Web Application OAuth Flow + Installation Access Tokens / User Tokens), not legacy classic OAuth Apps or personal access tokens.

1. Sign in to [GitHub](https://github.com/) (or create a free GitHub account).
2. Navigate to **Settings -> Developer settings -> GitHub Apps -> New GitHub App**.
3. Fill in the general settings:
   - **GitHub App name:** e.g. `ISPA Local Dev` (must be globally unique on GitHub).
   - **Homepage URL:** `http://localhost:5173`
   - **Callback URL:**
     ```text
     http://localhost:8000/api/v1/integrations/github/callback
     ```
   - **Expire user authorization tokens:** **Checked / Enabled** *(required so GitHub issues short-lived `ghu_` access tokens plus `ghr_` refresh tokens matching `offline_access`)*.
   - **Request user authorization (OAuth) during installation:** Optional (ISPA already handles connect and installation flows separately via `/repositories`).
   - **Webhook -> Active:** **Unchecked** *(webhooks are intentionally not enabled in Phase 3.x)*.
4. Set **Permissions -> Repository permissions** (minimum required across Phases 3.2–3.5):
   - **Metadata:** `Read-only` *(mandatory; required for `/repos/{owner}/{repo}` discovery & metadata sync)*
   - **Contents:** `Read-only` *(required for branches, commits, commit files/patches, commit comments, releases, and README/documentation files)*
   - **Issues:** `Read-only` *(required for issues, labels, milestones, and issue conversation comments)*
   - **Pull requests:** `Read-only` *(required for pull requests, PR reviews, PR review comments, labels, and milestones)*
   - Keep **Account permissions** empty/no access unless needed later; keep **Events** unchecked.
5. Under **Where can this GitHub App be installed?**, choose:
   - **Any account** (recommended if multiple ISPA test users will connect different GitHub accounts/orgs), or **Only on this account** for single-account testing.
6. Click **Create GitHub App**.
7. On the created GitHub App settings page (**General** tab), collect/generate:
   - **`App ID`** -> goes into `GITHUB_APP_ID`
   - **App URL slug** (from `https://github.com/apps/<your-app-slug>`) -> goes into `GITHUB_APP_SLUG`
   - **`Client ID`** -> goes into `GITHUB_APP_CLIENT_ID`
   - **Client secrets -> Generate a new client secret** -> copy immediately into `GITHUB_APP_CLIENT_SECRET`
   - **Private keys -> Generate a private key** -> downloads a `.pem` RSA private key file -> format into `GITHUB_APP_PRIVATE_KEY` (see [Section 4.B](#b-format-the-github-app-private-key-pem))

#### Install the GitHub App on Repositories
Creating the GitHub App alone does **not** grant repository access. You must install it on your GitHub account/organization:

1. Open `https://github.com/apps/<GITHUB_APP_SLUG>/installations/new` (or click **Install App** in your GitHub App sidebar).
2. Choose your personal GitHub account or an organization you administer.
3. Choose **All repositories** or **Only select repositories** and pick the repositories you want ISPA to discover and synchronize.
4. Click **Install**.

> **Important Permission Approval Rule:** If you ever add permissions to your GitHub App later (for example adding `Contents`, `Issues`, or `Pull requests`), GitHub does **not** automatically grant them to existing installations. You must go to **GitHub -> Settings -> Applications -> Installed GitHub Apps -> Configure** (`https://github.com/settings/installations`), click **Review request**, and accept the new permissions—otherwise sync stages will return `403 Forbidden` (`PERMISSION_DENIED`).

---

### B. ISPA Application User Account (Created Inside the App)

ISPA maintains its own application user accounts (`users` table in PostgreSQL) with strict per-user repository isolation:

- Two different ISPA users must each register, authenticate, connect their own GitHub accounts, and authorize/connect their own repositories.
- Register your account(s) through the frontend UI at `http://localhost:5173/register` (or `POST /api/v1/auth/register`):
  - **Name:** `1–150` characters (non-empty)
  - **Email:** valid email address (`<= 255` characters, normalized case-insensitively)
  - **Password:** `8–128` characters (hashed with Argon2id; `confirm_password` must match)

---

### C. Local Infrastructure & Reserved Future Accounts

1. **PostgreSQL & Neo4j Passwords (Required in `.env`):**
   - Choose strong local passwords for `DB_PASSWORD` (PostgreSQL `postgres` user) and `NEO4J_PASSWORD` (`neo4j` user). Docker Compose refuses to start `postgres` and `neo4j` if these are blank.
2. **LLM Provider Account (NOT Required Yet):**
   - `LLM_PROVIDER` and `LLM_API_KEY` are reserved placeholders in `.env` for future RAG/AI agent phases (Phase 4+). Leave them empty for now.
3. **Legacy GitHub Placeholders (Leave Empty):**
   - `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, and `GITHUB_ACCESS_TOKEN` are retained only for compatibility; leave them empty.

---

## 4. Environment Configuration (`.env`)

Create your root `.env` file from `.env.example`:

- **Windows PowerShell:**
  ```powershell
  Copy-Item .env.example .env
  ```
- **macOS / Linux:**
  ```bash
  cp .env.example .env
  ```

### A. Generate Required Cryptographic Secrets

ISPA enforces strict secret validation with **no insecure fallbacks**. Generate these secrets locally:

1. **`JWT_SECRET`** (must be at least 32 bytes / 256 bits):
   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
2. **`GITHUB_TOKEN_ENCRYPTION_KEYS`** (versioned AES-256-GCM 32-byte Base64 key(s)):
   ```powershell
   python -c "import os, base64; print('v1=' + base64.urlsafe_b64encode(os.urandom(32)).decode())"
   ```
   Set `GITHUB_TOKEN_ACTIVE_KEY_VERSION=v1` (matching the key version prefix `v1`, or `1` if you use `1=<key>`).

### B. Format the GitHub App Private Key (`.pem`)

Docker Compose `.env` passes environment variables line-by-line, so format the downloaded `.pem` file into a single line with `\n` escapes (`Settings.normalized_github_app_private_key` restores `\n` back into real PEM newlines automatically):

- **Windows PowerShell:**
  ```powershell
  $pem = (Get-Content -Raw "C:\path\to\your-app.private-key.pem").Trim() -replace "`r?`n", '\n'
  Write-Output "GITHUB_APP_PRIVATE_KEY=`"$pem`""
  ```
- **macOS / Linux:**
  ```bash
  python3 -c 'import pathlib; p=pathlib.Path("/path/to/key.pem").read_text().strip().replace("\n","\\n"); print(f"GITHUB_APP_PRIVATE_KEY=\"{p}\"")'
  ```

> Although the worker can fall back to user OAuth (`ghu_`) tokens when `GITHUB_APP_PRIVATE_KEY` is blank, configuring `GITHUB_APP_ID` + `GITHUB_APP_PRIVATE_KEY` enables repository-scoped **installation access tokens** (`POST /app/installations/{id}/access_tokens` with `{"repository_ids": [...]}`), which is the recommended mode for background synchronization.

### C. Complete `.env` Reference

#### 1. Application URLs & Backend Runtime
| Variable | Default / Recommended Local Value | Description |
| --- | --- | --- |
| `FRONTEND_URL` | `http://localhost:5173` | Trusted frontend origin for CORS & CSRF `Origin` checks (always use `localhost` consistently with your browser URL) |
| `BACKEND_URL` | `http://localhost:8000` | Backend base URL |
| `VITE_API_BASE_URL` | `http://localhost:8000/api/v1` | API base URL used by Vite/React frontend (`credentials: 'include'`) |
| `APP_NAME` | `intelligent-software-project-analysis` | Service name reported by `/api/v1/health` |
| `APP_VERSION` | `0.1.0` | API version |
| `APP_ENV` | `development` | `development`, `testing`, or `production` (`production` forces `Secure` cookies) |
| `API_V1_PREFIX` | `/api/v1` | API route prefix |
| `DEBUG` | `false` | Enables debug logging when `true` |
| `LOG_LEVEL` | `INFO` | Logging verbosity (`INFO`, `DEBUG`, etc.) |

#### 2. PostgreSQL Database
| Variable | Docker Compose Value | Local Host PG Value | Notes |
| --- | --- | --- | --- |
| `DOCKER_DB_PORT` | `5433` | `5433` | Host port mapped to `ispa-postgres:5432` |
| `DB_HOST` | *(overridden to `postgres` inside containers)* | `localhost` | Use `localhost` with `DOCKER_DB_PORT=5433` when running host `pytest` against Docker Postgres |
| `DB_PORT` | *(overridden to `5432` inside containers)* | `5432` (or `5433` for host -> Docker DB) | Port `backend/app` connects to when running outside Docker |
| `DB_NAME` | `software_intelligence_db` | `software_intelligence_db` | Target PostgreSQL database |
| `DB_USER` | `postgres` | `postgres` | Database role |
| `DB_PASSWORD` | **Required** | **Required** | Must be set cleanly before starting Compose |
| `DATABASE_URL` | *(overridden to `""` inside Docker so `DB_*` fields win)* | `postgresql+psycopg://postgres:<pw>@localhost:5432/software_intelligence_db` | Explicit SQLAlchemy connection string for local runs |

#### 3. Authentication, Cookies, CSRF, & Rate Limiting
| Variable | Default | Notes |
| --- | --- | --- |
| `JWT_SECRET` | **Required (`>= 32` bytes)** | HS256 signing secret |
| `JWT_ALGORITHM` | `HS256` | Strictly fixed to `HS256` |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | JWT lifetime |
| `AUTH_COOKIE_NAME` | `access_token` | HttpOnly JWT cookie name |
| `AUTH_COOKIE_SECURE` | `false` (`true` in `production`) | HTTPS cookie flag |
| `AUTH_COOKIE_SAMESITE` | `lax` | Cookie SameSite policy |
| `AUTH_COOKIE_PATH` | `/api/v1` | Cookie path |
| `CSRF_COOKIE_NAME` | `csrf_token` | Double-submit CSRF cookie name (matched with `X-CSRF-Token` header) |
| `CSRF_COOKIE_PATH` | `/api/v1` | CSRF cookie path |
| `AUTH_RATE_LIMIT_LOGIN_MAX_REQUESTS` | `5` | Max login requests per window |
| `AUTH_RATE_LIMIT_LOGIN_WINDOW_SECONDS` | `60` | Login rate-limit window |
| `AUTH_RATE_LIMIT_REGISTER_MAX_REQUESTS` | `5` | Max register requests per window |
| `AUTH_RATE_LIMIT_REGISTER_WINDOW_SECONDS` | `60` | Register rate-limit window |
| `TRUST_PROXY_HEADERS` / `TRUSTED_PROXY_IPS` | `false` / `""` | Enable only behind a trusted reverse proxy |

#### 4. GitHub App & Token Encryption
| Variable | Value / Example | Required |
| --- | --- | --- |
| `GITHUB_APP_CLIENT_ID` | `Iv1....` or `Iv23...` | **Yes** |
| `GITHUB_APP_CLIENT_SECRET` | `<client-secret>` | **Yes** |
| `GITHUB_APP_ID` | `<numeric-app-id>` | **Yes** |
| `GITHUB_APP_SLUG` | `<your-app-slug>` | **Yes** (drives direct `/apps/<slug>/installations/new` link in UI) |
| `GITHUB_APP_PRIVATE_KEY` | `"-----BEGIN RSA PRIVATE KEY-----\n...\n-----END RSA PRIVATE KEY-----"` | Recommended (required for scoped installation access tokens) |
| `GITHUB_APP_CALLBACK_URL` | `http://localhost:8000/api/v1/integrations/github/callback` | **Yes** (must match GitHub App Callback URL exactly) |
| `GITHUB_TOKEN_ENCRYPTION_KEYS` | `v1=<32-byte-base64-key>` | **Yes** |
| `GITHUB_TOKEN_ACTIVE_KEY_VERSION` | `v1` | **Yes** (must match a key version in `GITHUB_TOKEN_ENCRYPTION_KEYS`) |
| `GITHUB_APP_FRONTEND_SUCCESS_URL` | `http://localhost:5173/repositories?github=connected` | Yes (origin must match `FRONTEND_URL`) |
| `GITHUB_APP_FRONTEND_FAILURE_URL` | `http://localhost:5173/repositories?github=error` | Yes (origin must match `FRONTEND_URL`) |

#### 5. Synchronization Worker & Artifact Bounds
Default values already work cleanly; tune as needed:
- **Worker & retries:** `SYNC_WORKER_POLL_INTERVAL_SECONDS=2.0`, `SYNC_WORKER_HEARTBEAT_INTERVAL_SECONDS=10.0`, `SYNC_JOB_STALE_TIMEOUT_SECONDS=120`, `SYNC_JOB_MAX_RETRIES=3`, `SYNC_RETRY_BASE_DELAY_SECONDS=15`, `SYNC_RETRY_MAX_DELAY_SECONDS=300`
- **Pagination & Stage Bounds:** `SYNC_HISTORY_LOOKBACK_DAYS=90`, `SYNC_HISTORY_MAX_RECORDS_PER_ARTIFACT=500`, `SYNC_PAGE_SIZE=100`, `SYNC_MAX_PAGES_PER_STAGE=100`
- **Extended Artifacts (Phase 3.5):** `SYNC_COMMIT_LOOKBACK_DAYS=90`, `SYNC_MAX_COMMITS_PER_RUN=500`, `SYNC_MAX_FILES_PER_COMMIT=300`, `SYNC_MAX_COMMENTS_PER_TYPE=500`, `SYNC_MAX_RELEASES_PER_RUN=100`, `SYNC_DOC_MAX_FILE_SIZE_BYTES=1048576` (1 MiB), `SYNC_DOC_MAX_FILES_PER_RUN=100`, `SYNC_DOC_SUPPORTED_EXTENSIONS=.md,.mdx,.txt,.rst,.adoc`

#### 6. Reserved Future Infrastructure
- `NEO4J_URI=bolt://localhost:7687`, `NEO4J_USERNAME=neo4j`, `NEO4J_PASSWORD=<strong-password>`
- `CHROMA_HOST=localhost`, `CHROMA_PORT=8001`
- `LLM_PROVIDER=`, `LLM_API_KEY=`

---

## 5. Step-by-Step Setup & Startup

### Option A: Docker Compose Full Stack (Recommended)

1. **Start Docker Desktop** and verify the Docker daemon is responsive:
   ```powershell
   docker info
   ```
2. **Build and start all 6 services** from the repository root (`intelligent-software-project-analysis/`):
   ```powershell
   docker compose up -d --build
   ```
   *(If images are already built and you only modified `.env` or source files under bind-mounted `./backend/app`, `./backend/alembic`, or `./frontend`, use `docker compose up -d --no-build`.)*
3. **Apply all PostgreSQL database migrations (Alembic):**
   ```powershell
   docker compose exec -T backend alembic upgrade head
   docker compose exec -T backend alembic current
   docker compose exec -T backend alembic check
   ```
   Expected head revision (through Phase 3.5.2): **`c597d25e51c1 (head)`**, and `alembic check` should output `No new upgrade operations detected.`
4. **Verify all containers are healthy:**
   ```powershell
   docker compose ps
   ```
   Confirm `ispa-postgres`, `ispa-backend`, `ispa-worker`, `ispa-frontend`, `ispa-chromadb`, and `ispa-neo4j` report `(healthy)`.
5. **Verify live HTTP endpoints:**
   - Frontend: `http://localhost:5173`
   - Backend Swagger UI: `http://localhost:8000/docs`
   - Service Health: `http://localhost:8000/api/v1/health` -> `200 {"status": "healthy", ...}`
   - Database Health: `http://localhost:8000/api/v1/health/database` -> `200 {"status": "healthy", "database": "connected"}`

---

### Option B: Local Host Development (Without Full Docker Stack)

Use this option if you want to run FastAPI, the background worker, and Vite directly on your host machine:

1. **Database setup:** Either start only DB containers (`docker compose up -d postgres neo4j chromadb` on port `5433` and set `DB_PORT=5433` + `DATABASE_URL=...:5433/software_intelligence_db` in `.env`), **or** create `software_intelligence_db` on local host PostgreSQL (`5432`):
   ```sql
   CREATE DATABASE software_intelligence_db;
   ```
2. **Backend virtual environment & dependencies:**
   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
3. **Run Alembic migrations:**
   ```powershell
   cd backend
   .\.venv\Scripts\alembic.exe upgrade head
   .\.venv\Scripts\alembic.exe current
   ```
4. **Start FastAPI (Terminal 1):**
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
5. **Start the Synchronization Worker (Terminal 2 — mandatory for repository syncing):**
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m app.worker.sync_worker
   ```
6. **Install and start the Frontend (Terminal 3):**
   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

---

## 6. First-Time Application Onboarding Walkthrough

Once services are running and migrations are at `head`:

1. **Create an ISPA User Account:**
   - Open `http://localhost:5173/register` in Chrome/Edge/Firefox (use `http://localhost:5173`, **not** `http://127.0.0.1:5173`, so origins match `FRONTEND_URL` cookies & CSRF checks).
   - Register with Name, Email, and Password (>= 8 characters). You are signed in automatically via HttpOnly cookies and redirected to the Dashboard (`/`).
2. **Connect Your GitHub Account:**
   - Navigate to **Repositories** (`/repositories`).
   - Click **Connect GitHub** inside the GitHub Connection card.
   - GitHub asks you to authorize your GitHub App -> approve.
   - GitHub redirects back to `/api/v1/integrations/github/callback` -> ISPA exchanges the code server-side using PKCE `S256`, encrypts tokens with AES-256-GCM, and redirects to `/repositories?github=connected`, displaying your GitHub `@username`.
3. **Discover Installations & Select Repositories:**
   - If you have not installed the GitHub App yet, click the installation prompt link (`https://github.com/apps/<GITHUB_APP_SLUG>/installations/new`), install it on your target repos, and return to click **Refresh Installations**.
   - Select an installation to list repositories accessible to your account.
   - Check one or more repositories and click **Connect Selected** to create per-user repository memberships in PostgreSQL.
4. **Synchronize & Explore Artifacts (Repository Hub):**
   - Click **Sync Now** on a connected repository to enqueue a persistent background sync job (processed by `ispa-worker` across all 12 stages: metadata, branches, labels, milestones, issues, pull requests, commits, commit files, PR reviews, comments, releases, and text documentation).
   - Click **View Details** to open `/repositories/:repositoryId` and browse Overview counts, Issues, Pull Requests, Commits & file diffs/patches, PR Reviews, Comments, Releases, Documentation text previews, and Sync History.

---

## 7. Running Tests & Verification

### Backend Tests (`pytest`)

Backend tests run with savepoint rollback isolation (`join_transaction_mode="create_savepoint"`), so running `pytest` preserves existing users, connections, and synced repositories in Docker PostgreSQL.

- **Windows PowerShell (targeting Docker PostgreSQL on port `5433` using `.env` password):**
  ```powershell
  cd backend
  .\.venv\Scripts\python.exe -c "import os, sys, pytest; from dotenv import dotenv_values; env = dotenv_values('../.env'); os.environ['DB_PASSWORD'] = env.get('DB_PASSWORD', ''); os.environ['DOCKER_DB_PORT'] = env.get('DOCKER_DB_PORT', '5433'); sys.exit(pytest.main(['-v']))"
  ```
- Verified count through Phase 3.5.2: **74 tests** covering Auth/CSRF, JWT, Argon2id, crypto key rotation, OAuth PKCE, discovery, sync worker/checkpoints, extended artifacts, strict two-user isolation, and PostgreSQL comment integrity constraints.

### Frontend Tests & Production Build

```powershell
cd frontend
npm test         # Vitest + Testing Library suite (21 tests across 5 files)
npm run build    # Vite production bundle check into frontend/dist/
```

---

## 8. Daily Operations, Stopping Services, & Key Rotation

- **Stop services cleanly (preserves database data):**
  ```powershell
  docker compose down
  ```
  > **Warning:** Never run `docker compose down -v` unless you intentionally want to destroy all Docker database volumes (`postgres_data`, `neo4j_data`, `chroma_data`).
- **Reload containers after `.env` changes:**
  ```powershell
  docker compose up -d --no-build
  ```
- **Encryption Key Rotation (Zero Downtime):**
  1. Generate a new 32-byte Base64 key (`v2=...`).
  2. Set `GITHUB_TOKEN_ENCRYPTION_KEYS=v1=<old-key>,v2=<new-key>` and `GITHUB_TOKEN_ACTIVE_KEY_VERSION=v2` in `.env` (keep `v1` in the map so existing DB records still decrypt).
  3. Recreate `backend` and `worker` (`docker compose up -d --no-build backend worker`). Newly connected or refreshed tokens encrypt under `v2`.

---

## 9. Troubleshooting Common Issues

| Symptom / Error | Root Cause | Resolution |
| --- | --- | --- |
| `Sync` ends `partially_completed` with `PERMISSION_DENIED` / `403` on branches, issues, PRs, commits | GitHub App lacks `Contents`, `Issues`, or `Pull requests` (`Read-only`), OR the installation has not accepted updated permissions | Update permissions in GitHub App settings, then visit `https://github.com/settings/installations` -> **Review request -> Accept new permissions**, and click **Refresh Installations** in ISPA |
| Sync job stays `pending` indefinitely | Worker process is not running | Ensure `ispa-worker` is `(healthy)` in Docker (`docker compose ps`), or run `python -m app.worker.sync_worker` in local dev |
| `403` CSRF or cookie/login failure on `localhost:5173` | Accessing via `127.0.0.1:5173` when `FRONTEND_URL=http://localhost:5173`, or stale browser cookies | Always open `http://localhost:5173` (matching `FRONTEND_URL`), or clear cookies and reload `/login` |
| `GITHUB_APP_PRIVATE_KEY` fails JWT signing | Multiline PEM pasted directly into `.env` without `\n` escapes | Convert PEM newlines into literal `\n` on a single quoted line (Section 4.B), then run `docker compose up -d --no-build backend worker` |
| `alembic` says `Target database is not up to date` or hits wrong DB on host | Running `alembic` on Windows host defaults to port `5432` instead of Docker PostgreSQL `5433` | Run Alembic inside Docker (`docker compose exec -T backend alembic upgrade head`) |
| `open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified` | Docker Desktop is stopped or still starting | Start **Docker Desktop**, wait until `docker info` succeeds, then run `docker compose up -d --no-build` |
| `docker compose build` fails with TLS error against `auth.docker.io` | Host network proxy/TLS inspection blocks Docker Hub image pulls | Use `docker compose up -d --no-build` if images (`intelligent-software-project-analysis-backend`, `intelligent-software-project-analysis-frontend`) already exist locally; bind mounts load latest code live |
