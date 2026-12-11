# Docker Setup

Contains container definitions for the multi-service development environment orchestrated by `docker-compose.yml` at the repository root:

- `backend.Dockerfile`: Python 3.12 + FastAPI + Uvicorn (`--reload`) container
- `frontend.Dockerfile`: Node 22 + Vite (`--host 0.0.0.0`) container using `npm ci`

`postgres` (exposed on host port `5433` to avoid conflicting with local PostgreSQL on `5432`), `neo4j`, and `chromadb` use official upstream images on the `ispa_network` bridge network with named persistent volumes.

See [docs/docker-setup.md](../docs/docker-setup.md) for full usage instructions.
