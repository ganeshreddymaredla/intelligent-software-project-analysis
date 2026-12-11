import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Archive,
  Building2,
  CheckCircle2,
  ExternalLink,
  GitBranch,
  Globe,
  Lock,
  Plus,
  RefreshCw,
  ShieldAlert,
  User as UserIcon,
} from 'lucide-react';
import Badge from '../Badge.jsx';
import Button from '../Button.jsx';
import Card from '../Card.jsx';
import EmptyState from '../EmptyState.jsx';
import ErrorMessage from '../ErrorMessage.jsx';
import Input from '../Input.jsx';
import Loading from '../Loading.jsx';
import { useAuth } from '../../context/AuthContext.jsx';
import {
  connectRepositoriesRequest,
  getGitHubInstallationsRequest,
  getInstallationRepositoriesRequest,
} from '../../services/apiClient.js';

function isSafeHttpUrl(url) {
  return typeof url === 'string' && /^https?:\/\//i.test(url);
}

function VisibilityBadge({ visibility }) {
  if (visibility === 'private') {
    return (
      <Badge variant="warning" className="gap-1">
        <Lock className="h-3 w-3" aria-hidden="true" />
        Private
      </Badge>
    );
  }
  if (visibility === 'internal') {
    return (
      <Badge variant="info" className="gap-1">
        <ShieldAlert className="h-3 w-3" aria-hidden="true" />
        Internal
      </Badge>
    );
  }
  return (
    <Badge variant="default" className="gap-1">
      <Globe className="h-3 w-3" aria-hidden="true" />
      Public
    </Badge>
  );
}

