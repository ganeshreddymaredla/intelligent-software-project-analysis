import Badge from './Badge.jsx';
import Card from './Card.jsx';
import EmptyState from './EmptyState.jsx';
import PageHeader from './PageHeader.jsx';
import { useDocumentTitle } from '../hooks/useDocumentTitle.js';

export default function PlaceholderPage({
  title,
  description,
  plannedCapabilities = [],
  icon,
}) {
  useDocumentTitle(title);

  return (
    <div className="space-y-6">
      <PageHeader
        title={title}
        description={description}
        badge="Placeholder Module"
      />

      <Card
        title="Module Status"
        description="Structural foundation only — coming in a later development phase."
      >
        <EmptyState
          icon={icon}
          title={`${title} is not connected yet`}
          description={`This view is a structural placeholder for the ${title} module. Live data, backend API integration, and analysis pipelines will be implemented in later phases.`}
          action={<Badge variant="default">Phase 1 Foundation</Badge>}
        />

        {plannedCapabilities.length > 0 && (
          <div className="mt-6 border-t border-[var(--color-border)] pt-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--color-text-muted)]">
              Planned Capabilities
            </h3>
            <ul className="mt-2.5 list-disc space-y-1.5 pl-5 text-sm text-[var(--color-text-secondary)]">
              {plannedCapabilities.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
        )}
      </Card>
    </div>
  );
}
