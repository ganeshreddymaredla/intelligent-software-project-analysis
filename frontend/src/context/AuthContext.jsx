import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import {
  fetchCsrfToken,
  getCurrentUserRequest,
  loginRequest,
  logoutRequest,
  registerRequest,
} from '../services/apiClient.js';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [authError, setAuthError] = useState(null);
  const csrfTokenRef = useRef(null);

  const ensureCsrfToken = useCallback(async (forceRefresh = false) => {
    if (!forceRefresh && csrfTokenRef.current) {
      return csrfTokenRef.current;
    }
    const token = await fetchCsrfToken();
    csrfTokenRef.current = token;
    return token;
  }, []);

  const refreshUser = useCallback(async (signal) => {
    try {
      const currentUser = await getCurrentUserRequest(signal);
      setUser(currentUser);
      setAuthError(null);
      return { ok: true, user: currentUser };
    } catch (err) {
      if (err?.name === 'AbortError') {
        return { ok: false, aborted: true };
      }

      setUser(null);
      if (err?.status === 401) {
        setAuthError(null);
        return { ok: false, unauthenticated: true };
      }
      if (err?.status === 403) {
        const message = err.message || 'Your account is currently unavailable.';
        setAuthError(message);
        return { ok: false, error: message, status: 403 };
      }

      const message =
        err?.message || 'Unable to verify authentication status. Please try again.';
      setAuthError(message);
      return {
        ok: false,
        error: message,
        status: err?.status || 0,
        isNetworkError: Boolean(err?.isNetworkError),
      };
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    (async () => {
      await refreshUser(controller.signal);
      if (active && !controller.signal.aborted) {
        setIsLoading(false);
      }
    })();

    return () => {
      active = false;
      controller.abort();
    };
  }, [refreshUser]);

  const executeWithCsrf = useCallback(
    async (requestFn) => {
      let token = await ensureCsrfToken(false);
      try {
        return await requestFn(token);
      } catch (err) {
        if (err?.status === 403 && /csrf/i.test(err.message || '')) {
          csrfTokenRef.current = null;
          token = await ensureCsrfToken(true);
          return await requestFn(token);
        }
        throw err;
      }
    },
    [ensureCsrfToken]
  );

  const login = useCallback(
    async ({ email, password }) => {
      setAuthError(null);
      try {
        const data = await executeWithCsrf((token) =>
          loginRequest({ email, password }, token)
        );
        setUser(data.user);
        return { ok: true, user: data.user };
      } catch (err) {
        return {
          ok: false,
          error: err?.message || 'Sign in failed. Please try again.',
          status: err?.status || 0,
          isNetworkError: Boolean(err?.isNetworkError),
        };
      }
    },
    [executeWithCsrf]
  );

  const register = useCallback(
    async ({ name, email, password, confirm_password }) => {
      setAuthError(null);
      try {
        const data = await executeWithCsrf((token) =>
          registerRequest({ name, email, password, confirm_password }, token)
        );
        setUser(data.user);
        return { ok: true, user: data.user };
      } catch (err) {
        return {
          ok: false,
          error: err?.message || 'Registration failed. Please try again.',
          status: err?.status || 0,
          isNetworkError: Boolean(err?.isNetworkError),
        };
      }
    },
    [executeWithCsrf]
  );

  const logout = useCallback(async () => {
    try {
      await executeWithCsrf((token) => logoutRequest(token));
      return { ok: true };
    } catch (err) {
      return {
        ok: false,
        error: err?.message || 'Logout completed locally; server session cleanup failed.',
      };
    } finally {
      csrfTokenRef.current = null;
      setUser(null);
      setAuthError(null);
    }
  }, [executeWithCsrf]);

  return (
    <AuthContext.Provider
      value={{
        user,
        isAuthenticated: Boolean(user),
        isLoading,
        authError,
        login,
        register,
        logout,
        refreshUser,
        executeWithCsrf,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
