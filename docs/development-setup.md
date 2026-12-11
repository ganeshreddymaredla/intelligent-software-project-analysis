# Development Setup (Phase 1)

## Prerequisites

- **Node.js** 20+ and **npm**
- **Python** 3.11+ and **pip**
- **PostgreSQL** 16+ (optional for running Phase 1 health checks; required once persistence features are added, or via Docker)
- **Docker & Docker Compose** (optional, for containerized development)

## 1. Environment Configuration

Copy `.env.example` to `.env` at the project root:

```bash
cp .env.example .env
```

Update `DATABASE_URL` and local passwords in `.env` as needed. Never commit `.env` to version control.

## 2. Backend Setup

```bash
cd backend
python -m venv .venv
```

Activate the virtual environment:

- Windows PowerShell:
  ```powershell
  .\.venv\Scripts\Activate.ps1
  ```
- macOS / Linux:
  ```bash
  source .venv/bin/activate
  ```

Install dependencies and start Uvicorn:

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Verify the health endpoint:

```http
GET http://127.0.0.1:8000/api/v1/health
```

Run backend foundation tests:

```bash
pytest
```

## 3. Frontend Setup

```bash
cd frontend
npm install
npm run dev
```

The Vite development server starts at `http://127.0.0.1:5173`.

## 4. Docker Setup (Optional)

```bash
docker compose up --build
```

This provisions `frontend`, `backend`, `postgres`, `neo4j`, and `chromadb`. Note that `neo4j` and `chromadb` are provisioned in advance for future phases and are not yet queried by the application.
