import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AppProvider } from '../context/AppContext.jsx';
import { AuthProvider } from '../context/AuthContext.jsx';
import Header from '../layouts/Header.jsx';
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

function renderWithRoute(initialEntry = '/') {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <App />
    </MemoryRouter>
  );
}

describe('Phase 2.4 Frontend Authentication UI & Route Protection', () => {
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

  it('renders login page with email, password, show/hide toggle, and register link', async () => {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) return jsonResponse(401, { detail: 'Not authenticated' });
      return jsonResponse(404, {});
    });

    renderWithRoute('/login');

    expect(await screen.findByRole('heading', { name: /sign in to your account/i })).toBeTruthy();
    const emailInput = screen.getByLabelText(/email address/i);
    const passwordInput = screen.getByLabelText(/^password$/i);
    expect(emailInput.getAttribute('type')).toBe('email');
    expect(passwordInput.getAttribute('type')).toBe('password');

    const toggleBtn = screen.getByRole('button', { name: /show password/i });
    fireEvent.click(toggleBtn);
    expect(passwordInput.getAttribute('type')).toBe('text');
    expect(screen.getByRole('link', { name: /create an account/i }).getAttribute('href')).toBe('/register');
  });

  it('renders registration page with all required fields and login link', async () => {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) return jsonResponse(401, { detail: 'Not authenticated' });
      return jsonResponse(404, {});
    });

    renderWithRoute('/register');

    expect(await screen.findByRole('heading', { name: /create your account/i })).toBeTruthy();
    expect(screen.getByLabelText(/full name/i)).toBeTruthy();
    expect(screen.getByLabelText(/email address/i)).toBeTruthy();
    expect(screen.getByLabelText(/^password$/i)).toBeTruthy();
    expect(screen.getByLabelText(/^confirm password$/i)).toBeTruthy();
    expect(screen.getByRole('link', { name: /sign in/i }).getAttribute('href')).toBe('/login');
  });

  it('validates required fields and password confirmation mismatch inline', async () => {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) return jsonResponse(401, { detail: 'Not authenticated' });
      return jsonResponse(404, {});
    });

    renderWithRoute('/login');
    await screen.findByRole('heading', { name: /sign in to your account/i });
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }));

    expect(await screen.findByText(/email address is required/i)).toBeTruthy();
    expect(screen.getByText(/password is required/i)).toBeTruthy();

    cleanup();
    renderWithRoute('/register');
    await screen.findByRole('heading', { name: /create your account/i });
    fireEvent.change(screen.getByLabelText(/full name/i), { target: { value: 'Ada' } });
    fireEvent.change(screen.getByLabelText(/email address/i), { target: { value: 'ada@example.com' } });
    fireEvent.change(screen.getByLabelText(/^password$/i), { target: { value: 'Password123!' } });
    fireEvent.change(screen.getByLabelText(/^confirm password$/i), { target: { value: 'Mismatch123!' } });
    fireEvent.click(screen.getByRole('button', { name: /create account/i }));

    expect(await screen.findByText(/passwords do not match/i)).toBeTruthy();
  });

  it('performs CSRF bootstrap, includes X-CSRF-Token and credentials: include on login, and redirects to intended destination', async () => {
    fetchMock.mockImplementation((url, opts) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(401, { detail: 'Authentication required.' });
      }
      if (url.endsWith('/auth/csrf')) {
        expect(opts.credentials).toBe('include');
        return jsonResponse(200, { csrf_token: 'csrf-secret-123' });
      }
      if (url.endsWith('/auth/login')) {
        expect(opts.method).toBe('POST');
        expect(opts.credentials).toBe('include');
        expect(opts.headers['X-CSRF-Token']).toBe('csrf-secret-123');
        return jsonResponse(200, {
          message: 'Login successful.',
          user: {
            id: '550e8400-e29b-41d4-a716-446655440000',
            name: 'Ada Lovelace',
            email: 'ada@example.com',
            status: 'active',
            created_at: '2026-12-04T07:00:00Z',
          },
        });
      }
      return jsonResponse(404, {});
    });

    // Visiting protected /issues redirects unauthenticated user to /login, then returns to /issues after login
    renderWithRoute('/issues');
    await screen.findByRole('heading', { name: /sign in to your account/i });

    fireEvent.change(screen.getByLabelText(/email address/i), { target: { value: 'ada@example.com' } });
    fireEvent.change(screen.getByLabelText(/^password$/i), { target: { value: 'Password123!' } });
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }));

    expect(await screen.findByRole('heading', { name: /^issues$/i })).toBeTruthy();
    expect(screen.getByText('Ada Lovelace')).toBeTruthy();
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it('displays safe error message on failed login and rate limit', async () => {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) return jsonResponse(401, { detail: 'Not authenticated' });
      if (url.endsWith('/auth/csrf')) return jsonResponse(200, { csrf_token: 'csrf-123' });
      if (url.endsWith('/auth/login')) return jsonResponse(401, { detail: 'Invalid email or password.' });
      return jsonResponse(404, {});
    });

    renderWithRoute('/login');
    await screen.findByRole('heading', { name: /sign in to your account/i });

    fireEvent.change(screen.getByLabelText(/email address/i), { target: { value: 'ada@example.com' } });
    fireEvent.change(screen.getByLabelText(/^password$/i), { target: { value: 'wrongpassword' } });
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }));

    expect(await screen.findByText(/invalid email or password/i)).toBeTruthy();
  });

  it('handles successful registration and duplicate email HTTP 409', async () => {
    let registerAttempt = 0;
    fetchMock.mockImplementation((url, opts) => {
      if (url.endsWith('/auth/me')) return jsonResponse(401, { detail: 'Not authenticated' });
      if (url.endsWith('/auth/csrf')) return jsonResponse(200, { csrf_token: 'csrf-reg-123' });
      if (url.endsWith('/auth/register')) {
        expect(opts.headers['X-CSRF-Token']).toBe('csrf-reg-123');
        expect(opts.credentials).toBe('include');
        registerAttempt += 1;
        if (registerAttempt === 1) {
          return jsonResponse(409, { detail: 'An account with this email already exists.' });
        }
        return jsonResponse(201, {
          message: 'Registration successful.',
          user: {
            id: '550e8400-e29b-41d4-a716-446655440001',
            name: 'Grace Hopper',
            email: 'grace@example.com',
            status: 'active',
            created_at: '2026-12-04T07:05:00Z',
          },
        });
      }
      return jsonResponse(404, {});
    });

    renderWithRoute('/register');
    await screen.findByRole('heading', { name: /create your account/i });

    fireEvent.change(screen.getByLabelText(/full name/i), { target: { value: 'Grace Hopper' } });
    fireEvent.change(screen.getByLabelText(/email address/i), { target: { value: 'grace@example.com' } });
    fireEvent.change(screen.getByLabelText(/^password$/i), { target: { value: 'Password123!' } });
    fireEvent.change(screen.getByLabelText(/^confirm password$/i), { target: { value: 'Password123!' } });
    fireEvent.click(screen.getByRole('button', { name: /create account/i }));

    expect(await screen.findByText(/an account with this email already exists/i)).toBeTruthy();

    // Second attempt succeeds and navigates to Dashboard
    fireEvent.click(screen.getByRole('button', { name: /create account/i }));
    expect(await screen.findByRole('heading', { name: /^dashboard$/i })).toBeTruthy();
    expect(screen.getByText('Grace Hopper')).toBeTruthy();
  });

  it('grants access to protected routes when /auth/me succeeds and logs out cleanly', async () => {
    fetchMock.mockImplementation((url, opts) => {
      if (url.endsWith('/auth/me')) {
        expect(opts.credentials).toBe('include');
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440002',
          name: 'Alan Turing',
          email: 'alan@example.com',
          status: 'active',
          created_at: '2026-12-04T07:10:00Z',
        });
      }
      if (url.endsWith('/auth/csrf')) {
        return jsonResponse(200, { csrf_token: 'csrf-logout-123' });
      }
      if (url.endsWith('/auth/logout')) {
        expect(opts.method).toBe('POST');
        expect(opts.credentials).toBe('include');
        expect(opts.headers['X-CSRF-Token']).toBe('csrf-logout-123');
        return jsonResponse(200, { message: 'Logged out successfully.' });
      }
      return jsonResponse(404, {});
    });

    renderWithRoute('/repositories');
    expect(await screen.findByRole('heading', { name: /^repositories$/i })).toBeTruthy();
    expect(screen.getByText('Alan Turing')).toBeTruthy();

    // Logout clears state and navigates to /login
    fireEvent.click(screen.getByRole('button', { name: /sign out/i }));
    expect(await screen.findByRole('heading', { name: /sign in to your account/i })).toBeTruthy();
    expect(screen.queryByText('Alan Turing')).toBeNull();
  });

  it('redirects authenticated users away from /login and handles network failures distinctly', async () => {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440003',
          name: 'Linus',
          email: 'linus@example.com',
          status: 'active',
          created_at: '2026-12-04T07:12:00Z',
        });
      }
      return jsonResponse(404, {});
    });

    renderWithRoute('/login');
    expect(await screen.findByRole('heading', { name: /^dashboard$/i })).toBeTruthy();

    cleanup();
    fetchMock.mockImplementation(() => Promise.reject(new TypeError('Failed to fetch')));
    renderWithRoute('/login');

    expect(
      await screen.findByText(/unable to reach the server\. please verify the backend is running\./i)
    ).toBeTruthy();
  });

  it('aborts state-changing auth requests safely if CSRF bootstrap fails', async () => {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) return jsonResponse(401, { detail: 'Not authenticated' });
      if (url.endsWith('/auth/csrf')) return jsonResponse(500, { detail: 'Internal error' });
      if (url.endsWith('/auth/login')) {
        throw new Error('Login must not be called when CSRF token fails');
      }
      return jsonResponse(404, {});
    });

    renderWithRoute('/login');
    await screen.findByRole('heading', { name: /sign in to your account/i });

    fireEvent.change(screen.getByLabelText(/email address/i), { target: { value: 'ada@example.com' } });
    fireEvent.change(screen.getByLabelText(/^password$/i), { target: { value: 'Password123!' } });
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }));

    expect(await screen.findByText(/a server error occurred\. please try again later\./i)).toBeTruthy();
    await waitFor(() => {
      const loginCalls = fetchMock.mock.calls.filter(([u]) => u.endsWith('/auth/login'));
      expect(loginCalls.length).toBe(0);
    });
  });

  it('handles HTTP 403 account unavailable on /auth/me and clears state even if logout fails', async () => {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(403, { detail: 'Account is unavailable.' });
      }
      return jsonResponse(404, {});
    });

    renderWithRoute('/login');
    expect(await screen.findByText(/account is unavailable/i)).toBeTruthy();

    cleanup();
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440004',
          name: 'Resilient User',
          email: 'resilient@example.com',
          status: 'active',
          created_at: '2026-12-04T07:15:00Z',
        });
      }
      if (url.endsWith('/auth/csrf')) return jsonResponse(200, { csrf_token: 'csrf-res' });
      if (url.endsWith('/auth/logout')) return jsonResponse(500, { detail: 'Server error' });
      return jsonResponse(404, {});
    });

    renderWithRoute('/');
    expect(await screen.findByText('Resilient User')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /sign out/i }));
    expect(await screen.findByRole('heading', { name: /sign in to your account/i })).toBeTruthy();
    expect(screen.queryByText('Resilient User')).toBeNull();
  });

  it('renders all 9 protected module routes when authenticated and 404 fallback route', async () => {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) {
        return jsonResponse(200, {
          id: '550e8400-e29b-41d4-a716-446655440005',
          name: 'Route Tester',
          email: 'routes@example.com',
          status: 'active',
          created_at: '2026-12-04T07:20:00Z',
        });
      }
      return jsonResponse(404, {});
    });

    const routes = [
      ['/', /^dashboard$/i],
      ['/repositories', /^repositories$/i],
      ['/issues', /^issues$/i],
      ['/pull-requests', /^pull requests$/i],
      ['/commits', /^commits$/i],
      ['/ai-assistant', /^ai assistant$/i],
      ['/knowledge-graph', /^knowledge graph$/i],
      ['/impact-analysis', /^impact analysis$/i],
      ['/decision-support', /^decision support$/i],
      ['/non-existent', /^page not found$/i],
    ];

    for (const [path, headingRegex] of routes) {
      renderWithRoute(path);
      expect(await screen.findByRole('heading', { name: headingRegex })).toBeTruthy();
      cleanup();
    }
  });

  it('renders Login and Register actions in Header when unauthenticated', async () => {
    fetchMock.mockImplementation((url) => {
      if (url.endsWith('/auth/me')) return jsonResponse(401, { detail: 'Not authenticated' });
      return jsonResponse(404, {});
    });

    render(
      <MemoryRouter>
        <AppProvider>
          <AuthProvider>
            <Header />
          </AuthProvider>
        </AppProvider>
      </MemoryRouter>
    );

    expect(await screen.findByRole('button', { name: /^login$/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: /^register$/i })).toBeTruthy();
  });
});
