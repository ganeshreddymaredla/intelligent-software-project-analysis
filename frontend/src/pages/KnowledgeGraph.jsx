import PlaceholderPage from '../components/PlaceholderPage.jsx';

export default function KnowledgeGraph() {
  return (
    <PlaceholderPage
      title="Knowledge Graph"
      description="Visualize relationships across developers, issues, pull requests, commits, and artifacts."
      plannedCapabilities={[
        'Neo4j-backed software project entity and relationship exploration',
        'Dependency and authorship graph traversal',
        'Cross-artifact traceability views',
      ]}
    />
  );
}
