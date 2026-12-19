import axios, { AxiosRequestConfig } from 'axios';
import {
  AuthResponse,
  Project,
  ProjectDocument,
  DocumentChunk,
  EvidenceItem,
  TaskItem,
  HandoverReport,
  KnowledgeGraphData,
  DashboardStats,
  ProjectMember,
  User,
  EmployeeProfile,
  EmployeePassportData,
  EmployeeHandoverItem,
  IncomingWorkspaceData,
  ContinuationActionItem,
  SourceConnection,
  ConflictItem,
  AskAIResponse,
  BackgroundJobItem,
  GlobalSearchResponse,
} from '../types';

/**
 * Normalizes VITE_API_BASE_URL cleanly:
 * - Trims whitespace and accidental surrounding quotes
 * - Strips trailing slashes and collapses duplicate trailing /api segments
 * - Ensures a single /api suffix (or defaults to '/api' for same-origin/proxy dev)
 */
export function normalizeApiBaseUrl(raw?: string): string {
  const cleaned = (raw ?? '')
    .trim()
    .replace(/^['"]+|['"]+$/g, '')
    .trim()
    .replace(/\/+$/, '');
  if (!cleaned) return '/api';
  const withoutDuplicateApi = cleaned.replace(/(\/api)+$/i, '');
  if (!withoutDuplicateApi) return '/api';
  return `${withoutDuplicateApi}/api`;
}

const rawApiBase = import.meta.env.VITE_API_BASE_URL as string | undefined;

export const API_BASE_URL = normalizeApiBaseUrl(rawApiBase);

export const COLD_START_TIMEOUT_MS = 25_000;
const TRANSIENT_RETRY_DELAYS_MS = [1500, 3000];

interface RetryableConfig extends AxiosRequestConfig {
  _retryCount?: number;
  _coldStartRetry?: boolean;
}

export type BackendHealthStatus = 'checking' | 'waking_up' | 'online' | 'degraded' | 'offline';

export interface BackendHealthResult {
  status: BackendHealthStatus;
  detail: string;
  authReady: boolean;
  attempts: number;
}

export type ClassifiedApiErrorCategory =
  | 'waking_up'
  | 'unavailable'
  | 'invalid_credentials'
  | 'auth_failure'
  | 'rate_limited'
  | 'validation'
  | 'unknown';

export interface ClassifiedApiError {
  category: ClassifiedApiErrorCategory;
  message: string;
  retryable: boolean;
  status?: number;
}

export function isTransientConnectivityError(err: any): boolean {
  if (!err || axios.isCancel?.(err) || err.code === 'ERR_CANCELED' || err.name === 'AbortError') {
    return false;
  }
  const status = err.response?.status;
  if (!err.response) return true;
  if (err.code === 'ERR_NETWORK' || err.code === 'ECONNABORTED' || err.code === 'ETIMEDOUT') {
    return true;
  }
  if (typeof status === 'number' && [408, 502, 503, 504].includes(status)) {
    return true;
  }
  if (typeof err.response?.data === 'string' && err.response.data.includes('ECONNREFUSED')) {
    return true;
  }
  return false;
}

export function classifyApiError(err: any, isLocalHost = false): ClassifiedApiError {
  const status: number | undefined = err?.response?.status;
  const rawDetail = err?.response?.data?.detail;
  const detailText =
    typeof rawDetail === 'string'
      ? rawDetail
      : rawDetail
        ? JSON.stringify(rawDetail)
        : undefined;

  if (status === 401) {
    return {
      category: 'invalid_credentials',
      message: detailText || 'Invalid email or password. Please check your credentials and try again.',
      retryable: false,
      status,
    };
  }
  if (status === 429) {
    return {
      category: 'rate_limited',
      message: detailText || 'Too many failed login attempts. Please wait before trying again.',
      retryable: false,
      status,
    };
  }
  if (status === 403 || status === 423) {
    return {
      category: 'auth_failure',
      message: detailText || 'Authentication failed or account access is restricted.',
      retryable: false,
      status,
    };
  }
  if (status === 400 || status === 422) {
    return {
      category: 'validation',
      message: detailText || 'Please check the submitted details and try again.',
      retryable: false,
      status,
    };
  }
  if (isTransientConnectivityError(err) || status === 500) {
    if (isLocalHost) {
      return {
        category: 'unavailable',
        message: 'Backend API is offline or unreachable at http://127.0.0.1:8000. Launch the FastAPI server and retry.',
        retryable: true,
        status,
      };
    }
    return {
      category: status === 500 ? 'unavailable' : 'waking_up',
      message:
        status === 500
          ? detailText || 'Backend encountered an internal error while processing your request. Please retry.'
          : 'Backend API is waking up from cold start or temporarily unreachable. Retrying automatically or click Sign In to retry.',
      retryable: true,
      status,
    };
  }
  return {
    category: 'unknown',
    message: detailText || err?.message || 'Authentication failed. Please verify your credentials.',
    retryable: false,
    status,
  };
}

function sleepWithSignal(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException('Aborted', 'AbortError'));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

/**
 * Bounded exponential-backoff health check resilient to Render free-tier cold starts.
 * Prefers /health/live (no external Qdrant/AI initialization), falls back to /health,
 * and recognizes degraded vector store responses (database ready) as auth-ready.
 */
export async function checkBackendHealthWithRetry(options?: {
  signal?: AbortSignal;
  maxAttempts?: number;
  attemptTimeoutMs?: number;
  delaysMs?: number[];
  onProgress?: (state: { status: BackendHealthStatus; attempt: number; maxAttempts: number; detail: string }) => void;
}): Promise<BackendHealthResult> {
  const maxAttempts = Math.max(1, options?.maxAttempts ?? 4);
  const attemptTimeoutMs = options?.attemptTimeoutMs ?? 12_000;
  const delaysMs = options?.delaysMs ?? [1500, 3000, 5000];
  const outerSignal = options?.signal;

  const probeOnce = async (endpoint: string): Promise<{ ok: boolean; status: number; data: any }> => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), attemptTimeoutMs);
    const onOuterAbort = () => controller.abort();
    outerSignal?.addEventListener('abort', onOuterAbort, { once: true });
    try {
      const res = await fetch(`${API_BASE_URL}${endpoint}`, {
        method: 'GET',
        signal: controller.signal,
        headers: { Accept: 'application/json' },
      });
      const data = typeof (res as any)?.json === 'function' ? await (res as any).json().catch(() => null) : null;
      return { ok: Boolean(res?.ok), status: Number((res as any)?.status ?? (res?.ok ? 200 : 0)), data };
    } finally {
      clearTimeout(timer);
      outerSignal?.removeEventListener('abort', onOuterAbort);
    }
  };

  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    if (outerSignal?.aborted) {
      throw new DOMException('Aborted', 'AbortError');
    }

    try {
      let probe = await probeOnce('/health/live');
      if (!probe.ok && probe.status === 404) {
        probe = await probeOnce('/health');
      }

      if (probe.ok) {
        return {
          status: 'online',
          detail: 'Connected',
          authReady: true,
          attempts: attempt,
        };
      }

      // If /health returned 503 solely due to optional Qdrant vector store degradation while DB/liveness is up
      const dbStatus = probe.data?.dependencies?.database?.status;
      if (probe.data?.auth_ready === true || dbStatus === 'ready' || probe.data?.liveness === 'alive') {
        return {
          status: 'degraded',
          detail: 'Core API & database connected (vector store degraded)',
          authReady: true,
          attempts: attempt,
        };
      }
    } catch (err: any) {
      if (outerSignal?.aborted) {
        throw err;
      }
    }

    if (attempt < maxAttempts) {
      const delayMs = delaysMs[Math.min(attempt - 1, delaysMs.length - 1)] ?? 3000;
      options?.onProgress?.({
        status: 'waking_up',
        attempt,
        maxAttempts,
        detail: `Waking backend server (attempt ${attempt}/${maxAttempts})...`,
      });
      await sleepWithSignal(delayMs, outerSignal);
    }
  }

  return {
    status: 'offline',
    detail: 'Backend API did not respond after retries.',
    authReady: false,
    attempts: maxAttempts,
  };
}

