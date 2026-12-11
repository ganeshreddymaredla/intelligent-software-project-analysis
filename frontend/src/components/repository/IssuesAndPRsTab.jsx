import { useCallback, useEffect, useState } from 'react';
import { CircleDot, ExternalLink, GitMerge, GitPullRequest, Search } from 'lucide-react';
import Badge from '../Badge.jsx';
import EmptyState from '../EmptyState.jsx';
import ErrorMessage from '../ErrorMessage.jsx';
import Loading from '../Loading.jsx';
import PaginationControls from './PaginationControls.jsx';
import {
  getRepositoryIssuesRequest,
  getRepositoryPullRequestsRequest,
} from '../../services/apiClient.js';

function isSafeHttpUrl(url) {
  return typeof url === 'string' && /^https?:\/\//i.test(url);
}

function formatDate(iso) {
  if (!iso) return 'N/A';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? 'N/A' : d.toLocaleString();
}

export function IssuesTab({ repositoryId, refreshKey = 0 }) {
  const [stateFilter, setStateFilter] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ issues: [], total: 0, per_page: 10, has_next: false });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadIssues = useCallback(
    async (signal) => {
      setLoading(true);
      setError('');
      try {
        const res = await getRepositoryIssuesRequest(repositoryId, {
          state: stateFilter || undefined,
          search: search.trim() || undefined,
          page,
          perPage: 10,
          signal,
        });
        setData(res || { issues: [], total: 0, per_page: 10, has_next: false });
      } catch (err) {
        if (err?.name === 'AbortError') return;
        setError(err?.message || 'Unable to load repository issues.');
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [repositoryId, stateFilter, search, page]
  );

  useEffect(() => {
    const controller = new AbortController();
    loadIssues(controller.signal);
    return () => controller.abort();
  }, [loadIssues, refreshKey]);

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative max-w-xs flex-1">
          <Search
            className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
            aria-hidden="true"
          />
          <input
            type="search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search issues..."
            aria-label="Search issues"
            className="w-full rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-white py-2 pl-9 pr-3 text-xs focus:border-blue-600 focus:outline-none"
          />
        </div>
        <div className="flex items-center gap-1.5">
          {['', 'open', 'closed'].map((val) => (
            <button
              key={val || 'all'}
              type="button"
              onClick={() => {
                setStateFilter(val);
                setPage(1);
              }}
              className={`rounded-[var(--radius-sm)] border px-2.5 py-1 text-xs font-medium ${
                stateFilter === val
                  ? 'border-blue-600 bg-blue-50 text-blue-700'
                  : 'border-[var(--color-border)] bg-white text-slate-600 hover:bg-slate-50'
              }`}
            >
              {val ? val[0].toUpperCase() + val.slice(1) : 'All'}
            </button>
          ))}
        </div>
      </div>

      <ErrorMessage title="Issues error" message={error} />

      {loading ? (
        <Loading message="Loading issues..." />
      ) : data.issues.length === 0 ? (
        <EmptyState
          icon={CircleDot}
          title="No synchronized issues found"
          description="No issues matched your filters or none have been synchronized yet."
        />
      ) : (
        <div className="divide-y divide-[var(--color-border)] rounded-[var(--radius-md)] border border-[var(--color-border)] bg-white">
          {data.issues.map((issue) => (
            <div key={issue.id} className="space-y-1.5 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2 min-w-0">
                  <Badge variant={issue.state === 'open' ? 'success' : 'default'}>
                    {issue.state}
                  </Badge>
                  <span className="text-xs font-mono text-[var(--color-text-muted)]">
                    #{issue.number}
                  </span>
                  <span className="text-sm font-semibold text-[var(--color-text-primary)]">
                    {issue.title}
                  </span>
                </div>
                {isSafeHttpUrl(issue.html_url) && (
                  <a
                    href={issue.html_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-xs text-blue-600 hover:underline"
                  >
                    GitHub <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </a>
                )}
              </div>
              {issue.body && (
                <p className="line-clamp-2 whitespace-pre-wrap text-xs text-[var(--color-text-secondary)]">
                  {issue.body}
                </p>
              )}
              <div className="flex flex-wrap items-center gap-3 text-[11px] text-[var(--color-text-muted)]">
                <span>Author: {issue.author_login || 'Deleted user'}</span>
                <span>Comments: {issue.comments_count}</span>
                <span>Updated: {formatDate(issue.github_updated_at)}</span>
              </div>
            </div>
          ))}
        </div>
      )}

      <PaginationControls
        page={page}
        total={data.total}
        perPage={data.per_page}
        hasNext={data.has_next}
        onPageChange={setPage}
      />
    </div>
  );
}

export function PullRequestsTab({ repositoryId, refreshKey = 0, onInspectReviews }) {
  const [stateFilter, setStateFilter] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ pull_requests: [], total: 0, per_page: 10, has_next: false });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadPRs = useCallback(
    async (signal) => {
      setLoading(true);
      setError('');
      try {
        const res = await getRepositoryPullRequestsRequest(repositoryId, {
          state: stateFilter || undefined,
          search: search.trim() || undefined,
          page,
          perPage: 10,
          signal,
        });
        setData(res || { pull_requests: [], total: 0, per_page: 10, has_next: false });
      } catch (err) {
        if (err?.name === 'AbortError') return;
        setError(err?.message || 'Unable to load pull requests.');
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [repositoryId, stateFilter, search, page]
  );

  useEffect(() => {
    const controller = new AbortController();
    loadPRs(controller.signal);
    return () => controller.abort();
  }, [loadPRs, refreshKey]);

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative max-w-xs flex-1">
          <Search
            className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
            aria-hidden="true"
          />
          <input
            type="search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search pull requests..."
            aria-label="Search pull requests"
            className="w-full rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-white py-2 pl-9 pr-3 text-xs focus:border-blue-600 focus:outline-none"
          />
        </div>
        <div className="flex items-center gap-1.5">
          {['', 'open', 'closed'].map((val) => (
            <button
              key={val || 'all'}
              type="button"
              onClick={() => {
                setStateFilter(val);
                setPage(1);
              }}
              className={`rounded-[var(--radius-sm)] border px-2.5 py-1 text-xs font-medium ${
                stateFilter === val
                  ? 'border-blue-600 bg-blue-50 text-blue-700'
                  : 'border-[var(--color-border)] bg-white text-slate-600 hover:bg-slate-50'
              }`}
            >
              {val ? val[0].toUpperCase() + val.slice(1) : 'All'}
            </button>
          ))}
        </div>
      </div>

      <ErrorMessage title="Pull requests error" message={error} />

      {loading ? (
        <Loading message="Loading pull requests..." />
      ) : data.pull_requests.length === 0 ? (
        <EmptyState
          icon={GitPullRequest}
          title="No synchronized pull requests found"
          description="No pull requests matched your filters or none have been synchronized yet."
        />
      ) : (
        <div className="divide-y divide-[var(--color-border)] rounded-[var(--radius-md)] border border-[var(--color-border)] bg-white">
          {data.pull_requests.map((pr) => (
            <div key={pr.id} className="space-y-1.5 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2 min-w-0">
                  {pr.is_merged ? (
                    <Badge variant="info" className="gap-1">
                      <GitMerge className="h-3 w-3" aria-hidden="true" />
                      Merged
                    </Badge>
                  ) : (
                    <Badge variant={pr.state === 'open' ? 'success' : 'default'}>{pr.state}</Badge>
                  )}
                  {pr.is_draft && <Badge variant="warning">Draft</Badge>}
                  <span className="text-xs font-mono text-[var(--color-text-muted)]">
                    #{pr.number}
                  </span>
                  <span className="text-sm font-semibold text-[var(--color-text-primary)]">
                    {pr.title}
                  </span>
                </div>
                <div className="flex items-center gap-3">
                  {onInspectReviews && (
                    <button
                      type="button"
                      onClick={() => onInspectReviews(pr)}
                      className="text-xs font-medium text-blue-600 hover:underline"
                    >
                      Reviews
                    </button>
                  )}
                  {isSafeHttpUrl(pr.html_url) && (
                    <a
                      href={pr.html_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-xs text-blue-600 hover:underline"
                    >
                      GitHub <ExternalLink className="h-3 w-3" aria-hidden="true" />
                    </a>
                  )}
                </div>
              </div>
              {pr.body && (
                <p className="line-clamp-2 whitespace-pre-wrap text-xs text-[var(--color-text-secondary)]">
                  {pr.body}
                </p>
              )}
              <div className="flex flex-wrap items-center gap-3 text-[11px] text-[var(--color-text-muted)]">
                <span>Author: {pr.author_login || 'Deleted user'}</span>
                <span className="font-mono">
                  {pr.head_ref} → {pr.base_ref}
                </span>
                <span>Updated: {formatDate(pr.github_updated_at)}</span>
              </div>
            </div>
          ))}
        </div>
      )}

      <PaginationControls
        page={page}
        total={data.total}
        perPage={data.per_page}
        hasNext={data.has_next}
        onPageChange={setPage}
      />
    </div>
  );
}
