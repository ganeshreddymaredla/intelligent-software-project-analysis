import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import App from '../App.jsx';

function jsonResponse(status, body, headers = {}) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    headers: {
      get: (name) => {
        const match = Object.keys(headers).find(
          (k) => k.toLowerCase() === name.toLowerCase()
        );
        return match ? headers[match] : null;
      },
    },
    json: () => Promise.resolve(body),
  });
}

describe('Phase 3.4 Frontend Repository Synchronization UI', () => {
  let fetchMock;

  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    fetchMock = vi.fn();
    globalThis.fetch = fetchMock;
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('triggers background sync, blocks duplicate active clicks, displays progress, and inspects job history', async () => {
    const repoId = '77777777-e29b-41d4-a716-446655440001';
    const jobId = '88888888-e29b-41d4-a716-446655440002';
    let syncPostCalls = 0;
    let currentJob = null;

    fetchMock.mockImplementation((url, opts) => {
      const method = (opts?.method || 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440090',
          name: 'Linus Torvalds',
          email: 'linus@example.com',
          status: 'active',
          created_at: '2026-12-05T05:00:00Z',
        });
      }
      if (url.endsWith('/auth/csrf')) {
        return jsonResponse(200, { csrf_token: 'csrf-sync-token' });
      }
      if (url.endsWith('/integrations/github/status')) {
        return jsonResponse(200, {
          connected: true,
          status: 'active',
          reauthorization_required: false,
          account: {
            github_user_id: 2020,
            login: 'linus-gh',
            html_url: 'https://github.com/linus-gh',
            account_type: 'User',
          },
        });
      }
      if (url.endsWith('/integrations/github/installations')) {
        return jsonResponse(200, {
          installed: true,
          installations: [
            {
              github_installation_id: 5050,
              github_account_id: 2020,
              account_login: 'linus-gh',
              account_type: 'User',
              repository_selection: 'selected',
              status: 'active',
              permissions: { metadata: 'read' },
            },
          ],
          total_count: 1,
          install_url: 'https://github.com/apps/ispa/installations/new',
        });
      }
      if (url.includes('/integrations/github/installations/5050/repositories')) {
        return jsonResponse(200, {
          installation: {
            github_installation_id: 5050,
            github_account_id: 2020,
            account_login: 'linus-gh',
            account_type: 'User',
            repository_selection: 'selected',
            status: 'active',
            permissions: { metadata: 'read' },
            repository_count: 1,
          },
          repositories: [
            {
              github_repo_id: 123456,
              name: 'kernel-analyzer',
              full_name: 'linus-gh/kernel-analyzer',
              description: 'Analysis project',
              html_url: 'https://github.com/linus-gh/kernel-analyzer',
              owner_github_id: 2020,
              owner_login: 'linus-gh',
              owner_type: 'User',
              visibility: 'private',
              is_private: true,
              default_branch: 'main',
              language: 'Python',
              is_archived: false,
              is_disabled: false,
              is_fork: false,
              already_connected: true,
              connected_repository_id: repoId,
            },
          ],
          total_count: 1,
          page: 1,
          per_page: 30,
          has_next: false,
        });
      }
      if (url.endsWith('/repositories') && method === 'GET') {
        return jsonResponse(200, {
          repositories: [
            {
              id: repoId,
              github_repo_id: 123456,
              name: 'kernel-analyzer',
              full_name: 'linus-gh/kernel-analyzer',
              description: 'Analysis project',
              html_url: 'https://github.com/linus-gh/kernel-analyzer',
              owner_github_id: 2020,
              owner_login: 'linus-gh',
              owner_type: 'User',
              visibility: 'private',
              is_private: true,
              default_branch: 'main',
              language: 'Python',
              is_archived: false,
              is_disabled: false,
              is_fork: false,
              stargazers_count: 10,
              forks_count: 2,
              open_issues_count: 3,
              membership_status: 'active',
              connected_at: '2026-12-05T10:00:00Z',
              last_verified_at: '2026-12-05T10:00:00Z',
              last_metadata_refresh_at: '2026-12-05T10:00:00Z',
              sync_status: 'idle',
              last_synced_at: null,
              latest_sync_job: null,
            },
          ],
          total: 1,
        });
      }
      if (url.endsWith(`/repositories/${repoId}/sync`) && method === 'POST') {
        syncPostCalls += 1;
        expect(opts.headers['X-CSRF-Token']).toBe('csrf-sync-token');
        currentJob = {
          id: jobId,
          repository_id: repoId,
          job_type: 'manual',
          status: 'running',
          requested_artifacts: ['metadata', 'branches', 'labels', 'milestones', 'issues', 'pull_requests'],
          current_stage: 'issues',
          stages_total: 6,
          stages_completed: 4,
          progress_percent: 66,
          items_processed: 19,
          history_window_days: 90,
          history_max_records: 500,
          retry_count: 0,
          max_retries: 3,
          created_at: '2026-12-05T12:00:00Z',
          updated_at: '2026-12-05T12:01:00Z',
        };
        return jsonResponse(202, currentJob);
      }
      if (url.endsWith(`/repositories/${repoId}/sync/status`)) {
        return jsonResponse(200, {
          repository_id: repoId,
          sync_status: currentJob ? currentJob.status : 'idle',
          last_successful_sync_at: '2026-12-05T12:02:00Z',
          active_job: currentJob,
          latest_job: currentJob,
          artifact_statuses: [
            { artifact_type: 'metadata', status: 'completed', items_synced: 1 },
            { artifact_type: 'branches', status: 'completed', items_synced: 4 },
            { artifact_type: 'issues', status: 'running', items_synced: 14 },
          ],
        });
      }
      if (url.includes(`/repositories/${repoId}/sync/jobs`)) {
        return jsonResponse(200, {
          repository_id: repoId,
          jobs: currentJob ? [currentJob] : [],
          total: currentJob ? 1 : 0,
          page: 1,
          per_page: 10,
          has_next: false,
        });
      }
      return jsonResponse(404, {});
    });

    render(
      <MemoryRouter initialEntries={['/repositories']}>
        <App />
      </MemoryRouter>
    );

    const syncBtn = await screen.findByRole(
      'button',
      { name: /sync linus-gh\/kernel-analyzer/i },
      { timeout: 5000 }
    );
    expect(screen.getByText(/not synced/i)).toBeTruthy();

    fireEvent.click(syncBtn);

    expect(
      await screen.findByText(/synchronization job queued for linus-gh\/kernel-analyzer/i, {}, { timeout: 5000 })
    ).toBeTruthy();
    expect(screen.getByText(/stage: issues/i)).toBeTruthy();
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('66');

    // Sync button is disabled while active so repeated clicks do not submit duplicate jobs.
    const activeBtn = screen.getByRole('button', { name: /sync linus-gh\/kernel-analyzer/i });
    expect(activeBtn.disabled).toBe(true);
    fireEvent.click(activeBtn);
    await waitFor(() => expect(syncPostCalls).toBe(1));

    // Open Sync History to inspect per-artifact breakdown & jobs.
    fireEvent.click(screen.getByRole('button', { name: /sync history/i }));
    expect(
      await screen.findByText(/synchronization details & recent jobs/i, {}, { timeout: 5000 })
    ).toBeTruthy();
    expect(screen.getByText(/^4 items$/i)).toBeTruthy();
    expect(screen.getByText(/manual sync/i)).toBeTruthy();
  });

  it('displays useful error state when synchronization fails', async () => {
    const repoId = '77777777-e29b-41d4-a716-446655440009';

    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440091',
          name: 'Margaret Hamilton',
          email: 'margaret@example.com',
          status: 'active',
          created_at: '2026-12-05T05:00:00Z',
        });
      }
      if (url.endsWith('/integrations/github/status')) {
        return jsonResponse(200, { connected: false, status: 'disconnected', reauthorization_required: false });
      }
      if (url.endsWith('/repositories')) {
        return jsonResponse(200, {
          repositories: [
            {
              id: repoId,
              github_repo_id: 987654,
              name: 'apollo-guidance',
              full_name: 'nasa/apollo-guidance',
              html_url: 'https://github.com/nasa/apollo-guidance',
              owner_github_id: 3030,
              owner_login: 'nasa',
              owner_type: 'Organization',
              visibility: 'public',
              is_private: false,
              default_branch: 'main',
              is_archived: false,
              is_disabled: false,
              is_fork: false,
              stargazers_count: 100,
              forks_count: 10,
              open_issues_count: 0,
              membership_status: 'active',
              connected_at: '2026-12-05T10:00:00Z',
              last_verified_at: '2026-12-05T10:00:00Z',
              last_metadata_refresh_at: '2026-12-05T10:00:00Z',
              sync_status: 'failed',
              last_synced_at: null,
              latest_sync_job: {
                id: '99999999-e29b-41d4-a716-446655440009',
                repository_id: repoId,
                job_type: 'manual',
                status: 'failed',
                requested_artifacts: ['metadata'],
                stages_total: 1,
                stages_completed: 0,
                progress_percent: 0,
                items_processed: 0,
                history_window_days: 90,
                history_max_records: 500,
                retry_count: 2,
                max_retries: 2,
                error_code: 'PERMISSION_DENIED',
                error_summary: 'GitHub denied access to the requested repository artifacts.',
                created_at: '2026-12-05T12:00:00Z',
                updated_at: '2026-12-05T12:01:00Z',
              },
            },
          ],
          total: 1,
        });
      }
      return jsonResponse(404, {});
    });

    render(
      <MemoryRouter initialEntries={['/repositories']}>
        <App />
      </MemoryRouter>
    );

    expect(
      await screen.findByText(/github denied access to the requested repository artifacts/i, {}, { timeout: 5000 })
    ).toBeTruthy();
    expect(screen.getByText(/synchronization failed:/i)).toBeTruthy();
  });
});
