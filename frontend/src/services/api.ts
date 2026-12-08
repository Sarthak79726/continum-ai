import axios from 'axios';
import {
  AuthResponse,
  Project,
  ProjectDocument,
  DocumentChunk,
  EvidenceItem,
  TaskItem,
  DecisionItem,
  RiskItem,
  DependencyItem,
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
  AskAIResponse
} from '../types';

const rawApiBase = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim();

export const API_BASE_URL = rawApiBase
  ? `${rawApiBase.replace(/\/+$/, '')}${rawApiBase.replace(/\/+$/, '').endsWith('/api') ? '' : '/api'}`
  : '/api';

const api = axios.create({
  baseURL: API_BASE_URL,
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

// Response interceptor for token expiry handling
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('continuum_token');
      localStorage.removeItem('continuum_user');
      if (window.location.pathname !== '/login') {
        window.location.href = '/login';
      }
    }
    return Promise.reject(error);
  }
);

export const authApi = {
  login: (data: { email: string; password: string }) =>
    api.post<AuthResponse>('/auth/login', data).then((res) => res.data),
  register: (data: { name: string; email: string; password: string; role?: string }) =>
    api.post<AuthResponse>('/auth/register', data).then((res) => res.data),
  getCurrentUser: () =>
    api.get<User>('/auth/me').then((res) => res.data),
};

export const projectApi = {
  list: () => api.get<Project[]>('/projects').then((res) => res.data),
  get: (id: number) => api.get<Project>(`/projects/${id}`).then((res) => res.data),
  create: (data: { name: string; description?: string; status?: string }) =>
    api.post<Project>('/projects', data).then((res) => res.data),
  update: (id: number, data: Partial<Project>) =>
    api.put<Project>(`/projects/${id}`, data).then((res) => res.data),
  delete: (id: number) => api.delete(`/projects/${id}`).then((res) => res.data),
  getAuditLogs: (projectId: number) =>
    api.get<any[]>(`/projects/${projectId}/audit-logs`).then((res) => res.data),
};

export const documentApi = {
  list: (projectId: number) =>
    api.get<ProjectDocument[]>(`/projects/${projectId}/documents`).then((res) => res.data),
  get: (id: number) =>
    api.get<ProjectDocument>(`/documents/${id}`).then((res) => res.data),
  getChunks: (id: number) =>
    api.get<DocumentChunk[]>(`/documents/${id}/chunks`).then((res) => res.data),
  upload: (projectId: number, formData: FormData) =>
    api.post<ProjectDocument[]>(`/projects/${projectId}/documents`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then((res) => res.data),
  download: (id: number) =>
    api.get(`/documents/${id}/download`, { responseType: 'blob' }).then((res) => res.data),
  delete: (id: number) =>
    api.delete(`/documents/${id}`).then((res) => res.data),
};

export const aiApi = {
  analyseProject: (projectId: number) =>
    api.post<{ status: string; message: string; analysis: any }>(`/projects/${projectId}/analyse`).then((res) => res.data),
  getKnowledge: (projectId: number) =>
    api.get<{ project_id: number; categories: Record<string, any> }>(`/projects/${projectId}/knowledge`).then((res) => res.data),
};

export const evidenceApi = {
  list: (projectId: number) =>
    api.get<EvidenceItem[]>(`/projects/${projectId}/evidence`).then((res) => res.data),
  verifyProject: (projectId: number) =>
    api.post<{ status: string; total_checked: number; verified: number; stale_or_needs_review: number }>(`/projects/${projectId}/evidence/verify`).then((res) => res.data),
  updateStatus: (evidenceId: number, data: { verification_status: string; quality_label?: string }) =>
    api.put<EvidenceItem>(`/evidence/${evidenceId}`, data).then((res) => res.data),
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
  downloadPdf: (reportId: number) =>
    api.get(`/handovers/${reportId}/pdf`, { responseType: 'blob' }).then((res) => res.data),
  downloadMarkdown: (reportId: number) =>
    api.get(`/handovers/${reportId}/markdown`, { responseType: 'blob' }).then((res) => res.data),
};

export const reviewApi = {
  listReviews: () =>
    api.get<{ pending: HandoverReport[]; approved: HandoverReport[]; rejected: HandoverReport[]; total_reviews: number }>('/reviews').then((res) => res.data),
};

export const teamApi = {
  listMembers: (projectId: number) =>
    api.get<ProjectMember[]>(`/projects/${projectId}/members`).then((res) => res.data),
  addMember: (projectId: number, data: { email: string; role: string }) =>
    api.post<ProjectMember>(`/projects/${projectId}/members`, data).then((res) => res.data),
  updateRole: (projectId: number, userId: number, role: string) =>
    api.put<ProjectMember>(`/projects/${projectId}/members/${userId}`, null, { params: { role } }).then((res) => res.data),
  removeMember: (projectId: number, userId: number) =>
    api.delete(`/projects/${projectId}/members/${userId}`).then((res) => res.data),
};

export const analyticsApi = {
  getStats: () =>
    api.get<DashboardStats>('/analytics').then((res) => res.data),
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
};

export const employeeApi = {
  listByProject: (projectId: number) =>
    api.get<EmployeeProfile[]>(`/employees/project/${projectId}`).then((res) => res.data),
  get: (id: number) =>
    api.get<EmployeeProfile>(`/employees/${id}`).then((res) => res.data),
  create: (projectId: number, data: Partial<EmployeeProfile>) =>
    api.post<EmployeeProfile>(`/employees/project/${projectId}`, data).then((res) => res.data),
  update: (id: number, data: Partial<EmployeeProfile>) =>
    api.put<EmployeeProfile>(`/employees/${id}`, data).then((res) => res.data),
  getPassport: (id: number, signal?: AbortSignal) =>
    api.get<EmployeePassportData>(`/employees/${id}/passport`, { signal }).then((res) => res.data),
  reconstruct: (id: number) =>
    api.post<EmployeePassportData>(`/employees/${id}/reconstruct`).then((res) => res.data),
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
};

export const sourceApi = {
  listByProject: (projectId: number) =>
    api.get<SourceConnection[]>(`/sources/project/${projectId}`).then((res) => res.data),
  connectGitHub: (
    projectId: number,
    data: { owner?: string; repo?: string; repo_url?: string; branch?: string; token?: string }
  ) =>
    api.post<any>(`/sources/project/${projectId}/github/connect`, data).then((res) => res.data),
  syncGitHub: (projectId: number, data?: { branch?: string; token?: string; source_id?: number }) =>
    api.post<any>(`/sources/project/${projectId}/github/sync`, data || {}).then((res) => res.data),
  syncById: (sourceId: number, data?: { branch?: string; token?: string }) =>
    api.post<any>(`/sources/${sourceId}/sync`, data || {}).then((res) => res.data),
  updateBranch: (sourceId: number, branch: string) =>
    api.put<{ status: string; source_id: number; branch: string }>(`/sources/${sourceId}/branch`, { branch }).then((res) => res.data),
  disconnect: (sourceId: number) =>
    api.delete<{ status: string; message: string }>(`/sources/${sourceId}`).then((res) => res.data),
  getInventory: (projectId: number) =>
    api.get<any>(`/sources/project/${projectId}/inventory`).then((res) => res.data),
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
};

export const askAiApi = {
  ask: (data: { project_id: number; question: string; employee_id?: number; role_scope?: string }) =>
    api.post<AskAIResponse>('/ai/ask', data).then((res) => res.data),
};

export default api;

