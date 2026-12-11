"""enforce_same_pr_review_comment_fk

Revision ID: c597d25e51c1
Revises: 2bfe84f9ba2e
Create Date: 2026-12-05 11:04:18.495703

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c597d25e51c1'
down_revision: Union[str, Sequence[str], None] = '2bfe84f9ba2e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _verify_same_pr_review_comment_integrity() -> None:
    """Fail closed if any existing comment references a review from a different PR or repository."""
    bind = op.get_bind()
    mismatched_rows = bind.execute(
        sa.text(
            """
            SELECT rc.id,
                   rc.repository_id,
                   rc.pull_request_id AS comment_pull_request_id,
                   rc.pr_review_id,
                   r.pull_request_id AS review_pull_request_id,
                   r.repository_id AS review_repository_id
            FROM repository_comments rc
            LEFT JOIN repository_pr_reviews r ON rc.pr_review_id = r.id
            WHERE rc.pr_review_id IS NOT NULL
              AND (
                  r.id IS NULL
                  OR rc.repository_id IS DISTINCT FROM r.repository_id
                  OR rc.pull_request_id IS DISTINCT FROM r.pull_request_id
              )
            LIMIT 25
            """
        )
    ).fetchall()

    if mismatched_rows:
        sample_ids = ", ".join(str(row[0]) for row in mismatched_rows)
        raise RuntimeError(
            "Cannot apply fk_repository_comments_repo_pr_review_exact: found repository_comments rows whose "
            "pr_review_id does not belong to the referenced (repository_id, pull_request_id) "
            f"(sample_count={len(mismatched_rows)} comment_ids=[{sample_ids}]). "
            "Inspect and resolve affected rows manually without destructive automatic fixes."
        )


def upgrade() -> None:
    """Upgrade schema."""
    _verify_same_pr_review_comment_integrity()

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_uniques = inspector.get_unique_constraints('repository_pr_reviews')
    has_exact_unique = any(
        uc.get('name') == 'uq_repository_pr_reviews_repo_pr_id_id'
        or tuple(uc.get('column_names') or ()) == ('repository_id', 'pull_request_id', 'id')
        for uc in existing_uniques
    )
    if not has_exact_unique:
        op.create_unique_constraint(
            'uq_repository_pr_reviews_repo_pr_id_id',
            'repository_pr_reviews',
            ['repository_id', 'pull_request_id', 'id'],
        )

    op.create_foreign_key(
        'fk_repository_comments_repo_pr_review_exact',
        'repository_comments',
        'repository_pr_reviews',
        ['repository_id', 'pull_request_id', 'pr_review_id'],
        ['repository_id', 'pull_request_id', 'id'],
        ondelete='CASCADE',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('fk_repository_comments_repo_pr_review_exact', 'repository_comments', type_='foreignkey')
    op.drop_constraint('uq_repository_pr_reviews_repo_pr_id_id', 'repository_pr_reviews', type_='unique')
