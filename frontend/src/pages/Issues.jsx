import PlaceholderPage from '../components/PlaceholderPage.jsx';

export default function Issues() {
  return (
    <PlaceholderPage
      title="Issues"
      description="Explore tracked project issues, semantic clusters, and issue discussion threads."
      plannedCapabilities={[
        'Issue listing, filtering, and comment inspection',
        'Semantic similarity and duplicate issue detection via SBERT',
        'Issue-to-code and issue-to-PR traceability',
      ]}
    />
  );
}
