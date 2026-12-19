import React, { Suspense, lazy, useEffect } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { QueryClientProvider } from '@tanstack/react-query';
import { queryClient } from './lib/queryClient';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ProjectProvider } from './context/ProjectContext';
import { Layout } from './components/layout/Layout';
import { PageSkeletonFallback } from './components/common/Skeleton';
import { BrandLogo } from './components/common/BrandLogo';

// Lazy-loaded Pages for Route-Level Code Splitting
const LoginPage = lazy(() => import('./pages/LoginPage').then(m => ({ default: m.LoginPage })));
const DashboardPage = lazy(() => import('./pages/DashboardPage').then(m => ({ default: m.DashboardPage })));
const ProjectsPage = lazy(() => import('./pages/ProjectsPage').then(m => ({ default: m.ProjectsPage })));
const ProjectDetailPage = lazy(() => import('./pages/ProjectDetailPage').then(m => ({ default: m.ProjectDetailPage })));
const DocumentsPage = lazy(() => import('./pages/DocumentsPage').then(m => ({ default: m.DocumentsPage })));
const KnowledgeGraphPage = lazy(() => import('./pages/KnowledgeGraphPage').then(m => ({ default: m.KnowledgeGraphPage })));
const EvidencePassportPage = lazy(() => import('./pages/EvidencePassportPage').then(m => ({ default: m.EvidencePassportPage })));
const ContinuityBlueprintPage = lazy(() => import('./pages/ContinuityBlueprintPage').then(m => ({ default: m.ContinuityBlueprintPage })));
const HandoverReportsPage = lazy(() => import('./pages/HandoverReportsPage').then(m => ({ default: m.HandoverReportsPage })));
const ReviewCentrePage = lazy(() => import('./pages/ReviewCentrePage').then(m => ({ default: m.ReviewCentrePage })));
const TeamPage = lazy(() => import('./pages/TeamPage').then(m => ({ default: m.TeamPage })));
const SettingsPage = lazy(() => import('./pages/SettingsPage').then(m => ({ default: m.SettingsPage })));
const EmployeePassportPage = lazy(() => import('./pages/EmployeePassportPage').then(m => ({ default: m.EmployeePassportPage })));
const IncomingWorkspacePage = lazy(() => import('./pages/IncomingWorkspacePage').then(m => ({ default: m.IncomingWorkspacePage })));
const AskProjectAIPage = lazy(() => import('./pages/AskProjectAIPage').then(m => ({ default: m.AskProjectAIPage })));
const SourceIntegrationsPage = lazy(() => import('./pages/SourceIntegrationsPage').then(m => ({ default: m.SourceIntegrationsPage })));
const ConflictsPage = lazy(() => import('./pages/ConflictsPage').then(m => ({ default: m.ConflictsPage })));

const ROUTE_TITLES: [RegExp, string][] = [
  [/^\/login$/, 'Sign In | Continuum AI'],
  [/^\/$/, 'Dashboard | Continuum AI'],
  [/^\/projects\/\d+/, 'Project Overview | Continuum AI'],
  [/^\/projects$/, 'Projects | Continuum AI'],
  [/^\/documents$/, 'Documents Vault | Continuum AI'],
  [/^\/sources$/, 'Source Integrations | Continuum AI'],
  [/^\/employees$/, 'Employee Knowledge Passport | Continuum AI'],
  [/^\/incoming-workspace$/, 'Incoming Workspace | Continuum AI'],
  [/^\/ask-ai$/, 'Ask Project AI | Continuum AI'],
  [/^\/conflicts$/, 'Conflicts Radar | Continuum AI'],
  [/^\/graph$/, 'Knowledge Graph | Continuum AI'],
  [/^\/evidence$/, 'Evidence Passport | Continuum AI'],
  [/^\/tasks$/, 'Continuity Blueprint | Continuum AI'],
  [/^\/blueprint$/, 'Continuity Blueprint | Continuum AI'],
  [/^\/handovers$/, 'Handover Reports | Continuum AI'],
  [/^\/reviews$/, 'Review Centre | Continuum AI'],
  [/^\/team$/, 'Team & Access | Continuum AI'],
  [/^\/settings$/, 'Settings | Continuum AI'],
];

const RouteTitleSync: React.FC = () => {
  const { pathname } = useLocation();
  useEffect(() => {
    const matched = ROUTE_TITLES.find(([re]) => re.test(pathname));
    document.title = matched ? matched[1] : 'Continuum AI — Knowledge Continuity Platform';
  }, [pathname]);
  return null;
};

// Protected Route Wrapper (light shell, non-blocking when cached session exists)
const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="min-h-screen bg-slate-50 p-6 md:p-10 max-w-7xl mx-auto">
        <PageSkeletonFallback />
      </div>
    );
  }

  if (!isAuthenticated) {
    const returnTo = `${location.pathname}${location.search || ''}`;
    if (returnTo && returnTo !== '/login') {
      try {
        sessionStorage.setItem('continuum_post_login_redirect', returnTo);
      } catch {
        // ignore storage errors
      }
    }
    return <Navigate to="/login" state={{ from: returnTo }} replace />;
  }

  return <>{children}</>;
};

const RoleRoute: React.FC<{ deniedRoles?: string[]; fallbackTo?: string; children: React.ReactNode }> = ({
  deniedRoles = [],
  fallbackTo = '/incoming-workspace',
  children,
}) => {
  const { user } = useAuth();
  if (user && deniedRoles.includes(user.role)) {
    return <Navigate to={fallbackTo} replace />;
  }
  return <>{children}</>;
};

export const App: React.FC = () => {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <RouteTitleSync />
          <ProjectProvider>
            <Routes>
              <Route
                path="/login"
                element={
                  <Suspense
                    fallback={
                      <div className="min-h-screen bg-slate-950 flex items-center justify-center">
                        <BrandLogo variant="icon" theme="dark" size="lg" animateNodes />
                      </div>
                    }
                  >
                    <LoginPage />
                  </Suspense>
                }
              />

              <Route
                path="/"
                element={
                  <ProtectedRoute>
                    <Layout />
                  </ProtectedRoute>
                }
              >
                <Route index element={<DashboardPage />} />
                <Route path="projects" element={<ProjectsPage />} />
                <Route path="projects/:id" element={<ProjectDetailPage />} />
                <Route path="documents" element={<DocumentsPage />} />
                <Route path="sources" element={<SourceIntegrationsPage />} />
                <Route path="employees" element={<EmployeePassportPage />} />
                <Route path="incoming-workspace" element={<IncomingWorkspacePage />} />
                <Route path="ask-ai" element={<AskProjectAIPage />} />
                <Route path="conflicts" element={<ConflictsPage />} />
                <Route path="graph" element={<KnowledgeGraphPage />} />
                <Route path="evidence" element={<EvidencePassportPage />} />
                <Route path="tasks" element={<ContinuityBlueprintPage />} />
                <Route path="blueprint" element={<ContinuityBlueprintPage />} />
                <Route path="handovers" element={<HandoverReportsPage />} />
                <Route path="reviews" element={<ReviewCentrePage />} />
                <Route
                  path="team"
                  element={
                    <RoleRoute deniedRoles={['INCOMING_MEMBER']}>
                      <TeamPage />
                    </RoleRoute>
                  }
                />
                <Route path="settings" element={<SettingsPage />} />
              </Route>

              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </ProjectProvider>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
};

export default App;
