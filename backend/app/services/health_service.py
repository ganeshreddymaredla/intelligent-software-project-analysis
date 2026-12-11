from app.core.config import Settings
from app.repositories.health_repository import HealthRepository
from app.schemas.health import DatabaseHealthResponse, HealthResponse


class HealthService:
    """Service layer handling system and database health checks."""

    def __init__(self, settings: Settings, repository: HealthRepository | None = None) -> None:
        self._settings = settings
        self._repository = repository or HealthRepository()

    def get_health_status(self) -> HealthResponse:
        """Return the service health status payload without performing database checks."""
        return HealthResponse(
            status="healthy",
            service=self._settings.APP_NAME,
        )

    def get_database_health_status(self) -> DatabaseHealthResponse:
        """Verify live PostgreSQL connectivity and return database health status."""
        self._repository.check_database_connection()
        return DatabaseHealthResponse(
            status="healthy",
            database="connected",
        )
