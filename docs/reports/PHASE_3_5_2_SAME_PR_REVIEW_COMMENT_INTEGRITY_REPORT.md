# Phase 3.5.2 — Enforce Same Pull Request Review-Comment Relationship Report

**Project:** Intelligent Software Project Analysis & Decision Support System (ISPA)  
**Phase:** 3.5.2 — Enforce Same Pull Request Review-Comment Relationship  
**Status:** Completed and Verified  
**Author:** Antigravity Agent  
**Date:** 2026-12-05

---

## 1. Initial Schema Inspection

Before making any modifications, the Phase 3.5.1 implementation report, `backend/app/models/artifacts.py` (`RepositoryComment`, `RepositoryPullRequest`, `RepositoryPullRequestReview`), migration `2bfe84f9ba2e_enforce_comment_relationship_integrity.py`, `SyncArtifactRepository.upsert_comments`, `backend/tests/test_comment_database_integrity.py`, Alembic history/current revision, and live Docker PostgreSQL `pg_constraint`/`pg_indexes` catalogs were inspected.

Verified baseline facts:
- Live Alembic revision was `2bfe84f9ba2e (head)` (`enforce_comment_relationship_integrity`).
- `repository_comments` preserves the established column name `pr_review_id`.
- `SyncArtifactRepository.upsert_comments` already queried `RepositoryPullRequestReview` scoped by both `repository_id` and `pull_request_id`, skipping unresolved or mismatched items at sync time.

---

## 2. Existing Constraint Findings

PostgreSQL catalog inspection prior to Phase 3.5.2 confirmed:
- **`repository_pr_reviews`** exposed `uq_repository_pr_reviews_repo_gh_id` (`(repository_id, github_review_id)`) and `uq_repository_pr_reviews_repo_id_id` (`(repository_id, id)`), but had **no** unique constraint or index covering `(repository_id, pull_request_id, id)`.
- **`repository_comments`** enforced `fk_repository_comments_repo_pr` (`(repository_id, pull_request_id) -> repository_pull_requests(repository_id, id)`) and `fk_repository_comments_repo_pr_review` (`(repository_id, pr_review_id) -> repository_pr_reviews(repository_id, id)`), which guaranteed both references belonged to the same repository, **but allowed** a `pr_review_comment` in Repository A to reference Pull Request A alongside a review belonging to Pull Request B in Repository A.

---

## 3. Invalid Relationship Data Findings

Direct inspection of live Docker PostgreSQL (`software_intelligence_db` on port `5433`) verified:
- `repository_comments` row count: **`0`**.
- Mismatched `(repository_id, pull_request_id, pr_review_id)` rows joined against `repository_pr_reviews`: **`0`** (`[]`).
- No existing data required modification, repair, or deletion.

---

## 4. Parent Unique Constraint Details

- **Table:** `repository_pr_reviews`
- **Constraint Name:** `uq_repository_pr_reviews_repo_pr_id_id`
- **Definition:** `UNIQUE (repository_id, pull_request_id, id)`
- **Backing Index:** `uq_repository_pr_reviews_repo_pr_id_id` (`CREATE UNIQUE INDEX uq_repository_pr_reviews_repo_pr_id_id ON public.repository_pr_reviews USING btree (repository_id, pull_request_id, id)`)
- Confirmed no equivalent 3-column unique constraint existed prior to creation; the migration checks `inspector.get_unique_constraints('repository_pr_reviews')` before creation.

---

## 5. Composite Foreign-Key Details

- **Table:** `repository_comments`
- **Constraint Name:** `fk_repository_comments_repo_pr_review_exact`
- **Columns:** `(repository_id, pull_request_id, pr_review_id)`
- **References:** `repository_pr_reviews (repository_id, pull_request_id, id)`
- **Referential Action:** `ON DELETE CASCADE`
- **PostgreSQL Enforcement (`MATCH SIMPLE`):**
  - For `issue_comment` and `commit_comment`, `ck_repository_comments_parent_integrity` enforces `pull_request_id IS NULL AND pr_review_id IS NULL`, so PostgreSQL `MATCH SIMPLE` skips `fk_repository_comments_repo_pr_review_exact`.
  - For `pr_review_comment`, `ck_repository_comments_parent_integrity` requires both `pull_request_id IS NOT NULL` and `pr_review_id IS NOT NULL` (and `repository_id` is `NOT NULL`), so PostgreSQL strictly requires `(repository_id, pull_request_id, pr_review_id)` to match an exact row in `repository_pr_reviews(repository_id, pull_request_id, id)`.