const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: COLD_START_TIMEOUT_MS,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Request interceptor to attach JWT token
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('continuum_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

let onUnauthorizedCallback: (() => void) | null = null;
export function setOnUnauthorizedHandler(cb: (() => void) | null): void {
  onUnauthorizedCallback = cb;
}

// Response interceptor: bounded exponential-backoff retry for cold starts + SPA 401 session cleanup
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const config = (error?.config || {}) as RetryableConfig;
    const method = String(config.method || 'get').toUpperCase();
    const canRetryColdStart =
      (method === 'GET' || method === 'HEAD' || Boolean(config._coldStartRetry)) &&
      isTransientConnectivityError(error);

    const retryCount = config._retryCount ?? 0;
    if (canRetryColdStart && retryCount < TRANSIENT_RETRY_DELAYS_MS.length) {
      const nextRetry = retryCount + 1;
      config._retryCount = nextRetry;
      const delayMs = TRANSIENT_RETRY_DELAYS_MS[retryCount] ?? 3000;
      await sleepWithSignal(delayMs, config.signal as AbortSignal | undefined);
      return api.request(config);
    }

    const reqUrl = String(config.url || '');
    const isCredentialAttempt = reqUrl.includes('/auth/login') || reqUrl.includes('/auth/register');
    if (error.response?.status === 401 && !isCredentialAttempt) {
      localStorage.removeItem('continuum_token');
      localStorage.removeItem('continuum_user');
      if (onUnauthorizedCallback) {
        onUnauthorizedCallback();
      }
    }
    return Promise.reject(error);
  }
);

