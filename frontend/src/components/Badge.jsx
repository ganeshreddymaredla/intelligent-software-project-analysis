export default function Badge({ children, variant = 'default', className = '' }) {
  const normalizedVariant = variant === 'information' ? 'info' : variant;

  const variantStyles = {
    default: 'border-slate-200 bg-slate-100 text-slate-700',
    success: 'border-emerald-200 bg-emerald-50 text-emerald-700',
    warning: 'border-amber-200 bg-amber-50 text-amber-800',
    error: 'border-rose-200 bg-rose-50 text-rose-700',
    info: 'border-blue-200 bg-blue-50 text-blue-700',
  };

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${
        variantStyles[normalizedVariant] || variantStyles.default
      } ${className}`}
    >
      {children}
    </span>
  );
}
