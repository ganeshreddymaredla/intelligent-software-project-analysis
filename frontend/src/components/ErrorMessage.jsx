import { AlertCircle } from 'lucide-react';

export default function ErrorMessage({ title = 'Error', message = '' }) {
  if (!message) return null;

  return (
    <div
      role="alert"
      className="flex items-start gap-3 rounded-[var(--radius-md)] border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
    >
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
      <div>
        <p className="font-medium text-rose-800">{title}</p>
        <p className="mt-0.5 text-xs text-rose-700">{message}</p>
      </div>
    </div>
  );
}
