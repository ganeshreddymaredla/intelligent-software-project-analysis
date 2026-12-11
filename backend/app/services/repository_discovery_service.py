from datetime import datetime, timezone
from typing import Callable, Optional, TypeVar

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.integrations.github.repository_client import (
    GitHubInstallationDTO,
    GitHubPermissionError,
    GitHubRepositoryClient,
    GitHubRepositoryDTO,
    GitHubResourceNotFoundError,
    GitHubUnauthorizedTokenError,
)
from app.models.repository import Repository
from app.models.user import User
from app.repositories.github_repository import GitHubRepository
from app.repositories.repository_repository import RepositoryRepository
from app.schemas.repository import (
    ConnectedRepositorySummary,
    DiscoveredRepositoryItem,
    GitHubInstallationListResponse,
    GitHubInstallationSummary,
    InstallationRepositoriesResponse,
    RepositoryConnectRequest,
    RepositoryConnectResponse,
)
from app.services.github_token_service import (
    GitHubNotConnectedError,
    GitHubTokenService,
)

logger = get_logger(__name__)
T = TypeVar("T")


def to_connected_summary(
    repo: Repository,
    membership,
    *,
    latest_sync_job=None,
    last_synced_at: Optional[datetime] = None,
) -> ConnectedRepositorySummary:
    """Map canonical Repository, RepositoryMembership, and optional user sync summary into DTO."""
    sync_status = latest_sync_job.status if latest_sync_job is not None else "idle"
    return ConnectedRepositorySummary(
        id=repo.id,
        github_repo_id=repo.github_repo_id,
        name=repo.name,
        full_name=repo.full_name,
        description=repo.description,
        html_url=repo.html_url,
        owner_github_id=repo.owner_github_id,
        owner_login=repo.owner_login,
        owner_type=repo.owner_type,
        visibility=repo.visibility,
        is_private=repo.is_private,
        default_branch=repo.default_branch,
        language=repo.language,
        is_archived=repo.is_archived,
        is_disabled=repo.is_disabled,
        is_fork=repo.is_fork,
        stargazers_count=repo.stargazers_count,
        forks_count=repo.forks_count,
        open_issues_count=repo.open_issues_count,
        membership_status=membership.status,
        connected_at=membership.connected_at,
        last_verified_at=membership.last_verified_at,
        last_metadata_refresh_at=repo.last_metadata_refresh_at,
        sync_status=sync_status,
        last_synced_at=last_synced_at,
        latest_sync_job=latest_sync_job,
    )


