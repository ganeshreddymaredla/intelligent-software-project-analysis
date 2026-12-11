from fastapi import APIRouter

from app.api.v1.endpoints import auth, github, health, repositories, repository_artifacts

api_router = APIRouter()

api_router.include_router(health.router)
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(github.router, prefix="/integrations/github", tags=["github-integration"])
api_router.include_router(repositories.router, prefix="/repositories", tags=["repositories"])
api_router.include_router(repository_artifacts.router, prefix="/repositories", tags=["repository-artifacts"])
