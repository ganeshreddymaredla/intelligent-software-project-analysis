# Intelligent Software Project Analysis & Decision Support System

## Current Status

**Phase 1 — Initial Project Foundation**

This repository contains only the initial foundational architecture for the system. No domain-specific analysis, authentication, external API integrations, or AI pipelines are implemented yet.

---

## Current Features

At this stage:

- **React frontend exists** (Vite + React + JavaScript/JSX + Tailwind CSS) with an application shell, navigation sidebar, and placeholder pages
- **FastAPI backend exists** with Uvicorn ASGI entry point, logging, centralized exception handling, and CORS configuration
- **PostgreSQL foundation exists** (SQLAlchemy engine, session management, FastAPI `get_db` dependency, and declarative `Base` model)
- **API versioning exists** under `/api/v1`
- **Health endpoint exists** at `GET /api/v1/health`
- **Project architecture exists** with clean separation across API, services, repositories, database, models, schemas, integrations, and AI modules
- **Environment configuration exists** via centralized settings and `.env.example`
- **Docker foundation exists** with `docker-compose.yml` prepared for future services

---

## Not Implemented Yet

The following capabilities are intentionally **not implemented** in Phase 1 and will be built in subsequent phases:

- Authentication (user registration, login, JWT, RBAC)
- GitHub integration (OAuth, REST API client, repository sync)
- Data collection (issues, pull requests, commits, code reviews, comments, releases)
- NLP preprocessing
- SBERT & sentence embeddings
- Semantic similarity & cosine similarity
- Vector database integration (ChromaDB)
- Knowledge graph generation (Neo4j)
- RAG (Retrieval-Augmented Generation)
- AI agents (LangChain / LangGraph)
- Impact analysis
- Decision support & risk recommendations

---

## Project Structure

```text
intelligent-software-project-analysis/
├── frontend/          # React + Vite + Tailwind CSS (JS/JSX only)
├── backend/           # FastAPI + Uvicorn + PostgreSQL foundation
├── ai/                # Future NLP, SBERT, RAG, KG, and agent modules
├── data/              # Local dataset workspace (gitignored data files)
├── tests/             # Cross-project integration/smoke test placeholders
├── docs/              # Architecture and setup documentation
├── docker/            # Dockerfiles for frontend and backend
├── docker-compose.yml # Multi-container development topology
├── .env.example       # Environment variable template
├── .gitignore
└── README.md
```

---

## Quick Start

See [docs/development-setup.md](docs/development-setup.md) and [docs/docker-setup.md](docs/docker-setup.md) for detailed instructions.

### Docker Compose (Full Stack)

```bash
docker compose build
docker compose up -d
docker compose ps
```

Stop containers while preserving persistent volumes:

```bash
docker compose down
```

### Local Development (Host PostgreSQL)

```bash
cd backend
python -m venv .venv
# Activate virtual environment, then:
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Health checks:

```http
GET http://127.0.0.1:8000/api/v1/health
GET http://127.0.0.1:8000/api/v1/health/database
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```