export const authApi = {
  login: (data: { email: string; password: string }) =>
    api
      .post<AuthResponse>('/auth/login', data, { _coldStartRetry: true, timeout: 35_000 } as RetryableConfig)
      .then((res) => res.data),
  register: (data: { name: string; email: string; password: string; role?: string }) =>
    api
      .post<AuthResponse>('/auth/register', data, { _coldStartRetry: true, timeout: 35_000 } as RetryableConfig)
      .then((res) => res.data),
  getCurrentUser: () =>
    api.get<User>('/auth/me').then((res) => res.data),
  logout: () =>
    api.post('/auth/logout').then((res) => res.data).catch(() => null),
};

export const projectApi = {
  list: () => api.get<Project[]>('/projects').then((res) => res.data),
  get: (id: number) => api.get<Project>(`/projects/${id}`).then((res) => res.data),
  getOverview: (id: number) => api.get<any>(`/projects/${id}/overview`).then((res) => res.data),
  create: (data: {
    name: string;
    description?: string;
    status?: string;
    github_repo_url?: string;
    github_branch?: string;
    github_token?: string;
    auto_sync?: boolean;
  }) => api.post<Project>('/projects', data).then((res) => res.data),
  update: (id: number, data: Partial<Project>) =>
    api.put<Project>(`/projects/${id}`, data).then((res) => res.data),
  archive: (id: number) => api.post<Project>(`/projects/${id}/archive`).then((res) => res.data),
  unarchive: (id: number) => api.post<Project>(`/projects/${id}/unarchive`).then((res) => res.data),
  delete: (id: number) => api.delete(`/projects/${id}`).then((res) => res.data),
  getAuditLogs: (projectId: number) =>
    api.get<any[]>(`/projects/${projectId}/audit-logs`).then((res) => res.data),
};

