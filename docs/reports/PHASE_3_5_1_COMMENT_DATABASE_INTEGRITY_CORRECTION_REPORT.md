# Phase 3.5.1 — Repository Comments Database Integrity Correction Report

**Project:** Intelligent Software Project Analysis & Decision Support System (ISPA)  
**Phase:** 3.5.1 — Repository Comments Database Integrity Correction  
**Status:** Completed and Verified  
**Author:** Antigravity Agent  
**Date:** 2026-12-05

---

## 1. Initial Schema Inspection

Prior to modifying any schema, model, or test files, the Phase 3.5 implementation report, SQLAlchemy models (`backend/app/models/artifacts.py`), migration history (`00bbf24088fb_create_extended_artifact_tables.py`), comment synchronization mappers (`backend/app/repositories/sync_artifact_repository.py`, `backend/app/services/sync_worker_service.py`), API schemas (`backend/app/schemas/artifacts.py`), and live Docker PostgreSQL catalog tables (`pg_constraint`, `pg_indexes`, `information_schema.columns`) were inspected.

Key structural details observed:
- `repository_comments` stores three comment categories (`issue_comment`, `pr_review_comment`, `commit_comment`) keyed uniquely by `(repository_id, comment_type, github_comment_id)` (`uq_repository_comments_repo_type_gh_id`).
- The established schema names the pull-request review foreign-key column **`pr_review_id`** (referencing `repository_pr_reviews.id`) rather than `review_id`. API schemas, query filters, and UI bindings already depend on `pr_review_id`, so that column name was preserved while enforcing the exact required integrity guarantees.

---

## 2. Existing Constraint Findings

Before this correction, PostgreSQL catalog inspection of `repository_comments` and its four parent tables revealed five critical integrity gaps:

1. **Missing `issue_comment` and `pr_review_comment` parent rules:** `ck_repository_comments_commit_isolation` only checked `comment_type != 'commit_comment' OR (issue_id IS NULL AND pull_request_id IS NULL AND pr_review_id IS NULL)`. It did **not** require `commit_id IS NOT NULL` for `commit_comment`, nor did it enforce any parent column rules for `issue_comment` or `pr_review_comment`.
2. **Orphan / parentless comments allowed at DB level:** All four parent FK columns (`issue_id`, `pull_request_id`, `commit_id`, `pr_review_id`) were nullable without a compensating multi-branch check constraint, permitting orphan comments with all parent references `NULL`.
3. **Cross-repository parent references possible at DB level:** The four parent FKs (`repository_comments_issue_id_fkey`, `repository_comments_pull_request_id_fkey`, `repository_comments_commit_id_fkey`, `repository_comments_pr_review_id_fkey`) were single-column FKs referencing `parent(id)` only. PostgreSQL therefore allowed a comment row with `repository_id = Repo A` to reference a commit, issue, PR, or PR review belonging to `Repo B`.
4. **Parent tables lacked composite `(repository_id, id)` unique targets:** `repository_issues`, `repository_pull_requests`, `repository_commits`, and `repository_pr_reviews` exposed `(repository_id, github_*_id)` or `(repository_id, sha)` unique constraints, not `(repository_id, id)`.
5. **Missing index on `pr_review_id`:** `repository_comments` indexed `issue_id`, `pull_request_id`, and `commit_id`, but lacked `ix_repository_comments_pr_review_id`.
6. **Mapper fallback bug (`SyncArtifactRepository.upsert_comments`):** When `/issues/comments` returned a PR conversation comment (e.g., `/issues/<pr_number>`), the mapper fell back to setting `issue_id=None, pull_request_id=<pr_id>` on an `issue_comment`, and inserted `pr_review_comment` rows even when `pr_review_id` was unresolved (`None`). Both behaviors violate the corrected PostgreSQL rules.

---

## 3. Invalid Data Findings

Direct inspection of live Docker PostgreSQL (`software_intelligence_db` on port `5433`) showed:
- `SELECT COUNT(*) FROM repository_comments;` returned **`0`** rows.
- Zero invalid, orphaned, or cross-repository rows existed in `repository_comments`.
- Existing migration `00bbf24088fb` remained untouched; no records were deleted or fabricated.

---

## 4. Corrected Relationship Rules (Database-Enforced vs. Application-Level)

