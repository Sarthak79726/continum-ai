import { describe, it, expect, vi, beforeEach } from 'vitest';
import React from 'react';
import { render, screen, waitFor, within, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClientProvider } from '@tanstack/react-query';
import { queryClient, queryKeys } from '../lib/queryClient';
import { AuthContext } from '../context/AuthContext';
import { ProjectContext, ProjectProvider } from '../context/ProjectContext';
import { Layout } from '../components/layout/Layout';
import { DashboardPage } from '../pages/DashboardPage';
import { ProjectsPage } from '../pages/ProjectsPage';
import { IncomingWorkspacePage } from '../pages/IncomingWorkspacePage';
import { AskProjectAIPage } from '../pages/AskProjectAIPage';
import { MarkdownRenderer } from '../components/common/MarkdownRenderer';
import { EmployeePassportPage } from '../pages/EmployeePassportPage';
import { SettingsPage } from '../pages/SettingsPage';
import { LoginPage } from '../pages/LoginPage';
import { Sidebar } from '../components/layout/Sidebar';
import { KnowledgeGraphPage } from '../pages/KnowledgeGraphPage';
import { SourceIntegrationsPage } from '../pages/SourceIntegrationsPage';
import { ProjectDetailPage } from '../pages/ProjectDetailPage';
import * as apiModule from '../services/api';

const mockUser = {
  id: 1,
  name: 'Jordan PM',
  email: 'pm@continuum.ai',
  role: 'PROJECT_MANAGER' as const,
  is_active: true,
  created_at: '2026-01-01T00:00:00Z',
};

const mockProject = {
  id: 42,
  name: 'Smart-Review-Analyzer',
  description: 'ML & FastAPI microservice handover',
  status: 'active',
  owner_id: 1,
  owner_name: 'Jordan PM',
  is_demo: false,
  document_count: 3,
  task_count: 4,
  risk_count: 1,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-02T00:00:00Z',
};

function renderWithProviders(
  ui: React.ReactElement,
  { initialRoute = '/', user = mockUser }: { initialRoute?: string; user?: typeof mockUser | null } = {}
) {
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider
        value={{
          user,
          token: user ? 'fake-jwt' : null,
          isAuthenticated: !!user,
          isLoading: false,
          login: vi.fn(),
          register: vi.fn(),
          logout: vi.fn(),
        }}
      >
        <ProjectContext.Provider
          value={{
            projects: [mockProject],
            selectedProjectId: mockProject.id,
            selectedProject: mockProject,
            setSelectedProjectId: vi.fn(),
            loadingProjects: false,
            projectsError: null,
            refreshProjects: vi.fn().mockResolvedValue([mockProject]),
          }}
        >
          <MemoryRouter initialEntries={[initialRoute]}>{ui}</MemoryRouter>
        </ProjectContext.Provider>
      </AuthContext.Provider>
    </QueryClientProvider>
  );
}

