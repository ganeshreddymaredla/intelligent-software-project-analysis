from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Response schema for the service health check endpoint."""

    status: str
    service: str


class DatabaseHealthResponse(BaseModel):
    """Response schema for the PostgreSQL health check endpoint."""

    status: str
    database: str