class RepositoryDiscoveryService:
    """Orchestrates GitHub App installation discovery, repository discovery, and user-isolated connection."""

    def __init__(
        self,
        *,
        db: Session,
        github_repository: GitHubRepository,
        repository_repo: RepositoryRepository,
        token_service: GitHubTokenService,
        repo_client: GitHubRepositoryClient,
        settings: Settings,
    ) -> None:
        self._db = db
        self._github_repository = github_repository
        self._repository_repo = repository_repo
        self._token_service = token_service
        self._repo_client = repo_client
        self._settings = settings

    def _call_with_token_refresh(self, user: User, fn: Callable[[str], T]) -> T:
        """Obtain a valid access token and retry at most once if GitHub reports 401."""
        access_token = self._token_service.get_valid_access_token(user.id)
        try:
            return fn(access_token)
        except GitHubUnauthorizedTokenError:
            refreshed = self._token_service.refresh_connection_for_user(user.id, force=True)
            fresh_token = self._token_service.get_valid_access_token(refreshed.user_id)
            return fn(fresh_token)

    def _find_user_installation(
        self,
        user: User,
        installation_id: int,
    ) -> tuple[GitHubInstallationDTO, list[GitHubInstallationDTO]]:
        installations = self._call_with_token_refresh(
            user,
            lambda token: self._repo_client.list_user_installations(access_token=token),
        )
        matched = next(
            (inst for inst in installations if inst.github_installation_id == installation_id),
            None,
        )
        if matched is None:
            raise GitHubResourceNotFoundError("GitHub App installation was not found for this account.")
        return matched, installations

    def list_installations(self, user: User) -> GitHubInstallationListResponse:
        """Discover installations accessible to the user's connected GitHub App token."""
        installations = self._call_with_token_refresh(
            user,
            lambda token: self._repo_client.list_user_installations(access_token=token),
        )
        now = datetime.now(timezone.utc)
        summaries: list[GitHubInstallationSummary] = []

        try:
            for dto in installations:
                saved = self._repository_repo.upsert_installation(dto, verified_at=now)
                summaries.append(
                    GitHubInstallationSummary(
                        github_installation_id=saved.github_installation_id,
                        github_account_id=saved.github_account_id,
                        account_login=saved.account_login,
                        account_type=saved.account_type,
                        account_avatar_url=saved.account_avatar_url,
                        html_url=saved.html_url,
                        repository_selection=saved.repository_selection,
                        status=saved.status,
                        permissions=saved.permissions,
                        suspended_at=saved.suspended_at,
                    )
                )
            self._db.commit()
        except SQLAlchemyError as exc:
            self._db.rollback()
            logger.error("Failed persisting installation discovery metadata (%s).", type(exc).__name__)
            raise AppException("Failed to persist installation metadata.", status_code=500) from exc

        return GitHubInstallationListResponse(
            installed=len(summaries) > 0,
            installations=summaries,
            total_count=len(summaries),
            install_url=self._settings.github_app_install_url,
        )

    def list_installation_repositories(
        self,
        user: User,
        *,
        installation_id: int,
        page: int = 1,
        per_page: int = 30,
    ) -> InstallationRepositoriesResponse:
        """Discover paginated repositories for a verified installation without auto-connecting them."""
        matched_inst, _ = self._find_user_installation(user, installation_id)
        now = datetime.now(timezone.utc)

        if matched_inst.status == "suspended":
            self._repository_repo.upsert_installation(matched_inst, verified_at=now)
            self._db.commit()
            raise GitHubPermissionError("This GitHub App installation is suspended.")

        repos, total_count, has_next = self._call_with_token_refresh(
            user,
            lambda token: self._repo_client.list_installation_repositories(
                access_token=token,
                installation_id=installation_id,
                page=page,
                per_page=per_page,
                fetch_all=False,
            ),
        )

        try:
            inst_row = self._repository_repo.upsert_installation(matched_inst, verified_at=now)
            persisted_repo_ids = []
            for dto in repos:
                saved_repo = self._repository_repo.upsert_repository(dto, refreshed_at=now)
                persisted_repo_ids.append(saved_repo.id)

            self._repository_repo.sync_installation_repository_links(
                installation_id=inst_row.id,
                seen_repository_ids=persisted_repo_ids,
                seen_at=now,
                mark_missing_inaccessible=(page == 1 and not has_next),
            )
            self._db.commit()
        except SQLAlchemyError as exc:
            self._db.rollback()
            logger.error("Failed persisting discovered repositories (%s).", type(exc).__name__)
            raise AppException("Failed to persist discovered repositories.", status_code=500) from exc

        user_connected_map = self._repository_repo.get_active_memberships_map_for_user(
            user.id,
            [dto.github_repo_id for dto in repos],
        )

        items = [
            DiscoveredRepositoryItem(
                github_repo_id=dto.github_repo_id,
                name=dto.name,
                full_name=dto.full_name,
                description=dto.description,
                html_url=dto.html_url,
                owner_github_id=dto.owner_github_id,
                owner_login=dto.owner_login,
                owner_type=dto.owner_type,
                visibility=dto.visibility,
                is_private=dto.is_private,
                default_branch=dto.default_branch,
                language=dto.language,
                is_archived=dto.is_archived,
                is_disabled=dto.is_disabled,
                is_fork=dto.is_fork,
                already_connected=dto.github_repo_id in user_connected_map,
                connected_repository_id=user_connected_map.get(dto.github_repo_id),
            )
            for dto in repos
        ]

        return InstallationRepositoriesResponse(
            installation=GitHubInstallationSummary(
                github_installation_id=inst_row.github_installation_id,
                github_account_id=inst_row.github_account_id,
                account_login=inst_row.account_login,
                account_type=inst_row.account_type,
                account_avatar_url=inst_row.account_avatar_url,
                html_url=inst_row.html_url,
                repository_selection=inst_row.repository_selection,
                status=inst_row.status,
                permissions=inst_row.permissions,
                suspended_at=inst_row.suspended_at,
                repository_count=total_count,
            ),
            repositories=items,
            total_count=total_count,
            page=page,
            per_page=per_page,
            has_next=has_next,
        )

    def connect_repositories(
        self,
        user: User,
        *,
        payload: RepositoryConnectRequest,
    ) -> RepositoryConnectResponse:
        """Validate installation & repository ownership live via GitHub and create user memberships."""
        connection = self._github_repository.get_linked_connection_for_user(user.id)
        if connection is None or connection.status != "active":
            raise GitHubNotConnectedError("An active GitHub connection is required before connecting repositories.")

        matched_inst, _ = self._find_user_installation(user, payload.github_installation_id)
        now = datetime.now(timezone.utc)
        if matched_inst.status == "suspended":
            self._repository_repo.upsert_installation(matched_inst, verified_at=now)
            self._db.commit()
            raise GitHubPermissionError("Cannot connect repositories from a suspended GitHub App installation.")

        accessible_dtos, _, _ = self._call_with_token_refresh(
            user,
            lambda token: self._repo_client.list_installation_repositories(
                access_token=token,
                installation_id=payload.github_installation_id,
                page=1,
                per_page=100,
                fetch_all=True,
            ),
        )
        accessible_by_gh_id = {dto.github_repo_id: dto for dto in accessible_dtos}

        missing_or_disabled = [
            gh_id
            for gh_id in payload.github_repo_ids
            if gh_id not in accessible_by_gh_id or accessible_by_gh_id[gh_id].is_disabled
        ]
        if missing_or_disabled:
            raise GitHubPermissionError(
                "One or more selected repositories are not accessible through this installation."
            )

        connected_count = 0
        already_connected_count = 0
        summaries: list[ConnectedRepositorySummary] = []

        try:
            inst_row = self._repository_repo.upsert_installation(matched_inst, verified_at=now)
            all_saved_ids = []
            saved_by_gh_id: dict[int, Repository] = {}

            for dto in accessible_dtos:
                repo_row = self._repository_repo.upsert_repository(dto, refreshed_at=now)
                all_saved_ids.append(repo_row.id)
                saved_by_gh_id[dto.github_repo_id] = repo_row

            self._repository_repo.sync_installation_repository_links(
                installation_id=inst_row.id,
                seen_repository_ids=all_saved_ids,
                seen_at=now,
                mark_missing_inaccessible=True,
            )

            for selected_gh_id in payload.github_repo_ids:
                repo_row = saved_by_gh_id[selected_gh_id]
                membership, newly_connected = self._repository_repo.upsert_membership(
                    user_id=user.id,
                    repository_id=repo_row.id,
                    github_connection_id=connection.id,
                    installation_id=inst_row.id,
                    now=now,
                )
                if newly_connected:
                    connected_count += 1
                else:
                    already_connected_count += 1
                summaries.append(to_connected_summary(repo_row, membership))

            self._db.commit()
        except SQLAlchemyError as exc:
            self._db.rollback()
            logger.error("Failed persisting repository memberships (%s).", type(exc).__name__)
            raise AppException("Failed to connect selected repositories.", status_code=500) from exc

        logger.info(
            "User connected repositories cleanly (user_id=%s, installation_id=%s, newly_connected=%s, already_connected=%s).",
            user.id,
            payload.github_installation_id,
            connected_count,
            already_connected_count,
        )
        return RepositoryConnectResponse(
            connected_count=connected_count,
            already_connected_count=already_connected_count,
            repositories=summaries,
        )
