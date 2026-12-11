import { useCallback, useEffect, useState } from 'react';
import { ExternalLink, MessageSquare, ShieldCheck } from 'lucide-react';
import Badge from '../Badge.jsx';
import EmptyState from '../EmptyState.jsx';
import ErrorMessage from '../ErrorMessage.jsx';
import Loading from '../Loading.jsx';
import PaginationControls from './PaginationControls.jsx';
import {
  getPullRequestReviewsRequest,
  getRepositoryCommentsRequest,
  getRepositoryReviewsRequest,
} from '../../services/apiClient.js';

function isSafeHttpUrl(url) {
  return typeof url === 'string' && /^https?:\/\//i.test(url);
}

function formatDate(iso) {
  if (!iso) return 'N/A';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? 'N/A' : d.toLocaleString();
}

function ReviewStateBadge({ state }) {
  switch (state) {
    case 'APPROVED':
      return <Badge variant="success">APPROVED</Badge>;
    case 'CHANGES_REQUESTED':
      return <Badge variant="error">CHANGES REQUESTED</Badge>;
    case 'DISMISSED':
      return <Badge variant="warning">DISMISSED</Badge>;
    case 'PENDING':
      return <Badge variant="info">PENDING</Badge>;
    default:
      return <Badge variant="default">COMMENTED</Badge>;
  }
}

