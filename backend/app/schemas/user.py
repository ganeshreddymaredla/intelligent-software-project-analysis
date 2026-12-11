from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict


class UserResponse(BaseModel):
    """Public-safe user representation excluding sensitive credentials."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    email: str
    status: str
    created_at: datetime