export const documentApi = {
  list: (projectId: number, params?: { q?: string; category?: string; status_filter?: string }) =>
    api.get<ProjectDocument[]>(`/projects/${projectId}/documents`, { params }).then((res) => res.data),
  get: (id: number) =>
    api.get<ProjectDocument>(`/documents/${id}`).then((res) => res.data),
  preview: (id: number) =>
    api.get<{ id: number; filename: string; file_type: string; category: string; processing_status: string; error_message: string | null; preview_text: string; total_chunks: number }>(`/documents/${id}/preview`).then((res) => res.data),
  updateMetadata: (id: number, data: { filename?: string; category?: string; contributor_id?: number }) =>
    api.put<ProjectDocument>(`/documents/${id}`, data).then((res) => res.data),
  reindex: (id: number) =>
    api.post<ProjectDocument>(`/documents/${id}/reindex`).then((res) => res.data),
  getChunks: (id: number) =>
    api.get<DocumentChunk[]>(`/documents/${id}/chunks`).then((res) => res.data),
  upload: (projectId: number, formData: FormData, onProgress?: (pct: number) => void) =>
    api.post<ProjectDocument[]>(`/projects/${projectId}/documents`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress: (evt) => {
        if (onProgress && evt.total) {
          onProgress(Math.round((evt.loaded / evt.total) * 100));
        }
      },
    }).then((res) => res.data),
  download: (id: number) =>
    api.get(`/documents/${id}/download`, { responseType: 'blob' }).then((res) => res.data),
  delete: (id: number) =>
    api.delete(`/documents/${id}`).then((res) => res.data),
};

export const aiApi = {
  analyseProject: (projectId: number, asyncJob = false) =>
    api.post<{ status: string; message: string; job_id?: number; analysis?: any }>(`/projects/${projectId}/analyse`, null, {
      params: asyncJob ? { async_job: true } : undefined,
    }).then((res) => res.data),
  getKnowledge: (projectId: number) =>
    api.get<{ project_id: number; categories: Record<string, any> }>(`/projects/${projectId}/knowledge`).then((res) => res.data),
};

export const evidenceApi = {
  list: (projectId: number, params?: { status_filter?: string; flagged_only?: boolean }) =>
    api.get<EvidenceItem[]>(`/projects/${projectId}/evidence`, { params }).then((res) => res.data),
  verifyProject: (projectId: number) =>
    api.post<{ status: string; total_checked: number; verified: number; stale_or_needs_review: number }>(`/projects/${projectId}/evidence/verify`).then((res) => res.data),
  updateStatus: (
    evidenceId: number,
    data: { verification_status: string; quality_label?: string; verification_notes?: string; claim_text?: string; source_snippet?: string }
  ) => api.put<EvidenceItem>(`/evidence/${evidenceId}`, data).then((res) => res.data),
  reverify: (evidenceId: number) =>
    api.post<EvidenceItem>(`/evidence/${evidenceId}/reverify`).then((res) => res.data),
  flag: (evidenceId: number, reason: string) =>
    api.post<EvidenceItem>(`/evidence/${evidenceId}/flag`, { reason }).then((res) => res.data),
};

export const taskApi = {
  list: (projectId: number) =>
    api.get<TaskItem[]>(`/projects/${projectId}/tasks`).then((res) => res.data),
  create: (projectId: number, data: Partial<TaskItem>) =>
    api.post<TaskItem>(`/projects/${projectId}/tasks`, data).then((res) => res.data),
  update: (taskId: number, data: Partial<TaskItem>) =>
    api.put<TaskItem>(`/tasks/${taskId}`, data).then((res) => res.data),
  delete: (taskId: number) =>
    api.delete(`/tasks/${taskId}`).then((res) => res.data),
};

