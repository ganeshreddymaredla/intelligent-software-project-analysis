import Button from '../Button.jsx';

export default function PaginationControls({ page, total, perPage, hasNext, onPageChange }) {
  const totalPages = Math.max(1, Math.ceil((total || 0) / Math.max(1, perPage || 10)));
  if (!hasNext && total <= perPage && page <= 1) return null;

  return (
    <div className="flex items-center justify-between border-t border-[var(--color-border)] pt-3 text-xs text-[var(--color-text-muted)]">
      <span>
        Page {page} of {totalPages} ({total} total)
      </span>
      <div className="flex items-center gap-2">
        <Button
          variant="outline"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
          className="px-2.5 py-1 text-xs"
        >
          Previous
        </Button>
        <Button
          variant="outline"
          disabled={!hasNext}
          onClick={() => onPageChange(page + 1)}
          className="px-2.5 py-1 text-xs"
        >
          Next
        </Button>
      </div>
    </div>
  );
}