### Database-Enforced Rules (`repository_comments`)
Enforced unconditionally by PostgreSQL regardless of client, ORM, worker, or raw SQL path:
- **`repository_id`:** `NOT NULL`, FK `repositories(id) ON DELETE CASCADE`.
- **Allowed `comment_type` (`ck_repository_comments_type`):** `'issue_comment'`, `'pr_review_comment'`, or `'commit_comment'`.
- **Strict Parent Mutual-Exclusivity & Required Parents (`ck_repository_comments_parent_integrity`):**
  - `commit_comment`: `commit_id IS NOT NULL AND issue_id IS NULL AND pull_request_id IS NULL AND pr_review_id IS NULL`
  - `issue_comment`: `issue_id IS NOT NULL AND commit_id IS NULL AND pull_request_id IS NULL AND pr_review_id IS NULL`
  - `pr_review_comment`: `pull_request_id IS NOT NULL AND pr_review_id IS NOT NULL AND commit_id IS NULL AND issue_id IS NULL`
- **Same-Repository Parent Existence (Composite Foreign Keys):**
  - `fk_repository_comments_repo_commit`: `(repository_id, commit_id) -> repository_commits(repository_id, id) ON DELETE CASCADE`
  - `fk_repository_comments_repo_issue`: `(repository_id, issue_id) -> repository_issues(repository_id, id) ON DELETE CASCADE`
  - `fk_repository_comments_repo_pr`: `(repository_id, pull_request_id) -> repository_pull_requests(repository_id, id) ON DELETE CASCADE`
  - `fk_repository_comments_repo_pr_review`: `(repository_id, pr_review_id) -> repository_pr_reviews(repository_id, id) ON DELETE CASCADE`
- **Deleted/Ghost GitHub Users:** `author_github_id`, `author_login`, `author_type`, `author_association` remain nullable.
- **Idempotent GitHub Uniqueness:** `uq_repository_comments_repo_type_gh_id` on `(repository_id, comment_type, github_comment_id)`.

### Application-Level Mapper Behavior (`SyncArtifactRepository.upsert_comments`)
- Resolves `issue_id` strictly against `repository_issues` for `repository_id` (`issue_comment`); removes the `pull_request_id` fallback and skips items without a persisted `RepositoryIssue`.
- Resolves `pr_review_id` strictly against `repository_pr_reviews` matching both `repository_id` and `pull_request_id` (`pr_review_comment`); skips items lacking either parent UUID.
- Resolves `commit_id` strictly against `repository_commits` for `repository_id` (`commit_comment`); skips items without a resolved commit UUID.
- *Known boundary:* Application mapping enforces that a `pr_review_comment`'s `pr_review_id` belongs to the same `pull_request_id`, whereas the DB schema enforces `(repository_id, pull_request_id)` and `(repository_id, pr_review_id)` separately within the same repository (see Section 13).

---

## 5. Migration Revision

- **Revision ID:** `2bfe84f9ba2e` (`enforce_comment_relationship_integrity`)
- **Revises:** `00bbf24088fb`
- **File:** `backend/alembic/versions/2bfe84f9ba2e_enforce_comment_relationship_integrity.py`
- **Pre-Check Guard (`_verify_existing_comment_integrity`):** Queries `repository_comments` for any malformed parent-column shape, orphaned parent ID, or cross-repository parent mismatch **before** altering constraints. If any violating row exists, raises `RuntimeError` with counts and sample UUIDs without deleting or altering any record.
- **Upgrade Steps:**
  1. Creates composite unique constraints on parent tables (`uq_repository_commits_repo_id_id`, `uq_repository_issues_repo_id_id`, `uq_repository_pr_reviews_repo_id_id`, `uq_repository_prs_repo_id_id`).
  2. Drops legacy single-column parent FKs and creates the 4 composite `(repository_id, parent_id)` FKs with `ON DELETE CASCADE`.
  3. Drops `ck_repository_comments_commit_isolation` and creates `ck_repository_comments_parent_integrity`.
  4. Adds index `ix_repository_comments_pr_review_id` on `pr_review_id`.
- **Downgrade Steps:** Fully reversible (drops index, restores `ck_repository_comments_commit_isolation`, swaps composite FKs back to single-column FKs, and drops parent `(repository_id, id)` unique constraints).

---

## 6. SQLAlchemy Model Changes (`backend/app/models/artifacts.py`)

- Added `UniqueConstraint("repository_id", "id", ...)` to `RepositoryIssue`, `RepositoryPullRequest`, `RepositoryCommit`, and `RepositoryPullRequestReview`.
- Replaced `ck_repository_comments_commit_isolation` with `ck_repository_comments_parent_integrity` on `RepositoryComment`.
- Replaced single-column `ForeignKey(...)` definitions on `RepositoryComment.issue_id`, `pull_request_id`, `commit_id`, and `pr_review_id` with table-level composite `ForeignKeyConstraint` definitions (`fk_repository_comments_repo_issue`, `fk_repository_comments_repo_pr`, `fk_repository_comments_repo_commit`, `fk_repository_comments_repo_pr_review`).
- Added `Index("ix_repository_comments_pr_review_id", "pr_review_id")`.
- Configured explicit SQLAlchemy `relationship` attributes on `RepositoryComment` (`issue`, `pull_request`, `commit`, `pr_review`) with `primaryjoin`, `foreign_keys`, and `overlaps` verified with `configure_mappers()` under `-W error` (`MAPPERS_OK`).

