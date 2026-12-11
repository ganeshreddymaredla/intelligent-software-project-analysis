export default function Card({ title, description, subtitle, children, className = '' }) {
  const cardDescription = description ?? subtitle;

  return (
    <section
      className={`rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-[var(--space-card)] shadow-xs ${className}`}
    >
      {(title || cardDescription) && (
        <header className="mb-4 border-b border-[var(--color-border)] pb-3">
          {title && (
            <h2 className="text-base font-semibold text-[var(--color-text-primary)]">
              {title}
            </h2>
          )}
          {cardDescription && (
            <p className="mt-1 text-sm text-[var(--color-text-secondary)]">
              {cardDescription}
            </p>
          )}
        </header>
      )}
      <div>{children}</div>
    </section>
  );
}