- **Preserved Constraints:** All Phase 3.5.1 constraints remain active and unweakened (`ck_repository_comments_type`, `ck_repository_comments_parent_integrity`, `fk_repository_comments_repo_pr`, `fk_repository_comments_repo_pr_review`, `fk_repository_comments_repo_commit`, `fk_repository_comments_repo_issue`).

---

## 6. Migration Revision

- **Revision ID:** `c597d25e51c1` (`enforce_same_pr_review_comment_fk`)
- **Revises:** `2bfe84f9ba2e`
- **File:** `backend/alembic/versions/c597d25e51c1_enforce_same_pr_review_comment_fk.py`
- **Pre-Check Guard (`_verify_same_pr_review_comment_integrity`):** Queries `repository_comments LEFT JOIN repository_pr_reviews` for any row where `pr_review_id IS NOT NULL` and `(r.id IS NULL OR rc.repository_id IS DISTINCT FROM r.repository_id OR rc.pull_request_id IS DISTINCT FROM r.pull_request_id)`. Aborts with `RuntimeError` reporting affected comment IDs without altering or deleting records.
- **Upgrade Order:** Checks/creates `uq_repository_pr_reviews_repo_pr_id_id` first, then creates `fk_repository_comments_repo_pr_review_exact` (`ON DELETE CASCADE`).
- **Downgrade Order:** Drops `fk_repository_comments_repo_pr_review_exact` first, then drops `uq_repository_pr_reviews_repo_pr_id_id`.

---

## 7. SQLAlchemy Model Changes (`backend/app/models/artifacts.py`)

- Added `UniqueConstraint("repository_id", "pull_request_id", "id", name="uq_repository_pr_reviews_repo_pr_id_id")` to `RepositoryPullRequestReview.__table_args__`.
- Added `ForeignKeyConstraint(["repository_id", "pull_request_id", "pr_review_id"], ["repository_pr_reviews.repository_id", "repository_pr_reviews.pull_request_id", "repository_pr_reviews.id"], name="fk_repository_comments_repo_pr_review_exact", ondelete="CASCADE")` to `RepositoryComment.__table_args__`.
- Preserved `pr_review_id` naming and all existing ORM relationships (`RepositoryComment.issue`, `pull_request`, `commit`, `pr_review`).
- Verified `sqlalchemy.orm.configure_mappers()` under `-W error` returns **`MAPPERS_OK`** with zero warnings.

---

## 8. Application-Level Validation Findings

Inspected `SyncArtifactRepository.upsert_comments` (`backend/app/repositories/sync_artifact_repository.py`):
- For `pr_review_comment`, requires `pull_request_id is not None` and queries `RepositoryPullRequestReview` filtering both `RepositoryPullRequestReview.repository_id == repository_id` and `RepositoryPullRequestReview.pull_request_id == pull_request_id`.
- Any DTO whose `pr_review_github_id` belongs to a different PR or repository is absent from `review_map` and safely skipped before `INSERT`.
- **Database vs. Application Boundary:** `upsert_comments` acts as an application-layer safeguard for sync pipelines so unrelated/unsynced reviews do not abort valid batches, while PostgreSQL `fk_repository_comments_repo_pr_review_exact` guarantees no ORM insert, bulk statement, or direct SQL write can persist a mismatched review-to-PR association.

---

## 9. Tests Added & Results

- **Added in `backend/tests/test_comment_database_integrity.py`:**
  - `test_same_pr_review_comment_exact_fk_enforced_by_postgres`:
    - **Valid case:** Seeds Repository A with PR A and PR A2; inserts `pr_review_comment` referencing PR A and Review A (on PR A) -> succeeds and ORM `.pull_request` / `.pr_review` load cleanly.
    - **Invalid case 1 (Different PR in same repository):** Raw SQL `INSERT` into `repository_comments` in Repository A referencing PR A (`pr_a.id`) and Review A2 (belonging to PR A2) -> PostgreSQL raises `IntegrityError` naming `fk_repository_comments_repo_pr_review_exact`.
    - **Invalid case 2 (Different repository):** Comment in Repo A referencing Review B in Repo B -> PostgreSQL `IntegrityError`.
    - **Invalid case 3 (Missing parent):** `pr_review_comment` without `pr_review_id` -> PostgreSQL `IntegrityError`.
    - **Application-level check:** `SyncArtifactRepository.upsert_comments` for PR A safely skips a `pr_review_comment` DTO referencing PR A2's `github_review_id` (`written == 0`).
