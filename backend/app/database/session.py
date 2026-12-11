from collections.abc import Generator
from typing import Optional

from sqlalchemy import Engine, URL, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.exceptions import DatabaseUnavailableException
from app.core.logging import get_logger

logger = get_logger(__name__)

_engine: Optional[Engine] = None
_session_factory: Optional[sessionmaker[Session]] = None


def init_db_engine(database_url: Optional[str | URL] = None) -> Optional[Engine]:
    """Initialize and cache the SQLAlchemy engine if database configuration exists."""
    global _engine, _session_factory

    resolved_url = (
        database_url
        if database_url is not None
        else get_settings().resolved_database_url
    )
    if not resolved_url:
        logger.info("Database URL is not configured; PostgreSQL engine initialization skipped.")
        return None

    if _engine is not None:
        return _engine

    url_str = str(resolved_url)
    engine_kwargs: dict = {
        "pool_pre_ping": True,
        "future": True,
    }
    if not url_str.startswith("sqlite"):
        engine_kwargs["pool_size"] = 5
        engine_kwargs["max_overflow"] = 10

    _engine = create_engine(resolved_url, **engine_kwargs)
    _session_factory = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=_engine,
        class_=Session,
    )
    logger.info("PostgreSQL SQLAlchemy engine initialized.")
    return _engine


def get_engine() -> Optional[Engine]:
    """Return the active SQLAlchemy engine, initializing it lazily if configured."""
    if _engine is None:
        return init_db_engine()
    return _engine


def get_session_factory() -> Optional[sessionmaker[Session]]:
    """Return the configured SQLAlchemy sessionmaker (SessionLocal factory)."""
    if _session_factory is None:
        init_db_engine()
    return _session_factory


def SessionLocal() -> Session:
    """Create a new SQLAlchemy Session from the configured session factory."""
    factory = get_session_factory()
    if factory is None:
        raise DatabaseUnavailableException(
            "Database connection is not configured."
        )
    return factory()


def reset_db_engine() -> None:
    """Dispose and reset cached engine/session state (useful for shutdown and tests)."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency providing a scoped database session that closes cleanly."""
    factory = get_session_factory()
    if factory is None:
        raise DatabaseUnavailableException(
            "Database connection is not configured."
        )

    db = factory()
    try:
        yield db
    finally:
        db.close()


def verify_database_connection() -> int:
    """Execute SELECT 1 against PostgreSQL and return 1 if connected."""
    engine = get_engine()
    if engine is None:
        raise DatabaseUnavailableException(
            "Database connection is not configured."
        )

    try:
        with engine.connect() as connection:
            result = connection.execute(text("SELECT 1")).scalar_one()
            if result != 1:
                raise DatabaseUnavailableException(
                    "Database connectivity check returned an unexpected result."
                )
            return int(result)
    except DatabaseUnavailableException:
        raise
    except SQLAlchemyError as exc:
        logger.error("PostgreSQL connectivity check failed (%s).", type(exc).__name__)
        raise DatabaseUnavailableException(
            "PostgreSQL database is unavailable."
        ) from exc
