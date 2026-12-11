from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.database.session import init_db_engine, reset_db_engine


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Manage application startup and shutdown lifecycle."""
    settings = get_settings()
    logger = get_logger(__name__)
    logger.info("Starting %s in %s mode.", settings.APP_NAME, settings.APP_ENV)
    init_db_engine(settings.resolved_database_url)
    try:
        yield
    finally:
        reset_db_engine()
        logger.info("Shutting down %s.", settings.APP_NAME)


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()
    configure_logging(settings.effective_log_level)

    app = FastAPI(
        title="Intelligent Software Project Analysis & Decision Support System",
        version=settings.APP_VERSION,
        description="Backend API foundation for the Intelligent Software Project Analysis & Decision Support System.",
        debug=settings.DEBUG,
        lifespan=lifespan,
    )

    # Strict CORS configuration using explicit trusted origins from environment config.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", settings.CSRF_HEADER_NAME],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response

    register_exception_handlers(app)

    # TODO(security): Implement refresh-token revocation and RBAC authorization in later phases.
    app.include_router(api_router, prefix=settings.API_V1_PREFIX)

    return app


app = create_app()