export const graphApi = {
  getGraph: (
    projectId: number,
    params?: {
      view?: string;
      contributor_id?: number;
      node_type?: string;
      severity?: string;
      confidence?: string;
      search?: string;
    }
  ) =>
    api.get<KnowledgeGraphData>(`/projects/${projectId}/graph`, { params }).then((res) => res.data),
  rebuildGraph: (projectId: number) =>
    api.post<{ status: string; project_id: number; nodes_count: number; edges_count: number; has_database: boolean }>(`/projects/${projectId}/graph/rebuild`).then((res) => res.data),
  getNodeDetails: (projectId: number, nodeKey: string) =>
    api.get<import('../types').GraphNodeInspection>(`/projects/${projectId}/graph/nodes/${encodeURIComponent(nodeKey)}`).then((res) => res.data),
};

export const handoverApi = {
  list: (projectId: number) =>
    api.get<HandoverReport[]>(`/projects/${projectId}/handovers`).then((res) => res.data),
  get: (reportId: number) =>
    api.get<HandoverReport>(`/handovers/${reportId}`).then((res) => res.data),
  generate: (
    projectId: number,
    data: {
      title?: string;
      view_mode?: string;
      departing_employee_id?: number;
      successor_employee_id?: number;
      handover_id?: number;
    }
  ) =>
    api.post<HandoverReport>(`/projects/${projectId}/handovers`, data).then((res) => res.data),
  update: (reportId: number, data: Partial<HandoverReport>) =>
    api.put<HandoverReport>(`/handovers/${reportId}`, data).then((res) => res.data),
  approve: (reportId: number, comments?: string) =>
    api.post<HandoverReport>(`/handovers/${reportId}/approve`, { action: 'approved', comments }).then((res) => res.data),
  reject: (reportId: number, comments?: string) =>
    api.post<HandoverReport>(`/handovers/${reportId}/reject`, { action: 'rejected', comments }).then((res) => res.data),
  reopen: (reportId: number, comments?: string) =>
    api.post<HandoverReport>(`/handovers/${reportId}/reopen`, { action: 'reopen', comments }).then((res) => res.data),
  requestChanges: (reportId: number, comments: string) =>
    api.post<HandoverReport>(`/handovers/${reportId}/request-changes`, { action: 'changes_requested', comments }).then((res) => res.data),
  listComments: (reportId: number) =>
    api.get<any[]>(`/handovers/${reportId}/comments`).then((res) => res.data),
  addComment: (reportId: number, comment: string) =>
    api.post<any>(`/handovers/${reportId}/comments`, { comment }).then((res) => res.data),
  downloadPdf: (reportId: number) =>
    api.get(`/handovers/${reportId}/pdf`, { responseType: 'blob' }).then((res) => res.data),
  downloadMarkdown: (reportId: number) =>
    api.get(`/handovers/${reportId}/markdown`, { responseType: 'blob' }).then((res) => res.data),
  downloadJson: (reportId: number) =>
    api.get(`/handovers/${reportId}/json`, { responseType: 'blob' }).then((res) => res.data),
};

export const reviewApi = {
  listReviews: (projectId?: number | null) =>
    api.get<{
      pending: HandoverReport[];
      approved: HandoverReport[];
      rejected: HandoverReport[];
      flagged_evidence?: EvidenceItem[];
      open_conflicts?: ConflictItem[];
      total_reviews: number;
    }>('/reviews', { params: projectId ? { project_id: projectId } : undefined }).then((res) => res.data),
};

export const teamApi = {
  listMembers: (projectId: number) =>
    api.get<ProjectMember[]>(`/projects/${projectId}/members`).then((res) => res.data),
  addMember: (projectId: number, data: { email: string; role: string }) =>
    api.post<ProjectMember>(`/projects/${projectId}/members`, data).then((res) => res.data),
  inviteMember: (projectId: number, data: { name: string; email: string; password?: string; role: string; role_title?: string; create_employee_profile?: boolean }) =>
    api.post<{ member: ProjectMember; employee_profile_id: number | null; created_user: boolean }>(`/projects/${projectId}/members/invite`, data).then((res) => res.data),
  updateRole: (projectId: number, userId: number, role: string) =>
    api.put<ProjectMember>(`/projects/${projectId}/members/${userId}`, { role }).then((res) => res.data),
  removeMember: (projectId: number, userId: number) =>
    api.delete(`/projects/${projectId}/members/${userId}`).then((res) => res.data),
  getAudit: (projectId: number) =>
    api.get<any[]>(`/projects/${projectId}/members/audit`).then((res) => res.data),
};

