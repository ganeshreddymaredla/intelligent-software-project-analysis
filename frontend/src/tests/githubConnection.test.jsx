import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AppProvider } from '../context/AppContext.jsx';
import { AuthProvider } from '../context/AuthContext.jsx';
import GitHubConnectionCard from '../components/github/GitHubConnectionCard.jsx';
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

describe('Phase 3.2 Frontend GitHub App Connection UI', () => {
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

  it('shows disconnected state and redirects to backend GitHub connect endpoint', async () => {
    const redirectMock = vi.fn();
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440010',
          name: 'Ada Lovelace',
          email: 'ada@example.com',
          status: 'active',
          created_at: '2026-12-04T10:00:00Z',
        });
      }
      if (url.endsWith('/integrations/github/status')) {
        return jsonResponse(200, {
          connected: false,
          status: 'disconnected',
          reauthorization_required: false,
          account: null,
        });
      }
      return jsonResponse(404, {});
    });

    render(
      <MemoryRouter initialEntries={['/repositories']}>
        <AppProvider>
          <AuthProvider>
            <GitHubConnectionCard onConnectRedirect={redirectMock} />
          </AuthProvider>
        </AppProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText(/no github account linked/i)).toBeTruthy();
    expect(screen.getByText(/not connected/i)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /connect github/i }));
    expect(redirectMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/api\/v1\/integrations\/github\/connect$/)
    );
  });

  it('displays connected GitHub username and disconnects cleanly with CSRF protection', async () => {
    fetchMock.mockImplementation((url, opts) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440011',
          name: 'Grace Hopper',
          email: 'grace@example.com',
          status: 'active',
          created_at: '2026-12-04T10:00:00Z',
        });
      }
      if (url.endsWith('/integrations/github/status')) {
        return jsonResponse(200, {
          connected: true,
          status: 'active',
          reauthorization_required: false,
          account: {
            github_user_id: 424242,
            login: 'grace-gh',
            display_name: 'Grace Hopper',
            html_url: 'https://github.com/grace-gh',
            account_type: 'User',
          },
          access_token_expires_at: '2026-12-04T18:00:00Z',
        });
      }
      if (url.endsWith('/auth/csrf')) {
        return jsonResponse(200, { csrf_token: 'csrf-gh-disconnect' });
      }
      if (url.endsWith('/integrations/github/disconnect')) {
        expect(opts.method).toBe('DELETE');
        expect(opts.credentials).toBe('include');
        expect(opts.headers['X-CSRF-Token']).toBe('csrf-gh-disconnect');
        return jsonResponse(200, {
          message: 'GitHub account disconnected successfully.',
          connected: false,
          status: 'disconnected',
          provider_revoked: true,
          disconnected_at: '2026-12-04T10:30:00Z',
        });
      }
      return jsonResponse(404, {});
    });

    render(
      <MemoryRouter initialEntries={['/repositories?github=connected']}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText('@grace-gh')).toBeTruthy();
    expect(screen.getByText(/github account connected successfully/i)).toBeTruthy();
    expect(screen.getByText(/github account id: 424242/i)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /disconnect github/i }));

    expect(await screen.findByText(/github account disconnected successfully/i)).toBeTruthy();
    await waitFor(() => {
      expect(screen.getByText(/no github account linked/i)).toBeTruthy();
    });
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it('displays callback error banner and reauthorization state cleanly', async () => {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440012',
          name: 'Alan Turing',
          email: 'alan@example.com',
          status: 'active',
          created_at: '2026-12-04T10:00:00Z',
        });
      }
      if (url.endsWith('/integrations/github/status')) {
        return jsonResponse(200, {
          connected: false,
          status: 'reauth_required',
          reauthorization_required: true,
          account: {
            github_user_id: 999111,
            login: 'alan-gh',
            display_name: 'Alan Turing',
            html_url: 'https://github.com/alan-gh',
            account_type: 'User',
          },
          last_error_message: 'GitHub authorization expired or was revoked. Please reconnect.',
        });
      }
      return jsonResponse(404, {});
    });

    render(
      <MemoryRouter initialEntries={['/repositories?github=error&reason=access_denied']}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText(/github authorization was canceled/i)).toBeTruthy();
    expect(screen.getByText('@alan-gh')).toBeTruthy();
    expect(screen.getByText(/reauthorization required/i)).toBeTruthy();
    expect(screen.getByRole('button', { name: /reconnect github/i })).toBeTruthy();
  });
});
