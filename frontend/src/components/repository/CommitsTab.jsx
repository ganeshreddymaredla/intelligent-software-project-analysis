import { useCallback, useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, ExternalLink, FileCode2, GitCommitHorizontal, Search } from 'lucide-react';
import Badge from '../Badge.jsx';
import EmptyState from '../EmptyState.jsx';
import ErrorMessage from '../ErrorMessage.jsx';
import Loading from '../Loading.jsx';
import PaginationControls from './PaginationControls.jsx';
import {
  getRepositoryCommitDetailRequest,
  getRepositoryCommitsRequest,
} from '../../services/apiClient.js';

function isSafeHttpUrl(url) {
  return typeof url === 'string' && /^https?:\/\//i.test(url);
}

function formatDate(iso) {
  if (!iso) return 'N/A';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? 'N/A' : d.toLocaleString();
}

export default function CommitsTab({ repositoryId, refreshKey = 0 }) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ commits: [], total: 0, per_page: 15, has_next: false });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selectedCommitId, setSelectedCommitId] = useState(null);
  const [detailById, setDetailById] = useState({});
  const [loadingDetailId, setLoadingDetailId] = useState(null);
  const [expandedPatchFiles, setExpandedPatchFiles] = useState({});

  const loadCommits = useCallback(
    async (signal) => {
      setLoading(true);
      setError('');
      try {
        const res = await getRepositoryCommitsRequest(repositoryId, {
          search: search.trim() || undefined,
          page,
          perPage: 15,
          signal,
        });
        setData(res || { commits: [], total: 0, per_page: 15, has_next: false });
      } catch (err) {
        if (err?.name === 'AbortError') return;
        setError(err?.message || 'Unable to load repository commits.');
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [repositoryId, search, page]
  );

  useEffect(() => {
    const controller = new AbortController();
    loadCommits(controller.signal);
    return () => controller.abort();
  }, [loadCommits, refreshKey]);

  const handleSelectCommit = async (commit) => {
    if (selectedCommitId === commit.id) {
      setSelectedCommitId(null);
      return;
    }
    setSelectedCommitId(commit.id);
    if (detailById[commit.id]) return;

    setLoadingDetailId(commit.id);
    try {
      const detail = await getRepositoryCommitDetailRequest(repositoryId, commit.id);
      setDetailById((prev) => ({ ...prev, [commit.id]: detail }));
    } catch (err) {
      setDetailById((prev) => ({
        ...prev,
        [commit.id]: { error: err?.message || 'Unable to load commit files.' },
      }));
    } finally {
      setLoadingDetailId(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="relative max-w-sm">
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
          placeholder="Search commits by message, SHA, or author..."
          aria-label="Search commits"
          className="w-full rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-white py-2 pl-9 pr-3 text-xs focus:border-blue-600 focus:outline-none"
        />
      </div>

      <ErrorMessage title="Commits error" message={error} />

      {loading ? (
        <Loading message="Loading commits..." />
      ) : data.commits.length === 0 ? (
        <EmptyState
          icon={GitCommitHorizontal}
          title="No synchronized commits found"
          description="Synchronize this repository or adjust your search query."
        />
      ) : (
        <div className="divide-y divide-[var(--color-border)] rounded-[var(--radius-md)] border border-[var(--color-border)] bg-white">
          {data.commits.map((commit) => {
            const isSelected = selectedCommitId === commit.id;
            const detail = detailById[commit.id];

            return (
              <div key={commit.id} className="p-4 space-y-3">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => handleSelectCommit(commit)}
                        aria-expanded={isSelected}
                        className="inline-flex items-center gap-1 text-left text-sm font-semibold text-[var(--color-text-primary)] hover:text-blue-700"
                      >
                        {isSelected ? (
                          <ChevronDown className="h-4 w-4 shrink-0" aria-hidden="true" />
                        ) : (
                          <ChevronRight className="h-4 w-4 shrink-0" aria-hidden="true" />
                        )}
                        <span>{commit.message_summary}</span>
                      </button>
                      <Badge variant="default" className="font-mono">
                        {commit.sha.slice(0, 7)}
                      </Badge>
                    </div>
                    <div className="flex flex-wrap items-center gap-3 text-xs text-[var(--color-text-muted)]">
                      <span>Author: {commit.author_login || commit.author_name || 'Unknown'}</span>
                      <span>Committed: {formatDate(commit.committed_at || commit.authored_at)}</span>
                      <span>{commit.files_count} files</span>
                      <span className="text-emerald-700">+{commit.additions}</span>
                      <span className="text-rose-700">-{commit.deletions}</span>
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-3">
                    <button
                      type="button"
                      onClick={() => handleSelectCommit(commit)}
                      className="text-xs font-medium text-blue-600 hover:underline"
                    >
                      {isSelected ? 'Hide Files' : 'Inspect Files'}
                    </button>
                    {isSafeHttpUrl(commit.html_url) && (
                      <a
                        href={commit.html_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-xs text-slate-600 hover:underline"
                      >
                        GitHub <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                    )}
                  </div>
                </div>

                {isSelected && (
                  <div className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-slate-50/70 p-3 space-y-3">
                    <pre className="whitespace-pre-wrap break-words font-sans text-xs text-[var(--color-text-secondary)]">
                      {commit.message}
                    </pre>

                    {loadingDetailId === commit.id ? (
                      <Loading message="Loading changed files..." />
                    ) : detail?.error ? (
                      <p className="text-xs text-rose-700">{detail.error}</p>
                    ) : detail?.files?.length ? (
                      <div className="space-y-2">
                        <p className="text-xs font-semibold text-[var(--color-text-secondary)]">
                          Changed Files ({detail.files.length})
                        </p>
                        {detail.files.map((file) => {
                          const patchOpen = Boolean(expandedPatchFiles[file.id]);
                          return (
                            <div
                              key={file.id}
                              className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-white p-2.5 space-y-2"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                                <div className="flex flex-wrap items-center gap-2 min-w-0">
                                  <FileCode2 className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                                  <span className="truncate font-mono text-[var(--color-text-primary)]">
                                    {file.file_path}
                                  </span>
                                  <Badge variant="default">{file.status}</Badge>
                                  {file.previous_filename && (
                                    <span className="text-[11px] text-[var(--color-text-muted)]">
                                      from {file.previous_filename}
                                    </span>
                                  )}
                                </div>
                                <div className="flex items-center gap-2">
                                  <span className="text-emerald-700">+{file.additions}</span>
                                  <span className="text-rose-700">-{file.deletions}</span>
                                  {file.has_patch ? (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        setExpandedPatchFiles((prev) => ({
                                          ...prev,
                                          [file.id]: !prev[file.id],
                                        }))
                                      }
                                      className="text-xs font-medium text-blue-600 hover:underline"
                                    >
                                      {patchOpen ? 'Hide Patch' : 'Show Patch'}
                                    </button>
                                  ) : (
                                    <span className="text-[11px] text-[var(--color-text-muted)]">
                                      Patch omitted
                                    </span>
                                  )}
                                </div>
                              </div>
                              {patchOpen && file.patch && (
                                <pre className="max-h-64 overflow-auto rounded bg-slate-900 p-2.5 font-mono text-[11px] text-slate-100">
                                  {file.patch}
                                </pre>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="text-xs text-[var(--color-text-muted)]">
                        No changed file records recorded for this commit yet.
                      </p>
                    )}
                  </div>
                )}
              </div>
            );
          })}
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
