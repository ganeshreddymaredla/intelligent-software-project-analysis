import { NavLink } from 'react-router-dom';
import {
  Activity,
  Bot,
  CircleDot,
  Compass,
  FolderGit2,
  GitCommitHorizontal,
  GitPullRequest,
  LayoutDashboard,
  Share2,
  X,
} from 'lucide-react';
import { useAppContext } from '../context/AppContext.jsx';
import { NAVIGATION_ITEMS } from '../utils/navigation.js';

const ICON_MAP = {
  LayoutDashboard,
  FolderGit2,
  CircleDot,
  GitPullRequest,
  GitCommitHorizontal,
  Bot,
  Share2,
  Activity,
  Compass,
};

function SidebarNavList({ collapsed = false, onNavigate }) {
  return (
    <nav aria-label="Primary navigation" className="flex flex-col gap-1">
      {NAVIGATION_ITEMS.map((item) => {
        const Icon = ICON_MAP[item.icon] || LayoutDashboard;
        return (
          <NavLink
            key={item.path}
            to={item.path}
            end={item.path === '/'}
            onClick={onNavigate}
            title={collapsed ? item.label : undefined}
            aria-label={item.label}
            className={({ isActive }) =>
              `group flex items-center rounded-[var(--radius-md)] py-2 text-sm font-medium transition-colors focus:outline-none focus:ring-2 focus:ring-blue-600 ${
                collapsed ? 'justify-center px-2' : 'gap-3 px-3'
              } ${
                isActive
                  ? 'bg-blue-50 text-blue-700 ring-1 ring-inset ring-blue-200'
                  : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
              }`
            }
          >
            <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
            {collapsed ? (
              <span className="sr-only">{item.label}</span>
            ) : (
              <span className="truncate">{item.label}</span>
            )}
          </NavLink>
        );
      })}
    </nav>
  );
}

export default function Sidebar() {
  const { sidebarCollapsed, mobileMenuOpen, closeMobileMenu } = useAppContext();

  return (
    <>
      {/* Desktop / tablet collapsible sidebar */}
      <aside
        aria-label="Sidebar"
        className={`hidden shrink-0 border-r border-[var(--color-border)] bg-[var(--color-surface)] transition-[width] duration-150 md:flex md:flex-col ${
          sidebarCollapsed ? 'w-16 p-2' : 'w-64 p-3'
        }`}
      >
        <SidebarNavList collapsed={sidebarCollapsed} />
      </aside>

      {/* Mobile responsive drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <div
            aria-hidden="true"
            onClick={closeMobileMenu}
            className="fixed inset-0 bg-slate-900/30"
          />
          <aside
            aria-label="Mobile navigation"
            className="relative z-50 flex w-64 max-w-[80vw] flex-col border-r border-[var(--color-border)] bg-[var(--color-surface)] p-3 shadow-lg"
          >
            <div className="mb-3 flex items-center justify-between border-b border-[var(--color-border)] pb-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Navigation
              </span>
              <button
                type="button"
                onClick={closeMobileMenu}
                aria-label="Close navigation menu"
                className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] text-slate-500 hover:bg-slate-100 hover:text-slate-800 focus:outline-none focus:ring-2 focus:ring-blue-600"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
            <SidebarNavList collapsed={false} onNavigate={closeMobileMenu} />
          </aside>
        </div>
      )}
    </>
  );
}