---

## 7. Composite Foreign-Key Strategy

Composite foreign keys using PostgreSQL's default `MATCH SIMPLE` semantics were chosen over triggers or separate tables:
- Because `repository_comments.repository_id` is `NOT NULL` and a comment's inactive parent FK columns are enforced `NULL` by `ck_repository_comments_parent_integrity`:
  - When a parent FK column is `NULL` (e.g., `issue_id IS NULL` on a `commit_comment`), PostgreSQL `MATCH SIMPLE` skips that composite FK check cleanly.
  - When a parent FK column is `NOT NULL`, both columns in `(repository_id, parent_id)` are non-null, forcing PostgreSQL to verify `(repository_id, parent_id)` exists in the target parent's `UNIQUE (repository_id, id)` index.
- Cross-repository links are therefore impossible at the storage engine level, and parent deletions cleanly cascade via `ON DELETE CASCADE`.

---

## 8. Tests Added & Updated

- **New:** `backend/tests/test_comment_database_integrity.py` (3 comprehensive tests running against live Docker PostgreSQL inside rollback-isolated savepoints):
  1. `test_valid_comment_types_relationships_and_idempotent_upsert`: Tests valid `commit_comment`, `issue_comment`, and `pr_review_comment` persistence, deleted/null GitHub author fields, ORM relationships (`comment.commit`, `comment.issue`, `comment.pull_request`, `comment.pr_review`), idempotent `SyncArtifactRepository.upsert_comments` updates, and safe skipping of unresolved/PR-targeted `/issues/comments` items.
  2. `test_invalid_comment_parent_combinations_and_cross_repo_fk_rejected_by_postgres`: Issues direct SQL `INSERT` statements inside savepoints expecting PostgreSQL `IntegrityError` for missing required parents (4 cases), cross-type parent contamination (8 cases), unknown `comment_type`, and cross-repository parent references for all 4 parent tables (`commit_b`, `issue_b`, `pr_b`, `review_b` under `repo_a`).
  3. `test_composite_fk_cascade_delete_and_fail_closed_diagnostic_guard`: Verifies composite FK `ON DELETE CASCADE` deletes associated comments when `repository_commits`, `repository_issues`, or `repository_pr_reviews` parent rows are deleted.
- **Updated:** `backend/tests/test_extended_artifact_sync.py`: Updated `issue_comment` deleted-user fixture (`6002`) to reference `issues/10` (`seeded_issue.id`) and kept a PR-targeted `/issues/comments` fixture (`6003` -> `/issues/20`) verifying it is safely excluded rather than mislinked to `pull_request_id`.

---

## 9. Test Results

- **Full Backend Regression Suite (`backend/.venv/Scripts/python.exe -m pytest -v` against Docker PostgreSQL on port `5433`):**
  - **73 passed, 0 failed** (1 pre-existing Starlette `httpx` testclient deprecation warning) in **49.93s**.
  - All 3 tests in `tests/test_comment_database_integrity.py`, both tests in `tests/test_extended_artifact_sync.py`, `tests/test_extended_artifact_security.py`, and all auth/OAuth/discovery/sync/isolation regression tests passed.
- **Mapper Warning Check (`python -W error -c "... configure_mappers()"`):** **`MAPPERS_OK`** (0 warnings).

---

## 10. Migration Validation

- **Isolated Temporary Database Test (`ispa_migration_test_tmp` inside Docker PostgreSQL):**
  - Upgraded cleanly from empty schema -> `be409f9f12fb` -> `850ceab3c8b7` -> `bb2a9901b698` -> `64013c659224` -> `00bbf24088fb` -> `2bfe84f9ba2e` (`SCRATCH_UPGRADE_HEAD_OK`).
  - Downgraded cleanly `2bfe84f9ba2e` -> `00bbf24088fb` (`SCRATCH_DOWNGRADE_PREV_OK`).
  - Re-upgraded cleanly `00bbf24088fb` -> `2bfe84f9ba2e` (`SCRATCH_REUPGRADE_TARGET_OK`), then dropped temporary DB.
- **Live Docker Database (`software_intelligence_db`):**
  - `docker compose exec -T backend alembic upgrade head` succeeded (`00bbf24088fb -> 2bfe84f9ba2e`).
  - `docker compose exec -T backend alembic current` reported **`2bfe84f9ba2e (head)`**.
  - `docker compose exec -T backend alembic check` reported **`No new upgrade operations detected.`**

---