export const analyticsApi = {
  getStats: (projectId?: number | null) =>
    api.get<DashboardStats>('/analytics', { params: projectId ? { project_id: projectId } : undefined }).then((res) => res.data),
};

export const demoApi = {
  loadDemo: () =>
    api.post<{ status: string; message: string; project_id: number; project_name: string }>('/demo/load').then((res) => res.data),
  purgeDemo: () =>
    api.delete<{ status: string; message: string }>('/demo/purge').then((res) => res.data),
};

export const settingsApi = {
  getStatus: () =>
    api.get<any>('/settings/status').then((res) => res.data),
  update: (data: { ai_provider?: string; ai_api_key?: string; ai_model?: string }) =>
    api.put<any>('/settings', data).then((res) => res.data),
  testGemini: () =>
    api.post<any>('/settings/test-gemini').then((res) => res.data),
  getDiagnostics: (verify = true) =>
    api.get<any>('/settings/diagnostics', { params: { verify } }).then((res) => res.data),
};

export const employeeApi = {
  listByProject: (projectId: number) =>
    api.get<EmployeeProfile[]>(`/employees/project/${projectId}`).then((res) => res.data),
  get: (id: number) =>
    api.get<EmployeeProfile>(`/employees/${id}`).then((res) => res.data),
  create: (projectId: number, data: Partial<EmployeeProfile> & { email?: string; project_role?: string }) =>
    api.post<EmployeeProfile>(`/employees/project/${projectId}`, data).then((res) => res.data),
  update: (id: number, data: Partial<EmployeeProfile> & { email?: string }) =>
    api.put<EmployeeProfile>(`/employees/${id}`, data).then((res) => res.data),
  getPassport: (id: number, signal?: AbortSignal) =>
    api.get<EmployeePassportData>(`/employees/${id}/passport`, { signal }).then((res) => res.data),
  reconstruct: (id: number) =>
    api.post<EmployeePassportData>(`/employees/${id}/reconstruct`).then((res) => res.data),
  reconstructAsync: (id: number) =>
    api.post<{ status: string; job_id: number; employee_id: number; message: string }>(`/employees/${id}/reconstruct/async`).then((res) => res.data),
  initiateHandover: (id: number, data: { departing_employee_id?: number; successor_id?: number; notes?: string }) =>
    api.post<{ status: string; message: string; data: any }>(`/employees/${id}/handover/initiate`, data).then((res) => res.data),
  listHandovers: (projectId: number, signal?: AbortSignal) =>
    api.get<EmployeeHandoverItem[]>(`/employees/project/${projectId}/handovers`, { signal }).then((res) => res.data),
  getIncomingWorkspace: (projectId: number, handoverId?: number | null, signal?: AbortSignal) =>
    api
      .get<IncomingWorkspaceData>(`/employees/project/${projectId}/incoming-workspace`, {
        params: handoverId ? { handover_id: handoverId } : undefined,
        signal,
      })
      .then((res) => res.data),
  getSnapshot: (handoverId: number) =>
    api.get<any>(`/employees/handovers/${handoverId}/snapshot`).then((res) => res.data),
  acknowledgeHandover: (id: number, data: { handover_id?: number; comments?: string }) =>
    api.post<{ status: string; message: string; acknowledged_at: string; acknowledged_by: string; handover_id?: number }>(`/employees/${id}/handover/acknowledge`, data).then((res) => res.data),
  completeHandover: (handoverId: number, comments?: string) =>
    api.post<EmployeeHandoverItem>(`/employees/handovers/${handoverId}/complete`, { comments }).then((res) => res.data),
  transitionHandover: (handoverId: number, action: string, comments?: string) =>
    api.post<EmployeeHandoverItem>(`/employees/handovers/${handoverId}/transition`, { action, comments }).then((res) => res.data),
  delete: (employeeId: number) =>
    api.delete(`/employees/${employeeId}`).then((res) => res.data),
  getActions: (id: number) =>
    api.get<ContinuationActionItem[]>(`/employees/${id}/actions`).then((res) => res.data),
  toggleAction: (actionId: number) =>
    api.put<ContinuationActionItem>(`/employees/actions/${actionId}/toggle`).then((res) => res.data),
  updateAction: (actionId: number, data: { notes?: string; title?: string; description?: string; priority?: string }) =>
    api.put<ContinuationActionItem>(`/employees/actions/${actionId}`, data).then((res) => res.data),
  listActionComments: (actionId: number) =>
    api.get<any[]>(`/employees/actions/${actionId}/comments`).then((res) => res.data),
  addActionComment: (actionId: number, comment: string) =>
    api.post<any>(`/employees/actions/${actionId}/comments`, { comment }).then((res) => res.data),
};

