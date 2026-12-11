from datetime import datetime
from typing import Optional
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.integrations.github.repository_client import (
    GitHubInstallationDTO,
    GitHubRepositoryDTO,
)
from app.models.repository import (
    Repository,
    RepositoryInstallation,
    RepositoryInstallationRepository,
    RepositoryMembership,
)


class RepositoryRepository:
    """Persistence layer for GitHub installations, canonical repositories, and user memberships."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def upsert_installation(
        self,
        dto: GitHubInstallationDTO,
        *,
        verified_at: datetime,
    ) -> RepositoryInstallation:
        """Create or update canonical RepositoryInstallation keyed by github_installation_id."""
        stmt = select(RepositoryInstallation).where(
            RepositoryInstallation.github_installation_id == dto.github_installation_id
        )
        record = self._db.execute(stmt).scalar_one_or_none()
        if record is None:
            record = RepositoryInstallation(
                github_installation_id=dto.github_installation_id,
                github_account_id=dto.github_account_id,
                account_login=dto.account_login,
                account_type=dto.account_type,
                account_avatar_url=dto.account_avatar_url,
                html_url=dto.html_url,
                repository_selection=dto.repository_selection,
                status=dto.status,
                permissions=dto.permissions,
                suspended_at=dto.suspended_at,
                last_verified_at=verified_at,
            )
            self._db.add(record)
            self._db.flush()
            return record

        record.github_account_id = dto.github_account_id
        record.account_login = dto.account_login
        record.account_type = dto.account_type
        record.account_avatar_url = dto.account_avatar_url
        record.html_url = dto.html_url
        record.repository_selection = dto.repository_selection
        record.status = dto.status
        record.permissions = dto.permissions
        record.suspended_at = dto.suspended_at
        record.last_verified_at = verified_at
        self._db.flush()
        return record

    def upsert_repository(
        self,
        dto: GitHubRepositoryDTO,
        *,
        refreshed_at: datetime,
    ) -> Repository:
        """Create or update canonical Repository keyed by numeric github_repo_id."""
        stmt = select(Repository).where(Repository.github_repo_id == dto.github_repo_id)
        repo = self._db.execute(stmt).scalar_one_or_none()
        if repo is None:
            repo = Repository(
                github_repo_id=dto.github_repo_id,
                node_id=dto.node_id,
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
                stargazers_count=dto.stargazers_count,
                forks_count=dto.forks_count,
                open_issues_count=dto.open_issues_count,
                github_created_at=dto.github_created_at,
                github_updated_at=dto.github_updated_at,
                github_pushed_at=dto.github_pushed_at,
                last_metadata_refresh_at=refreshed_at,
            )
            self._db.add(repo)
            self._db.flush()
            return repo

        repo.node_id = dto.node_id
        repo.name = dto.name
        repo.full_name = dto.full_name
        repo.description = dto.description
        repo.html_url = dto.html_url
        repo.owner_github_id = dto.owner_github_id
        repo.owner_login = dto.owner_login
        repo.owner_type = dto.owner_type
        repo.visibility = dto.visibility
        repo.is_private = dto.is_private
        repo.default_branch = dto.default_branch
        repo.language = dto.language
        repo.is_archived = dto.is_archived
        repo.is_disabled = dto.is_disabled
        repo.is_fork = dto.is_fork
        repo.stargazers_count = dto.stargazers_count
        repo.forks_count = dto.forks_count
        repo.open_issues_count = dto.open_issues_count
        repo.github_created_at = dto.github_created_at
        repo.github_updated_at = dto.github_updated_at
        repo.github_pushed_at = dto.github_pushed_at
        repo.last_metadata_refresh_at = refreshed_at
        self._db.flush()
        return repo

    def sync_installation_repository_links(
        self,
        *,
        installation_id: uuid.UUID,
        seen_repository_ids: list[uuid.UUID],
        seen_at: datetime,
        mark_missing_inaccessible: bool = False,
    ) -> None:
        """Upsert links between installation and discovered repositories."""
        existing_rows = list(
            self._db.execute(
                select(RepositoryInstallationRepository).where(
                    RepositoryInstallationRepository.installation_id == installation_id
                )
            )
            .scalars()
            .all()
        )
        by_repo_id = {row.repository_id: row for row in existing_rows}
        seen_set = set(seen_repository_ids)

        for repo_id in seen_set:
            link = by_repo_id.get(repo_id)
            if link is None:
                self._db.add(
                    RepositoryInstallationRepository(
                        installation_id=installation_id,
                        repository_id=repo_id,
                        is_accessible=True,
                        last_seen_at=seen_at,
                    )
                )
            else:
                link.is_accessible = True
                link.last_seen_at = seen_at

        if mark_missing_inaccessible:
            for repo_id, link in by_repo_id.items():
                if repo_id not in seen_set:
                    link.is_accessible = False

        self._db.flush()

    def get_active_memberships_map_for_user(
        self,
        user_id: uuid.UUID,
        github_repo_ids: list[int],
    ) -> dict[int, uuid.UUID]:
        """Return mapping {github_repo_id: repository.id} strictly for user_id active memberships."""
        if not github_repo_ids:
            return {}
        stmt = (
            select(Repository.github_repo_id, Repository.id)
            .join(RepositoryMembership, RepositoryMembership.repository_id == Repository.id)
            .where(
                RepositoryMembership.user_id == user_id,
                RepositoryMembership.status == "active",
                Repository.github_repo_id.in_(github_repo_ids),
            )
        )
        return {int(gh_id): repo_uuid for gh_id, repo_uuid in self._db.execute(stmt).all()}

    def list_active_memberships_for_user(
        self,
        user_id: uuid.UUID,
    ) -> list[tuple[RepositoryMembership, Repository]]:
        """Return all active (RepositoryMembership, Repository) pairs owned by user_id."""
        stmt = (
            select(RepositoryMembership, Repository)
            .join(Repository, Repository.id == RepositoryMembership.repository_id)
            .where(
                RepositoryMembership.user_id == user_id,
                RepositoryMembership.status == "active",
            )
            .order_by(Repository.full_name.asc())
        )
        return list(self._db.execute(stmt).all())

    def get_active_membership_for_user_and_repo(
        self,
        user_id: uuid.UUID,
        repository_id: uuid.UUID,
    ) -> Optional[tuple[RepositoryMembership, Repository]]:
        """Look up active membership + repository strictly filtered by user_id."""
        stmt = (
            select(RepositoryMembership, Repository)
            .join(Repository, Repository.id == RepositoryMembership.repository_id)
            .where(
                RepositoryMembership.user_id == user_id,
                RepositoryMembership.repository_id == repository_id,
                RepositoryMembership.status == "active",
            )
        )
        row = self._db.execute(stmt).first()
        return (row[0], row[1]) if row is not None else None

    def upsert_membership(
        self,
        *,
        user_id: uuid.UUID,
        repository_id: uuid.UUID,
        github_connection_id: uuid.UUID,
        installation_id: uuid.UUID,
        now: datetime,
    ) -> tuple[RepositoryMembership, bool]:
        """Create or reactivate user's membership idempotently. Returns (membership, newly_connected)."""
        stmt = select(RepositoryMembership).where(
            RepositoryMembership.user_id == user_id,
            RepositoryMembership.repository_id == repository_id,
        )
        membership = self._db.execute(stmt).scalar_one_or_none()
        if membership is None:
            membership = RepositoryMembership(
                user_id=user_id,
                repository_id=repository_id,
                github_connection_id=github_connection_id,
                installation_id=installation_id,
                status="active",
                connected_at=now,
                last_verified_at=now,
                disconnected_at=None,
            )
            self._db.add(membership)
            self._db.flush()
            return membership, True

        was_active = membership.status == "active"
        membership.github_connection_id = github_connection_id
        membership.installation_id = installation_id
        membership.status = "active"
        membership.last_verified_at = now
        membership.disconnected_at = None
        if not was_active:
            membership.connected_at = now
        self._db.flush()
        return membership, (not was_active)

    def disconnect_membership(
        self,
        *,
        membership: RepositoryMembership,
        repository: Repository,
        now: datetime,
    ) -> bool:
        """Deactivate only this user's membership; delete canonical repo only if no active members remain."""
        membership.status = "disconnected"
        membership.disconnected_at = now
        self._db.flush()

        remaining_active = self._db.execute(
            select(func.count())
            .select_from(RepositoryMembership)
            .where(
                RepositoryMembership.repository_id == repository.id,
                RepositoryMembership.status == "active",
            )
        ).scalar_one()

        if remaining_active == 0:
            self._db.delete(repository)
            self._db.flush()
            return True
        return False