## 11. PostgreSQL Constraint Verification (`pg_constraint` & `pg_indexes`)

Verified directly against live Docker PostgreSQL catalog tables:
- **`repository_issues`:** `uq_repository_issues_repo_id_id` (`UNIQUE (repository_id, id)`)
- **`repository_pull_requests`:** `uq_repository_prs_repo_id_id` (`UNIQUE (repository_id, id)`)
- **`repository_commits`:** `uq_repository_commits_repo_id_id` (`UNIQUE (repository_id, id)`)
- **`repository_pr_reviews`:** `uq_repository_pr_reviews_repo_id_id` (`UNIQUE (repository_id, id)`)
- **`repository_comments` constraints:**
  - `ck_repository_comments_type`: `CHECK (((comment_type)::text = ANY ((ARRAY['issue_comment'::character varying, 'pr_review_comment'::character varying, 'commit_comment'::character varying])::text[])))`
  - `ck_repository_comments_parent_integrity`: `CHECK (((((comment_type)::text = 'commit_comment'::text) AND (commit_id IS NOT NULL) AND (issue_id IS NULL) AND (pull_request_id IS NULL) AND (pr_review_id IS NULL)) OR (((comment_type)::text = 'issue_comment'::text) AND (issue_id IS NOT NULL) AND (commit_id IS NULL) AND (pull_request_id IS NULL) AND (pr_review_id IS NULL)) OR (((comment_type)::text = 'pr_review_comment'::text) AND (pull_request_id IS NOT NULL) AND (pr_review_id IS NOT NULL) AND (commit_id IS NULL) AND (issue_id IS NULL))))`
  - `fk_repository_comments_repo_commit`: `FOREIGN KEY (repository_id, commit_id) REFERENCES repository_commits(repository_id, id) ON DELETE CASCADE`
  - `fk_repository_comments_repo_issue`: `FOREIGN KEY (repository_id, issue_id) REFERENCES repository_issues(repository_id, id) ON DELETE CASCADE`
  - `fk_repository_comments_repo_pr`: `FOREIGN KEY (repository_id, pull_request_id) REFERENCES repository_pull_requests(repository_id, id) ON DELETE CASCADE`
  - `fk_repository_comments_repo_pr_review`: `FOREIGN KEY (repository_id, pr_review_id) REFERENCES repository_pr_reviews(repository_id, id) ON DELETE CASCADE`
  - `repository_comments_repository_id_fkey`: `FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE`
  - `uq_repository_comments_repo_type_gh_id`: `UNIQUE (repository_id, comment_type, github_comment_id)`
- **`repository_comments` indexes:**
  - `ix_repository_comments_commit_id`, `ix_repository_comments_issue_id`, `ix_repository_comments_pr_id`, `ix_repository_comments_pr_review_id`, `ix_repository_comments_repo_type_created`, `repository_comments_pkey`, `uq_repository_comments_repo_type_gh_id`.
- **Docker Health:** All 6 containers (`ispa-backend`, `ispa-worker`, `ispa-postgres`, `ispa-frontend`, `ispa-neo4j`, `ispa-chromadb`) `(healthy)`; `GET /api/v1/health` -> `200` and `GET /api/v1/health/database` -> `200`.

---

## 12. Files Created and Modified

### Created
- `backend/alembic/versions/2bfe84f9ba2e_enforce_comment_relationship_integrity.py`
- `backend/tests/test_comment_database_integrity.py`
- `docs/reports/PHASE_3_5_1_COMMENT_DATABASE_INTEGRITY_CORRECTION_REPORT.md`

### Modified
- `backend/app/models/artifacts.py`
- `backend/app/repositories/sync_artifact_repository.py`
- `backend/tests/test_extended_artifact_sync.py`

---

## 13. Known Limitations

1. **Same-PR vs. Same-Repository for `(pull_request_id, pr_review_id)`:** Database composite FKs enforce that both `pull_request_id` and `pr_review_id` belong to `repository_comments.repository_id`. Matching that `pr_review_id` specifically belongs to `pull_request_id` (rather than another PR in the same repository) is enforced by `SyncArtifactRepository.upsert_comments` at sync time (`RepositoryPullRequestReview.pull_request_id == pull_request_id`), not via an additional 3-column FK `(repository_id, pull_request_id, pr_review_id)`.
2. **PR Conversation Comments in GitHub `/issues/comments`:** Because GitHub mixes general PR conversation comments into `/repos/{owner}/{repo}/issues/comments` and Phase 3.5.1 enforces `issue_comment -> issue_id IS NOT NULL` and `pull_request_id IS NULL` (while `repository_issues` strictly excludes pull requests), PR-targeted entries from `/issues/comments` are cleanly skipped during synchronization rather than persisted as `issue_comment` rows without an issue parent.
