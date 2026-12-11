import PlaceholderPage from '../components/PlaceholderPage.jsx';

export default function ImpactAnalysis() {
  return (
    <PlaceholderPage
      title="Impact Analysis"
      description="Assess downstream change impact, coupling hotspots, and technical risk."
      plannedCapabilities={[
        'Semantic and structural change impact estimation',
        'Affected component and stakeholder identification',
        'Historical change risk correlation',
      ]}
    />
  );
}
