# PostgreSQL Database Setup Guide

## 1. PostgreSQL Installation Requirements

- **PostgreSQL** `15+` (verified locally on Windows with PostgreSQL 18 at `C:\Program Files\PostgreSQL\18`)
- Ensure `psql` CLI tools are installed with the PostgreSQL server package.

---

## 2. Verify PostgreSQL Is Running

### Windows PowerShell

```powershell
Get-Service *postgres*
```

Confirm the status is `Running` (e.g., `postgresql-x64-18`). You can also verify port `5432` is listening:

```powershell
Test-NetConnection -ComputerName localhost -Port 5432
```

### macOS / Linux

```bash
pg_isready -h localhost -p 5432
```

---

## 3. Create `software_intelligence_db`

Connect to PostgreSQL as the `postgres` user (you will be prompted for your local password) and check whether `software_intelligence_db` already exists:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h localhost -p 5432 -c "\l"
```

If `software_intelligence_db` does not exist, create it safely without overwriting existing databases:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h localhost -p 5432 -c "CREATE DATABASE software_intelligence_db;"
```

Verify creation:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h localhost -p 5432 -d software_intelligence_db -c "SELECT 1;"
```

---

## 4. Configure `.env`

Copy `.env.example` to `.env` (in the project root or `backend/`):

```powershell
Copy-Item .env.example .env
```

Set your local PostgreSQL password in `.env` (never commit `.env` to Git):

```dotenv
DB_HOST=localhost
DB_PORT=5432
DB_NAME=software_intelligence_db
DB_USER=postgres
DB_PASSWORD=YOUR_LOCAL_POSTGRES_PASSWORD
DATABASE_URL=postgresql+psycopg://postgres:YOUR_LOCAL_POSTGRES_PASSWORD@localhost:5432/software_intelligence_db
```

> **Note:** If `DATABASE_URL` is omitted but `DB_PASSWORD` is provided, `Settings.resolved_database_url` constructs the `postgresql+psycopg://` URL safely via `sqlalchemy.engine.URL.create`.

---

## 5. Install Backend Dependencies

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Required database packages included in `backend/requirements.txt`: `sqlalchemy`, `psycopg[binary]`, `alembic`, `pydantic-settings`, and `python-dotenv`.

---

## 6. How the SQLAlchemy Engine Works

Implemented in `backend/app/database/session.py`:

- Uses a single cached `_engine` created lazily via `init_db_engine()`.
- Uses the `postgresql+psycopg` driver (`psycopg` 3).
- Enables `pool_pre_ping=True`, `pool_size=5`, and `max_overflow=10` for connection pooling.
- Never connects at module import time and skips initialization safely when database credentials are absent.

---

## 7. How Database Sessions Are Managed

- `sessionmaker(autocommit=False, autoflush=False, bind=_engine)` creates scoped `Session` instances.
- FastAPI routes inject sessions through `get_db()` (`Depends(get_db)`), which yields a session and closes it in a `finally:` block.
- `SessionLocal()` is available for non-route contexts.
- `Base(DeclarativeBase)` in `backend/app/database/base.py` provides the single declarative base for future ORM models.

---

## 8. Run the Backend

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

---

## 9. Verify Database Connectivity

### Via Python / SQLAlchemy

```powershell
cd backend
.\.venv\Scripts\python.exe -c "from app.database.session import verify_database_connection; print('SELECT 1 =>', verify_database_connection())"
```

### Via Pytest

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

---

## 10. Database Health Endpoint

- **Service health (no DB required):** `GET http://localhost:8000/api/v1/health`
  ```json
  {
    "status": "healthy",
    "service": "intelligent-software-project-analysis"
  }
  ```
- **Database health (executes live `SELECT 1`):** `GET http://localhost:8000/api/v1/health/database`
  - Returns **HTTP 200** when PostgreSQL is reachable:
    ```json
    {
      "status": "healthy",
      "database": "connected"
    }
    ```
  - Returns **HTTP 503** when PostgreSQL is unconfigured or unavailable, without exposing credentials or connection URLs.

---

## 11. Using Alembic in Future Development

Alembic is initialized under `backend/alembic/` with `backend/alembic.ini` and `backend/alembic/env.py` wired to `Base.metadata` and `get_settings().resolved_database_url`.

When domain models are added in future phases:

```powershell
cd backend
.\.venv\Scripts\alembic.exe revision --autogenerate -m "describe_schema_change"
.\.venv\Scripts\alembic.exe upgrade head
```

---

## 12. Common PostgreSQL Connection Errors and Solutions

| Error | Cause | Solution |
| --- | --- | --- |
| `fe_sendauth: no password supplied` / `password authentication failed` | `DB_PASSWORD` / `DATABASE_URL` missing or wrong password | Update `.env` with your local `postgres` password |
| `connection to server at "localhost", port 5432 failed` | PostgreSQL service is stopped | Start the `postgresql-x64-*` Windows service (`Start-Service postgresql-x64-18`) |
| `database "software_intelligence_db" does not exist` | Target database not created yet | Run `CREATE DATABASE software_intelligence_db;` via `psql` |
| `HTTP 503` on `/api/v1/health/database` | `.env` missing or PostgreSQL unreachable | Verify `.env` location/values and confirm PostgreSQL service is running |
