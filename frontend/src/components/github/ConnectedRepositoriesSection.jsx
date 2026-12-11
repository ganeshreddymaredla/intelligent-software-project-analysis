import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Code2,
  ExternalLink,
  Eye,
  FolderGit2,
  GitBranch,
  Globe,
  History,
  Lock,
  RefreshCw,
  Search,
  ShieldAlert,
  Unlink,
} from 'lucide-react';
import Badge from '../Badge.jsx';
import Button from '../Button.jsx';
import Card from '../Card.jsx';
import EmptyState from '../EmptyState.jsx';
import ErrorMessage from '../ErrorMessage.jsx';
import Loading from '../Loading.jsx';
import RepositorySyncPanel, {
  ACTIVE_SYNC_STATUSES,
  SyncProgressAndError,
  SyncStatusBadge,
  formatSyncTimestamp,
} from './RepositorySyncPanel.jsx';
import { useAuth } from '../../context/AuthContext.jsx';
import {
  disconnectRepositoryRequest,
  getConnectedRepositoriesRequest,
  getRepositorySyncJobsRequest,
  getRepositorySyncStatusRequest,
  triggerRepositorySyncRequest,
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

export default function ConnectedRepositoriesSection({
  refreshTrigger = 0,
  onRepositoryDisconnected,
}) {
  const { isAuthenticated, executeWithCsrf } = useAuth();
  const [repositories, setRepositories] = useState([]);
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState('');
  const [successMessage, setSuccessMessage] = useState('');
  const [disconnectingId, setDisconnectingId] = useState(null);
  const [submittingSyncIds, setSubmittingSyncIds] = useState({});
  const [syncStates, setSyncStates] = useState({});
  const [expandedRepoIds, setExpandedRepoIds] = useState({});
  const [historyByRepo, setHistoryByRepo] = useState({});
  const [searchQuery, setSearchQuery] = useState('');
  const inFlightPollRef = useRef(false);

  const filteredRepositories = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return repositories;
    return repositories.filter(
      (r) =>
        (r.full_name || '').toLowerCase().includes(q) ||
        (r.owner_login || '').toLowerCase().includes(q) ||
        (r.language || '').toLowerCase().includes(q)
    );
  }, [repositories, searchQuery]);

  const loadConnected = useCallback(
    async (signal) => {
      if (!isAuthenticated) {
        setRepositories([]);
        setLoading(false);
        return;
      }
      setLoading(true);
      setErrorMessage('');
      try {
        const data = await getConnectedRepositoriesRequest(signal);
        const list = data?.repositories || [];
        setRepositories(list);
        setSyncStates((prev) => {
          const next = { ...prev };
          for (const repo of list) {
            next[repo.id] = {
              sync_status: repo.sync_status || 'idle',
              last_successful_sync_at: repo.last_synced_at || null,
              latest_job: repo.latest_sync_job || null,
              artifact_statuses: prev[repo.id]?.artifact_statuses || [],
            };
          }
          return next;
        });
      } catch (err) {
        if (err?.name === 'AbortError') return;
        setErrorMessage(err?.message || 'Unable to load connected repositories.');
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [isAuthenticated]
  );

  useEffect(() => {
    const controller = new AbortController();
    loadConnected(controller.signal);
    return () => controller.abort();
  }, [loadConnected, refreshTrigger]);

  const loadRepoHistory = useCallback(async (repoId) => {
    setHistoryByRepo((prev) => ({
      ...prev,
      [repoId]: { ...(prev[repoId] || {}), loading: true, error: '' },
    }));
    try {
      const [statusData, jobsData] = await Promise.all([
        getRepositorySyncStatusRequest(repoId),
        getRepositorySyncJobsRequest(repoId, { page: 1, perPage: 10 }),
      ]);
      setSyncStates((prev) => ({
        ...prev,
        [repoId]: {
          sync_status: statusData?.sync_status || 'idle',
          last_successful_sync_at: statusData?.last_successful_sync_at || null,
          latest_job: statusData?.latest_job || null,
          artifact_statuses: statusData?.artifact_statuses || [],
        },
      }));
      setHistoryByRepo((prev) => ({
        ...prev,
        [repoId]: {
          loading: false,
          error: '',
          jobs: jobsData?.jobs || [],
        },
      }));
    } catch (err) {
      setHistoryByRepo((prev) => ({
        ...prev,
        [repoId]: {
          ...(prev[repoId] || {}),
          loading: false,
          error: err?.message || 'Failed to load synchronization history.',
        },
      }));
    }
  }, []);

  const hasActiveSync = repositories.some((repo) => {
    const status = syncStates[repo.id]?.sync_status || repo.sync_status;
    return ACTIVE_SYNC_STATUSES.has(status);
  });

  useEffect(() => {
    if (!isAuthenticated || !hasActiveSync) return undefined;

    const timer = window.setInterval(async () => {
      if (inFlightPollRef.current) return;
      inFlightPollRef.current = true;
      try {
        const activeIds = repositories
          .filter((repo) => {
            const st = syncStates[repo.id]?.sync_status || repo.sync_status;
            return ACTIVE_SYNC_STATUSES.has(st);
          })
          .map((repo) => repo.id);

        await Promise.all(
          activeIds.map(async (repoId) => {
            const statusData = await getRepositorySyncStatusRequest(repoId);
            setSyncStates((prev) => ({
              ...prev,
              [repoId]: {
                sync_status: statusData?.sync_status || 'idle',
                last_successful_sync_at: statusData?.last_successful_sync_at || null,
                latest_job: statusData?.latest_job || null,
                artifact_statuses: statusData?.artifact_statuses || [],
              },
            }));
            if (expandedRepoIds[repoId]) {
              const jobsData = await getRepositorySyncJobsRequest(repoId, {
                page: 1,
                perPage: 10,
              });
              setHistoryByRepo((prev) => ({
                ...prev,
                [repoId]: { loading: false, error: '', jobs: jobsData?.jobs || [] },
              }));
            }
          })
        );
      } catch {
        // Ignore transient poll errors; next interval or manual refresh updates cleanly.
      } finally {
        inFlightPollRef.current = false;
      }
    }, 2500);

    return () => window.clearInterval(timer);
  }, [expandedRepoIds, hasActiveSync, isAuthenticated, repositories, syncStates]);

  const handleTriggerSync = async (repo) => {
    const currentStatus = syncStates[repo.id]?.sync_status || repo.sync_status;
    if (submittingSyncIds[repo.id] || ACTIVE_SYNC_STATUSES.has(currentStatus)) {
      return;
    }

    setSubmittingSyncIds((prev) => ({ ...prev, [repo.id]: true }));
    setErrorMessage('');
    setSuccessMessage('');
    try {
      const job = await executeWithCsrf((token) => triggerRepositorySyncRequest(repo.id, token));
      setSyncStates((prev) => ({
        ...prev,
        [repo.id]: {
          sync_status: job.status,
          last_successful_sync_at: prev[repo.id]?.last_successful_sync_at || repo.last_synced_at || null,
          latest_job: job,
          artifact_statuses: prev[repo.id]?.artifact_statuses || [],
        },
      }));
      setSuccessMessage(`Synchronization job queued for ${repo.full_name}.`);
      if (expandedRepoIds[repo.id]) {
        loadRepoHistory(repo.id);
      }
    } catch (err) {
      setErrorMessage(err?.message || `Failed to start synchronization for ${repo.full_name}.`);
      if (err?.status === 409) {
        loadRepoHistory(repo.id);
      }
    } finally {
      setSubmittingSyncIds((prev) => ({ ...prev, [repo.id]: false }));
    }
  };

  const handleToggleHistory = (repoId) => {
    const nextExpanded = !expandedRepoIds[repoId];
    setExpandedRepoIds((prev) => ({ ...prev, [repoId]: nextExpanded }));
    if (nextExpanded) {
      loadRepoHistory(repoId);
    }
  };

  const handleDisconnect = async (repo) => {
    if (disconnectingId) return;
    setDisconnectingId(repo.id);
    setErrorMessage('');
    setSuccessMessage('');
    try {
      await executeWithCsrf((token) => disconnectRepositoryRequest(repo.id, token));
      setRepositories((prev) => prev.filter((item) => item.id !== repo.id));
      setSuccessMessage(`Disconnected ${repo.full_name}.`);
      onRepositoryDisconnected?.();
    } catch (err) {
      setErrorMessage(err?.message || 'Failed to disconnect repository.');
    } finally {
      setDisconnectingId(null);
    }
  };

  return (
    <Card
      title="Connected Repositories"
      description="Repositories currently authorized for your account. Trigger background synchronization to ingest repository metadata, branches, labels, milestones, issues, and pull requests."
    >
      <div className="space-y-4">
        <ErrorMessage title="Connected repositories error" message={errorMessage} />

        {successMessage && (
          <div
            role="status"
            className="flex items-start gap-2.5 rounded-[var(--radius-md)] border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
          >
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
            <p className="text-xs font-medium text-emerald-800">{successMessage}</p>
          </div>
        )}

        {loading ? (
          <div className="py-6">
            <Loading message="Loading connected repositories..." />
          </div>
        ) : repositories.length === 0 ? (
          <EmptyState
            icon={FolderGit2}
            title="No repositories connected yet"
            description="Select one or more repositories from your GitHub App installations above to connect them to your workspace."
          />
        ) : (
          <div className="space-y-3">
            <div className="relative max-w-sm">
              <Search
                className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
                aria-hidden="true"
              />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter connected repositories..."
                aria-label="Filter connected repositories"
                className="w-full rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-white py-2 pl-9 pr-3 text-xs text-[var(--color-text-primary)] focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600"
              />
            </div>

            {filteredRepositories.length === 0 ? (
              <p className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-slate-50 p-4 text-xs text-[var(--color-text-muted)]">
                No connected repositories match "{searchQuery}".
              </p>
            ) : (
              <div className="divide-y divide-[var(--color-border)] rounded-[var(--radius-md)] border border-[var(--color-border)]">
                {filteredRepositories.map((repo) => {
              const syncState = syncStates[repo.id] || {
                sync_status: repo.sync_status || 'idle',
                last_successful_sync_at: repo.last_synced_at || null,
                latest_job: repo.latest_sync_job || null,
                artifact_statuses: [],
              };
              const isSubmitting = Boolean(submittingSyncIds[repo.id]);
              const isJobActive = ACTIVE_SYNC_STATUSES.has(syncState.sync_status);
              const isExpanded = Boolean(expandedRepoIds[repo.id]);
              const historyState = historyByRepo[repo.id] || {
                loading: false,
                error: '',
                jobs: [],
              };

              return (
                <div key={repo.id} className="p-4">
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate text-sm font-semibold text-[var(--color-text-primary)]">
                          {repo.full_name}
                        </span>
                        <VisibilityBadge visibility={repo.visibility} />
                        <Badge variant="success">
                          {repo.membership_status === 'active' ? 'Connected' : repo.membership_status}
                        </Badge>
                        <SyncStatusBadge status={syncState.sync_status} />
                      </div>
                      {repo.description && (
                        <p className="text-xs text-[var(--color-text-secondary)]">{repo.description}</p>
                      )}
                      <div className="flex flex-wrap items-center gap-3 text-xs text-[var(--color-text-muted)]">
                        <span>Owner: {repo.owner_login}</span>
                        {repo.language && (
                          <span className="inline-flex items-center gap-1">
                            <Code2 className="h-3 w-3" aria-hidden="true" />
                            {repo.language}
                          </span>
                        )}
                        <span className="inline-flex items-center gap-1">
                          <GitBranch className="h-3 w-3" aria-hidden="true" />
                          {repo.default_branch}
                        </span>
                        <span>Last verified: {formatSyncTimestamp(repo.last_verified_at)}</span>
                        <span>Last synced: {formatSyncTimestamp(syncState.last_successful_sync_at)}</span>
                      </div>

                      <SyncProgressAndError job={syncState.latest_job} />
                    </div>

                    <div className="flex shrink-0 flex-wrap items-center gap-2">
                      <Link
                        to={`/repositories/${repo.id}`}
                        className="inline-flex items-center gap-1 rounded-[var(--radius-sm)] border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs font-medium text-blue-700 hover:bg-blue-100"
                      >
                        <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                        View Details
                      </Link>

                      <Button
                        variant="primary"
                        onClick={() => handleTriggerSync(repo)}
                        loading={isSubmitting}
                        disabled={isSubmitting || isJobActive || disconnectingId === repo.id}
                        aria-label={`Sync ${repo.full_name}`}
                        className="px-2.5 py-1.5 text-xs"
                      >
                        <RefreshCw
                          className={`h-3.5 w-3.5 ${isJobActive ? 'animate-spin' : ''}`}
                          aria-hidden="true"
                        />
                        {isJobActive ? 'Syncing...' : 'Sync Now'}
                      </Button>

                      <Button
                        variant="outline"
                        onClick={() => handleToggleHistory(repo.id)}
                        aria-expanded={isExpanded}
                        className="px-2.5 py-1.5 text-xs"
                      >
                        <History className="h-3.5 w-3.5" aria-hidden="true" />
                        Sync History
                        {isExpanded ? (
                          <ChevronUp className="h-3 w-3" aria-hidden="true" />
                        ) : (
                          <ChevronDown className="h-3 w-3" aria-hidden="true" />
                        )}
                      </Button>

                      {isSafeHttpUrl(repo.html_url) && (
                        <a
                          href={repo.html_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 rounded-[var(--radius-sm)] border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                        >
                          GitHub
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </a>
                      )}

                      <Button
                        variant="outline"
                        onClick={() => handleDisconnect(repo)}
                        loading={disconnectingId === repo.id}
                        disabled={Boolean(disconnectingId && disconnectingId !== repo.id)}
                        className="px-2.5 py-1.5 text-xs"
                      >
                        <Unlink className="h-3.5 w-3.5" aria-hidden="true" />
                        Disconnect
                      </Button>
                    </div>
                  </div>

                  {isExpanded && (
                    <RepositorySyncPanel
                      loading={historyState.loading}
                      errorMessage={historyState.error}
                      artifactStatuses={syncState.artifact_statuses}
                      jobs={historyState.jobs}
                      onRefreshHistory={() => loadRepoHistory(repo.id)}
                    />
                  )}
                </div>
              );
            })}
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}
