import { useCallback, useEffect, useState } from 'react';
import { BookOpen, ExternalLink, FileText, Tag } from 'lucide-react';
import Badge from '../Badge.jsx';
import EmptyState from '../EmptyState.jsx';
import ErrorMessage from '../ErrorMessage.jsx';
import Loading from '../Loading.jsx';
import PaginationControls from './PaginationControls.jsx';
import {
  getRepositoryDocumentDetailRequest,
  getRepositoryDocumentsRequest,
  getRepositoryReleasesRequest,
} from '../../services/apiClient.js';

function isSafeHttpUrl(url) {
  return typeof url === 'string' && /^https?:\/\//i.test(url);
}

function formatDate(iso) {
  if (!iso) return 'N/A';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? 'N/A' : d.toLocaleString();
}

function formatBytes(bytes) {
  if (typeof bytes !== 'number' || bytes < 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function ReleasesTab({ repositoryId, refreshKey = 0 }) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ releases: [], total: 0, per_page: 10, has_next: false });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadReleases = useCallback(
    async (signal) => {
      setLoading(true);
      setError('');
      try {
        const res = await getRepositoryReleasesRequest(repositoryId, { page, perPage: 10, signal });
        setData(res || { releases: [], total: 0, per_page: 10, has_next: false });
      } catch (err) {
        if (err?.name === 'AbortError') return;
        setError(err?.message || 'Unable to load repository releases.');
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [repositoryId, page]
  );

  useEffect(() => {
    const controller = new AbortController();
    loadReleases(controller.signal);
    return () => controller.abort();
  }, [loadReleases, refreshKey]);

  return (
    <div className="space-y-4">
      <ErrorMessage title="Releases error" message={error} />

      {loading ? (
        <Loading message="Loading releases..." />
      ) : data.releases.length === 0 ? (
        <EmptyState
          icon={Tag}
          title="No synchronized releases found"
          description="No releases have been published or synchronized for this repository yet."
        />
      ) : (
        <div className="divide-y divide-[var(--color-border)] rounded-[var(--radius-md)] border border-[var(--color-border)] bg-white">
          {data.releases.map((rel) => (
            <div key={rel.id} className="space-y-2 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-[var(--color-text-primary)]">
                    {rel.name || rel.tag_name}
                  </span>
                  <Badge variant="info" className="font-mono">
                    {rel.tag_name}
                  </Badge>
                  {rel.is_draft && <Badge variant="warning">Draft</Badge>}
                  {rel.is_prerelease && <Badge variant="default">Pre-release</Badge>}
                </div>
                {isSafeHttpUrl(rel.html_url) && (
                  <a
                    href={rel.html_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-xs text-blue-600 hover:underline"
                  >
                    GitHub <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </a>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-3 text-xs text-[var(--color-text-muted)]">
                <span>Author: {rel.author_login || 'Unknown'}</span>
                <span>Published: {formatDate(rel.published_at || rel.github_created_at)}</span>
                {rel.target_commitish && <span>Target: {rel.target_commitish}</span>}
              </div>
              {rel.body && (
                <pre className="whitespace-pre-wrap break-words rounded-[var(--radius-sm)] bg-slate-50 p-3 font-sans text-xs text-[var(--color-text-secondary)]">
                  {rel.body}
                </pre>
              )}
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

export function DocumentsTab({ repositoryId, refreshKey = 0 }) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ documents: [], total: 0, per_page: 20, has_next: false });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selectedDocId, setSelectedDocId] = useState(null);
  const [detailById, setDetailById] = useState({});
  const [loadingDetailId, setLoadingDetailId] = useState(null);

  const loadDocs = useCallback(
    async (signal) => {
      setLoading(true);
      setError('');
      try {
        const res = await getRepositoryDocumentsRequest(repositoryId, { page, perPage: 20, signal });
        setData(res || { documents: [], total: 0, per_page: 20, has_next: false });
      } catch (err) {
        if (err?.name === 'AbortError') return;
        setError(err?.message || 'Unable to load repository documentation.');
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [repositoryId, page]
  );

  useEffect(() => {
    const controller = new AbortController();
    loadDocs(controller.signal);
    return () => controller.abort();
  }, [loadDocs, refreshKey]);

  const handleSelectDoc = async (doc) => {
    if (selectedDocId === doc.id) {
      setSelectedDocId(null);
      return;
    }
    setSelectedDocId(doc.id);
    if (detailById[doc.id]) return;

    setLoadingDetailId(doc.id);
    try {
      const res = await getRepositoryDocumentDetailRequest(repositoryId, doc.id);
      setDetailById((prev) => ({ ...prev, [doc.id]: res }));
    } catch (err) {
      setDetailById((prev) => ({
        ...prev,
        [doc.id]: { error: err?.message || 'Unable to load document text.' },
      }));
    } finally {
      setLoadingDetailId(null);
    }
  };

  return (
    <div className="space-y-4">
      <ErrorMessage title="Documentation error" message={error} />

      {loading ? (
        <Loading message="Loading repository documentation..." />
      ) : data.documents.length === 0 ? (
        <EmptyState
          icon={BookOpen}
          title="No synchronized documentation files found"
          description="No supported README or documentation files were found or synced yet."
        />
      ) : (
        <div className="divide-y divide-[var(--color-border)] rounded-[var(--radius-md)] border border-[var(--color-border)] bg-white">
          {data.documents.map((doc) => {
            const isSelected = selectedDocId === doc.id;
            const detail = detailById[doc.id];

            return (
              <div key={doc.id} className="p-4 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <FileText className="h-4 w-4 text-slate-500" aria-hidden="true" />
                    <button
                      type="button"
                      onClick={() => handleSelectDoc(doc)}
                      className="text-left font-mono text-xs font-semibold text-blue-700 hover:underline"
                    >
                      {doc.document_path}
                    </button>
                    <Badge variant="info">{doc.doc_type}</Badge>
                    <Badge variant="default">{doc.file_extension}</Badge>
                  </div>
                  <div className="flex items-center gap-3 text-xs text-[var(--color-text-muted)]">
                    <span>{formatBytes(doc.file_size)}</span>
                    <span>Updated: {formatDate(doc.last_fetched_at)}</span>
                    <button
                      type="button"
                      onClick={() => handleSelectDoc(doc)}
                      className="font-medium text-blue-600 hover:underline"
                    >
                      {isSelected ? 'Close Preview' : 'Preview Text'}
                    </button>
                    {isSafeHttpUrl(doc.html_url) && (
                      <a
                        href={doc.html_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-slate-600 hover:underline"
                      >
                        GitHub <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                    )}
                  </div>
                </div>

                {isSelected && (
                  <div className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-slate-50 p-3">
                    {loadingDetailId === doc.id ? (
                      <Loading message="Loading document preview..." />
                    ) : detail?.error ? (
                      <p className="text-xs text-rose-700">{detail.error}</p>
                    ) : (
                      <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words font-mono text-xs text-[var(--color-text-primary)]">
                        {detail?.content_text || ''}
                      </pre>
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
