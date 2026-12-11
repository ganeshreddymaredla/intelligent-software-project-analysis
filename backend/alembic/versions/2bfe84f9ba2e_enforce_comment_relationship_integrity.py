"""enforce_comment_relationship_integrity

Revision ID: 2bfe84f9ba2e
Revises: 00bbf24088fb
Create Date: 2026-12-05 10:42:38.274875

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2bfe84f9ba2e'
down_revision: Union[str, Sequence[str], None] = '00bbf24088fb'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PARENT_INTEGRITY_SQL = (
    "("
    "(comment_type = 'commit_comment' AND commit_id IS NOT NULL AND issue_id IS NULL AND pull_request_id IS NULL AND pr_review_id IS NULL) OR "
    "(comment_type = 'issue_comment' AND issue_id IS NOT NULL AND commit_id IS NULL AND pull_request_id IS NULL AND pr_review_id IS NULL) OR "
    "(comment_type = 'pr_review_comment' AND pull_request_id IS NOT NULL AND pr_review_id IS NOT NULL AND commit_id IS NULL AND issue_id IS NULL)"
    ")"
)


def _verify_existing_comment_integrity() -> None:
    """Inspect existing repository_comments records and fail closed before applying constraints."""
    bind = op.get_bind()

    invalid_shape_rows = bind.execute(
        sa.text(
            """
            SELECT id, repository_id, comment_type, github_comment_id,
                   issue_id, pull_request_id, commit_id, pr_review_id
            FROM repository_comments
            WHERE NOT (
                (comment_type = 'commit_comment' AND commit_id IS NOT NULL AND issue_id IS NULL AND pull_request_id IS NULL AND pr_review_id IS NULL) OR
                (comment_type = 'issue_comment' AND issue_id IS NOT NULL AND commit_id IS NULL AND pull_request_id IS NULL AND pr_review_id IS NULL) OR
                (comment_type = 'pr_review_comment' AND pull_request_id IS NOT NULL AND pr_review_id IS NOT NULL AND commit_id IS NULL AND issue_id IS NULL)
            )
            LIMIT 25
            """
        )
    ).fetchall()

    cross_repo_or_orphaned_rows = bind.execute(
        sa.text(
            """
            SELECT rc.id, rc.repository_id, rc.comment_type, rc.github_comment_id,
                   i.repository_id AS issue_repo_id,
                   p.repository_id AS pr_repo_id,
                   cm.repository_id AS commit_repo_id,
                   r.repository_id AS review_repo_id
            FROM repository_comments rc
            LEFT JOIN repository_issues i ON rc.issue_id = i.id
            LEFT JOIN repository_pull_requests p ON rc.pull_request_id = p.id
            LEFT JOIN repository_commits cm ON rc.commit_id = cm.id
            LEFT JOIN repository_pr_reviews r ON rc.pr_review_id = r.id
            WHERE (rc.issue_id IS NOT NULL AND (i.id IS NULL OR i.repository_id <> rc.repository_id))
               OR (rc.pull_request_id IS NOT NULL AND (p.id IS NULL OR p.repository_id <> rc.repository_id))
               OR (rc.commit_id IS NOT NULL AND (cm.id IS NULL OR cm.repository_id <> rc.repository_id))
               OR (rc.pr_review_id IS NOT NULL AND (r.id IS NULL OR r.repository_id <> rc.repository_id))
            LIMIT 25
            """
        )
    ).fetchall()

    if invalid_shape_rows or cross_repo_or_orphaned_rows:
        diagnostics = []
        if invalid_shape_rows:
            sample_ids = ", ".join(str(r[0]) for r in invalid_shape_rows[:10])
            diagnostics.append(
                f"invalid_parent_shape_sample_count={len(invalid_shape_rows)} sample_ids=[{sample_ids}]"
            )
        if cross_repo_or_orphaned_rows:
            sample_ids = ", ".join(str(r[0]) for r in cross_repo_or_orphaned_rows[:10])
            diagnostics.append(
                f"cross_repo_or_orphaned_sample_count={len(cross_repo_or_orphaned_rows)} sample_ids=[{sample_ids}]"
            )
        raise RuntimeError(
            "Cannot apply Phase 3.5.1 repository_comments integrity constraints: existing invalid/orphaned/cross-repo "
            f"comment records detected ({'; '.join(diagnostics)}). Resolve or quarantine affected rows manually first."
        )


def upgrade() -> None:
    """Upgrade schema."""
    _verify_existing_comment_integrity()

    # 1. Expose composite (repository_id, id) unique targets on parent tables before creating composite FKs.
    op.create_unique_constraint('uq_repository_commits_repo_id_id', 'repository_commits', ['repository_id', 'id'])
    op.create_unique_constraint('uq_repository_issues_repo_id_id', 'repository_issues', ['repository_id', 'id'])
    op.create_unique_constraint('uq_repository_pr_reviews_repo_id_id', 'repository_pr_reviews', ['repository_id', 'id'])
    op.create_unique_constraint('uq_repository_prs_repo_id_id', 'repository_pull_requests', ['repository_id', 'id'])

    # 2. Replace single-column parent FKs with composite (repository_id, parent_id) FKs.
    op.drop_constraint('repository_comments_pr_review_id_fkey', 'repository_comments', type_='foreignkey')
    op.drop_constraint('repository_comments_issue_id_fkey', 'repository_comments', type_='foreignkey')
    op.drop_constraint('repository_comments_pull_request_id_fkey', 'repository_comments', type_='foreignkey')
    op.drop_constraint('repository_comments_commit_id_fkey', 'repository_comments', type_='foreignkey')

    op.create_foreign_key(
        'fk_repository_comments_repo_pr',
        'repository_comments',
        'repository_pull_requests',
        ['repository_id', 'pull_request_id'],
        ['repository_id', 'id'],
        ondelete='CASCADE',
    )
    op.create_foreign_key(
        'fk_repository_comments_repo_issue',
        'repository_comments',
        'repository_issues',
        ['repository_id', 'issue_id'],
        ['repository_id', 'id'],
        ondelete='CASCADE',
    )
    op.create_foreign_key(
        'fk_repository_comments_repo_commit',
        'repository_comments',
        'repository_commits',
        ['repository_id', 'commit_id'],
        ['repository_id', 'id'],
        ondelete='CASCADE',
    )
    op.create_foreign_key(
        'fk_repository_comments_repo_pr_review',
        'repository_comments',
        'repository_pr_reviews',
        ['repository_id', 'pr_review_id'],
        ['repository_id', 'id'],
        ondelete='CASCADE',
    )

    # 3. Replace partial commit-only isolation check with complete three-type parent integrity check.
    op.drop_constraint('ck_repository_comments_commit_isolation', 'repository_comments', type_='check')
    op.create_check_constraint(
        'ck_repository_comments_parent_integrity',
        'repository_comments',
        _PARENT_INTEGRITY_SQL,
    )

    # 4. Supporting index for pr_review_id lookups and cascading deletes.
    op.create_index('ix_repository_comments_pr_review_id', 'repository_comments', ['pr_review_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_repository_comments_pr_review_id', table_name='repository_comments')

    op.drop_constraint('ck_repository_comments_parent_integrity', 'repository_comments', type_='check')
    op.create_check_constraint(
        'ck_repository_comments_commit_isolation',
        'repository_comments',
        "comment_type != 'commit_comment' OR (issue_id IS NULL AND pull_request_id IS NULL AND pr_review_id IS NULL)",
    )

    op.drop_constraint('fk_repository_comments_repo_pr_review', 'repository_comments', type_='foreignkey')
    op.drop_constraint('fk_repository_comments_repo_commit', 'repository_comments', type_='foreignkey')
    op.drop_constraint('fk_repository_comments_repo_issue', 'repository_comments', type_='foreignkey')
    op.drop_constraint('fk_repository_comments_repo_pr', 'repository_comments', type_='foreignkey')

    op.create_foreign_key(
        'repository_comments_commit_id_fkey',
        'repository_comments',
        'repository_commits',
        ['commit_id'],
        ['id'],
        ondelete='CASCADE',
    )
    op.create_foreign_key(
        'repository_comments_pull_request_id_fkey',
        'repository_comments',
        'repository_pull_requests',
        ['pull_request_id'],
        ['id'],
        ondelete='CASCADE',
    )
    op.create_foreign_key(
        'repository_comments_issue_id_fkey',
        'repository_comments',
        'repository_issues',
        ['issue_id'],
        ['id'],
        ondelete='CASCADE',
    )
    op.create_foreign_key(
        'repository_comments_pr_review_id_fkey',
        'repository_comments',
        'repository_pr_reviews',
        ['pr_review_id'],
        ['id'],
        ondelete='CASCADE',
    )

    op.drop_constraint('uq_repository_prs_repo_id_id', 'repository_pull_requests', type_='unique')
    op.drop_constraint('uq_repository_pr_reviews_repo_id_id', 'repository_pr_reviews', type_='unique')
    op.drop_constraint('uq_repository_issues_repo_id_id', 'repository_issues', type_='unique')
    op.drop_constraint('uq_repository_commits_repo_id_id', 'repository_commits', type_='unique')
