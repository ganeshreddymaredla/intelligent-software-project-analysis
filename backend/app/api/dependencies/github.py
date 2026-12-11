from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.integrations.github.oauth_client import GitHubOAuthClient
from app.integrations.github.repository_client import GitHubRepositoryClient
from app.repositories.github_repository import GitHubRepository
from app.repositories.repository_repository import RepositoryRepository
from app.services.github_oauth_service import GitHubOAuthService
from app.services.github_token_service import GitHubTokenService
from app.services.repository_artifact_service import RepositoryArtifactService
from app.services.repository_discovery_service import RepositoryDiscoveryService
from app.services.repository_service import RepositoryService
from app.services.repository_sync_service import RepositorySyncService


def get_github_oauth_client(
    settings: Settings = Depends(get_settings),
) -> GitHubOAuthClient:
    """Construct the HTTP adapter for GitHub App OAuth calls."""
    return GitHubOAuthClient(settings=settings)


def get_github_repository_client(
    settings: Settings = Depends(get_settings),
) -> GitHubRepositoryClient:
    """Construct the rate-limit-aware HTTP adapter for GitHub App installation/repo discovery."""
    return GitHubRepositoryClient(settings=settings)


def get_github_oauth_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    oauth_client: GitHubOAuthClient = Depends(get_github_oauth_client),
) -> GitHubOAuthService:
    """Construct GitHubOAuthService wired to the scoped database session."""
    return GitHubOAuthService(
        db=db,
        repository=GitHubRepository(db),
        oauth_client=oauth_client,
        settings=settings,
    )


def get_github_token_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    oauth_client: GitHubOAuthClient = Depends(get_github_oauth_client),
) -> GitHubTokenService:
    """Construct GitHubTokenService wired to the scoped database session."""
    return GitHubTokenService(
        db=db,
        repository=GitHubRepository(db),
        oauth_client=oauth_client,
        settings=settings,
    )


def get_repository_discovery_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    token_service: GitHubTokenService = Depends(get_github_token_service),
    repo_client: GitHubRepositoryClient = Depends(get_github_repository_client),
) -> RepositoryDiscoveryService:
    """Construct RepositoryDiscoveryService wired to DB, token refresh, and discovery client."""
    return RepositoryDiscoveryService(
        db=db,
        github_repository=GitHubRepository(db),
        repository_repo=RepositoryRepository(db),
        token_service=token_service,
        repo_client=repo_client,
        settings=settings,
    )


def get_repository_service(
    db: Session = Depends(get_db),
) -> RepositoryService:
    """Construct RepositoryService for user-isolated repository operations."""
    return RepositoryService(db=db)


def get_repository_sync_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RepositorySyncService:
    """Construct RepositorySyncService for user-isolated sync job enqueue & status lookup."""
    return RepositorySyncService(db=db, settings=settings)


def get_repository_artifact_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RepositoryArtifactService:
    """Construct RepositoryArtifactService for caller-authorized artifact queries."""
    return RepositoryArtifactService(db=db, settings=settings)
