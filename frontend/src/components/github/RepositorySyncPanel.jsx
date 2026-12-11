import { AlertCircle, CheckCircle2, Clock, RefreshCw, XCircle } from 'lucide-react';
import Badge from '../Badge.jsx';
import Loading from '../Loading.jsx';

const STAGE_LABELS = {
  metadata: 'Repository metadata',
  branches: 'Branches',
  labels: 'Labels',
  milestones: 'Milestones',
  issues: 'Issues',
  pull_requests: 'Pull requests',
  commits: 'Commits',
  commit_files: 'Commit files',
  pr_reviews: 'PR reviews',
  comments: 'Comments',
  releases: 'Releases',
  documents: 'Documents',
};

export const ACTIVE_SYNC_STATUSES = new Set(['pending', 'running']);

export function formatSyncTimestamp(isoString) {
  if (!isoString) return 'Never';
  const date = new Date(isoString);
  return Number.isNaN(date.getTime()) ? 'Never' : date.toLocaleString();
}

export function SyncStatusBadge({ status }) {
  switch (status) {
    case 'pending':
      return (
        <Badge variant="info" className="gap-1">
          <Clock className="h-3 w-3" aria-hidden="true" />
          Pending
        </Badge>
      );
    case 'running':
      return (
        <Badge variant="info" className="gap-1">
          <RefreshCw className="h-3 w-3 animate-spin" aria-hidden="true" />
          Syncing
        </Badge>
      );
    case 'completed':
      return (
        <Badge variant="success" className="gap-1">
          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
          Synced
        </Badge>
      );
    case 'partially_completed':
      return (
        <Badge variant="warning" className="gap-1">
          <AlertCircle className="h-3 w-3" aria-hidden="true" />
          Partial
        </Badge>
      );
    case 'failed':
      return (
        <Badge variant="error" className="gap-1">
          <XCircle className="h-3 w-3" aria-hidden="true" />
          Failed
        </Badge>
      );
    case 'cancelled':
      return (
        <Badge variant="warning" className="gap-1">
          <AlertCircle className="h-3 w-3" aria-hidden="true" />
          Cancelled
        </Badge>
      );
    default:
      return <Badge variant="default">Not synced</Badge>;
  }
}

export function SyncProgressAndError({ job }) {
  if (!job) return null;

  const isActive = ACTIVE_SYNC_STATUSES.has(job.status);
  const hasFailure =
    job.status === 'failed' ||
    job.status === 'partially_completed' ||
    job.status === 'cancelled';
  const stageText = job.current_stage ? STAGE_LABELS[job.current_stage] || job.current_stage : 'Queued';
  const pct = Math.max(0, Math.min(100, Number(job.progress_percent || 0)));

  return (
    <div className="space-y-2 pt-1">
      {isActive && (
        <div className="rounded-[var(--radius-sm)] border border-blue-100 bg-blue-50/70 px-3 py-2">
          <div className="flex items-center justify-between text-xs font-medium text-blue-900">
            <span>
              {job.status === 'pending' ? 'Queued for background worker' : `Stage: ${stageText}`}
            </span>
            <span>
              {pct}% ({job.stages_completed}/{job.stages_total} stages, {job.items_processed} items)
            </span>
          </div>
          <div
            role="progressbar"
            aria-valuenow={pct}
            aria-valuemin={0}
            aria-valuemax={100}
            className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-blue-200"
          >
            <div
              className="h-full rounded-full bg-blue-600 transition-all duration-300"
              style={{ width: `${pct}%` }}
            />
          </div>
        </div>
      )}

      {hasFailure && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-[var(--radius-sm)] border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
        >
          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" aria-hidden="true" />
          <div className="min-w-0">
            <span className="font-semibold">
              {job.status === 'partially_completed'
                ? 'Synchronization partially completed: '
                : job.status === 'cancelled'
                  ? 'Synchronization stopped: '
                  : 'Synchronization failed: '}
            </span>
            <span>{job.error_summary || 'Check your GitHub connection permissions and retry.'}</span>
          </div>
        </div>
      )}
    </div>
  );
}

export default function RepositorySyncPanel({
  loading,
  errorMessage,
  artifactStatuses = [],
  jobs = [],
  onRefreshHistory,
}) {
  return (
    <div className="mt-3 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-slate-50/70 p-3.5 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-xs font-semibold uppercase tracking-wide text-[var(--color-text-secondary)]">
          Synchronization Details & Recent Jobs
        </h4>
        <button
          type="button"
          onClick={onRefreshHistory}
          className="inline-flex items-center gap-1 rounded-[var(--radius-sm)] border border-slate-300 bg-white px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-3 w-3" aria-hidden="true" />
          Refresh
        </button>
      </div>

      {loading ? (
        <div className="py-3">
          <Loading message="Loading synchronization history..." />
        </div>
      ) : errorMessage ? (
        <p className="text-xs text-rose-700">{errorMessage}</p>
      ) : (
        <>
          {artifactStatuses.length > 0 && (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
              {artifactStatuses.map((art) => (
                <div
                  key={art.artifact_type}
                  className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-white px-2.5 py-2"
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="truncate text-xs font-medium text-[var(--color-text-primary)]">
                      {STAGE_LABELS[art.artifact_type] || art.artifact_type}
                    </span>
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[11px] text-[var(--color-text-muted)]">
                    <span className="capitalize">{art.status}</span>
                    <span>{art.items_synced} items</span>
                  </div>
                </div>
              ))}
            </div>
          )}

          {jobs.length === 0 ? (
            <p className="text-xs text-[var(--color-text-muted)]">
              No synchronization jobs have been started for this repository yet.
            </p>
          ) : (
            <div className="divide-y divide-[var(--color-border)] rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-white">
              {jobs.map((job) => (
                <div
                  key={job.id}
                  className="flex flex-col gap-1 px-3 py-2 text-xs sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <SyncStatusBadge status={job.status} />
                    <span className="font-medium capitalize text-[var(--color-text-primary)]">
                      {job.job_type} sync
                    </span>
                    <span className="text-[var(--color-text-muted)]">
                      {job.stages_completed}/{job.stages_total} stages • {job.items_processed} items
                    </span>
                    {job.retry_count > 0 && (
                      <span className="text-[var(--color-text-muted)]">
                        Retries: {job.retry_count}/{job.max_retries}
                      </span>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-3 text-[11px] text-[var(--color-text-muted)]">
                    <span>Started: {formatSyncTimestamp(job.created_at)}</span>
                    {job.completed_at && (
                      <span>Finished: {formatSyncTimestamp(job.completed_at)}</span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
