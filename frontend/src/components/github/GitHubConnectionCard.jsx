import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, ExternalLink, Github, Link2, RefreshCw, Unlink } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import Badge from '../Badge.jsx';
import Button from '../Button.jsx';
import Card from '../Card.jsx';
import ErrorMessage from '../ErrorMessage.jsx';
import Loading from '../Loading.jsx';
import { useAuth } from '../../context/AuthContext.jsx';
import {
  disconnectGitHubRequest,
  getGitHubConnectUrl,
  getGitHubStatusRequest,
} from '../../services/apiClient.js';

const CALLBACK_ERROR_MESSAGES = {
  access_denied: 'GitHub authorization was canceled. No account was linked.',
  provider_error: 'GitHub authorization failed. Please try again.',
  account_already_linked: 'This GitHub account is already linked to another user.',
  oauth_exchange_failed: 'Could not complete GitHub authorization exchange. Please try again.',
};

function formatTimestamp(isoString) {
  if (!isoString) return null;
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleString();
}

export default function GitHubConnectionCard({
  onConnectRedirect = (url) => window.location.assign(url),
  onStatusChange,
}) {
  const { isAuthenticated, executeWithCsrf } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const [statusData, setStatusData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [disconnecting, setDisconnecting] = useState(false);
  const [redirecting, setRedirecting] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [successMessage, setSuccessMessage] = useState('');

  const loadStatus = useCallback(
    async (signal) => {
      if (!isAuthenticated) {
        setStatusData(null);
        setLoading(false);
        return;
      }

      setLoading(true);
      try {
        const data = await getGitHubStatusRequest(signal);
        setStatusData(data);
        onStatusChange?.(data);
      } catch (err) {
        if (err?.name === 'AbortError') return;
        setErrorMessage(err?.message || 'Unable to load GitHub connection status.');
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [isAuthenticated]
  );

  useEffect(() => {
    const githubResult = searchParams.get('github');
    const reason = searchParams.get('reason');
    if (githubResult === 'connected') {
      setSuccessMessage('GitHub account connected successfully.');
      setErrorMessage('');
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.delete('github');
          next.delete('reason');
          return next;
        },
        { replace: true }
      );
    } else if (githubResult === 'error') {
      setErrorMessage(
        CALLBACK_ERROR_MESSAGES[reason] || 'GitHub authorization could not be completed.'
      );
      setSuccessMessage('');
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.delete('github');
          next.delete('reason');
          return next;
        },
        { replace: true }
      );
    }
  }, [searchParams, setSearchParams]);

  useEffect(() => {
    const controller = new AbortController();
    loadStatus(controller.signal);
    return () => controller.abort();
  }, [loadStatus]);

  const handleConnect = () => {
    if (redirecting || disconnecting) return;
    setErrorMessage('');
    setSuccessMessage('');
    setRedirecting(true);
    onConnectRedirect(getGitHubConnectUrl());
  };

  const handleDisconnect = async () => {
    if (disconnecting || redirecting) return;
    setDisconnecting(true);
    setErrorMessage('');
    setSuccessMessage('');
    try {
      const result = await executeWithCsrf((token) => disconnectGitHubRequest(token));
      const nextStatus = {
        connected: false,
        status: result?.status || 'disconnected',
        reauthorization_required: false,
        account: null,
      };
      setStatusData(nextStatus);
      onStatusChange?.(nextStatus);
      setSuccessMessage(result?.message || 'GitHub account disconnected successfully.');
    } catch (err) {
      setErrorMessage(err?.message || 'Failed to disconnect GitHub account.');
    } finally {
      setDisconnecting(false);
    }
  };

  const isConnected = Boolean(statusData?.connected);
  const needsReauth = Boolean(statusData?.reauthorization_required);
  const hasLinkedRecord = isConnected || needsReauth;
  const account = statusData?.account || null;
  const expiryDisplay = formatTimestamp(statusData?.access_token_expires_at);

  let statusBadge = <Badge variant="default">Not Connected</Badge>;
  if (isConnected) {
    statusBadge = <Badge variant="success">Connected</Badge>;
  } else if (needsReauth) {
    statusBadge = <Badge variant="warning">Reauthorization Required</Badge>;
  }

  return (
    <Card
      title="GitHub Account Connection"
      description="Authorize access via GitHub App to link your GitHub identity securely."
    >
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--color-border)] pb-3">
          <span className="text-xs font-medium uppercase tracking-wider text-[var(--color-text-muted)]">
            Connection Status
          </span>
          {statusBadge}
        </div>

        <ErrorMessage title="GitHub connection error" message={errorMessage} />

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
          <div className="py-4">
            <Loading message="Checking GitHub connection..." />
          </div>
        ) : (
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-slate-200 bg-slate-50 text-slate-700">
                <Github className="h-5 w-5" aria-hidden="true" />
              </div>

              <div className="space-y-1">
                {hasLinkedRecord && account ? (
                  <>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-[var(--color-text-primary)]">
                        @{account.login}
                      </span>
                      {account.display_name && (
                        <span className="text-xs text-[var(--color-text-secondary)]">
                          ({account.display_name})
                        </span>
                      )}
                      {account.html_url && /^https?:\/\//i.test(account.html_url) && (
                        <a
                          href={account.html_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-xs font-medium text-blue-600 hover:text-blue-700"
                        >
                          Profile
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </a>
                      )}
                    </div>
                    <p className="text-xs text-[var(--color-text-muted)]">
                      GitHub Account ID: {account.github_user_id}
                      {expiryDisplay ? ` • Access token expires: ${expiryDisplay}` : ''}
                    </p>
                    {needsReauth && (
                      <p className="text-xs font-medium text-amber-800">
                        {statusData?.last_error_message ||
                          'Your GitHub authorization expired or was revoked. Please reconnect.'}
                      </p>
                    )}
                  </>
                ) : (
                  <>
                    <p className="text-sm font-medium text-[var(--color-text-primary)]">
                      No GitHub account linked
                    </p>
                    <p className="text-xs text-[var(--color-text-secondary)]">
                      Connect your GitHub account to enable future repository discovery and analysis.
                    </p>
                  </>
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {(!isConnected || needsReauth) && (
                <Button
                  variant="primary"
                  onClick={handleConnect}
                  loading={redirecting}
                  disabled={disconnecting}
                >
                  {needsReauth ? (
                    <>
                      <RefreshCw className="h-4 w-4" aria-hidden="true" />
                      Reconnect GitHub
                    </>
                  ) : (
                    <>
                      <Link2 className="h-4 w-4" aria-hidden="true" />
                      Connect GitHub
                    </>
                  )}
                </Button>
              )}

              {hasLinkedRecord && (
                <Button
                  variant="outline"
                  onClick={handleDisconnect}
                  loading={disconnecting}
                  disabled={redirecting}
                >
                  <Unlink className="h-4 w-4" aria-hidden="true" />
                  Disconnect GitHub
                </Button>
              )}
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}
