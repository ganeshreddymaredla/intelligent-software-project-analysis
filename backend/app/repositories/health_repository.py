from app.database.session import verify_database_connection


class HealthRepository:
    """Repository layer executing database connectivity checks."""

    def check_database_connection(self) -> int:
        """Execute SELECT 1 through the SQLAlchemy engine and return 1 on success."""
        return verify_database_connection()
