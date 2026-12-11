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

describe('Phase 3.3 Frontend Repository Discovery & Management UI', () => {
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

  it('shows installation-required empty state when GitHub user has zero installations', async () => {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440020',
          name: 'Ada Lovelace',
          email: 'ada@example.com',
          status: 'active',
          created_at: '2026-12-05T05:00:00Z',
        });
      }
      if (url.endsWith('/integrations/github/status')) {
        return jsonResponse(200, {
          connected: true,
          status: 'active',
          reauthorization_required: false,
          account: {
            github_user_id: 1001,
            login: 'ada-gh',
            html_url: 'https://github.com/ada-gh',
            account_type: 'User',
          },
        });
      }
      if (url.endsWith('/integrations/github/installations')) {
        return jsonResponse(200, {
          installed: false,
          installations: [],
          total_count: 0,
          install_url: 'https://github.com/apps/ispa-app/installations/new',
        });
      }
      if (url.endsWith('/repositories')) {
        return jsonResponse(200, { repositories: [], total: 0 });
      }
      return jsonResponse(404, {});
    });

    render(
      <MemoryRouter initialEntries={['/repositories']}>
        <App />
      </MemoryRouter>
    );

    expect(
      await screen.findByText(/github app installation required/i, {}, { timeout: 4000 })
    ).toBeTruthy();
    expect(screen.getByRole('link', { name: /install github app/i }).getAttribute('href')).toBe(
      'https://github.com/apps/ispa-app/installations/new'
    );
    expect(screen.getByText(/no repositories connected yet/i)).toBeTruthy();
  });

  it('discovers installation repositories, connects selection, and disconnects repository cleanly', async () => {
    let connectedRepos = [];

    fetchMock.mockImplementation((url, opts) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440021',
          name: 'Grace Hopper',
          email: 'grace@example.com',
          status: 'active',
          created_at: '2026-12-05T05:00:00Z',
        });
      }
      if (url.endsWith('/auth/csrf')) {
        return jsonResponse(200, { csrf_token: 'csrf-repo-token' });
      }
      if (url.endsWith('/integrations/github/status')) {
        return jsonResponse(200, {
          connected: true,
          status: 'active',
          reauthorization_required: false,
          account: {
            github_user_id: 1002,
            login: 'grace-gh',
            html_url: 'https://github.com/grace-gh',
            account_type: 'User',
          },
        });
      }
      if (url.endsWith('/integrations/github/installations')) {
        return jsonResponse(200, {
          installed: true,
          total_count: 1,
          install_url: 'https://github.com/apps/ispa-app/installations/new',
          installations: [
            {
              github_installation_id: 9001,
              github_account_id: 1002,
              account_login: 'grace-org',
              account_type: 'Organization',
              repository_selection: 'selected',
              status: 'active',
              permissions: { metadata: 'read' },
            },
          ],
        });
      }
      if (url.includes('/integrations/github/installations/9001/repositories')) {
        const connectedSet = new Set(connectedRepos.map((r) => r.github_repo_id));
        return jsonResponse(200, {
          installation: {
            github_installation_id: 9001,
            github_account_id: 1002,
            account_login: 'grace-org',
            account_type: 'Organization',
            repository_selection: 'selected',
            status: 'active',
            permissions: { metadata: 'read' },
            repository_count: 2,
          },
          total_count: 2,
          page: 1,
          per_page: 30,
          has_next: false,
          repositories: [
            {
              github_repo_id: 701,
              name: 'compiler-core',
              full_name: 'grace-org/compiler-core',
              description: 'Core compiler engine',
              html_url: 'https://github.com/grace-org/compiler-core',
              owner_github_id: 1002,
              owner_login: 'grace-org',
              owner_type: 'Organization',
              visibility: 'private',
              is_private: true,
              default_branch: 'main',
              language: 'Python',
              is_archived: false,
              is_disabled: false,
              is_fork: false,
              already_connected: connectedSet.has(701),
              connected_repository_id: connectedSet.has(701) ? 'uuid-repo-701' : null,
            },
            {
              github_repo_id: 702,
              name: 'docs-archive',
              full_name: 'grace-org/docs-archive',
              description: 'Old reference docs',
              html_url: 'https://github.com/grace-org/docs-archive',
              owner_github_id: 1002,
              owner_login: 'grace-org',
              owner_type: 'Organization',
              visibility: 'public',
              is_private: false,
              default_branch: 'main',
              language: 'Markdown',
              is_archived: true,
              is_disabled: false,
              is_fork: false,
              already_connected: connectedSet.has(702),
              connected_repository_id: null,
            },
          ],
        });
      }
      if (url.endsWith('/repositories/connect')) {
        expect(opts.method).toBe('POST');
        expect(opts.headers['X-CSRF-Token']).toBe('csrf-repo-token');
        const body = JSON.parse(opts.body);
        expect(body).toEqual({
          github_installation_id: 9001,
          github_repo_ids: [701],
        });
        connectedRepos = [
          {
            id: 'uuid-repo-701',
            github_repo_id: 701,
            name: 'compiler-core',
            full_name: 'grace-org/compiler-core',
            description: 'Core compiler engine',
            html_url: 'https://github.com/grace-org/compiler-core',
            owner_github_id: 1002,
            owner_login: 'grace-org',
            owner_type: 'Organization',
            visibility: 'private',
            is_private: true,
            default_branch: 'main',
            language: 'Python',
            is_archived: false,
            is_disabled: false,
            is_fork: false,
            stargazers_count: 5,
            forks_count: 1,
            open_issues_count: 2,
            membership_status: 'active',
            connected_at: '2026-12-05T05:30:00Z',
            last_verified_at: '2026-12-05T05:30:00Z',
            last_metadata_refresh_at: '2026-12-05T05:30:00Z',
          },
        ];
        return jsonResponse(201, {
          connected_count: 1,
          already_connected_count: 0,
          repositories: connectedRepos,
        });
      }
      if (url.endsWith('/repositories')) {
        return jsonResponse(200, {
          repositories: connectedRepos,
          total: connectedRepos.length,
        });
      }
      if (url.endsWith('/repositories/uuid-repo-701/disconnect')) {
        expect(opts.method).toBe('DELETE');
        expect(opts.headers['X-CSRF-Token']).toBe('csrf-repo-token');
        connectedRepos = [];
        return jsonResponse(200, {
          message: 'Repository disconnected successfully.',
          repository_id: 'uuid-repo-701',
          status: 'disconnected',
          disconnected_at: '2026-12-05T05:35:00Z',
        });
      }
      return jsonResponse(404, {});
    });

    render(
      <MemoryRouter initialEntries={['/repositories']}>
        <App />
      </MemoryRouter>
    );

    // Installation & discovered repositories loaded
    expect(await screen.findByText('grace-org', {}, { timeout: 4000 })).toBeTruthy();
    expect(
      await screen.findByText('grace-org/compiler-core', {}, { timeout: 4000 })
    ).toBeTruthy();
    expect(screen.getByText('grace-org/docs-archive')).toBeTruthy();
    expect(screen.getByText('Archived')).toBeTruthy();

    // Filter works
    fireEvent.change(screen.getByLabelText(/filter discovered repositories/i), {
      target: { value: 'compiler' },
    });
    expect(screen.queryByText('grace-org/docs-archive')).toBeNull();

    // Select & Connect Selected
    fireEvent.click(screen.getByLabelText('Select grace-org/compiler-core'));
    expect(screen.getByText('1 selected')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /connect selected/i }));

    expect(await screen.findByText(/connected 1 repository\./i)).toBeTruthy();
    expect(await screen.findByText(/already connected/i)).toBeTruthy();

    // Disconnect connected repository
    fireEvent.click(screen.getByRole('button', { name: /^disconnect$/i }));
    expect(await screen.findByText(/disconnected grace-org\/compiler-core\./i)).toBeTruthy();
    await waitFor(() => {
      expect(screen.getByText(/no repositories connected yet/i)).toBeTruthy();
    });

    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });
});
