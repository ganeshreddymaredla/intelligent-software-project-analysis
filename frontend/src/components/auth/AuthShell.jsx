import { Link } from 'react-router-dom';
import Card from '../Card.jsx';
import { APP_INFO } from '../../utils/navigation.js';
import logoUrl from '../../assets/logo.svg';

export default function AuthShell({ title, subtitle, footer, children }) {
  return (
    <div className="flex min-h-screen flex-col justify-center bg-[var(--color-bg)] px-4 py-10 sm:px-6">
      <div className="mx-auto w-full max-w-md space-y-6">
        <div className="flex flex-col items-center text-center">
          <Link
            to="/"
            className="inline-flex items-center gap-2.5 rounded-[var(--radius-sm)] focus:outline-none focus:ring-2 focus:ring-blue-600"
          >
            <img src={logoUrl} alt="" className="h-8 w-8" />
            <span className="text-lg font-semibold tracking-tight text-[var(--color-text-primary)]">
              {APP_INFO.name}
            </span>
          </Link>
          <p className="mt-1 text-xs text-[var(--color-text-muted)]">
            {APP_INFO.fullName}
          </p>
        </div>

        <Card title={title} description={subtitle}>
          {children}
        </Card>

        {footer && <div className="text-center text-sm text-[var(--color-text-secondary)]">{footer}</div>}
      </div>
    </div>
  );
}
