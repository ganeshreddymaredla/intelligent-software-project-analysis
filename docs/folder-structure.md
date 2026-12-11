# Folder Structure

```text
intelligent-software-project-analysis/
├── frontend/
│   ├── public/                  # Static public assets (favicon)
│   ├── src/
│   │   ├── assets/              # App-level SVG/media assets
│   │   ├── components/          # Reusable UI primitives (Button, Card, Input, Loading, ErrorMessage, PageHeader)
│   │   ├── context/             # React context providers (AppContext)
│   │   ├── hooks/               # Custom React hooks (useDocumentTitle)
│   │   ├── layouts/             # Application shell layouts (MainLayout)
│   │   ├── pages/               # Routed placeholder pages (Dashboard, Repositories, etc.)
│   │   ├── routes/              # Client-side route definitions (AppRoutes)
│   │   ├── services/            # Base API fetch helpers
│   │   ├── utils/               # Navigation constants and helpers
│   │   ├── App.jsx              # Root React component
│   │   ├── index.css            # Tailwind CSS entry point
│   │   └── main.jsx             # React DOM bootstrap
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   └── v1/              # Versioned API router and endpoints (/api/v1/health)
│   │   ├── core/                # Config, logging, and exception handlers
│   │   ├── database/            # SQLAlchemy engine, session factory, get_db, Base
│   │   ├── integrations/
│   │   │   └── github/          # Placeholder for future GitHub REST API client
│   │   ├── models/              # ORM Base re-export (no domain tables yet)
│   │   ├── repositories/        # Data-access repository layer
│   │   ├── schemas/             # Pydantic request/response schemas
│   │   ├── services/            # Business logic layer
│   │   ├── utils/               # Shared backend utilities
│   │   └── main.py              # FastAPI app factory and middleware setup
│   ├── tests/                   # Backend pytest suite
│   ├── README.md
│   └── requirements.txt
│
├── ai/
│   ├── preprocessing/           # Future NLP preprocessing
│   ├── embeddings/              # Future SBERT embeddings
│   ├── similarity/              # Future semantic similarity
│   ├── knowledge_graph/         # Future Neo4j graph pipelines
│   ├── rag/                     # Future ChromaDB + RAG pipelines
│   └── agents/                  # Future LangChain / LangGraph agents
│
├── data/                        # Local dataset workspace
├── tests/                       # Cross-service integration test workspace
├── docs/                        # Project documentation
├── docker/                      # Service Dockerfiles
├── .env.example                 # Environment variable template
├── .gitignore                   # Git exclusion rules
├── docker-compose.yml           # Multi-container orchestration
└── README.md                    # Root project overview
```
