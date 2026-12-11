import PlaceholderPage from '../components/PlaceholderPage.jsx';

export default function DecisionSupport() {
  return (
    <PlaceholderPage
      title="Decision Support"
      description="Evidence-based engineering recommendations for triage, review assignment, and release planning."
      plannedCapabilities={[
        'Prioritization and reviewer recommendation workflows',
        'Release readiness and bottleneck diagnostics',
        'Explainable decision rationale grounded in project artifacts',
      ]}
    />
  );
}
