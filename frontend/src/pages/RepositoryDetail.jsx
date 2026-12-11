import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  BookOpen,
  CircleDot,
  Code2,
  ExternalLink,
  GitBranch,
  GitCommitHorizontal,
  GitPullRequest,
  Globe,
  Lock,
  MessageSquare,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Tag,
} from 'lucide-react';
import Badge from '../components/Badge.jsx';
import Button from '../components/Button.jsx';
import Card from '../components/Card.jsx';
import ErrorMessage from '../components/ErrorMessage.jsx';
import Loading from '../components/Loading.jsx';
import PageHeader from '../components/PageHeader.jsx';
import RepositorySyncPanel, {
  ACTIVE_SYNC_STATUSES,
  SyncProgressAndError,
  SyncStatusBadge,
  formatSyncTimestamp,
} from '../components/github/RepositorySyncPanel.jsx';
import CommitsTab from '../components/repository/CommitsTab.jsx';
import { IssuesTab, PullRequestsTab } from '../components/repository/IssuesAndPRsTab.jsx';
import { DocumentsTab, ReleasesTab } from '../components/repository/ReleasesAndDocsTab.jsx';
import { CommentsTab, ReviewsTab } from '../components/repository/ReviewsAndCommentsTab.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { useDocumentTitle } from '../hooks/useDocumentTitle.js';
import {
  getRepositoryOverviewRequest,
  getRepositorySyncJobsRequest,
  triggerRepositorySyncRequest,
} from '../services/apiClient.js';

const TABS = [
  { id: 'overview', label: 'Overview' },
  { id: 'issues', label: 'Issues' },
  { id: 'pull_requests', label: 'Pull Requests' },
  { id: 'commits', label: 'Commits' },
  { id: 'reviews', label: 'Reviews' },
  { id: 'comments', label: 'Comments' },
  { id: 'releases', label: 'Releases' },
  { id: 'documents', label: 'Documentation' },
  { id: 'sync_history', label: 'Sync History' },
];

function isSafeHttpUrl(url) {
  return typeof url === 'string' && /^https?:\/\//i.test(url);
}

