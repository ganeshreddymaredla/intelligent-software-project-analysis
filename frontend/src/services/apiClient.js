import API_CONFIG from './apiConfig.js';

export class ApiError extends Error {
  constructor({
    status = 0,
    message = 'Request failed.',
    errors = null,
    retryAfter = null,
    isNetworkError = false,
  }) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.errors = errors;
    this.retryAfter = retryAfter;
    this.isNetworkError = isNetworkError;
  }
}

function cleanValidationMessage(rawMessage) {
  if (typeof rawMessage !== 'string' || !rawMessage.trim()) {
    return 'Please check your input and try again.';
  }
  return rawMessage.replace(/^Value error,\s*/i, '').trim();
}

function buildErrorMessage(status, data, retryAfter) {
  const detail = typeof data?.detail === 'string' ? data.detail.trim() : '';

  if (status === 401) {
    return detail || 'Authentication is required. Please sign in.';
  }
  if (status === 403) {
    return detail || 'Access denied. Please refresh and try again.';
  }
  if (status === 409) {
    return detail || 'An account with this email already exists.';
  }
  if (status === 422) {
    if (Array.isArray(data?.errors) && data.errors.length > 0) {
      return cleanValidationMessage(data.errors[0]?.msg);
    }
    return detail || 'Please check your input and try again.';
  }
  if (status === 429) {
    if (retryAfter) {
      return `Too many attempts. Please wait ${retryAfter} seconds and try again.`;
    }
    return 'Too many attempts. Please try again later.';
  }
  if (status >= 500) {
    return 'A server error occurred. Please try again later.';
  }
  return detail || 'Request could not be completed.';
}