describe('Continuum AI Platform Upgrade Integration Tests', () => {
  beforeEach(() => {
    queryClient.clear();
    queryClient.setDefaultOptions({ queries: { retry: false } });
    vi.restoreAllMocks();
    vi.spyOn(apiModule.jobApi, 'list').mockResolvedValue([]);
    vi.spyOn(apiModule.searchApi, 'search').mockResolvedValue({
      query: 'Smart',
      total: 1,
      categories: {
        projects: [
          {
            entity_type: 'project',
            entity_id: '42',
            project_id: 42,
            project_name: 'Smart-Review-Analyzer',
            title: 'Smart-Review-Analyzer',
            subtitle: 'Active workspace',
            route: '/projects/42',
          },
        ],
      },
      results: [],
    });
  });

  it('switches sidebar routes rapidly (<200ms) and deduplicates TanStack Query fetches across visits', async () => {
    const user = userEvent.setup();
    const getStatsSpy = vi.spyOn(apiModule.analyticsApi, 'getStats').mockResolvedValue({
      total_projects: 1,
      active_projects: 1,
      documents_processed: 3,
      pending_reviews: 1,
      identified_risks: 1,
      verified_evidence: 4,
      total_evidence: 5,
      connected_repos: 1,
      contributors: 3,
      synced_commits: 19,
      extracted_apis: 2,
      identified_components: 2,
      confirmed_bugs: 1,
      potential_risks: 1,
      active_blockers: 0,
      knowledge_gaps: 1,
      pending_handovers: 1,
      completed_handovers: 0,
      handover_readiness_pct: 82,
      handover_readiness_formula: 'Checklist + Evidence',
      knowledge_coverage_pct: 80,
      knowledge_coverage_formula: '4 verified / 5 total',
      task_completion_distribution: [{ name: 'Completed', value: 2, color: '#10b981' }],
      risk_severity_distribution: [{ severity: 'high', count: 1 }],
      recent_syncs: [],
      active_handover_list: [],
      recent_risks: [],
      contributor_concentration: [],
      recent_architecture_changes: [],
      activity_timeline: [],
      verification_breakdown: { verified: 4, needs_review: 1 },
    } as any);
    const listProjectsSpy = vi.spyOn(apiModule.projectApi, 'list').mockResolvedValue([mockProject]);

    render(
      <QueryClientProvider client={queryClient}>
        <AuthContext.Provider
          value={{
            user: mockUser,
            token: 'fake-jwt',
            isAuthenticated: true,
            isLoading: false,
            login: vi.fn(),
            register: vi.fn(),
            logout: vi.fn(),
          }}
        >
          <MemoryRouter initialEntries={['/']}>
            <ProjectProvider>
              <Routes>
                <Route element={<Layout />}>
                  <Route path="/" element={<DashboardPage />} />
                  <Route path="/projects" element={<ProjectsPage />} />
                </Route>
              </Routes>
            </ProjectProvider>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>
    );

    await waitFor(() => expect(screen.getByText(/82%/)).toBeInTheDocument());

    const t0 = performance.now();
    fireEvent.click(screen.getByRole('link', { name: /Projects/i }));
    await waitFor(() => expect(screen.getByRole('heading', { name: /Project Workspaces/i })).toBeInTheDocument(), { interval: 5 });
    const navElapsedMs = performance.now() - t0;
    expect(navElapsedMs).toBeLessThan(600);

    // Returning to Dashboard uses warm cache without duplicate analytics request
    const t1 = performance.now();
    fireEvent.click(screen.getByRole('link', { name: /Dashboard/i }));
    await waitFor(() => expect(screen.getByText(/82%/)).toBeInTheDocument(), { interval: 5 });
    const cachedNavMs = performance.now() - t1;
    expect(cachedNavMs).toBeLessThan(200);
    expect(getStatsSpy).toHaveBeenCalledTimes(1);
    expect(listProjectsSpy).toHaveBeenCalledTimes(1);
  });

  it('distinguishes loading skeletons from API error state and supports Retry on Dashboard', async () => {
    const user = userEvent.setup();
    const statsSpy = vi
      .spyOn(apiModule.analyticsApi, 'getStats')
      .mockRejectedValueOnce(new Error('Network timeout'))
      .mockResolvedValueOnce({
        total_projects: 1,
        active_projects: 1,
        documents_processed: 3,
        pending_reviews: 0,
        identified_risks: 0,
        total_evidence: 5,
        verified_evidence: 5,
        handover_readiness_pct: 100,
        knowledge_coverage_pct: 100,
        task_completion_distribution: [],
        risk_severity_distribution: [],
        recent_syncs: [],
        active_handover_list: [],
        recent_risks: [],
        contributor_concentration: [],
        recent_architecture_changes: [],
        activity_timeline: [],
        verification_breakdown: {},
      } as any);

    renderWithProviders(<DashboardPage />);

    await waitFor(() => expect(screen.getByText(/Unable to load Mission Control telemetry/i)).toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: /Retry Load/i }));
    await waitFor(() => expect(screen.getByText(/100%/)).toBeInTheDocument());
    expect(statsSpy).toHaveBeenCalledTimes(2);
  });

  it('updates Incoming Workspace readiness immediately after toggling a continuation checklist item', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiModule.employeeApi, 'listHandovers').mockResolvedValue([
      {
        id: 10,
        project_id: 42,
        departing_employee_id: 101,
        successor_employee_id: 102,
        departing_employee_name: 'Alice Departing',
        successor_employee_name: 'Bob Successor',
        status: 'HANDOVER_INITIATED',
        commits_count: 15,
        bugs_count: 1,
        knowledge_gaps_count: 1,
      },
    ]);

    const getWsSpy = vi
      .spyOn(apiModule.employeeApi, 'getIncomingWorkspace')
      .mockResolvedValueOnce({
        handover: {
          id: 10,
          project_id: 42,
          departing_employee_id: 101,
          successor_employee_id: 102,
          departing_employee_name: 'Alice Departing',
          successor_employee_name: 'Bob Successor',
          status: 'HANDOVER_INITIATED',
          commits_count: 15,
          bugs_count: 1,
          knowledge_gaps_count: 1,
        },
        passport: {
          employee: {
            id: 101,
            project_id: 42,
            user_id: null,
            employee_id_code: 'EMP-1',
            name: 'Alice Departing',
            role_title: 'Backend Engineer',
            department: 'Eng',
            responsibilities: ['FastAPI'],
            handover_status: 'HANDOVER_INITIATED',
            date_joined: '2025-01-01',
            handover_initiation_date: '2026-01-01',
            assigned_successor_id: 102,
            successor_name: 'Bob Successor',
            last_activity_date: '2026-01-01',
            contribution_summary: 'Built APIs',
            created_at: '2026-01-01T00:00:00Z',
            updated_at: '2026-01-01T00:00:00Z',
          },
          successor: null,
          timeline: [],
          commits: [],
          pull_requests: [],
          api_endpoints: [],
          schema_records: [],
          bugs_and_debt: [],
          blockers: [],
          knowledge_gaps: [],
          tasks: [],
          decisions: [],
          continuation_plan: [
            {
              id: 501,
              project_id: 42,
              departing_employee_id: 101,
              successor_id: 102,
              phase: 'DAY_1',
              title: 'Verify env credentials',
              description: 'Confirm .env keys',
              priority: 'critical',
              is_completed: false,
              completed_at: null,
              notes: null,
              relevant_files: ['.env.example'],
              evidence_snippet: null,
              created_at: '2026-01-01T00:00:00Z',
            },
          ],
        },
        approved_reports: [],
        readiness: {
          tasks_completed: 0,
          tasks_total: 1,
          task_completion_pct: 0,
          has_acknowledged: false,
          has_approved_handover: false,
          bugs_count: 0,
          knowledge_gaps_count: 0,
          overall_readiness_pct: 0,
          calculation_formula: 'Task completion weighted',
        },
      })
      .mockResolvedValueOnce({
        handover: {
          id: 10,
          project_id: 42,
          departing_employee_id: 101,
          successor_employee_id: 102,
          departing_employee_name: 'Alice Departing',
          successor_employee_name: 'Bob Successor',
          status: 'HANDOVER_INITIATED',
          commits_count: 15,
          bugs_count: 1,
          knowledge_gaps_count: 1,
        },
        passport: {
          employee: {
            id: 101,
            project_id: 42,
            user_id: null,
            employee_id_code: 'EMP-1',
            name: 'Alice Departing',
            role_title: 'Backend Engineer',
            department: 'Eng',
            responsibilities: ['FastAPI'],
            handover_status: 'HANDOVER_INITIATED',
            date_joined: '2025-01-01',
            handover_initiation_date: '2026-01-01',
            assigned_successor_id: 102,
            successor_name: 'Bob Successor',
            last_activity_date: '2026-01-01',
            contribution_summary: 'Built APIs',
            created_at: '2026-01-01T00:00:00Z',
            updated_at: '2026-01-01T00:00:00Z',
          },
          successor: null,
          timeline: [],
          commits: [],
          pull_requests: [],
          api_endpoints: [],
          schema_records: [],
          bugs_and_debt: [],
          blockers: [],
          knowledge_gaps: [],
          tasks: [],
          decisions: [],
          continuation_plan: [
            {
              id: 501,
              project_id: 42,
              departing_employee_id: 101,
              successor_id: 102,
              phase: 'DAY_1',
              title: 'Verify env credentials',
              description: 'Confirm .env keys',
              priority: 'critical',
              is_completed: true,
              completed_at: '2026-01-02T00:00:00Z',
              notes: null,
              relevant_files: ['.env.example'],
              evidence_snippet: null,
              created_at: '2026-01-01T00:00:00Z',
            },
          ],
        },
        approved_reports: [],
        readiness: {
          tasks_completed: 1,
          tasks_total: 1,
          task_completion_pct: 100,
          has_acknowledged: false,
          has_approved_handover: false,
          bugs_count: 0,
          knowledge_gaps_count: 0,
          overall_readiness_pct: 60,
          calculation_formula: 'Updated',
        },
      });

    const toggleSpy = vi.spyOn(apiModule.employeeApi, 'toggleAction').mockResolvedValue({
      id: 501,
      project_id: 42,
      departing_employee_id: 101,
      successor_id: 102,
      phase: 'DAY_1',
      title: 'Verify env credentials',
      description: 'Confirm .env keys',
      priority: 'critical',
      is_completed: true,
      completed_at: '2026-01-02T00:00:00Z',
      notes: null,
      relevant_files: [],
      evidence_snippet: null,
      created_at: '2026-01-01T00:00:00Z',
    });

    renderWithProviders(<IncomingWorkspacePage />);

    await waitFor(() => expect(screen.getByText(/Verify env credentials/)).toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: /Mark "Verify env credentials" complete/i }));

    await waitFor(() => expect(toggleSpy).toHaveBeenCalledWith(501));
    await waitFor(() => expect(screen.getByText(/60%/)).toBeInTheDocument());
    expect(getWsSpy).toHaveBeenCalledTimes(2);
  });

  it('loads persisted threads and clickable citations in AskProjectAIPage', async () => {
    vi.spyOn(apiModule.employeeApi, 'listByProject').mockResolvedValue([]);
    vi.spyOn(apiModule.askAiApi, 'listConversations').mockResolvedValue([
      {
        id: 77,
        project_id: 42,
        title: 'Auth architecture question',
        messages: [
          {
            id: 1,
            role: 'assistant',
            content: 'Auth uses JWT via FastAPI dependencies.',
            confidence: 'HIGH',
            citations: [{ source_type: 'document', title: 'architecture.md', reference: 'Chunk 1' }],
            follow_ups: [],
          },
        ],
      },
    ]);

    renderWithProviders(<AskProjectAIPage />);

    await waitFor(() => expect(screen.getByText(/Auth uses JWT via FastAPI dependencies/i)).toBeInTheDocument());
    const citLink = screen.getByRole('link', { name: /architecture\.md/i });
    expect(citLink).toHaveAttribute('href', '/documents?projectId=42');
  });

  it('renders structured architecture sections and collapsible technical diagnostics in AskProjectAIPage', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiModule.employeeApi, 'listByProject').mockResolvedValue([]);
    vi.spyOn(apiModule.askAiApi, 'listConversations').mockResolvedValue([]);
    vi.spyOn(apiModule.askAiApi, 'ask').mockResolvedValue({
      answer: '### Direct Answer\nUses FastAPI REST API with stateless ML pipeline.\n\n### Evidence & Confidence\n- INFERRED from code manifests.',
      confidence: 'MEDIUM',
      citations: [{ source_type: 'CODE_COMMIT', title: 'main.py', reference: 'main.py:1' }],
      missing_evidence_notice: 'No standalone ADR files were present; findings were reconstructed from source code.',
      contradictions_noted: null,
      recommended_follow_ups: [],
      diagnostic_details: 'Sources checked: decisions=0, components=3, endpoints=2',
    });

    renderWithProviders(<AskProjectAIPage />);
    const input = screen.getByPlaceholderText(/Ask about project architecture & continuity/i);
    await user.type(input, 'What is the architecture?{enter}');

    await waitFor(() => expect(screen.getByText(/Uses FastAPI REST API with stateless ML pipeline/i)).toBeInTheDocument());
    expect(screen.getByText(/Direct Answer/i)).toBeInTheDocument();
    expect(screen.getByText(/Technical Diagnostics & Retrieval Coverage/i)).toBeInTheDocument();
    expect(screen.getByText(/Sources checked: decisions=0, components=3, endpoints=2/i)).toBeInTheDocument();
  });

  it('filters Tech Debt cleanly on EmployeePassportPage and preserves Settings API key when left blank', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiModule.employeeApi, 'listByProject').mockResolvedValue([
      {
        id: 101,
        project_id: 42,
        user_id: null,
        employee_id_code: 'EMP-101',
        name: 'Sarthak Dev',
        role_title: 'Lead Developer',
        department: 'Engineering',
        responsibilities: ['Backend'],
        handover_status: 'ACTIVE',
        date_joined: '2025-01-01',
        handover_initiation_date: null,
        assigned_successor_id: null,
        successor_name: null,
        last_activity_date: '2026-01-01',
        contribution_summary: 'Built Smart-Review-Analyzer',
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
    ]);
    vi.spyOn(apiModule.employeeApi, 'getPassport').mockResolvedValue({
      employee: {
        id: 101,
        project_id: 42,
        user_id: null,
        employee_id_code: 'EMP-101',
        name: 'Sarthak Dev',
        role_title: 'Lead Developer',
        department: 'Engineering',
        responsibilities: ['Backend'],
        handover_status: 'ACTIVE',
        date_joined: '2025-01-01',
        handover_initiation_date: null,
        assigned_successor_id: null,
        successor_name: null,
        last_activity_date: '2026-01-01',
        contribution_summary: 'Built Smart-Review-Analyzer',
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
      successor: null,
      timeline: [],
      commits: [],
      pull_requests: [],
      api_endpoints: [],
      schema_records: [],
      bugs_and_debt: [
        {
          id: 9,
          project_id: 42,
          employee_id: 101,
          issue_code: 'DEBT-9',
          title: 'Legacy parser complexity',
          description: 'Refactor parser helpers',
          classification: 'TECH_DEBT' as any,
          severity: 'medium',
          priority: 'medium',
          affected_module: 'app.py',
          file_path: 'app.py',
          line_number: 40,
          evidence_snippet: null,
          investigation_performed: null,
          fixes_attempted: null,
          why_unresolved: null,
          recommended_next_action: 'Split module',
          confidence_level: 'HIGH',
          created_at: '2026-01-01T00:00:00Z',
        },
      ],
      blockers: [],
      knowledge_gaps: [],
      tasks: [],
      decisions: [],
      continuation_plan: [],
    });

    const { unmount } = renderWithProviders(<EmployeePassportPage />);
    await waitFor(() => expect(screen.getByText(/Built Smart-Review-Analyzer/)).toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: /Bugs & Debt/i }));
    await waitFor(() => expect(screen.getByText(/Legacy parser complexity/)).toBeInTheDocument());
    unmount();

    vi.spyOn(apiModule.settingsApi, 'getStatus').mockResolvedValue({
      ai_engine: { provider: 'gemini', model: 'gemini-2.0-flash', is_api_key_configured: true },
      storage: { database: 'PostgreSQL', vector_store: 'ChromaDB' },
    });
    const updSpy = vi.spyOn(apiModule.settingsApi, 'update').mockResolvedValue({ status: 'ok' });

    renderWithProviders(<SettingsPage />);
    await waitFor(() => expect(screen.getByText(/API Key Stored Securely/i)).toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: /Save AI Configuration/i }));
    await waitFor(() => expect(updSpy).toHaveBeenCalled());
    // Ensure ai_api_key was NOT sent as blank string overwriting existing key
    expect(updSpy.mock.calls[0][0]).not.toHaveProperty('ai_api_key');
  });

  it('excludes ADMIN role from public self-signup and validates password >= 8 chars on LoginPage', async () => {
    const user = userEvent.setup();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true }));

    renderWithProviders(<LoginPage />, { user: null });
    await user.click(screen.getByRole('button', { name: /Create Account/i }));

    const roleSelect = screen.getByLabelText(/Workspace Role/i);
    expect(within(roleSelect).queryByText(/System Administrator/i)).toBeNull();

    await user.type(screen.getByLabelText(/Full Name/i), 'New Engineer');
    await user.type(screen.getByLabelText(/Work Email/i), 'neweng@company.com');
    const pwdInput = document.getElementById('auth-password') as HTMLInputElement;
    await user.type(pwdInput, 'short');
    await user.click(screen.getByRole('button', { name: /Create Continuum Account/i }));

    // Native HTML5 minLength=8 enforcement check
    expect(pwdInput).toHaveAttribute('minLength', '8');
    // Official Continuum AI brand tagline present on Login
    expect(screen.getAllByText(/People Change\. Knowledge Continues\./i).length).toBeGreaterThanOrEqual(1);
  });

  it('renders official Continuum AI branding across Sidebar (expanded & collapsed) and Layout footer', () => {
    const user = { ...mockUser };
    localStorage.setItem('continuum_sidebar_collapsed', 'false');
    renderWithProviders(
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<div data-testid="dash">Dashboard</div>} />
        </Route>
      </Routes>,
      { initialRoute: '/', user }
    );

    expect(screen.getAllByText(/People Change\. Knowledge Continues\./i).length).toBeGreaterThanOrEqual(1);
    const collapseBtn = screen.getByRole('button', { name: /Collapse sidebar/i });
    fireEvent.click(collapseBtn);
    expect(localStorage.getItem('continuum_sidebar_collapsed')).toBe('true');
    expect(screen.getByRole('button', { name: /Expand sidebar/i })).toBeInTheDocument();
  });

  it('normalizes VITE_API_BASE_URL without duplicate /api, classifies errors, and retries cold-start health checks without blocking login', async () => {
    expect(apiModule.normalizeApiBaseUrl('https://continuum-ai-api.onrender.com')).toBe(
      'https://continuum-ai-api.onrender.com/api'
    );
    expect(apiModule.normalizeApiBaseUrl(' "https://continuum-ai-api.onrender.com/api/" ')).toBe(
      'https://continuum-ai-api.onrender.com/api'
    );
    expect(apiModule.normalizeApiBaseUrl('https://continuum-ai-api.onrender.com/api/api/')).toBe(
      'https://continuum-ai-api.onrender.com/api'
    );
    expect(apiModule.normalizeApiBaseUrl(undefined)).toBe('/api');

    // Error classification tests
    expect(
      apiModule.classifyApiError({ response: { status: 401, data: { detail: 'Invalid email or password.' } } }).category
    ).toBe('invalid_credentials');
    expect(apiModule.classifyApiError({ response: { status: 403 } }).category).toBe('auth_failure');
    expect(apiModule.classifyApiError({ response: { status: 429 } }).category).toBe('rate_limited');
    expect(apiModule.classifyApiError({ code: 'ECONNABORTED' }, false).category).toBe('waking_up');
    expect(apiModule.classifyApiError({ code: 'ERR_NETWORK' }, true).category).toBe('unavailable');

    // Bounded exponential backoff retry on health check: fails twice (502 / network), succeeds on 3rd attempt
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, status: 502, json: async () => null })
      .mockRejectedValueOnce(new Error('network timeout'))
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => ({ status: 'alive', auth_ready: true }) });
    vi.stubGlobal('fetch', fetchMock);

    const progressStates: string[] = [];
    const healthRes = await apiModule.checkBackendHealthWithRetry({
      maxAttempts: 4,
      attemptTimeoutMs: 1000,
      delaysMs: [5, 5, 5],
      onProgress: (p) => progressStates.push(p.status),
    });
    expect(healthRes.status).toBe('online');
    expect(healthRes.authReady).toBe(true);
    expect(healthRes.attempts).toBe(3);
    expect(progressStates).toEqual(['waking_up', 'waking_up']);

    // Degraded vector store 503 with DB ready -> 'degraded' (authReady: true), NOT offline
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce({ ok: false, status: 404, json: async () => null })
        .mockResolvedValueOnce({
          ok: false,
          status: 503,
          json: async () => ({
            liveness: 'alive',
            auth_ready: true,
            dependencies: { database: { status: 'ready' }, vector_store: { status: 'unavailable' } },
          }),
        })
    );
    const degradedRes = await apiModule.checkBackendHealthWithRetry({ maxAttempts: 1, attemptTimeoutMs: 1000 });
    expect(degradedRes.status).toBe('degraded');
    expect(degradedRes.authReady).toBe(true);

    // Failed health check must NOT disable Login form submission; 401 proves server is online
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
    const user = userEvent.setup();
    const loginErrSpy = vi.fn().mockRejectedValue({
      response: { status: 401, data: { detail: 'Invalid email or password.' } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AuthContext.Provider
          value={{
            user: null,
            token: null,
            isAuthenticated: false,
            isLoading: false,
            login: loginErrSpy,
            register: vi.fn(),
            logout: vi.fn(),
          }}
        >
          <MemoryRouter initialEntries={['/login']}>
            <LoginPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>
    );

    const signInBtn = screen.getByRole('button', { name: /Sign In to Workspace/i });
    expect(signInBtn).not.toBeDisabled();

    await user.type(screen.getByLabelText(/Work Email/i), 'test@company.com');
    await user.type(document.getElementById('auth-password') as HTMLInputElement, 'WrongPass1!');
    await user.click(signInBtn);

    await waitFor(() => expect(loginErrSpy).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByText(/Invalid Credentials/i)).toBeInTheDocument());
    expect(screen.getByText(/Backend API Connected|Backend Connected/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /1-Click Demo Login/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/demo@continuum\.ai/i)).not.toBeInTheDocument();
  });

  it('deletes project with confirmation, loading lock, cache cleanup, project fallback, and hides demo sandbox controls', async () => {
    const user = userEvent.setup();
    const demoProj = { ...mockProject, id: 2, name: 'Smart Campus Management System (DEMO)', is_demo: true };
    const realProj = { ...mockProject, id: 4, name: 'Smart-Review-Analyzer', is_demo: false };

    queryClient.setQueryData(queryKeys.projects, [demoProj, realProj]);
    queryClient.setQueryData(['employees', 2], [{ id: 11, name: 'Rahul' }]);
    queryClient.setQueryData(['passport', 11], { employee: { id: 11 } });

    const setSelSpy = vi.fn();
    const refreshSpy = vi.fn().mockResolvedValue([realProj]);
    const deferred: { resolve: (() => void) | null } = { resolve: null };
    const delSpy = vi.spyOn(apiModule.projectApi, 'delete').mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          deferred.resolve = resolve;
        })
    );
    vi.spyOn(apiModule.projectApi, 'list').mockResolvedValue([demoProj, realProj]);

    const { unmount } = render(
      <QueryClientProvider client={queryClient}>
        <AuthContext.Provider
          value={{
            user: mockUser,
            token: 'fake-jwt',
            isAuthenticated: true,
            isLoading: false,
            login: vi.fn(),
            register: vi.fn(),
            logout: vi.fn(),
          }}
        >
          <ProjectContext.Provider
            value={{
              projects: [demoProj, realProj],
              selectedProjectId: 2,
              selectedProject: demoProj,
              setSelectedProjectId: setSelSpy,
              loadingProjects: false,
              projectsError: null,
              refreshProjects: refreshSpy,
            }}
          >
            <MemoryRouter initialEntries={['/projects']}>
              <ProjectsPage />
            </MemoryRouter>
          </ProjectContext.Provider>
        </AuthContext.Provider>
      </QueryClientProvider>
    );

    const deleteButtons = screen.getAllByRole('button', { name: /Delete project/i });
    await user.click(deleteButtons[0]);
    expect(screen.getByText(/Confirm Project Deletion/i)).toBeInTheDocument();

    const confirmBtn = screen.getByRole('button', { name: /Delete Permanently/i });
    await user.click(confirmBtn);
    await waitFor(() => expect(confirmBtn).toBeDisabled());
    expect(screen.getByRole('button', { name: /Deleting\.\.\./i })).toBeDisabled();
    expect(delSpy).toHaveBeenCalledTimes(1);
    expect(delSpy).toHaveBeenCalledWith(2);

    deferred.resolve?.();
    await waitFor(() => expect(screen.getByText(/Deleted project 'Smart Campus Management System \(DEMO\)'/i)).toBeInTheDocument());
    expect(queryClient.getQueryData(['employees', 2])).toBeUndefined();
    expect(queryClient.getQueryData(['passport', 11])).toBeUndefined();
    expect(setSelSpy).toHaveBeenCalledWith(4);
    unmount();

    // Sidebar no longer renders Sample Sandbox or Load Demo controls
    render(
      <QueryClientProvider client={queryClient}>
        <AuthContext.Provider
          value={{
            user: mockUser,
            token: 'fake-jwt',
            isAuthenticated: true,
            isLoading: false,
            login: vi.fn(),
            register: vi.fn(),
            logout: vi.fn(),
          }}
        >
          <ProjectContext.Provider
            value={{
              projects: [realProj],
              selectedProjectId: 4,
              selectedProject: realProj,
              setSelectedProjectId: vi.fn(),
              loadingProjects: false,
              projectsError: null,
              refreshProjects: vi.fn().mockResolvedValue([realProj]),
            }}
          >
            <MemoryRouter initialEntries={['/projects']}>
              <Sidebar mobileOpen={false} onClose={vi.fn()} />
            </MemoryRouter>
          </ProjectContext.Provider>
        </AuthContext.Provider>
      </QueryClientProvider>
    );

    expect(screen.queryByText(/Sample Sandbox/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Load Demo/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Purge Demo Data/i })).not.toBeInTheDocument();
  });

  it('caches Knowledge Graph, Source Integrations, and defers ProjectDetail tab queries across back-and-forth navigation', async () => {
    const graphSpy = vi.spyOn(apiModule.graphApi, 'getGraph').mockResolvedValue({
      nodes: [
        {
          id: 'proj_42',
          type: 'project',
          label: 'Smart-Review-Analyzer',
          confidence: 'VERIFIED',
          data: { description: 'Root project' },
        },
      ],
      edges: [],
      view: 'overview',
      available_views: ['overview'],
      summary: { total_nodes: 1, visible_nodes: 1, visible_edges: 0 },
      coverage: { sources_connected: 1, files_discovered: 10, files_analyzed: 8, commits_synced: 34, limitations: [] },
      filters: { contributors: [], node_types: ['project'] },
    } as any);
    const ghStatusSpy = vi.spyOn(apiModule.sourceApi, 'getGitHubAppStatus').mockResolvedValue({
      github_app: { configured: false },
      installations: [],
    } as any);
    const sourcesSpy = vi.spyOn(apiModule.sourceApi, 'listByProject').mockResolvedValue([]);
    const inventorySpy = vi.spyOn(apiModule.sourceApi, 'getInventory').mockResolvedValue({
      project_id: 42,
      endpoints: [],
      schemas: [],
      env_vars: [],
      todos: [],
      dependencies: [],
      architecture_layers: [],
      analyzed_languages: [],
      has_database_schema: false,
      database_notice: 'No supported database schema detected in the inspected files.',
    } as any);
    vi.spyOn(apiModule.documentApi, 'list').mockResolvedValue([]);
    vi.spyOn(apiModule.employeeApi, 'listByProject').mockResolvedValue([]);
    vi.spyOn(apiModule.taskApi, 'list').mockResolvedValue([]);

    const projDetailSpy = vi.spyOn(apiModule.projectApi, 'get').mockResolvedValue(mockProject as any);
    const overviewSpy = vi.spyOn(apiModule.projectApi, 'getOverview').mockResolvedValue({
      project_id: 42,
      name: 'Smart-Review-Analyzer',
      status: 'active',
      languages: ['Python'],
      dependencies: ['fastapi'],
      components: ['API'],
      deployments: [],
      connected_repos: [],
      contributors_count: 2,
      apis_count: 5,
      risks_count: 1,
      handovers_count: 1,
      evidence_total: 4,
      evidence_verified: 4,
      evidence_coverage_pct: 100,
    } as any);
    const knowledgeSpy = vi.spyOn(apiModule.aiApi, 'getKnowledge').mockResolvedValue({ project_id: 42, categories: {} });
    const evidenceSpy = vi.spyOn(apiModule.evidenceApi, 'list').mockResolvedValue([]);
    const handoverListSpy = vi.spyOn(apiModule.handoverApi, 'list').mockResolvedValue([]);
    vi.spyOn(apiModule.projectApi, 'list').mockResolvedValue([mockProject]);

    render(
      <QueryClientProvider client={queryClient}>
        <AuthContext.Provider
          value={{
            user: mockUser,
            token: 'fake-jwt',
            isAuthenticated: true,
            isLoading: false,
            login: vi.fn(),
            register: vi.fn(),
            logout: vi.fn(),
          }}
        >
          <MemoryRouter initialEntries={['/graph']}>
            <ProjectProvider>
              <Routes>
                <Route element={<Layout />}>
                  <Route path="/graph" element={<KnowledgeGraphPage />} />
                  <Route path="/sources" element={<SourceIntegrationsPage />} />
                  <Route path="/projects/:id" element={<ProjectDetailPage />} />
                </Route>
              </Routes>
            </ProjectProvider>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>
    );

    await waitFor(() => expect(graphSpy).toHaveBeenCalledTimes(1));

    // Navigate to Source Integrations
    fireEvent.click(screen.getByRole('link', { name: /Source Integrations/i }));
    await waitFor(() => expect(sourcesSpy).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(ghStatusSpy).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(inventorySpy).toHaveBeenCalledTimes(1));

    // Navigate back to Knowledge Graph -> serves from React Query cache with zero duplicate fetch
    fireEvent.click(screen.getByRole('link', { name: /Knowledge Graph/i }));
    await waitFor(() => expect(screen.getByText(/Institutional Knowledge & Architecture Graph/i)).toBeInTheDocument());
    expect(graphSpy).toHaveBeenCalledTimes(1);

    // Revisit Source Integrations -> zero duplicate API calls
    fireEvent.click(screen.getByRole('link', { name: /Source Integrations/i }));
    await waitFor(() => expect(screen.getByText(/Source Integrations & Repository Onboarding/i)).toBeInTheDocument());
    expect(sourcesSpy).toHaveBeenCalledTimes(1);
    expect(ghStatusSpy).toHaveBeenCalledTimes(1);
    expect(inventorySpy).toHaveBeenCalledTimes(1);

    // Verify ProjectDetailPage loads core overview without eagerly downloading Evidence or Handovers lists
    render(
      <QueryClientProvider client={queryClient}>
        <AuthContext.Provider
          value={{
            user: mockUser,
            token: 'fake-jwt',
            isAuthenticated: true,
            isLoading: false,
            login: vi.fn(),
            register: vi.fn(),
            logout: vi.fn(),
          }}
        >
          <ProjectContext.Provider
            value={{
              projects: [mockProject],
              selectedProjectId: 42,
              selectedProject: mockProject,
              setSelectedProjectId: vi.fn(),
              loadingProjects: false,
              projectsError: null,
              refreshProjects: vi.fn().mockResolvedValue([mockProject]),
            }}
          >
            <MemoryRouter initialEntries={['/projects/42']}>
              <Routes>
                <Route path="/projects/:id" element={<ProjectDetailPage />} />
              </Routes>
            </MemoryRouter>
          </ProjectContext.Provider>
        </AuthContext.Provider>
      </QueryClientProvider>
    );

    await waitFor(() => expect(projDetailSpy).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(overviewSpy).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(knowledgeSpy).toHaveBeenCalledTimes(1));
    expect(evidenceSpy).not.toHaveBeenCalled();
    expect(handoverListSpy).not.toHaveBeenCalled();
  });

  it('renders rich Markdown cleanly in AskProjectAIPage without literal ** or backticks and blocks unsafe links', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiModule.employeeApi, 'listByProject').mockResolvedValue([]);
    vi.spyOn(apiModule.askAiApi, 'listConversations').mockResolvedValue([]);
    vi.spyOn(apiModule.askAiApi, 'ask').mockResolvedValue({
      answer: [
        '## Single Review Analysis',
        '',
        'The **single-review** module evaluates one review via `analyze_single_review` in `main.py:332`.',
        '',
        '### How it works',
        '1. Receives input text and optional `threshold`.',
        '2. Runs **VADER** and *TextBlob* sentiment scoring.',
        '3. Saves results cleanly to SQLite with **unclosed bold tail',
        '',
        '```python',
        'def analyze_single_review(text: str):',
        '    return sia.polarity_scores(text)',
        '```',
        '',
        '- Verified link: [Repository](https://github.com/surajsingh4507-del/Smart-Review-Analyzer)',
        '- Unsafe link: [ClickMe](javascript:alert(1))',
        '',
        '### Sources',
        '- `main.py` — main.py:332',
      ].join('\n'),
      confidence: 'HIGH',
      citations: [{ source_type: 'CODE_COMMIT', title: 'main.py', reference: 'main.py:332' }],
      missing_evidence_notice: null,
      contradictions_noted: null,
      recommended_follow_ups: [],
      diagnostic_details: 'llm=gemini:gemini-2.5-flash:success',
    });

    renderWithProviders(<AskProjectAIPage />);
    const input = screen.getByPlaceholderText(/Ask about project architecture & continuity/i);
    await user.type(input, 'Explain how single-review analysis works.{enter}');

    await waitFor(() => expect(screen.getByText('Single Review Analysis')).toBeInTheDocument());
    expect(screen.getByText('How it works')).toBeInTheDocument();
    expect(screen.getByText('single-review').tagName).toBe('STRONG');
    expect(screen.getByText('analyze_single_review').tagName).toBe('CODE');
    expect(screen.getByText('TextBlob').tagName).toBe('EM');
    expect(screen.getByText(/def analyze_single_review\(text: str\):/)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain('**');

    const safeAnchor = screen.getByRole('link', { name: 'Repository' });
    expect(safeAnchor).toHaveAttribute('href', 'https://github.com/surajsingh4507-del/Smart-Review-Analyzer');
    expect(screen.queryByRole('link', { name: 'ClickMe' })).not.toBeInTheDocument();
    expect(screen.getByText(/Unsafe link: ClickMe/)).toBeInTheDocument();

    const { container } = render(
      <MarkdownRenderer content={'| Module | Status |\n| --- | --- |\n| NLP | `VADER` |'} />
    );
    expect(container.querySelector('table')).toBeInTheDocument();
    expect(container.querySelector('td')?.textContent).toBe('NLP');
  });

  it('renders Mermaid diagrams safely via MermaidDiagram and falls back cleanly on invalid syntax', async () => {
    vi.doMock('mermaid', () => ({
      default: {
        initialize: vi.fn(),
        render: vi.fn(async (_id: string, code: string) => {
          if (code.includes('BROKEN_SYNTAX')) {
            throw new Error('Parse error');
          }
          return {
            svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40"><script>alert(1)</script><g onclick="alert(2)"><text>FastAPI</text></g></svg>',
          };
        }),
      },
    }));

    const { MarkdownRenderer: DynamicRenderer } = await import('../components/common/MarkdownRenderer');
    render(
      <DynamicRenderer
        content={[
          '```mermaid',
          'flowchart TD',
          '  A[Client] --> B[FastAPI]',
          '```',
        ].join('\n')}
      />
    );

    const svgHost = await screen.findByTestId('mermaid-diagram-svg');
    await waitFor(() => expect(svgHost.querySelector('svg')).not.toBeNull());
    expect(svgHost.textContent).toContain('FastAPI');
    expect(svgHost.querySelector('script')).toBeNull();
    expect(svgHost.querySelector('g')?.getAttribute('onclick')).toBeNull();

    // Verify invalid diagram syntax keeps readable source fallback cleanly without crashing
    render(
      <DynamicRenderer
        content={['```mermaid', 'not a valid diagram %%%%', '```'].join('\n')}
      />
    );
    await waitFor(() => expect(screen.getByText(/not a valid diagram/)).toBeInTheDocument());
    vi.doUnmock('mermaid');
  });
});