export function ReviewsTab({ repositoryId, pullRequestFilter = null, onClearFilter, refreshKey = 0 }) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ reviews: [], total: 0, per_page: 15, has_next: false });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    setPage(1);
  }, [pullRequestFilter?.id]);

  const loadReviews = useCallback(
    async (signal) => {
      setLoading(true);
      setError('');
      try {
        const res = pullRequestFilter?.id
          ? await getPullRequestReviewsRequest(repositoryId, pullRequestFilter.id, {
              page,
              perPage: 15,
              signal,
            })
          : await getRepositoryReviewsRequest(repositoryId, { page, perPage: 15, signal });
        setData(res || { reviews: [], total: 0, per_page: 15, has_next: false });
      } catch (err) {
        if (err?.name === 'AbortError') return;
        setError(err?.message || 'Unable to load pull request reviews.');
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [repositoryId, pullRequestFilter?.id, page]
  );

  useEffect(() => {
    const controller = new AbortController();
    loadReviews(controller.signal);
    return () => controller.abort();
  }, [loadReviews, refreshKey]);

  return (
    <div className="space-y-4">
      {pullRequestFilter && (
        <div className="flex items-center justify-between rounded-[var(--radius-sm)] border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-900">
          <span>
            Filtering reviews for PR #{pullRequestFilter.number}: {pullRequestFilter.title}
          </span>
          {onClearFilter && (
            <button
              type="button"
              onClick={onClearFilter}
              className="font-semibold text-blue-700 hover:underline"
            >
              Show All PR Reviews
            </button>
          )}
        </div>
      )}

      <ErrorMessage title="Reviews error" message={error} />

      {loading ? (
        <Loading message="Loading pull request reviews..." />
      ) : data.reviews.length === 0 ? (
        <EmptyState
          icon={ShieldCheck}
          title="No pull request reviews found"
          description="Synchronize pull requests with reviews or clear active PR filters."
        />
      ) : (
        <div className="divide-y divide-[var(--color-border)] rounded-[var(--radius-md)] border border-[var(--color-border)] bg-white">
          {data.reviews.map((rev) => (
            <div key={rev.id} className="space-y-1.5 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <ReviewStateBadge state={rev.state} />
                  <span className="text-xs font-semibold text-[var(--color-text-primary)]">
                    {rev.reviewer_login || 'Deleted user'}
                  </span>
                  {rev.pull_request_number && (
                    <span className="text-xs text-[var(--color-text-secondary)]">
                      on PR #{rev.pull_request_number}
                      {rev.pull_request_title ? ` — ${rev.pull_request_title}` : ''}
                    </span>
                  )}
                </div>
                {isSafeHttpUrl(rev.html_url) && (
                  <a
                    href={rev.html_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-xs text-blue-600 hover:underline"
                  >
                    GitHub <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </a>
                )}
              </div>
              {rev.body && (
                <p className="whitespace-pre-wrap text-xs text-[var(--color-text-secondary)]">
                  {rev.body}
                </p>
              )}
              <div className="flex flex-wrap items-center gap-3 text-[11px] text-[var(--color-text-muted)]">
                <span>Submitted: {formatDate(rev.submitted_at)}</span>
                {rev.commit_sha && <span className="font-mono">Commit: {rev.commit_sha.slice(0, 7)}</span>}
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

const COMMENT_TYPE_LABELS = {
  issue_comment: 'Issue comment',
  pr_review_comment: 'PR review comment',
  commit_comment: 'Commit comment',
};

export function CommentsTab({ repositoryId, refreshKey = 0 }) {
  const [commentType, setCommentType] = useState('');
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ comments: [], total: 0, per_page: 15, has_next: false });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadComments = useCallback(
    async (signal) => {
      setLoading(true);
      setError('');
      try {
        const res = await getRepositoryCommentsRequest(repositoryId, {
          commentType: commentType || undefined,
          page,
          perPage: 15,
          signal,
        });
        setData(res || { comments: [], total: 0, per_page: 15, has_next: false });
      } catch (err) {
        if (err?.name === 'AbortError') return;
        setError(err?.message || 'Unable to load repository comments.');
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [repositoryId, commentType, page]
  );

  useEffect(() => {
    const controller = new AbortController();
    loadComments(controller.signal);
    return () => controller.abort();
  }, [loadComments, refreshKey]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-1.5">
        {[
          { value: '', label: 'All Types' },
          { value: 'issue_comment', label: 'Issue Comments' },
          { value: 'pr_review_comment', label: 'PR Review Comments' },
          { value: 'commit_comment', label: 'Commit Comments' },
        ].map((opt) => (
          <button
            key={opt.value || 'all'}
            type="button"
            onClick={() => {
              setCommentType(opt.value);
              setPage(1);
            }}
            className={`rounded-[var(--radius-sm)] border px-2.5 py-1 text-xs font-medium ${
              commentType === opt.value
                ? 'border-blue-600 bg-blue-50 text-blue-700'
                : 'border-[var(--color-border)] bg-white text-slate-600 hover:bg-slate-50'
            }`}
          >
            {opt.label}
          </button>
        ))}
      </div>

      <ErrorMessage title="Comments error" message={error} />

      {loading ? (
        <Loading message="Loading comments..." />
      ) : data.comments.length === 0 ? (
        <EmptyState
          icon={MessageSquare}
          title="No synchronized comments found"
          description="No comments matched the selected comment type or none have been synchronized yet."
        />
      ) : (
        <div className="divide-y divide-[var(--color-border)] rounded-[var(--radius-md)] border border-[var(--color-border)] bg-white">
          {data.comments.map((comment) => (
            <div key={comment.id} className="space-y-1.5 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="info">
                    {COMMENT_TYPE_LABELS[comment.comment_type] || comment.comment_type}
                  </Badge>
                  <span className="text-xs font-semibold text-[var(--color-text-primary)]">
                    {comment.author_login || 'Deleted user'}
                  </span>
                  {comment.commit_id && comment.commit_sha && (
                    <Badge variant="default" className="font-mono">
                      Commit {comment.commit_sha.slice(0, 7)}
                    </Badge>
                  )}
                  {comment.file_path && (
                    <span className="font-mono text-[11px] text-[var(--color-text-muted)]">
                      {comment.file_path}
                      {comment.line ? `:${comment.line}` : ''}
                    </span>
                  )}
                </div>
                {isSafeHttpUrl(comment.html_url) && (
                  <a
                    href={comment.html_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-xs text-blue-600 hover:underline"
                  >
                    GitHub <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </a>
                )}
              </div>
              <p className="whitespace-pre-wrap break-words text-xs text-[var(--color-text-secondary)]">
                {comment.body}
              </p>
              <div className="flex flex-wrap items-center gap-3 text-[11px] text-[var(--color-text-muted)]">
                <span>Created: {formatDate(comment.github_created_at)}</span>
                {comment.github_updated_at && (
                  <span>Updated: {formatDate(comment.github_updated_at)}</span>
                )}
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