export default function RepositoryDetail() {
  const { repositoryId } = useParams();
  const { executeWithCsrf } = useAuth();
  const [overview, setOverview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [syncError, setSyncError] = useState('');
  const [submittingSync, setSubmittingSync] = useState(false);
  const [activeTab, setActiveTab] = useState('overview');
  const [refreshKey, setRefreshKey] = useState(0);
  const [prReviewFilter, setPrReviewFilter] = useState(null);
  const [jobsState, setJobsState] = useState({ loading: false, error: '', jobs: [] });
  const pollingRef = useRef(false);

  const repo = overview?.repository;
  const counts = overview?.artifact_counts;
  const syncStatus = overview?.sync_status;
  const latestJob = syncStatus?.latest_job;
  const isJobActive = ACTIVE_SYNC_STATUSES.has(syncStatus?.sync_status);

  useDocumentTitle(repo?.full_name || 'Repository Details');

  const loadOverview = useCallback(
    async (signal) => {
      if (!repositoryId) return;
      setError('');
      try {
        const res = await getRepositoryOverviewRequest(repositoryId, signal);
        setOverview(res);
      } catch (err) {
        if (err?.name === 'AbortError') return;
        setError(err?.message || 'Unable to load repository details.');
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [repositoryId]
  );

  const loadSyncJobs = useCallback(async () => {
    if (!repositoryId) return;
    setJobsState((prev) => ({ ...prev, loading: true, error: '' }));
    try {
      const res = await getRepositorySyncJobsRequest(repositoryId, { page: 1, perPage: 15 });
      setJobsState({ loading: false, error: '', jobs: res?.jobs || [] });
    } catch (err) {
      setJobsState((prev) => ({
        ...prev,
        loading: false,
        error: err?.message || 'Unable to load synchronization history.',
      }));
    }
  }, [repositoryId]);

  useEffect(() => {
    setLoading(true);
    const controller = new AbortController();
    loadOverview(controller.signal);
    return () => controller.abort();
  }, [loadOverview]);

  useEffect(() => {
    if (activeTab === 'sync_history') {
      loadSyncJobs();
    }
  }, [activeTab, loadSyncJobs, refreshKey]);

  useEffect(() => {
    if (!isJobActive || !repositoryId) return undefined;
    const timer = window.setInterval(async () => {
      if (pollingRef.current) return;
      pollingRef.current = true;
      try {
        const res = await getRepositoryOverviewRequest(repositoryId);
        setOverview(res);
        setRefreshKey((k) => k + 1);
      } catch {
        // Ignore transient poll errors cleanly.
      } finally {
        pollingRef.current = false;
      }
    }, 2500);
    return () => window.clearInterval(timer);
  }, [isJobActive, repositoryId]);

  const handleTriggerSync = async () => {
    if (!repositoryId || submittingSync || isJobActive) return;
    setSubmittingSync(true);
    setSyncError('');
    try {
      const job = await executeWithCsrf((token) => triggerRepositorySyncRequest(repositoryId, token));
      setOverview((prev) =>
        prev
          ? {
              ...prev,
              sync_status: {
                ...(prev.sync_status || {}),
                sync_status: job.status,
                active_job: job,
                latest_job: job,
              },
            }
          : prev
      );
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setSyncError(err?.message || 'Failed to enqueue synchronization job.');
    } finally {
      setSubmittingSync(false);
    }
  };

  if (loading) {
    return (
      <div className="py-12">
        <Loading message="Loading repository workspace..." />
      </div>
    );
  }

  if (error && !repo) {
    return (
      <div className="space-y-4">
        <Link
          to="/repositories"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-blue-600 hover:underline"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          Back to Repositories
        </Link>
        <ErrorMessage title="Repository unavailable" message={error} />
      </div>
    );
  }

  const statItems = [
    { id: 'issues', label: 'Issues', value: counts?.issues ?? 0, icon: CircleDot },
    { id: 'pull_requests', label: 'Pull Requests', value: counts?.pull_requests ?? 0, icon: GitPullRequest },
    { id: 'commits', label: 'Commits', value: counts?.commits ?? 0, icon: GitCommitHorizontal },
    { id: 'reviews', label: 'Reviews', value: counts?.pr_reviews ?? 0, icon: ShieldCheck },
    { id: 'comments', label: 'Comments', value: counts?.comments ?? 0, icon: MessageSquare },
    { id: 'releases', label: 'Releases', value: counts?.releases ?? 0, icon: Tag },
    { id: 'documents', label: 'Documentation', value: counts?.documents ?? 0, icon: BookOpen },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-2">
        <Link
          to="/repositories"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-blue-600 hover:underline"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          Back to Repositories
        </Link>
        {repo && isSafeHttpUrl(repo.html_url) && (
          <a
            href={repo.html_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 rounded-[var(--radius-sm)] border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            View on GitHub <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
          </a>
        )}
      </div>

      <PageHeader
        title={repo?.full_name || 'Repository'}
        description={repo?.description || 'Synchronized engineering artifact workspace.'}
        badge={repo?.visibility}
        action={
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              onClick={() => {
                loadOverview();
                setRefreshKey((k) => k + 1);
              }}
              className="px-3 py-1.5 text-xs"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              Refresh
            </Button>
            <Button
              variant="primary"
              onClick={handleTriggerSync}
              loading={submittingSync}
              disabled={submittingSync || isJobActive}
              className="px-3 py-1.5 text-xs"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isJobActive ? 'animate-spin' : ''}`}
                aria-hidden="true"
              />
              {isJobActive ? 'Syncing...' : 'Sync Now'}
            </Button>
          </div>
        }
      />

      <ErrorMessage title="Synchronization error" message={syncError} />

      {/* Overview metadata bar */}
      <div className="flex flex-wrap items-center gap-3 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)] px-4 py-3 text-xs text-[var(--color-text-secondary)]">
        <span className="inline-flex items-center gap-1 font-medium text-[var(--color-text-primary)]">
          {repo?.visibility === 'private' ? (
            <Lock className="h-3.5 w-3.5 text-amber-600" aria-hidden="true" />
          ) : repo?.visibility === 'internal' ? (
            <ShieldAlert className="h-3.5 w-3.5 text-blue-600" aria-hidden="true" />
          ) : (
            <Globe className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
          )}
          {repo?.visibility}
        </span>
        <span>Owner: {repo?.owner_login}</span>
        {repo?.language && (
          <span className="inline-flex items-center gap-1">
            <Code2 className="h-3.5 w-3.5" aria-hidden="true" />
            {repo.language}
          </span>
        )}
        <span className="inline-flex items-center gap-1">
          <GitBranch className="h-3.5 w-3.5" aria-hidden="true" />
          {repo?.default_branch}
        </span>
        <span>Last synced: {formatSyncTimestamp(syncStatus?.last_successful_sync_at)}</span>
        <SyncStatusBadge status={syncStatus?.sync_status || 'idle'} />
      </div>

      <SyncProgressAndError job={latestJob} />

      {/* Artifact overview counts grid */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
        {statItems.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setActiveTab(item.id)}
              className={`rounded-[var(--radius-md)] border p-3 text-left transition-colors ${
                activeTab === item.id
                  ? 'border-blue-600 bg-blue-50/70'
                  : 'border-[var(--color-border)] bg-[var(--color-surface)] hover:bg-slate-50'
              }`}
            >
              <div className="flex items-center justify-between text-slate-500">
                <span className="text-xs font-medium">{item.label}</span>
                <Icon className="h-4 w-4" aria-hidden="true" />
              </div>
              <p className="mt-1.5 text-xl font-semibold text-[var(--color-text-primary)]">
                {item.value}
              </p>
            </button>
          );
        })}
      </div>

      {/* Tab navigation bar */}
      <nav aria-label="Repository artifact sections" className="flex flex-wrap gap-1.5 border-b border-[var(--color-border)] pb-2">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setActiveTab(tab.id)}
            aria-current={activeTab === tab.id ? 'page' : undefined}
            className={`rounded-[var(--radius-sm)] px-3 py-1.5 text-xs font-medium transition-colors ${
              activeTab === tab.id
                ? 'bg-blue-600 text-white'
                : 'bg-white text-slate-600 hover:bg-slate-100'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </nav>

      {/* Active tab body */}
      {activeTab === 'overview' && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Repository Metadata" description="Canonical metadata stored in PostgreSQL.">
            <dl className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <dt className="text-[var(--color-text-muted)]">Full Name</dt>
                <dd className="font-medium text-[var(--color-text-primary)]">{repo?.full_name}</dd>
              </div>
              <div>
                <dt className="text-[var(--color-text-muted)]">Default Branch</dt>
                <dd className="font-mono text-[var(--color-text-primary)]">{repo?.default_branch}</dd>
              </div>
              <div>
                <dt className="text-[var(--color-text-muted)]">Branches / Labels / Milestones</dt>
                <dd className="text-[var(--color-text-primary)]">
                  {counts?.branches ?? 0} branches • {counts?.labels ?? 0} labels • {counts?.milestones ?? 0} milestones
                </dd>
              </div>
              <div>
                <dt className="text-[var(--color-text-muted)]">Stars / Forks / Open Issues</dt>
                <dd className="text-[var(--color-text-primary)]">
                  {repo?.stargazers_count ?? 0} / {repo?.forks_count ?? 0} / {repo?.open_issues_count ?? 0}
                </dd>
              </div>
            </dl>
          </Card>

          <Card
            title="Per-Artifact Synchronization Status"
            description="Stage outcomes from your latest synchronization run."
          >
            {(syncStatus?.artifact_statuses || []).length === 0 ? (
              <p className="text-xs text-[var(--color-text-muted)]">
                No artifact synchronization has completed for your account yet. Click Sync Now to begin.
              </p>
            ) : (
              <div className="space-y-2">
                {syncStatus.artifact_statuses.map((st) => (
                  <div
                    key={st.artifact_type}
                    className="flex items-center justify-between gap-2 rounded-[var(--radius-sm)] border border-[var(--color-border)] px-3 py-2 text-xs"
                  >
                    <div className="min-w-0">
                      <span className="font-medium capitalize text-[var(--color-text-primary)]">
                        {st.artifact_type.replace('_', ' ')}
                      </span>
                      {st.error_summary && (
                        <p className="mt-0.5 text-[11px] text-rose-700">{st.error_summary}</p>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <span className="text-[var(--color-text-muted)]">{st.items_synced} items</span>
                      <Badge
                        variant={
                          st.status === 'completed'
                            ? 'success'
                            : st.status === 'failed'
                              ? 'error'
                              : st.status === 'running'
                                ? 'info'
                                : 'default'
                        }
                      >
                        {st.status}
                      </Badge>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}

      {activeTab === 'issues' && <IssuesTab repositoryId={repositoryId} refreshKey={refreshKey} />}

      {activeTab === 'pull_requests' && (
        <PullRequestsTab
          repositoryId={repositoryId}
          refreshKey={refreshKey}
          onInspectReviews={(pr) => {
            setPrReviewFilter(pr);
            setActiveTab('reviews');
          }}
        />
      )}

      {activeTab === 'commits' && <CommitsTab repositoryId={repositoryId} refreshKey={refreshKey} />}

      {activeTab === 'reviews' && (
        <ReviewsTab
          repositoryId={repositoryId}
          pullRequestFilter={prReviewFilter}
          onClearFilter={() => setPrReviewFilter(null)}
          refreshKey={refreshKey}
        />
      )}

      {activeTab === 'comments' && <CommentsTab repositoryId={repositoryId} refreshKey={refreshKey} />}

      {activeTab === 'releases' && <ReleasesTab repositoryId={repositoryId} refreshKey={refreshKey} />}

      {activeTab === 'documents' && <DocumentsTab repositoryId={repositoryId} refreshKey={refreshKey} />}

      {activeTab === 'sync_history' && (
        <RepositorySyncPanel
          loading={jobsState.loading}
          errorMessage={jobsState.error}
          artifactStatuses={syncStatus?.artifact_statuses || []}
          jobs={jobsState.jobs}
          onRefreshHistory={() => {
            loadOverview();
            loadSyncJobs();
          }}
        />
      )}
    </div>
  );
}
