# Backend — Intelligent Software Project Analysis & Decision Support System

## Purpose

The backend provides the REST API, configuration, logging, centralized error handling, and PostgreSQL persistence foundation for the **Intelligent Software Project Analysis & Decision Support System**.

At this stage (**Prompt 1.2 — Backend Foundation**), only the core FastAPI infrastructure, versioned routing, health endpoint, and SQLAlchemy database foundation are implemented. Authentication, GitHub ingestion, database migrations, and AI/ML pipelines belong to later phases.

---

## Technology Stack

- **Python** (`3.11+`)
- **FastAPI** — Web API framework and OpenAPI/Swagger documentation
- **Uvicorn** — ASGI server
- **Pydantic & Pydantic Settings** — Data validation and environment-based configuration
- **SQLAlchemy** (`2.x`) & **psycopg** — PostgreSQL connectivity foundation
- **Pytest & HTTPX** — Automated backend testing

---

## Folder Structure

```text
backend/
├── app/
│   ├── api/
│   │   └── v1/
│   │       ├── endpoints/
│   │       │   └── health.py    # GET /api/v1/health endpoint
│   │       └── router.py        # API v1 router registration
│   ├── core/
│   │   ├── config.py            # Pydantic Settings environment config
│   │   ├── exceptions.py        # Custom exceptions and centralized handlers
│   │   └── logging.py           # Application logging setup
│   ├── database/
│   │   ├── base.py              # SQLAlchemy DeclarativeBase
│   │   └── session.py           # Engine, sessionmaker, and get_db dependency
│   ├── integrations/
│   │   └── github/              # Placeholder for future GitHub integration
│   ├── models/
│   │   └── base.py              # Base ORM model re-export (no domain tables yet)
│   ├── repositories/
│   │   └── health_repository.py # Repository layer placeholder
│   ├── schemas/
│   │   └── health.py            # Pydantic HealthResponse schema
│   ├── services/
│   │   └── health_service.py    # HealthService business logic
│   ├── utils/                   # Shared backend utilities
│   └── main.py                  # FastAPI application factory and middleware
├── tests/
│   └── test_foundation.py       # Foundation pytest suite
├── .env.example
├── pytest.ini
├── README.md
└── requirements.txt
```

---

## Environment Setup

See [docs/database-setup.md](../docs/database-setup.md) for complete PostgreSQL setup, `.env` configuration, and Alembic migration instructions.

1. Copy `.env.example` (in `backend/` or the repository root) to `.env`:
   ```bash
   cp .env.example .env
   ```
2. Adjust values such as `FRONTEND_URL`, `BACKEND_URL`, and `LOG_LEVEL` as needed.
3. Optional secret variables (`JWT_SECRET`, `GITHUB_ACCESS_TOKEN`, `LLM_API_KEY`, `DATABASE_URL`) may remain empty in this phase; missing optional variables will not prevent the backend from starting.
4. Never commit `.env` files to Git.

---

## Dependency Installation

Create and activate a virtual environment inside `backend/`:

```bash
cd backend
python -m venv .venv
```

- **Windows PowerShell:**
  ```powershell
  .\.venv\Scripts\Activate.ps1
  ```
- **macOS / Linux:**
  ```bash
  source .venv/bin/activate
  ```

Install dependencies:

```bash
pip install -r requirements.txt
```

---

## Running the Backend

Start the FastAPI server with Uvicorn:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- Interactive Swagger UI: `http://127.0.0.1:8000/docs`
- OpenAPI JSON schema: `http://127.0.0.1:8000/openapi.json`

---

## Health Endpoints

- **Service Health (`GET /api/v1/health`)** — `200 OK` (no database required):
  ```json
  {
    "status": "healthy",
    "service": "intelligent-software-project-analysis"
  }
  ```

- **Database Health (`GET /api/v1/health/database`)** — executes live `SELECT 1` via SQLAlchemy:
  - `200 OK` when connected:
    ```json
    {
      "status": "healthy",
      "database": "connected"
    }
    ```
  - `503 Service Unavailable` when PostgreSQL is unconfigured or unreachable.

---

## Running Tests

Execute the backend foundation test suite from `backend/`:

```bash
pytest -v
```