export const sourceApi = {
  listByProject: (projectId: number) =>
    api.get<SourceConnection[]>(`/sources/project/${projectId}`).then((res) => res.data),
  getGitHubAppStatus: () =>
    api.get<{ github_app: any; installations: any[] }>('/sources/github-app/status').then((res) => res.data),
  createGitHubAppInstallUrl: (data: { project_id?: number; redirect_path?: string; mode?: 'auto' | 'install' | 'oauth' }) =>
    api.post<{ install_url: string; app_install_url?: string; oauth_authorize_url?: string | null; flow?: string; state: string; expires_at: string; app_slug: string }>('/sources/github-app/install-url', data).then((res) => res.data),
  completeGitHubAppCallback: (data: { installation_id?: number; state: string; setup_action?: string; code?: string }) =>
    api.post<any>('/sources/github-app/callback', data).then((res) => res.data),
  listInstallationRepos: (installationDbId: number, refresh = true, page = 1) =>
    api.get<any>(`/sources/github-app/installations/${installationDbId}/repositories`, { params: { refresh, page } }).then((res) => res.data),
  disconnectGitHubAppInstallation: (installationDbId: number) =>
    api.delete<{ status: string; installation_id: number; account_login: string }>(`/sources/github-app/installations/${installationDbId}`).then((res) => res.data),
  importGitHubAppRepos: (
    projectId: number,
    data: { installation_db_id: number; repositories: Array<{ owner: string; repo: string; branch?: string }>; retention_policy?: string },
    asyncJob = true
  ) =>
    api.post<any>(`/sources/project/${projectId}/github-app/import`, data, { params: { async_job: asyncJob } }).then((res) => res.data),
  connectGitHub: (
    projectId: number,
    data: { owner?: string; repo?: string; repo_url?: string; branch?: string; token?: string; installation_db_id?: number; retention_policy?: string },
    asyncJob = false
  ) =>
    api.post<any>(`/sources/project/${projectId}/github/connect`, data, {
      params: asyncJob ? { async_job: true } : undefined,
    }).then((res) => res.data),
  syncGitHub: (projectId: number, data?: { branch?: string; token?: string; source_id?: number }, asyncJob = false) =>
    api.post<any>(`/sources/project/${projectId}/github/sync`, data || {}, {
      params: asyncJob ? { async_job: true } : undefined,
    }).then((res) => res.data),
  syncById: (sourceId: number, data?: { branch?: string; token?: string }, asyncJob = false) =>
    api.post<any>(`/sources/${sourceId}/sync`, data || {}, {
      params: asyncJob ? { async_job: true } : undefined,
    }).then((res) => res.data),
  resumeSync: (sourceId: number, asyncJob = true) =>
    api.post<any>(`/sources/${sourceId}/resume`, {}, {
      params: { async_job: asyncJob },
    }).then((res) => res.data),
  updateBranch: (sourceId: number, branch: string) =>
    api.put<{ status: string; source_id: number; branch: string }>(`/sources/${sourceId}/branch`, { branch }).then((res) => res.data),
  updateToken: (sourceId: number, token: string | null) =>
    api.put<{ status: string; source_id: number; auth_token_preview: string | null }>(`/sources/${sourceId}/token`, { token }).then((res) => res.data),
  updateRetentionPolicy: (sourceId: number, retention_policy: string) =>
    api.put<{ status: string; source_id: number; retention_policy: string }>(`/sources/${sourceId}/retention-policy`, { retention_policy }).then((res) => res.data),
  disconnect: (sourceId: number) =>
    api.delete<{ status: string; message: string }>(`/sources/${sourceId}`).then((res) => res.data),
  getInventory: (projectId: number, sourceId?: number) =>
    api.get<any>(`/sources/project/${projectId}/inventory`, { params: sourceId ? { source_id: sourceId } : undefined }).then((res) => res.data),
};