export default function InstallationDiscoverySection({
  githubConnected,
  refreshTrigger = 0,
  onRepositoriesConnected,
}) {
  const { executeWithCsrf } = useAuth();

  const [installationsData, setInstallationsData] = useState(null);
  const [loadingInstallations, setLoadingInstallations] = useState(false);
  const [installationsError, setInstallationsError] = useState('');

  const [selectedInstallationId, setSelectedInstallationId] = useState(null);
  const [repoPage, setRepoPage] = useState(1);
  const [reposData, setReposData] = useState(null);
  const [loadingRepos, setLoadingRepos] = useState(false);
  const [reposError, setReposError] = useState('');

  const [searchQuery, setSearchQuery] = useState('');
  const [selectedRepoIds, setSelectedRepoIds] = useState([]);
  const [connecting, setConnecting] = useState(false);
  const [connectSuccess, setConnectSuccess] = useState('');
  const [connectError, setConnectError] = useState('');

  const loadInstallations = useCallback(async (signal) => {
    setLoadingInstallations(true);
    setInstallationsError('');
    try {
      const data = await getGitHubInstallationsRequest(signal);
      setInstallationsData(data);
      const list = data?.installations || [];
      setSelectedInstallationId((prev) => {
        if (prev && list.some((inst) => inst.github_installation_id === prev)) {
          return prev;
        }
        const firstActive = list.find((inst) => inst.status === 'active');
        return firstActive ? firstActive.github_installation_id : list[0]?.github_installation_id || null;
      });
    } catch (err) {
      if (err?.name === 'AbortError') return;
      setInstallationsError(err?.message || 'Unable to load GitHub App installations.');
    } finally {
      if (!signal?.aborted) {
        setLoadingInstallations(false);
      }
    }
  }, []);

  const loadRepositories = useCallback(async (installationId, page, signal) => {
    if (!installationId) {
      setReposData(null);
      return;
    }
    setLoadingRepos(true);
    setReposError('');
    try {
      const data = await getInstallationRepositoriesRequest(installationId, {
        page,
        perPage: 30,
        signal,
      });
      setReposData(data);
    } catch (err) {
      if (err?.name === 'AbortError') return;
      setReposData(null);
      setReposError(err?.message || 'Unable to discover repositories for this installation.');
    } finally {
      if (!signal?.aborted) {
        setLoadingRepos(false);
      }
    }
  }, []);

  useEffect(() => {
    if (!githubConnected) {
      setInstallationsData(null);
      setSelectedInstallationId(null);
      setReposData(null);
      setSelectedRepoIds([]);
      setInstallationsError('');
      setReposError('');
      return;
    }
    const controller = new AbortController();
    loadInstallations(controller.signal);
    return () => controller.abort();
  }, [githubConnected, loadInstallations]);

  useEffect(() => {
    if (!githubConnected || !selectedInstallationId) {
      setReposData(null);
      return;
    }
    const selectedInst = (installationsData?.installations || []).find(
      (i) => i.github_installation_id === selectedInstallationId
    );
    if (selectedInst && selectedInst.status === 'suspended') {
      setReposData(null);
      setReposError('This GitHub App installation is suspended on GitHub.');
      return;
    }
    const controller = new AbortController();
    loadRepositories(selectedInstallationId, repoPage, controller.signal);
    return () => controller.abort();
  }, [githubConnected, selectedInstallationId, repoPage, refreshTrigger, installationsData, loadRepositories]);

  const discoveredRepos = reposData?.repositories || [];
  const filteredRepos = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return discoveredRepos;
    return discoveredRepos.filter(
      (repo) =>
        repo.name.toLowerCase().includes(q) ||
        repo.full_name.toLowerCase().includes(q) ||
        (repo.description || '').toLowerCase().includes(q)
    );
  }, [discoveredRepos, searchQuery]);

  const selectableFilteredIds = useMemo(
    () =>
      filteredRepos
        .filter((repo) => !repo.already_connected && !repo.is_disabled)
        .map((repo) => repo.github_repo_id),
    [filteredRepos]
  );

  const toggleRepo = (repoId) => {
    setSelectedRepoIds((prev) =>
      prev.includes(repoId) ? prev.filter((id) => id !== repoId) : [...prev, repoId]
    );
  };

  const selectAllVisible = () => {
    setSelectedRepoIds((prev) => Array.from(new Set([...prev, ...selectableFilteredIds])));
  };

  const deselectAll = () => {
    setSelectedRepoIds([]);
  };

  const handleConnectSelected = async () => {
    if (!selectedInstallationId || selectedRepoIds.length === 0 || connecting) return;
    setConnecting(true);
    setConnectError('');
    setConnectSuccess('');
    try {
      const result = await executeWithCsrf((token) =>
        connectRepositoriesRequest(
          {
            github_installation_id: selectedInstallationId,
            github_repo_ids: selectedRepoIds,
          },
          token
        )
      );
      setSelectedRepoIds([]);
      setConnectSuccess(
        `Connected ${result.connected_count} repositor${result.connected_count === 1 ? 'y' : 'ies'}.`
      );
      await loadRepositories(selectedInstallationId, repoPage);
      onRepositoriesConnected?.();
    } catch (err) {
      setConnectError(err?.message || 'Unable to connect selected repositories.');
    } finally {
      setConnecting(false);
    }
  };

  if (!githubConnected) {
    return null;
  }

  const installations = installationsData?.installations || [];
  const isInstallationsPending =
    loadingInstallations || (installationsData === null && !installationsError);
  const installUrl = isSafeHttpUrl(installationsData?.install_url)
    ? installationsData.install_url
    : 'https://github.com/settings/installations';

  return (
    <div className="space-y-6">
      <Card
        title="GitHub App Installations"
        description="Select a GitHub App installation to discover accessible repositories."
      >
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-[var(--color-text-secondary)]">
              Installations define which GitHub accounts or organizations grant repository access.
            </span>
            <div className="flex items-center gap-2">
              <a
                href={installUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Configure on GitHub
                <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
              </a>
              <Button
                variant="outline"
                onClick={() => loadInstallations()}
                loading={loadingInstallations}
                className="px-3 py-1.5 text-xs"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                Refresh Installations
              </Button>
            </div>
          </div>

          <ErrorMessage title="Installation discovery error" message={installationsError} />

          {isInstallationsPending ? (
            <div className="py-4">
              <Loading message="Loading GitHub App installations..." />
            </div>
          ) : installations.length === 0 ? (
            <EmptyState
              icon={Building2}
              title="GitHub App installation required"
              description="Your GitHub account is authorized, but the GitHub App is not installed on any account or organization yet."
              action={
                <a
                  href={installUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] bg-blue-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-blue-700"
                >
                  Install GitHub App
                  <ExternalLink className="h-4 w-4" aria-hidden="true" />
                </a>
              }
            />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {installations.map((inst) => {
                const isSelected = inst.github_installation_id === selectedInstallationId;
                const countDisplay =
                  isSelected && reposData?.total_count !== undefined
                    ? reposData.total_count
                    : inst.repository_count;
                return (
                  <button
                    key={inst.github_installation_id}
                    type="button"
                    onClick={() => {
                      setSelectedInstallationId(inst.github_installation_id);
                      setRepoPage(1);
                      setSelectedRepoIds([]);
                      setConnectSuccess('');
                      setConnectError('');
                    }}
                    className={`flex flex-col gap-2 rounded-[var(--radius-md)] border p-3.5 text-left transition-colors focus:outline-none focus:ring-2 focus:ring-blue-600 ${
                      isSelected
                        ? 'border-blue-600 bg-blue-50/40'
                        : 'border-[var(--color-border)] bg-white hover:border-slate-300'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-[var(--color-text-primary)]">
                        {inst.account_type === 'Organization' ? (
                          <Building2 className="h-4 w-4 text-slate-600" aria-hidden="true" />
                        ) : (
                          <UserIcon className="h-4 w-4 text-slate-600" aria-hidden="true" />
                        )}
                        {inst.account_login}
                      </span>
                      <Badge variant={inst.status === 'active' ? 'success' : 'error'}>
                        {inst.status === 'active' ? 'Active' : 'Suspended'}
                      </Badge>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--color-text-secondary)]">
                      <span>Type: {inst.account_type}</span>
                      <span>•</span>
                      <span>
                        Access:{' '}
                        {inst.repository_selection === 'all'
                          ? 'All repositories'
                          : 'Selected repositories'}
                      </span>
                      {typeof countDisplay === 'number' && (
                        <>
                          <span>•</span>
                          <span>Available: {countDisplay}</span>
                        </>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </Card>

      {selectedInstallationId && (
        <Card
          title="Discover Repositories"
          description="Select repositories from the chosen installation to authorize for your workspace."
        >
          <div className="space-y-4">
            <ErrorMessage title="Discovery error" message={reposError} />
            <ErrorMessage title="Connection failed" message={connectError} />

            {connectSuccess && (
              <div
                role="status"
                className="flex items-start gap-2.5 rounded-[var(--radius-md)] border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
              >
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
                <p className="text-xs font-medium text-emerald-800">{connectSuccess}</p>
              </div>
            )}

            <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
              <div className="w-full sm:max-w-xs">
                <Input
                  id="repo-discovery-filter"
                  label="Filter discovered repositories"
                  placeholder="Search by name or description..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                />
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-medium text-[var(--color-text-secondary)]">
                  {selectedRepoIds.length} selected
                </span>
                <Button
                  variant="ghost"
                  onClick={selectAllVisible}
                  disabled={selectableFilteredIds.length === 0 || connecting}
                  className="px-2.5 py-1.5 text-xs"
                >
                  Select All
                </Button>
                <Button
                  variant="ghost"
                  onClick={deselectAll}
                  disabled={selectedRepoIds.length === 0 || connecting}
                  className="px-2.5 py-1.5 text-xs"
                >
                  Clear
                </Button>
                <Button
                  variant="primary"
                  onClick={handleConnectSelected}
                  loading={connecting}
                  disabled={selectedRepoIds.length === 0}
                >
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  Connect Selected
                </Button>
              </div>
            </div>

            {loadingRepos ? (
              <div className="py-6">
                <Loading message="Discovering installation repositories..." />
              </div>
            ) : filteredRepos.length === 0 ? (
              <EmptyState
                title="No repositories found"
                description={
                  discoveredRepos.length === 0
                    ? 'This installation has no repositories granted yet.'
                    : 'No discovered repositories match your search filter.'
                }
              />
            ) : (
              <div className="divide-y divide-[var(--color-border)] rounded-[var(--radius-md)] border border-[var(--color-border)]">
                {filteredRepos.map((repo) => {
                  const checked = selectedRepoIds.includes(repo.github_repo_id);
                  const disabled = repo.already_connected || repo.is_disabled || connecting;
                  return (
                    <div
                      key={repo.github_repo_id}
                      className="flex flex-col gap-3 p-3.5 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <label className="flex min-w-0 flex-1 cursor-pointer items-start gap-3">
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={disabled}
                          aria-label={`Select ${repo.full_name}`}
                          onChange={() => toggleRepo(repo.github_repo_id)}
                          className="mt-1 h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-600 disabled:opacity-50"
                        />
                        <div className="min-w-0 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="truncate text-sm font-semibold text-[var(--color-text-primary)]">
                              {repo.full_name}
                            </span>
                            <VisibilityBadge visibility={repo.visibility} />
                            {repo.is_archived && (
                              <Badge variant="default" className="gap-1">
                                <Archive className="h-3 w-3" aria-hidden="true" />
                                Archived
                              </Badge>
                            )}
                            {repo.already_connected && (
                              <Badge variant="success">Already Connected</Badge>
                            )}
                          </div>
                          {repo.description && (
                            <p className="line-clamp-2 text-xs text-[var(--color-text-secondary)]">
                              {repo.description}
                            </p>
                          )}
                          <div className="flex flex-wrap items-center gap-3 text-xs text-[var(--color-text-muted)]">
                            <span>Owner: {repo.owner_login}</span>
                            <span className="inline-flex items-center gap-1">
                              <GitBranch className="h-3 w-3" aria-hidden="true" />
                              {repo.default_branch}
                            </span>
                            {repo.language && <span>{repo.language}</span>}
                          </div>
                        </div>
                      </label>

                      {isSafeHttpUrl(repo.html_url) && (
                        <a
                          href={repo.html_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-blue-600 hover:text-blue-700"
                        >
                          GitHub
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </a>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {(repoPage > 1 || reposData?.has_next) && (
              <div className="flex items-center justify-between pt-2 text-xs text-[var(--color-text-secondary)]">
                <span>
                  Page {repoPage} • Total reported: {reposData?.total_count ?? discoveredRepos.length}
                </span>
                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    disabled={repoPage <= 1 || loadingRepos}
                    onClick={() => setRepoPage((p) => Math.max(1, p - 1))}
                    className="px-2.5 py-1 text-xs"
                  >
                    Previous
                  </Button>
                  <Button
                    variant="outline"
                    disabled={!reposData?.has_next || loadingRepos}
                    onClick={() => setRepoPage((p) => p + 1)}
                    className="px-2.5 py-1 text-xs"
                  >
                    Next
                  </Button>
                </div>
              </div>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
