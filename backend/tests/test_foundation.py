import logging
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

import app.database.session as db_session
from app.core.config import Settings, get_settings
from app.core.exceptions import AppException, DatabaseUnavailableException
from app.core.logging import configure_logging
from app.database.base import Base
from app.database.session import (
    get_db,
    get_engine,
    get_session_factory,
    init_db_engine,
    reset_db_engine,
    verify_database_connection,
)
from app.main import create_app


def test_app_initializes_and_exposes_swagger_docs():
    """Verify FastAPI initializes cleanly with expected metadata and Swagger UI."""
    app = create_app()
    assert app.title == "Intelligent Software Project Analysis & Decision Support System"
    assert app.version == get_settings().APP_VERSION

    with TestClient(app) as client:
        docs_response = client.get("/docs")
        openapi_response = client.get("/openapi.json")

    assert docs_response.status_code == 200
    assert openapi_response.status_code == 200


def test_health_endpoint_returns_200_without_database(monkeypatch):
    """Verify GET /api/v1/health continues working without PostgreSQL configured."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    get_settings.cache_clear()
    reset_db_engine()
    try:
        app = create_app()
        with TestClient(app) as client:
            response = client.get("/api/v1/health")

        assert response.status_code == 200
        assert response.json() == {
            "status": "healthy",
            "service": "intelligent-software-project-analysis",
        }
        assert response.headers.get("x-content-type-options") == "nosniff"
        assert response.headers.get("x-frame-options") == "DENY"
    finally:
        reset_db_engine()
        get_settings.cache_clear()


def test_database_configuration_loads_correctly(monkeypatch):
    """Verify DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD, and DATABASE_URL load properly."""
    monkeypatch.setenv("DB_HOST", "localhost")
    monkeypatch.setenv("DB_PORT", "5432")
    monkeypatch.setenv("DB_NAME", "software_intelligence_db")
    monkeypatch.setenv("DB_USER", "postgres")
    monkeypatch.setenv("DB_PASSWORD", "mock-test-pw")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    get_settings.cache_clear()
    try:
        settings = Settings(_env_file=None)
        assert settings.DB_HOST == "localhost"
        assert settings.DB_PORT == 5432
        assert settings.DB_NAME == "software_intelligence_db"
        assert settings.DB_USER == "postgres"
        assert settings.DB_PASSWORD == "mock-test-pw"
        resolved = settings.resolved_database_url
        assert resolved is not None
        assert "postgresql+psycopg" in str(resolved)
        assert "software_intelligence_db" in str(resolved)
    finally:
        get_settings.cache_clear()


def test_missing_optional_env_vars_do_not_crash_startup(monkeypatch):
    """Verify missing optional environment variables leave app startup intact."""
    optional_vars = [
        "DATABASE_URL",
        "DB_PASSWORD",
        "JWT_SECRET",
        "GITHUB_CLIENT_ID",
        "GITHUB_CLIENT_SECRET",
        "GITHUB_ACCESS_TOKEN",
        "GITHUB_TOKEN",
        "NEO4J_PASSWORD",
        "LLM_API_KEY",
    ]
    for var in optional_vars:
        monkeypatch.delenv(var, raising=False)

    get_settings.cache_clear()
    reset_db_engine()
    try:
        settings = Settings(_env_file=None)
        assert settings.DATABASE_URL is None
        assert settings.DB_PASSWORD is None
        assert settings.resolved_database_url is None

        app = create_app()
        with TestClient(app) as client:
            response = client.get("/api/v1/health")
        assert response.status_code == 200
    finally:
        reset_db_engine()
        get_settings.cache_clear()


def test_engine_and_session_factory_initialize_and_close_sessions(monkeypatch):
    """Verify engine initializes once, session factory works, and get_db closes sessions."""
    import app.models  # noqa: F401

    assert "users" in Base.metadata.tables

    reset_db_engine()
    try:
        engine_1 = init_db_engine("postgresql+psycopg://postgres:mock-pw@localhost:5432/software_intelligence_db")
        engine_2 = get_engine()
        assert engine_1 is not None
        assert engine_1 is engine_2

        factory = get_session_factory()
        assert factory is not None

        mock_session = MagicMock()
        monkeypatch.setattr(db_session, "get_session_factory", lambda: lambda: mock_session)

        gen = get_db()
        yielded = next(gen)
        assert yielded is mock_session
        with pytest.raises(StopIteration):
            next(gen)
        mock_session.close.assert_called_once()
    finally:
        reset_db_engine()


def test_verify_database_connection_executes_select_1_with_mocked_engine(monkeypatch):
    """Verify SELECT 1 execution path and return value using an isolated mock engine."""
    mock_result = MagicMock()
    mock_result.scalar_one.return_value = 1
    mock_conn = MagicMock()
    mock_conn.execute.return_value = mock_result
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn

    monkeypatch.setattr(db_session, "get_engine", lambda: mock_engine)
    assert verify_database_connection() == 1
    executed_sql = str(mock_conn.execute.call_args.args[0])
    assert "SELECT 1" in executed_sql


def test_database_health_returns_200_when_connected_and_503_without_leaking_credentials(monkeypatch):
    """Verify /api/v1/health/database returns 200 on success and safe 503 on failure."""
    app = create_app()

    # Success path (mocked repository check)
    monkeypatch.setattr(
        "app.repositories.health_repository.verify_database_connection",
        lambda: 1,
    )
    with TestClient(app) as client:
        ok_resp = client.get("/api/v1/health/database")
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {"status": "healthy", "database": "connected"}

    # Failure path (simulated OperationalError with secret in error string)
    secret_pw = "SuperSecretPostgresPassword123!"
    fake_engine = MagicMock()
    fake_engine.connect.side_effect = OperationalError(
        "SELECT 1",
        {},
        Exception(f"postgresql+psycopg://postgres:{secret_pw}@localhost:5432/software_intelligence_db"),
    )
    monkeypatch.setattr(db_session, "get_engine", lambda: fake_engine)
    monkeypatch.setattr(
        "app.repositories.health_repository.verify_database_connection",
        db_session.verify_database_connection,
    )
    with TestClient(app) as client:
        err_resp = client.get("/api/v1/health/database")
    assert err_resp.status_code == 503
    assert secret_pw not in err_resp.text
    assert "postgresql+psycopg://" not in err_resp.text
    assert err_resp.json() == {"detail": "PostgreSQL database is unavailable."}


def test_alembic_configuration_loads_base_metadata():
    """Verify alembic.ini and Base.metadata load cleanly without domain tables."""
    backend_dir = Path(__file__).resolve().parent.parent
    alembic_ini_path = backend_dir / "alembic.ini"
    assert alembic_ini_path.exists()

    alembic_cfg = Config(str(alembic_ini_path))
    assert alembic_cfg.get_main_option("sqlalchemy.url") in ("", None)
    script = ScriptDirectory.from_config(alembic_cfg)
    assert script.dir.endswith("alembic")
    assert "users" in Base.metadata.tables


def test_docker_compose_foundation_ports_and_volumes():
    """Verify docker-compose.yml preserves host Postgres 5432 and mounts ChromaDB /data."""
    import yaml

    repo_root = Path(__file__).resolve().parent.parent.parent
    compose_path = repo_root / "docker-compose.yml"
    assert compose_path.exists()

    data = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = data["services"]

    assert "5433" in services["postgres"]["ports"][0]
    assert services["backend"]["environment"]["DB_HOST"] == "postgres"
    assert services["backend"]["environment"]["DB_PORT"] == 5432
    assert "chroma_data:/data" in services["chromadb"]["volumes"]
    assert set(data["volumes"].keys()) == {
        "postgres_data",
        "neo4j_data",
        "neo4j_logs",
        "chroma_data",
    }


def test_logging_levels_and_centralized_exception_handling():
    """Verify logging configuration and safe centralized exception responses."""
    for level in ("DEBUG", "INFO", "WARNING", "ERROR"):
        configure_logging(level)
        assert logging.getLogger().level == getattr(logging, level)

    app = create_app()

    @app.get("/_test/app-error")
    def raise_app_error():
        raise AppException(message="Controlled test error.", status_code=400)

    @app.get("/_test/unexpected-error")
    def raise_unexpected():
        raise RuntimeError("sensitive internal detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        app_err_resp = client.get("/_test/app-error")
        unexp_resp = client.get("/_test/unexpected-error")

    assert app_err_resp.status_code == 400
    assert app_err_resp.json() == {"detail": "Controlled test error."}
    assert unexp_resp.status_code == 500
    assert unexp_resp.json() == {"detail": "Internal server error."}
    assert "sensitive internal detail" not in unexp_resp.text


@pytest.mark.live_db
def test_live_postgresql_select_1_and_health_endpoint():
    """Live PostgreSQL verification; skips explicitly if no live DB credentials are configured."""
    get_settings.cache_clear()
    reset_db_engine()
    settings = get_settings()
    if not settings.resolved_database_url:
        pytest.skip("DATABASE_URL / DB_PASSWORD not configured in local .env; live PostgreSQL test skipped.")

    try:
        assert verify_database_connection() == 1
        app = create_app()
        with TestClient(app) as client:
            resp = client.get("/api/v1/health/database")
        assert resp.status_code == 200
        assert resp.json() == {"status": "healthy", "database": "connected"}
    finally:
        reset_db_engine()
        get_settings.cache_clear()
