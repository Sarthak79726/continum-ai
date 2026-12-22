import React from 'react';
import { NavLink } from 'react-router-dom';
import {
  LayoutDashboard,
  FolderGit2,
  FileText,
  Network,
  ShieldCheck,
  ListTodo,
  FileCheck2,
  Users2,
  Settings,
  Sparkles,
  CheckCircle2,
  UserCheck,
  Compass,
  GitBranch,
  ShieldAlert,
  X,
  ChevronLeft,
  ChevronRight,
} from 'lucide-react';
import { analyticsApi, employeeApi, documentApi, sourceApi, conflictApi, evidenceApi, handoverApi, reviewApi, taskApi, graphApi, projectApi } from '../../services/api';
import { queryClient, queryKeys, prefetchRouteModule } from '../../lib/queryClient';
import { useAuth } from '../../context/AuthContext';
import { useProject } from '../../context/ProjectContext';
import { BrandLogo } from '../common/BrandLogo';

interface SidebarProps {
  mobileOpen: boolean;
  collapsed?: boolean;
  onToggleCollapse?: () => void;
  onClose: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({ mobileOpen, collapsed = false, onToggleCollapse, onClose }) => {
  const { user, isAuthenticated } = useAuth();
  const { selectedProjectId } = useProject();

  const isIncoming = user?.role === 'INCOMING_MEMBER';

  const handlePrefetch = (path: string) => {
    prefetchRouteModule(path);
    const pid = selectedProjectId;
    if (path === '/') {
      void queryClient.prefetchQuery({ queryKey: queryKeys.dashboard(null), queryFn: () => analyticsApi.getStats() });
    } else if (path === '/projects') {
      void queryClient.prefetchQuery({ queryKey: queryKeys.projects, queryFn: () => projectApi.list() });
    } else if (path === '/reviews') {
      void queryClient.prefetchQuery({ queryKey: queryKeys.reviews(pid), queryFn: () => reviewApi.listReviews(pid) });
    } else if (pid) {
      if (path === '/employees') {
        void queryClient.prefetchQuery({ queryKey: queryKeys.employees(pid), queryFn: () => employeeApi.listByProject(pid) });
      } else if (path === '/documents') {
        void queryClient.prefetchQuery({ queryKey: queryKeys.documents(pid), queryFn: () => documentApi.list(pid) });
      } else if (path === '/sources') {
        void queryClient.prefetchQuery({ queryKey: ['github-app-status'], queryFn: () => sourceApi.getGitHubAppStatus() });
        void queryClient.prefetchQuery({ queryKey: queryKeys.sources(pid), queryFn: () => sourceApi.listByProject(pid) });
        void queryClient.prefetchQuery({ queryKey: queryKeys.inventory(pid), queryFn: () => sourceApi.getInventory(pid) });
      } else if (path === '/conflicts') {
        void queryClient.prefetchQuery({ queryKey: queryKeys.conflicts(pid), queryFn: () => conflictApi.listByProject(pid) });
      } else if (path === '/graph') {
        void queryClient.prefetchQuery({ queryKey: queryKeys.graph(pid, 'overview', null), queryFn: () => graphApi.getGraph(pid, { view: 'overview' }) });
      } else if (path === '/evidence') {
        void queryClient.prefetchQuery({ queryKey: queryKeys.evidence(pid, { statusFilter: 'all', flaggedOnly: false }), queryFn: () => evidenceApi.list(pid) });
      } else if (path === '/tasks') {
        void queryClient.prefetchQuery({ queryKey: queryKeys.tasks(pid), queryFn: () => taskApi.list(pid) });
      } else if (path === '/handovers') {
        void queryClient.prefetchQuery({ queryKey: queryKeys.reports(pid), queryFn: () => handoverApi.list(pid) });
        void queryClient.prefetchQuery({ queryKey: queryKeys.handovers(pid), queryFn: () => employeeApi.listHandovers(pid) });
      } else if (path === '/incoming-workspace') {
        void queryClient.prefetchQuery({ queryKey: queryKeys.handovers(pid), queryFn: () => employeeApi.listHandovers(pid) });
        void queryClient.prefetchQuery({ queryKey: queryKeys.incomingWorkspace(pid, null), queryFn: () => employeeApi.getIncomingWorkspace(pid) });
      }
    }
  };

  const primaryNavItems = [
    { label: 'Dashboard', path: '/', icon: LayoutDashboard },
    { label: 'Projects', path: '/projects', icon: FolderGit2 },
    { label: 'Documents Vault', path: '/documents', icon: FileText },
    { label: 'Source Integrations', path: '/sources', icon: GitBranch },
  ];

  const handoverNavItems = [
    { label: 'Employee Passports', path: '/employees', icon: UserCheck, badge: 'Core' },
    { label: 'Incoming Workspace', path: '/incoming-workspace', icon: Compass, badge: 'Day 1' },
    { label: 'Ask Project AI', path: '/ask-ai', icon: Sparkles, badge: 'RAG' },
    { label: 'Conflicts Radar', path: '/conflicts', icon: ShieldAlert },
  ];

  const reportNavItems = [
    { label: 'Knowledge Graph', path: '/graph', icon: Network },
    { label: 'Evidence Passport', path: '/evidence', icon: ShieldCheck },
    { label: 'Continuity Blueprint', path: '/tasks', icon: ListTodo },
    { label: 'Handover Reports', path: '/handovers', icon: FileCheck2 },
    { label: 'Review Centre', path: '/reviews', icon: CheckCircle2 },
    { label: 'Team & Access', path: '/team', icon: Users2 },
    { label: 'Settings', path: '/settings', icon: Settings },
  ];

  return (
    <>
      {mobileOpen && (
        <div
          className="fixed inset-0 bg-slate-950/60 backdrop-blur-xs z-40 md:hidden"
          onClick={onClose}
          aria-hidden="true"
        />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-50 bg-slate-900 text-slate-300 flex flex-col shrink-0 h-screen border-r border-slate-800 transform transition-all duration-200 md:static md:translate-x-0 ${
          collapsed ? 'w-[72px]' : 'w-64'
        } ${mobileOpen ? 'translate-x-0' : '-translate-x-full'}`}
      >
        {/* Brand Header */}
        <div
          className={`h-16 flex items-center border-b border-slate-800 shrink-0 ${
            collapsed ? 'justify-center px-2' : 'justify-between px-4'
          }`}
        >
          <div onClick={onClose} className="min-w-0">
            <BrandLogo
              variant={collapsed ? 'icon' : 'compact'}
              theme="dark"
              size="sm"
              showTagline={!collapsed}
              to={isAuthenticated ? '/' : '/login'}
            />
          </div>
          <div className="flex items-center gap-1 shrink-0">
            {onToggleCollapse && (
              <button
                type="button"
                onClick={onToggleCollapse}
                aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
                title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
                className="hidden md:inline-flex p-1.5 text-slate-400 hover:text-white rounded-lg hover:bg-slate-800 transition-colors"
              >
                {collapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close navigation menu"
              className="md:hidden p-1.5 text-slate-400 hover:text-white rounded-lg hover:bg-slate-800"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Navigation Links */}
        <nav className={`flex-1 py-4 space-y-4 overflow-y-auto ${collapsed ? 'px-2' : 'px-3'}`}>
          <div className="space-y-1">
            {!collapsed && (
              <div className="px-3 pb-1.5 text-[10px] font-semibold text-slate-400 uppercase tracking-wider">
                Workspace & Sources
              </div>
            )}
            {primaryNavItems.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.path}
                  to={item.path}
                  end={item.path === '/'}
                  onClick={onClose}
                  title={item.label}
                  onMouseEnter={() => handlePrefetch(item.path)}
                  onFocus={() => handlePrefetch(item.path)}
                  className={({ isActive }) =>
                    `flex items-center rounded-lg text-xs font-medium transition-all ${
                      collapsed ? 'justify-center px-2 py-2.5' : 'gap-3 px-3 py-2'
                    } ${
                      isActive
                        ? 'bg-teal-500/15 text-teal-300 border border-teal-500/30'
                        : 'text-slate-300 hover:text-white hover:bg-slate-800/70'
                    }`
                  }
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  {!collapsed && <span className="truncate">{item.label}</span>}
                </NavLink>
              );
            })}
          </div>

          <div className="space-y-1">
            {!collapsed && (
              <div className="px-3 pb-1.5 text-[10px] font-semibold text-teal-400 uppercase tracking-wider flex items-center justify-between">
                <span>Handover Intelligence</span>
                <span className="text-[9px] bg-teal-500/20 text-teal-300 px-1.5 py-0.5 rounded font-mono">2.0</span>
              </div>
            )}
            {handoverNavItems.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.path}
                  to={item.path}
                  onClick={onClose}
                  title={item.label}
                  onMouseEnter={() => handlePrefetch(item.path)}
                  onFocus={() => handlePrefetch(item.path)}
                  className={({ isActive }) =>
                    `flex items-center rounded-lg text-xs font-medium transition-all ${
                      collapsed ? 'justify-center px-2 py-2.5' : 'justify-between px-3 py-2'
                    } ${
                      isActive
                        ? 'bg-teal-500/15 text-teal-300 border border-teal-500/30'
                        : 'text-slate-300 hover:text-white hover:bg-slate-800/70'
                    }`
                  }
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <Icon className="w-4 h-4 shrink-0" />
                    {!collapsed && <span className="truncate">{item.label}</span>}
                  </div>
                  {!collapsed && item.badge && (
                    <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-slate-800 text-teal-300 font-mono">
                      {item.badge}
                    </span>
                  )}
                </NavLink>
              );
            })}
          </div>

          <div className="space-y-1">
            {!collapsed && (
              <div className="px-3 pb-1.5 text-[10px] font-semibold text-slate-400 uppercase tracking-wider">
                Reports & Access
              </div>
            )}
            {reportNavItems
              .filter((item) => !(isIncoming && item.path === '/team'))
              .map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.path}
                  to={item.path}
                  onClick={onClose}
                  title={item.label}
                  onMouseEnter={() => handlePrefetch(item.path)}
                  onFocus={() => handlePrefetch(item.path)}
                  className={({ isActive }) =>
                    `flex items-center rounded-lg text-xs font-medium transition-all ${
                      collapsed ? 'justify-center px-2 py-2.5' : 'gap-3 px-3 py-2'
                    } ${
                      isActive
                        ? 'bg-teal-500/15 text-teal-300 border border-teal-500/30'
                        : 'text-slate-300 hover:text-white hover:bg-slate-800/70'
                    }`
                  }
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  {!collapsed && <span className="truncate">{item.label}</span>}
                </NavLink>
              );
            })}
          </div>
        </nav>
      </aside>
    </>
  );
};
