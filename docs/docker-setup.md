# Docker Development Environment Guide

## Overview

The Docker Compose configuration at the repository root provisions the five core services on a shared bridge network (`ispa_network`):

1. **postgres** (`postgres:16-alpine`) — Containerized PostgreSQL for Docker development
2. **backend** (`docker/backend.Dockerfile`) — FastAPI + Uvicorn with live reload
3. **frontend** (`docker/frontend.Dockerfile`) — React + Vite development server with live reload
4. **neo4j** (`neo4j:5-community`) — Reserved for future Knowledge Graph phases
5. **chromadb** (`chromadb/chroma:latest`) — Reserved for future Vector Search / RAG phases

---

## Local vs. Docker Environment Separation

- **Local development outside Docker:** Uses `.env` with `DB_HOST=localhost` and `DB_PORT=5432` to connect to the host PostgreSQL 18 installation (`software_intelligence_db`).
- **Docker Compose development:**
  - Uses `.env` (or an optional gitignored `.env.docker` created from `.env.docker.example`).
  - Docker PostgreSQL is exposed on host port **`5433`** (`5433:5432`) so it never conflicts with or overwrites the host PostgreSQL 18 service running on port `5432`.
  - The `backend` container overrides `DB_HOST=postgres`, `DB_PORT=5432`, `NEO4J_URI=bolt://neo4j:7687`, `CHROMA_HOST=chromadb`, and `CHROMA_PORT=8000` over `ispa_network`.
  - The `frontend` container receives `VITE_API_BASE_URL=http://localhost:8000/api/v1` so the host browser communicates with the backend on `localhost:8000`.

If using a dedicated Docker env file:

```powershell
Copy-Item .env.docker.example .env.docker
# Edit .env.docker with local container passwords, then pass --env-file .env.docker
```

---

## Docker Compose Commands

### Build images
```bash
docker compose build
```

### Start the environment
```bash
docker compose up -d
```

### View running services
```bash
docker compose ps
```

### View logs
```bash
docker compose logs -f
```

### View backend logs
```bash
docker compose logs -f backend
```

### Stop services (without deleting persistent data)
```bash
docker compose down
```

### Rebuild after configuration changes
```bash
docker compose up -d --build
```

> **Important — Stopping Containers vs. Deleting Volumes:**
> `docker compose down` stops and removes containers and the Compose network while **preserving** the named persistent volumes (`postgres_data`, `neo4j_data`, `neo4j_logs`, `chroma_data`).
> Do **not** use `docker compose down -v` as a routine shutdown command, because `-v` permanently deletes persistent Docker volumes and destroys container database data.

---

## Service URLs (Docker Compose)

| Service | URL / Endpoint |
| --- | --- |
| Frontend | `http://localhost:5173` |
| Backend API | `http://localhost:8000` |
| Swagger UI | `http://localhost:8000/docs` |
| Service Health | `http://localhost:8000/api/v1/health` |
| Database Health | `http://localhost:8000/api/v1/health/database` |
| Docker PostgreSQL (Host Port) | `localhost:5433` (internal: `postgres:5432`) |
| Neo4j Browser | `http://localhost:7474` (Bolt: `bolt://localhost:7687`) |
| ChromaDB API | `http://localhost:8001` |

---

## Running Locally Outside Docker (Existing Local PostgreSQL)

To run against the host PostgreSQL 18 installation on port `5432` without Docker containers:

```powershell
# Backend
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Frontend (in another terminal)
cd frontend
npm run dev
```