- **Full Backend Regression Suite (`backend/.venv/Scripts/python.exe -m pytest -v` against Docker PostgreSQL on `5433`):**
  - **74 passed, 0 failed** (1 pre-existing Starlette `httpx` testclient deprecation warning) in **80.34s**.
  - Covers all 4 tests in `test_comment_database_integrity.py`, both tests in `test_extended_artifact_sync.py`, `test_extended_artifact_security.py`, and all auth/OAuth/discovery/sync/isolation suites.

---

## 10. Migration Upgrade & Downgrade Results

- **Isolated Temporary Database Validation (`ispa_migration_test_352` inside Docker PostgreSQL):**
  - `upgrade head` (`be409f9f12fb -> ... -> 2bfe84f9ba2e -> c597d25e51c1`): `SCRATCH_352_UPGRADE_HEAD_OK`.
  - `downgrade 2bfe84f9ba2e`: `SCRATCH_352_DOWNGRADE_PREV_OK`.
  - Fail-closed guard test at `2bfe84f9ba2e`: Inserted a same-repo mismatched `(pr_a, review_on_pr_b)` comment, attempted `upgrade c597d25e51c1`, verified `RuntimeError` aborted cleanly citing exact `comment_id` (`SCRATCH_352_FAIL_CLOSED_GUARD_OK`), then removed test row and re-upgraded (`SCRATCH_352_REUPGRADE_TARGET_OK`). Temporary database was dropped.
- **Live Docker Database (`software_intelligence_db`):**
  - `docker compose exec -T backend alembic upgrade head` succeeded (`2bfe84f9ba2e -> c597d25e51c1`).
  - `docker compose exec -T backend alembic current`: **`c597d25e51c1 (head)`**.
  - `docker compose exec -T backend alembic check`: **`No new upgrade operations detected.`**

---

## 11. PostgreSQL Catalog Verification

Directly queried `pg_constraint` and `pg_indexes` on live Docker PostgreSQL:
- **`repository_pr_reviews`:**
  - `uq_repository_pr_reviews_repo_pr_id_id` (`u`): `UNIQUE (repository_id, pull_request_id, id)`
  - Preserved `uq_repository_pr_reviews_repo_gh_id` and `uq_repository_pr_reviews_repo_id_id`
- **`repository_comments`:**
  - `fk_repository_comments_repo_pr_review_exact` (`f`): `FOREIGN KEY (repository_id, pull_request_id, pr_review_id) REFERENCES repository_pr_reviews(repository_id, pull_request_id, id) ON DELETE CASCADE`
  - Preserved `ck_repository_comments_type`, `ck_repository_comments_parent_integrity`, `fk_repository_comments_repo_commit`, `fk_repository_comments_repo_issue`, `fk_repository_comments_repo_pr`, `fk_repository_comments_repo_pr_review`, `repository_comments_repository_id_fkey`, `uq_repository_comments_repo_type_gh_id`
- **Docker Health:** All 6 containers (`ispa-backend`, `ispa-worker`, `ispa-postgres`, `ispa-frontend`, `ispa-neo4j`, `ispa-chromadb`) `(healthy)`; `GET /api/v1/health` -> `200`, `GET /api/v1/health/database` -> `200`.

---

## 12. Files Created and Modified

### Created
- `backend/alembic/versions/c597d25e51c1_enforce_same_pr_review_comment_fk.py`
- `docs/reports/PHASE_3_5_2_SAME_PR_REVIEW_COMMENT_INTEGRITY_REPORT.md`

### Modified
- `backend/app/models/artifacts.py`
- `backend/tests/test_comment_database_integrity.py`

---

## 13. Known Limitations

1. **Redundant Parent Unique/FK Retention by Design:** Both `uq_repository_pr_reviews_repo_id_id` (`fk_repository_comments_repo_pr_review`) and `uq_repository_pr_reviews_repo_pr_id_id` (`fk_repository_comments_repo_pr_review_exact`) are intentionally retained as required by Phase 3.5.2 Section 3C for backward compatibility with Phase 3.5.1 constraints, adding one extra btree unique index maintenance cost on `repository_pr_reviews` writes.
2. **Sync Ordering Dependency:** GitHub PR review comments (`_sync_pr_review_comments_scope`) depend on PR reviews having been synchronized beforehand (`_sync_pr_reviews`) so `pr_review_id` exists in `repository_pr_reviews` for the exact `(repository_id, pull_request_id)`.
