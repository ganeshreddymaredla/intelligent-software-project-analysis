# Architecture Overview (Phase 1 Foundation)

## Current Scope

Phase 1 establishes a clean, decoupled baseline architecture without implementing authentication, external integrations, or AI/ML pipelines.

```text
+-------------------+        HTTP /api/v1        +----------------------+
|   React Frontend  | -------------------------> |   FastAPI Backend    |
| (Vite + Tailwind) |                            |   (API v1 Router)    |
+-------------------+                            +----------------------+
                                                            |
                                                            v
                                                 +----------------------+
                                                 |    Service Layer     |
                                                 +----------------------+
                                                            |
                                                            v
                                                 +----------------------+
                                                 |   Repository Layer   |
                                                 +----------------------+
                                                            |
                                                            v
                                                 +----------------------+
                                                 |  Database Foundation |
                                                 |  (PostgreSQL / SQLA) |
                                                 +----------------------+
```

## Implemented Layers (Phase 1)

1. **Frontend (`frontend/`)**:
   - React + Vite + JavaScript/JSX + Tailwind CSS shell.
   - `MainLayout` with Header, Sidebar navigation, and routed `<Outlet />`.
   - Placeholder pages for future modules without fake data.
   - Reusable base components (`Button`, `Card`, `Input`, `Loading`, `ErrorMessage`, `PageHeader`).
2. **API Layer (`backend/app/api/v1/`)**:
   - Versioned routing mounted at `/api/v1`.
   - Single operational endpoint: `GET /api/v1/health`.
3. **Service Layer (`backend/app/services/`)**:
   - Coordinates business logic (`HealthService`) independently from HTTP routing.
4. **Repository Layer (`backend/app/repositories/`)**:
   - Abstracts persistence checks (`HealthRepository`) from services.
5. **Database Foundation (`backend/app/database/` & `backend/app/models/`)**:
   - SQLAlchemy engine initialization, `SessionLocal` factory, `get_db` dependency, and declarative `Base`.
   - No domain tables are created yet.
6. **Core Infrastructure (`backend/app/core/`)**:
   - Environment-driven `Settings` (`config.py`), structured `logging.py`, and centralized `exceptions.py`.

## Planned for Later Phases

- **Phase 2+**: User authentication & JWT security, GitHub REST API/OAuth ingestion, PostgreSQL domain schema (`users`, `repositories`, `issues`, `pull_requests`, `commits`, `developers`, `artifacts`).
- **AI & Graph Phases**: NLP preprocessing, SBERT embeddings, semantic similarity, ChromaDB vector search, Neo4j knowledge graph, RAG, LangChain/LangGraph agents, impact analysis, and engineering decision support.
