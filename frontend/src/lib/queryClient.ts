import { QueryClient } from '@tanstack/react-query';

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 120_000,
      gcTime: 10 * 60_000,
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});

export const queryKeys = {
  projects: ['projects'] as const,
  project: (id: number | null) => ['project', id] as const,
  projectOverview: (id: number | null) => ['project-overview', id] as const,
  dashboard: (projectId?: number | null) => ['dashboard', projectId ?? 'all'] as const,
  documents: (projectId: number | null) => ['documents', projectId] as const,
  sources: (projectId: number | null) => ['sources', projectId] as const,
  inventory: (projectId: number | null) => ['inventory', projectId] as const,
  employees: (projectId: number | null) => ['employees', projectId] as const,
  passport: (employeeId: number | null) => ['passport', employeeId] as const,
  handovers: (projectId: number | null) => ['handovers', projectId] as const,
  incomingWorkspace: (projectId: number | null, handoverId?: number | null) =>
    ['incoming-workspace', projectId, handoverId ?? 'latest'] as const,
  conflicts: (projectId: number | null) => ['conflicts', projectId] as const,
  evidence: (projectId: number | null, filters?: { statusFilter?: string; flaggedOnly?: boolean }) =>
    filters ? (['evidence', projectId, filters.statusFilter ?? 'all', Boolean(filters.flaggedOnly)] as const) : (['evidence', projectId] as const),
  tasks: (projectId: number | null) => ['tasks', projectId] as const,
  knowledge: (projectId: number | null) => ['knowledge', projectId] as const,
  graph: (projectId: number | null, view: string, contributorId?: string | number | null) =>
    ['graph', projectId, view, contributorId ?? 'all'] as const,
  reports: (projectId: number | null) => ['reports', projectId] as const,
  reviews: (projectId?: number | null) => ['reviews', projectId ?? 'all'] as const,
  members: (projectId: number | null) => ['members', projectId] as const,
  teamMembers: (projectId: number | null) => ['members', projectId] as const,
  teamAudit: (projectId: number | null) => ['team-audit', projectId] as const,
  analytics: (projectId?: number | null) => ['dashboard', projectId ?? 'all'] as const,
  jobs: (projectId?: number | null) => ['jobs', projectId ?? 'all'] as const,
  askHistory: (projectId: number | null) => ['ask-history', projectId] as const,
  askAiConversations: (projectId: number | null) => ['ask-history', projectId] as const,
  settings: ['settings'] as const,
};

const PROJECT_SCOPED_PREFIXES = [
  'project',
  'projectDetail',
  'project-overview',
  'documents',
  'sources',
  'inventory',
  'employees',
  'handovers',
  'incoming-workspace',
  'conflicts',
  'evidence',
  'tasks',
  'knowledge',
  'graph',
  'reports',
  'members',
  'team-audit',
  'jobs',
  'ask-history',
] as const;

export function invalidateProjectScope(
  arg1: QueryClient | number | null | undefined,
  arg2?: number | null | undefined
): Promise<void> {
  const qc = arg1 instanceof QueryClient ? arg1 : queryClient;
  const projectId = arg1 instanceof QueryClient ? arg2 : arg1;
  qc.invalidateQueries({ queryKey: queryKeys.projects });
  qc.invalidateQueries({ queryKey: ['dashboard'] });
  qc.invalidateQueries({ queryKey: ['reviews'] });
  qc.invalidateQueries({ queryKey: ['passport'] });
  if (!projectId) return Promise.resolve();
  for (const p of PROJECT_SCOPED_PREFIXES) {
    qc.invalidateQueries({ queryKey: [p, projectId] });
  }
  return Promise.resolve();
}

export function removeProjectFromCache(
  arg1: QueryClient | number | null | undefined,
  arg2?: number | null | undefined
): void {
  const qc = arg1 instanceof QueryClient ? arg1 : queryClient;
  const projectId = arg1 instanceof QueryClient ? arg2 : arg1;
  if (projectId) {
    for (const p of PROJECT_SCOPED_PREFIXES) {
      qc.removeQueries({ queryKey: [p, projectId] });
    }
    qc.removeQueries({ queryKey: ['dashboard', projectId] });
  }
  qc.removeQueries({ queryKey: ['passport'] });
  qc.invalidateQueries({ queryKey: queryKeys.projects });
  qc.invalidateQueries({ queryKey: ['dashboard'] });
  qc.invalidateQueries({ queryKey: ['reviews'] });
}

const _prefetchedRoutes = new Set<string>();
let _idleChunksWarmed = false;

export function prefetchRouteModule(path: string): void {
  if (_prefetchedRoutes.has(path)) return;
  _prefetchedRoutes.add(path);
  if (/^\/projects\/\d+/.test(path)) {
    void import('../pages/ProjectDetailPage');
    return;
  }
  switch (path) {
    case '/':
      void import('../pages/DashboardPage');
      break;
    case '/projects':
      void import('../pages/ProjectsPage');
      break;
    case '/documents':
      void import('../pages/DocumentsPage');
      break;
    case '/sources':
      void import('../pages/SourceIntegrationsPage');
      break;
    case '/employees':
      void import('../pages/EmployeePassportPage');
      break;
    case '/incoming-workspace':
      void import('../pages/IncomingWorkspacePage');
      break;
    case '/ask-ai':
      void import('../pages/AskProjectAIPage');
      break;
    case '/conflicts':
      void import('../pages/ConflictsPage');
      break;
    case '/graph':
      void import('../pages/KnowledgeGraphPage');
      break;
    case '/evidence':
      void import('../pages/EvidencePassportPage');
      break;
    case '/tasks':
    case '/blueprint':
      void import('../pages/ContinuityBlueprintPage');
      break;
    case '/handovers':
      void import('../pages/HandoverReportsPage');
      break;
    case '/reviews':
      void import('../pages/ReviewCentrePage');
      break;
    case '/team':
      void import('../pages/TeamPage');
      break;
    case '/settings':
      void import('../pages/SettingsPage');
      break;
  }
}

export function warmIdleRouteChunks(): void {
  if (_idleChunksWarmed || typeof window === 'undefined') return;
  _idleChunksWarmed = true;
  const run = () => {
    for (const p of ['/projects', '/sources', '/employees', '/incoming-workspace', '/documents', '/conflicts', '/evidence', '/tasks', '/handovers', '/reviews']) {
      prefetchRouteModule(p);
    }
  };
  const ric = (window as unknown as { requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => void }).requestIdleCallback;
  if (typeof ric === 'function') {
    ric(run, { timeout: 2500 });
  } else {
    window.setTimeout(run, 1200);
  }
}