export async function apiRequest(
  path,
  { method = 'GET', body, headers = {}, csrfToken = null, signal } = {}
) {
  const url = `${API_CONFIG.baseUrl}${path}`;
  const requestHeaders = {
    Accept: 'application/json',
    ...headers,
  };

  if (body !== undefined) {
    requestHeaders['Content-Type'] = 'application/json';
  }
  if (csrfToken) {
    requestHeaders['X-CSRF-Token'] = csrfToken;
  }

  let response;
  try {
    response = await fetch(url, {
      method,
      credentials: 'include',
      headers: requestHeaders,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (err) {
    if (err?.name === 'AbortError') {
      throw err;
    }
    throw new ApiError({
      status: 0,
      message: 'Unable to reach the server. Please verify the backend is running.',
      isNetworkError: true,
    });
  }

  const data = await response.json().catch(() => null);

  if (!response.ok) {
    const retryAfter = response.headers?.get?.('Retry-After') || null;
    throw new ApiError({
      status: response.status,
      message: buildErrorMessage(response.status, data, retryAfter),
      errors: Array.isArray(data?.errors) ? data.errors : null,
      retryAfter,
      isNetworkError: false,
    });
  }

  return data;
}

export async function fetchCsrfToken(signal) {
  const data = await apiRequest('/auth/csrf', { method: 'GET', signal });
  if (typeof data?.csrf_token !== 'string' || !data.csrf_token) {
    throw new ApiError({
      status: 0,
      message: 'Security token could not be obtained. Please try again.',
    });
  }
  return data.csrf_token;
}

export function getCurrentUserRequest(signal) {
  return apiRequest('/auth/me', { method: 'GET', signal });
}

export function loginRequest(credentials, csrfToken) {
  if (!csrfToken) {
    throw new ApiError({
      status: 0,
      message: 'Security token is missing. Please refresh and try again.',
    });
  }
  return apiRequest('/auth/login', {
    method: 'POST',
    body: credentials,
    csrfToken,
  });
}

export function registerRequest(payload, csrfToken) {
  if (!csrfToken) {
    throw new ApiError({
      status: 0,
      message: 'Security token is missing. Please refresh and try again.',
    });
  }
  return apiRequest('/auth/register', {
    method: 'POST',
    body: payload,
    csrfToken,
  });
}

export function logoutRequest(csrfToken) {
  if (!csrfToken) {
    throw new ApiError({
      status: 0,
      message: 'Security token is missing. Please refresh and try again.',
    });
  }
  return apiRequest('/auth/logout', {
    method: 'POST',
    csrfToken,
  });
}

export function getGitHubConnectUrl() {
  return `${API_CONFIG.baseUrl}/integrations/github/connect`;
}

export function getGitHubStatusRequest(signal) {
  return apiRequest('/integrations/github/status', {
    method: 'GET',
    signal,
  });
}

export function disconnectGitHubRequest(csrfToken) {
  if (!csrfToken) {
    throw new ApiError({
      status: 0,
      message: 'Security token is missing. Please refresh and try again.',
    });
  }
  return apiRequest('/integrations/github/disconnect', {
    method: 'DELETE',
    csrfToken,
  });
}

export function getGitHubInstallationsRequest(signal) {
  return apiRequest('/integrations/github/installations', {
    method: 'GET',
    signal,
  });
}

export function getInstallationRepositoriesRequest(
  installationId,
  { page = 1, perPage = 30, signal } = {}
) {
  const params = new URLSearchParams({
    page: String(page),
    per_page: String(perPage),
  });
  return apiRequest(
    `/integrations/github/installations/${encodeURIComponent(installationId)}/repositories?${params.toString()}`,
    {
      method: 'GET',
      signal,
    }
  );
}

export function connectRepositoriesRequest(payload, csrfToken) {
  if (!csrfToken) {
    throw new ApiError({
      status: 0,
      message: 'Security token is missing. Please refresh and try again.',
    });
  }
  return apiRequest('/repositories/connect', {
    method: 'POST',
    body: payload,
    csrfToken,
  });
}

export function getConnectedRepositoriesRequest(signal) {
  return apiRequest('/repositories', {
    method: 'GET',
    signal,
  });
}

export function disconnectRepositoryRequest(repositoryId, csrfToken) {
  if (!csrfToken) {
    throw new ApiError({
      status: 0,
      message: 'Security token is missing. Please refresh and try again.',
    });
  }
  return apiRequest(`/repositories/${encodeURIComponent(repositoryId)}/disconnect`, {
    method: 'DELETE',
    csrfToken,
  });
}

export function triggerRepositorySyncRequest(
  repositoryId,
  csrfToken,
  payload = { job_type: 'manual' }
) {
  if (!csrfToken) {
    throw new ApiError({
      status: 0,
      message: 'Security token is missing. Please refresh and try again.',
    });
  }
  return apiRequest(`/repositories/${encodeURIComponent(repositoryId)}/sync`, {
    method: 'POST',
    body: payload,
    csrfToken,
  });
}

export function getRepositorySyncStatusRequest(repositoryId, signal) {
  return apiRequest(`/repositories/${encodeURIComponent(repositoryId)}/sync/status`, {
    method: 'GET',
    signal,
  });
}

export function getRepositorySyncJobsRequest(
  repositoryId,
  { page = 1, perPage = 10, signal } = {}
) {
  const params = new URLSearchParams({
    page: String(page),
    per_page: String(perPage),
  });
  return apiRequest(
    `/repositories/${encodeURIComponent(repositoryId)}/sync/jobs?${params.toString()}`,
    {
      method: 'GET',
      signal,
    }
  );
}

export function getRepositorySyncJobDetailRequest(repositoryId, jobId, signal) {
  return apiRequest(
    `/repositories/${encodeURIComponent(repositoryId)}/sync/jobs/${encodeURIComponent(jobId)}`,
    {
      method: 'GET',
      signal,
    }
  );
}

export function getRepositoryOverviewRequest(repositoryId, signal) {
  return apiRequest(`/repositories/${encodeURIComponent(repositoryId)}/overview`, {
    method: 'GET',
    signal,
  });
}

function buildQuery(paramsObj) {
  const params = new URLSearchParams();
  Object.entries(paramsObj).forEach(([key, val]) => {
    if (val !== undefined && val !== null && val !== '') {
      params.set(key, String(val));
    }
  });
  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

export function getRepositoryIssuesRequest(
  repositoryId,
  { state, search, page = 1, perPage = 10, signal } = {}
) {
  const qs = buildQuery({ state, search, page, per_page: perPage });
  return apiRequest(`/repositories/${encodeURIComponent(repositoryId)}/issues${qs}`, {
    method: 'GET',
    signal,
  });
}

export function getRepositoryPullRequestsRequest(
  repositoryId,
  { state, search, page = 1, perPage = 10, signal } = {}
) {
  const qs = buildQuery({ state, search, page, per_page: perPage });
  return apiRequest(`/repositories/${encodeURIComponent(repositoryId)}/pull-requests${qs}`, {
    method: 'GET',
    signal,
  });
}

export function getRepositoryCommitsRequest(
  repositoryId,
  { search, page = 1, perPage = 15, signal } = {}
) {
  const qs = buildQuery({ search, page, per_page: perPage });
  return apiRequest(`/repositories/${encodeURIComponent(repositoryId)}/commits${qs}`, {
    method: 'GET',
    signal,
  });
}

export function getRepositoryCommitDetailRequest(repositoryId, commitId, signal) {
  return apiRequest(
    `/repositories/${encodeURIComponent(repositoryId)}/commits/${encodeURIComponent(commitId)}`,
    {
      method: 'GET',
      signal,
    }
  );
}

export function getRepositoryReviewsRequest(
  repositoryId,
  { page = 1, perPage = 15, signal } = {}
) {
  const qs = buildQuery({ page, per_page: perPage });
  return apiRequest(`/repositories/${encodeURIComponent(repositoryId)}/reviews${qs}`, {
    method: 'GET',
    signal,
  });
}

export function getPullRequestReviewsRequest(
  repositoryId,
  pullRequestId,
  { page = 1, perPage = 15, signal } = {}
) {
  const qs = buildQuery({ page, per_page: perPage });
  return apiRequest(
    `/repositories/${encodeURIComponent(repositoryId)}/pull-requests/${encodeURIComponent(pullRequestId)}/reviews${qs}`,
    {
      method: 'GET',
      signal,
    }
  );
}

export function getRepositoryCommentsRequest(
  repositoryId,
  { commentType, issueId, pullRequestId, commitId, page = 1, perPage = 15, signal } = {}
) {
  const qs = buildQuery({
    comment_type: commentType,
    issue_id: issueId,
    pull_request_id: pullRequestId,
    commit_id: commitId,
    page,
    per_page: perPage,
  });
  return apiRequest(`/repositories/${encodeURIComponent(repositoryId)}/comments${qs}`, {
    method: 'GET',
    signal,
  });
}

export function getRepositoryReleasesRequest(
  repositoryId,
  { page = 1, perPage = 10, signal } = {}
) {
  const qs = buildQuery({ page, per_page: perPage });
  return apiRequest(`/repositories/${encodeURIComponent(repositoryId)}/releases${qs}`, {
    method: 'GET',
    signal,
  });
}

export function getRepositoryDocumentsRequest(
  repositoryId,
  { docType, page = 1, perPage = 20, signal } = {}
) {
  const qs = buildQuery({ doc_type: docType, page, per_page: perPage });
  return apiRequest(`/repositories/${encodeURIComponent(repositoryId)}/documents${qs}`, {
    method: 'GET',
    signal,
  });
}

export function getRepositoryDocumentDetailRequest(repositoryId, documentId, signal) {
  return apiRequest(
    `/repositories/${encodeURIComponent(repositoryId)}/documents/${encodeURIComponent(documentId)}`,
    {
      method: 'GET',
      signal,
    }
  );
}