export const conflictApi = {
  listByProject: (projectId: number) =>
    api.get<ConflictItem[]>(`/conflicts/project/${projectId}`).then((res) => res.data),
  scan: (projectId: number) =>
    api.post<ConflictItem[]>(`/conflicts/project/${projectId}/scan`).then((res) => res.data),
  resolve: (conflictId: number, data: { resolution_notes: string }) =>
    api.post<ConflictItem>(`/conflicts/${conflictId}/resolve`, data).then((res) => res.data),
  reopen: (conflictId: number) =>
    api.post<ConflictItem>(`/conflicts/${conflictId}/reopen`).then((res) => res.data),
  assign: (conflictId: number, assignedToUserId: number | null) =>
    api.post<ConflictItem>(`/conflicts/${conflictId}/assign`, { assigned_to_user_id: assignedToUserId }).then((res) => res.data),
  dismiss: (conflictId: number, reason: string) =>
    api.post<ConflictItem>(`/conflicts/${conflictId}/dismiss`, { reason }).then((res) => res.data),
  update: (conflictId: number, data: { title?: string; statement_a?: string; statement_b?: string; resolution_notes?: string }) =>
    api.put<ConflictItem>(`/conflicts/${conflictId}`, data).then((res) => res.data),
};

export const askAiApi = {
  ask: (
    data: { project_id: number; question: string; employee_id?: number; role_scope?: string },
    options?: { conversationId?: number; signal?: AbortSignal }
  ) =>
    api.post<AskAIResponse>('/ai/ask', data, {
      params: options?.conversationId ? { conversation_id: options.conversationId } : undefined,
      signal: options?.signal,
    }).then((res) => res.data),
  listConversations: (projectId: number) =>
    api.get<any[]>(`/ai/conversations/${projectId}`).then((res) => res.data),
  deleteConversation: (conversationId: number) =>
    api.delete(`/ai/conversations/${conversationId}`).then((res) => res.data),
};

export const jobApi = {
  list: (projectId?: number | null) =>
    api.get<BackgroundJobItem[]>('/jobs', { params: projectId ? { project_id: projectId } : undefined }).then((res) => res.data),
  get: (jobId: number) =>
    api.get<BackgroundJobItem>(`/jobs/${jobId}`).then((res) => res.data),
  cancel: (jobId: number) =>
    api.post<BackgroundJobItem>(`/jobs/${jobId}/cancel`).then((res) => res.data),
};

export const searchApi = {
  search: (q: string, projectId?: number | null, signal?: AbortSignal) =>
    api.get<GlobalSearchResponse>('/search', {
      params: { q, ...(projectId ? { project_id: projectId } : {}) },
      signal,
    }).then((res) => res.data),
};

export default api;

