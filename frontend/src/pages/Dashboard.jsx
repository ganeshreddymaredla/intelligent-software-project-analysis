import PlaceholderPage from '../components/PlaceholderPage.jsx';

export default function Dashboard() {
  return (
    <PlaceholderPage
      title="Dashboard"
      description="Central overview of analyzed software projects, engineering signals, and system status."
      plannedCapabilities={[
        'Project health summary and synchronization overview',
        'Recent repository activity feed',
        'Quick entry points to AI analysis and decision-support workflows',
      ]}
    />
  );
}
