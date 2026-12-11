import { useState } from 'react';
import {
  Bell,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  User,
} from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import Button from '../components/Button.jsx';
import { useAppContext } from '../context/AppContext.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { APP_INFO } from '../utils/navigation.js';
import logoUrl from '../assets/logo.svg';

export default function Header() {
  const { sidebarCollapsed, toggleSidebarCollapsed, toggleMobileMenu } = useAppContext();
  const { user, isAuthenticated, logout } = useAuth();
  const navigate = useNavigate();
  const [loggingOut, setLoggingOut] = useState(false);

  const handleLogout = async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    try {
      await logout();
      navigate('/login', { replace: true });
    } finally {
      setLoggingOut(false);
    }
  };

  return (
    <header className="sticky top-0 z-30 flex h-14 w-full items-center justify-between border-b border-[var(--color-border)] bg-[var(--color-surface)] px-3 sm:px-5">
      <div className="flex min-w-0 items-center gap-2.5">
        {/* Mobile drawer toggle */}
        <button
          type="button"
          onClick={toggleMobileMenu}
          aria-label="Open navigation menu"
          className="inline-flex h-9 w-9 items-center justify-center rounded-[var(--radius-sm)] text-slate-600 hover:bg-slate-100 hover:text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-600 md:hidden"
        >
          <Menu className="h-5 w-5" aria-hidden="true" />
        </button>

        {/* Desktop sidebar collapse/expand toggle */}
        <button
          type="button"
          onClick={toggleSidebarCollapsed}
          aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-expanded={!sidebarCollapsed}
          title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          className="hidden h-9 w-9 items-center justify-center rounded-[var(--radius-sm)] text-slate-600 hover:bg-slate-100 hover:text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-600 md:inline-flex"
        >
          {sidebarCollapsed ? (
            <PanelLeftOpen className="h-5 w-5" aria-hidden="true" />
          ) : (
            <PanelLeftClose className="h-5 w-5" aria-hidden="true" />
          )}
        </button>

        <Link
          to="/"
          className="flex min-w-0 items-center gap-2.5 rounded-[var(--radius-sm)] focus:outline-none focus:ring-2 focus:ring-blue-600"
        >
          <img src={logoUrl} alt="" className="h-7 w-7 shrink-0" />
          <div className="min-w-0">
            <span className="block truncate text-sm font-semibold tracking-tight text-[var(--color-text-primary)]">
              {APP_INFO.name}
            </span>
          </div>
        </Link>
      </div>

      {/* Right utility & authentication controls */}
      <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
        <button
          type="button"
          aria-label="Notifications placeholder"
          title="Notifications (coming in a later phase)"
          className="hidden h-9 w-9 items-center justify-center rounded-[var(--radius-sm)] text-slate-500 hover:bg-slate-100 hover:text-slate-800 focus:outline-none focus:ring-2 focus:ring-blue-600 sm:inline-flex"
        >
          <Bell className="h-4 w-4" aria-hidden="true" />
        </button>

        <button
          type="button"
          aria-label="Settings placeholder"
          title="Settings (coming in a later phase)"
          className="hidden h-9 w-9 items-center justify-center rounded-[var(--radius-sm)] text-slate-500 hover:bg-slate-100 hover:text-slate-800 focus:outline-none focus:ring-2 focus:ring-blue-600 sm:inline-flex"
        >
          <Settings className="h-4 w-4" aria-hidden="true" />
        </button>

        {isAuthenticated ? (
          <div className="ml-1 flex items-center gap-2">
            <div
              className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1"
              aria-label="Authenticated user"
            >
              <User className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />
              <span className="hidden max-w-[140px] truncate text-xs font-medium text-slate-700 sm:inline">
                {user?.name}
              </span>
            </div>
            <Button
              variant="outline"
              onClick={handleLogout}
              loading={loggingOut}
              aria-label="Sign out"
              className="px-2.5 py-1.5 text-xs"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="hidden sm:inline">Logout</span>
            </Button>
          </div>
        ) : (
          <div className="ml-1 flex items-center gap-1.5">
            <Link to="/login">
              <Button variant="ghost" className="px-2.5 py-1.5 text-xs">
                Login
              </Button>
            </Link>
            <Link to="/register">
              <Button variant="primary" className="px-2.5 py-1.5 text-xs">
                Register
              </Button>
            </Link>
          </div>
        )}
      </div>
    </header>
  );
}
