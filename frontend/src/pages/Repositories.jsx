import { useCallback, useState } from 'react';
import PageHeader from '../components/PageHeader.jsx';
import ConnectedRepositoriesSection from '../components/github/ConnectedRepositoriesSection.jsx';
import GitHubConnectionCard from '../components/github/GitHubConnectionCard.jsx';
import InstallationDiscoverySection from '../components/github/InstallationDiscoverySection.jsx';
import { useDocumentTitle } from '../hooks/useDocumentTitle.js';

export default function Repositories() {
  useDocumentTitle('Repositories');

  const [githubConnected, setGithubConnected] = useState(false);
  const [connectedRefreshKey, setConnectedRefreshKey] = useState(0);
  const [discoveryRefreshKey, setDiscoveryRefreshKey] = useState(0);

  const handleStatusChange = useCallback((statusData) => {
    setGithubConnected(Boolean(statusData?.connected));
  }, []);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Repositories"
        description="Authorize your GitHub account, discover installations, and connect repositories with strict per-user access isolation."
        badge="GitHub Integration"
      />

      <GitHubConnectionCard onStatusChange={handleStatusChange} />

      <InstallationDiscoverySection
        githubConnected={githubConnected}
        refreshTrigger={discoveryRefreshKey}
        onRepositoriesConnected={() => setConnectedRefreshKey((k) => k + 1)}
      />

      <ConnectedRepositoriesSection
        refreshTrigger={connectedRefreshKey}
        onRepositoryDisconnected={() => setDiscoveryRefreshKey((k) => k + 1)}
      />
    </div>
  );
}
