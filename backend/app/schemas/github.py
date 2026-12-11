from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class GitHubAccountSummary(BaseModel):
    """Public-safe GitHub account metadata (never includes secrets or tokens)."""

    model_config = ConfigDict(from_attributes=True)

    github_user_id: int
    login: str
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    html_url: str
    account_type: str


class GitHubConnectionStatusResponse(BaseModel):
    """Safe user-scoped GitHub App connection status response."""

    connected: bool
    status: str
    reauthorization_required: bool
    account: Optional[GitHubAccountSummary] = None
    access_token_expires_at: Optional[datetime] = None
    refresh_token_expires_at: Optional[datetime] = None
    last_refreshed_at: Optional[datetime] = None
    last_verified_at: Optional[datetime] = None
    last_error_code: Optional[str] = None
    last_error_message: Optional[str] = None


class GitHubDisconnectResponse(BaseModel):
    """Safe response confirming local credential removal and upstream revocation outcome."""

    message: str
    connected: bool
    status: str
    provider_revoked: bool
    disconnected_at: datetime
