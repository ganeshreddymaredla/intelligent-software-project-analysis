import PlaceholderPage from '../components/PlaceholderPage.jsx';

export default function PullRequests() {
  return (
    <PlaceholderPage
      title="Pull Requests"
      description="Inspect pull requests, code reviews, and change discussions."
      plannedCapabilities={[
        'Pull request metadata and review comment tracking',
        'Change scope and reviewer context analysis',
        'Cross-linking pull requests with related issues and commits',
      ]}
    />
  );
}
