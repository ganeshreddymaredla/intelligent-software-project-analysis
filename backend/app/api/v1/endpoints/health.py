from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.repositories.health_repository import HealthRepository
from app.schemas.health import DatabaseHealthResponse, HealthResponse
from app.services.health_service import HealthService

router = APIRouter(tags=["health"])


def get_health_service(settings: Settings = Depends(get_settings)) -> HealthService:
    """Dependency provider constructing HealthService."""
    return HealthService(settings=settings, repository=HealthRepository())


@router.get("/health", response_model=HealthResponse, summary="Service health check")
def health_check(
    service: HealthService = Depends(get_health_service),
) -> HealthResponse:
    """Return service health status without requiring a database connection."""
    return service.get_health_status()


@router.get(
    "/health/database",
    response_model=DatabaseHealthResponse,
    summary="PostgreSQL database health check",
)
def database_health_check(
    service: HealthService = Depends(get_health_service),
) -> DatabaseHealthResponse:
    """Verify PostgreSQL connectivity using a live SELECT 1 query."""
    return service.get_database_health_status()
