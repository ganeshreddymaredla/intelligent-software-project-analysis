import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import App from '../App.jsx';

function jsonResponse(status, body) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    headers: { get: () => null },
    json: () => Promise.resolve(body),
  });
}

describe('Phase 3.5 Frontend Repository Hub & Extended Artifacts UI', () => {
  let fetchMock;
  const repoId = 'aaaaaaaa-e29b-41d4-a716-446655440001';
  const commitId = 'bbbbbbbb-e29b-41d4-a716-446655440002';
  const docId = 'cccccccc-e29b-41d4-a716-446655440003';

  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    delete window.__xssTriggered;
    fetchMock = vi.fn();
    globalThis.fetch = fetchMock;
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  function setupDetailFetchMock({ authorizeRepo = true } = {}) {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440099',
          name: 'Grace Hopper',
          email: 'grace@example.com',
          status: 'active',
          created_at: '2026-12-05T05:00:00Z',
        });
      }
      if (!authorizeRepo) {
        return jsonResponse(404, { detail: 'Repository not found.' });
      }
      if (url.endsWith(`/repositories/${repoId}/overview`)) {
        return jsonResponse(200, {
          repository: {
            id: repoId,
            github_repo_id: 7771,
            name: 'intel-hub',
            full_name: 'octo-org/intel-hub',
            description: 'Software intelligence repo',
            html_url: 'https://github.com/octo-org/intel-hub',
            owner_github_id: 42,
            owner_login: 'octo-org',
            owner_type: 'Organization',
            visibility: 'private',
            is_private: true,
            default_branch: 'main',
            language: 'Python',
            is_archived: false,
            is_disabled: false,
            is_fork: false,
            stargazers_count: 18,
            forks_count: 4,
            open_issues_count: 2,
            membership_status: 'active',
            connected_at: '2026-12-05T10:00:00Z',
            last_verified_at: '2026-12-05T10:00:00Z',
            last_metadata_refresh_at: '2026-12-05T10:00:00Z',
            sync_status: 'completed',
            last_synced_at: '2026-12-05T12:00:00Z',
            latest_sync_job: null,
          },
          artifact_counts: {
            branches: 3,
            labels: 4,
            milestones: 1,
            issues: 5,
            pull_requests: 2,
            commits: 9,
            pr_reviews: 3,
            comments: 6,
            releases: 2,
            documents: 2,
          },
          sync_status: {
            repository_id: repoId,
            sync_status: 'completed',
            last_successful_sync_at: '2026-12-05T12:00:00Z',
            active_job: null,
            latest_job: null,
            artifact_statuses: [
              { artifact_type: 'commits', status: 'completed', items_synced: 9 },
              { artifact_type: 'documents', status: 'completed', items_synced: 2 },
            ],
          },
        });
      }
      if (url.includes(`/repositories/${repoId}/commits/${commitId}`)) {
        return jsonResponse(200, {
          commit: {
            id: commitId,
            repository_id: repoId,
            sha: 'abc1234567890',
            message: 'feat: add commit explorer\n\nSafe details',
            message_summary: 'feat: add commit explorer',
            author_login: 'octo-dev',
            committed_at: '2026-12-05T11:30:00Z',
            html_url: 'https://github.com/octo-org/intel-hub/commit/abc1234567890',
            verification_verified: true,
            parent_shas: [],
            additions: 20,
            deletions: 2,
            total_changes: 22,
            files_count: 2,
          },
          files: [
            {
              id: 'file-1',
              file_path: 'src/explorer.jsx',
              filename: 'explorer.jsx',
              status: 'modified',
              additions: 20,
              deletions: 2,
              changes: 22,
              has_patch: true,
              patch: '@@ -1,2 +1,20 @@\n+export default function Explorer() {}',
            },
            {
              id: 'file-2',
              file_path: 'assets/chart.png',
              filename: 'chart.png',
              status: 'added',
              additions: 0,
              deletions: 0,
              changes: 0,
              has_patch: false,
              patch: null,
            },
          ],
        });
      }
      if (url.includes(`/repositories/${repoId}/commits`)) {
        return jsonResponse(200, {
          repository_id: repoId,
          commits: [
            {
              id: commitId,
              repository_id: repoId,
              sha: 'abc1234567890',
              message: 'feat: add commit explorer',
              message_summary: 'feat: add commit explorer',
              author_login: 'octo-dev',
              committed_at: '2026-12-05T11:30:00Z',
              html_url: 'https://github.com/octo-org/intel-hub/commit/abc1234567890',
              verification_verified: true,
              parent_shas: [],
              additions: 20,
              deletions: 2,
              total_changes: 22,
              files_count: 2,
            },
          ],
          total: 16,
          page: 1,
          per_page: 15,
          has_next: true,
        });
      }
      if (url.includes(`/repositories/${repoId}/reviews`)) {
        return jsonResponse(200, {
          repository_id: repoId,
          reviews: [
            {
              id: 'rev-1',
              repository_id: repoId,
              pull_request_id: 'pr-1',
              github_review_id: 901,
              reviewer_login: 'lead-reviewer',
              state: 'APPROVED',
              body: 'Approved cleanly.',
              html_url: 'https://github.com/octo-org/intel-hub/pull/1#rev',
              submitted_at: '2026-12-05T11:00:00Z',
              pull_request_number: 1,
              pull_request_title: 'Initial PR',
            },
          ],
          total: 1,
          page: 1,
          per_page: 15,
          has_next: false,
        });
      }
      if (url.includes(`/repositories/${repoId}/comments`)) {
        return jsonResponse(200, {
          repository_id: repoId,
          comments: [
            {
              id: 'com-1',
              repository_id: repoId,
              github_comment_id: 501,
              comment_type: 'commit_comment',
              author_login: null,
              body: '<script>window.__xssTriggered=1</script>Safe plain text comment',
              html_url: 'https://github.com/octo-org/intel-hub/commit/abc1234#c501',
              commit_id: commitId,
              commit_sha: 'abc1234567890',
              github_created_at: '2026-12-05T11:45:00Z',
            },
          ],
          total: 1,
          page: 1,
          per_page: 15,
          has_next: false,
        });
      }
      if (url.includes(`/repositories/${repoId}/releases`)) {
        return jsonResponse(200, {
          repository_id: repoId,
          releases: [
            {
              id: 'rel-1',
              repository_id: repoId,
              github_release_id: 301,
              tag_name: 'v2.0.0-beta',
              name: 'Version 2 Beta',
              body: 'Beta release notes',
              is_draft: false,
              is_prerelease: true,
              author_login: 'release-bot',
              html_url: 'https://github.com/octo-org/intel-hub/releases/v2.0.0-beta',
              published_at: '2026-12-05T09:00:00Z',
            },
          ],
          total: 1,
          page: 1,
          per_page: 10,
          has_next: false,
        });
      }
      if (url.includes(`/repositories/${repoId}/documents/${docId}`)) {
        return jsonResponse(200, {
          id: docId,
          repository_id: repoId,
          document_path: 'README.md',
          filename: 'README.md',
          file_extension: '.md',
          doc_type: 'readme',
          blob_sha: 'bsha',
          branch_name: 'main',
          html_url: 'https://github.com/octo-org/intel-hub/blob/main/README.md',
          content_hash: 'h',
          file_size: 128,
          last_fetched_at: '2026-12-05T12:00:00Z',
          updated_at: '2026-12-05T12:00:00Z',
          content_text: '# Readme\n<img src=x onerror="window.__xssTriggered=1">',
        });
      }
      if (url.includes(`/repositories/${repoId}/documents`)) {
        return jsonResponse(200, {
          repository_id: repoId,
          documents: [
            {
              id: docId,
              repository_id: repoId,
              document_path: 'README.md',
              filename: 'README.md',
              file_extension: '.md',
              doc_type: 'readme',
              blob_sha: 'bsha',
              branch_name: 'main',
              html_url: 'https://github.com/octo-org/intel-hub/blob/main/README.md',
              content_hash: 'h',
              file_size: 128,
              last_fetched_at: '2026-12-05T12:00:00Z',
              updated_at: '2026-12-05T12:00:00Z',
            },
          ],
          total: 1,
          page: 1,
          per_page: 20,
          has_next: false,
        });
      }
      if (url.includes(`/repositories/${repoId}/issues`)) {
        return jsonResponse(200, { repository_id: repoId, issues: [], total: 0, page: 1, per_page: 10, has_next: false });
      }
      return jsonResponse(404, {});
    });
  }

  it('renders Repository Detail overview counts, explores commits/files, reviews, comments, releases, and safely previews documents without XSS', async () => {
    setupDetailFetchMock({ authorizeRepo: true });

    const { container } = render(
      <MemoryRouter initialEntries={[`/repositories/${repoId}`]}>
        <App />
      </MemoryRouter>
    );

    expect(
      await screen.findByRole('heading', { name: /octo-org\/intel-hub/i }, { timeout: 5000 })
    ).toBeTruthy();
    expect(screen.getByText('9')).toBeTruthy(); // commit count

    // Explore Commits tab & commit changed files + omitted patch notice + pagination
    fireEvent.click(screen.getByRole('button', { name: 'Commits' }));
    expect(
      await screen.findByText(/feat: add commit explorer/i, {}, { timeout: 4000 })
    ).toBeTruthy();
    expect(screen.getByText('abc1234')).toBeTruthy();
    expect(screen.getByRole('button', { name: /^next$/i })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /inspect files/i }));
    expect(await screen.findByText('src/explorer.jsx', {}, { timeout: 4000 })).toBeTruthy();
    expect(screen.getByText(/patch omitted/i)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /show patch/i }));
    expect(screen.getByText(/export default function Explorer/i)).toBeTruthy();

    // Reviews tab
    fireEvent.click(screen.getByRole('button', { name: 'Reviews' }));
    expect(await screen.findByText('APPROVED', {}, { timeout: 4000 })).toBeTruthy();
    expect(screen.getByText('Approved cleanly.')).toBeTruthy();

    // Comments tab (ensures script tag is escaped as text & deleted author handled)
    fireEvent.click(screen.getByRole('button', { name: 'Comments' }));
    expect(await screen.findByText(/safe plain text comment/i, {}, { timeout: 4000 })).toBeTruthy();
    expect(screen.getByText('Deleted user')).toBeTruthy();
    expect(container.querySelector('script')).toBeNull();

    // Releases tab
    fireEvent.click(screen.getByRole('button', { name: 'Releases' }));
    expect(await screen.findByText('Version 2 Beta', {}, { timeout: 4000 })).toBeTruthy();
    expect(screen.getByText('Pre-release')).toBeTruthy();

    // Documentation tab & safe preview (never renders executable img tag)
    fireEvent.click(screen.getByRole('button', { name: 'Documentation' }));
    expect(await screen.findByText('README.md', {}, { timeout: 4000 })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /preview text/i }));
    expect(await screen.findByText(/# Readme/i, {}, { timeout: 4000 })).toBeTruthy();
    expect(container.querySelector('img[src="x"]')).toBeNull();
    expect(window.__xssTriggered).toBeUndefined();

    // Empty state on Issues tab
    fireEvent.click(screen.getByRole('button', { name: 'Issues' }));
    expect(
      await screen.findByText(/no synchronized issues found/i, {}, { timeout: 4000 })
    ).toBeTruthy();
  });

  it('displays authorization error cleanly when repository overview returns 404', async () => {
    setupDetailFetchMock({ authorizeRepo: false });

    render(
      <MemoryRouter initialEntries={[`/repositories/${repoId}`]}>
        <App />
      </MemoryRouter>
    );

    expect(
      await screen.findByText(/repository not found\./i, {}, { timeout: 4000 })
    ).toBeTruthy();
    expect(screen.getByRole('link', { name: /back to repositories/i })).toBeTruthy();
  });
});
