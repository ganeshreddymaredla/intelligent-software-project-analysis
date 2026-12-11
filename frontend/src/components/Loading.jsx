export default function Loading({ message = 'Loading...', size = 'md', className = '' }) {
  const sizeStyles = {
    sm: 'h-3.5 w-3.5 border-2',
    md: 'h-4 w-4 border-2',
    lg: 'h-6 w-6 border-[2.5px]',
  };

  return (
    <div
      role="status"
      aria-live="polite"
      className={`inline-flex items-center gap-2.5 text-sm text-[var(--color-text-secondary)] ${className}`}
    >
      <span
        aria-hidden="true"
        className={`animate-spin rounded-full border-slate-300 border-t-blue-600 ${
          sizeStyles[size] || sizeStyles.md
        }`}
      />
      <span>{message}</span>
    </div>
  );
}
