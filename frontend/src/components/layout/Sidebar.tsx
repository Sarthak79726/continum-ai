import React, { useState } from 'react';
import { NavLink, useNavigate } from 'react-router-dom';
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
  Trash2,
  CheckCircle2,
  Layers,
  UserCheck,
  Compass,
  GitBranch,
  ShieldAlert,
  X,
  ChevronLeft,
  ChevronRight,
  Loader2,
} from 'lucide-react';
import { demoApi, analyticsApi, employeeApi, documentApi, sourceApi, conflictApi, evidenceApi, handoverApi, reviewApi, taskApi } from '../../services/api';
import { queryClient, queryKeys, invalidateProjectScope, removeProjectFromCache, prefetchRouteModule } from '../../lib/queryClient';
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
  const navigate = useNavigate();
  const { user, isAuthenticated } = useAuth();
  const { projects, selectedProjectId, selectedProject, refreshProjects, setSelectedProjectId } = useProject();
  const [loadingDemo, setLoadingDemo] = useState(false);
  const [purgingDemo, setPurgingDemo] = useState(false);
  const [demoNotice, setDemoNotice] = useState<{ text: string; isError?: boolean } | null>(null);

  const isIncoming = user?.role === 'INCOMING_MEMBER';

  const handlePrefetch = (path: string) => {
    prefetchRouteModule(path);
    const pid = selectedProjectId;
    if (path === '/') {
      void queryClient.prefetchQuery({ queryKey: queryKeys.dashboard(null), queryFn: () => analyticsApi.getStats() });
    } else if (path === '/reviews') {
      void queryClient.prefetchQuery({ queryKey: queryKeys.reviews(null), queryFn: () => reviewApi.listReviews() });
    } else if (pid) {
      if (path === '/employees') void queryClient.prefetchQuery({ queryKey: queryKeys.employees(pid), queryFn: () => employeeApi.listByProject(pid) });
      else if (path === '/documents') void queryClient.prefetchQuery({ queryKey: queryKeys.documents(pid), queryFn: () => documentApi.list(pid) });
      else if (path === '/sources') void queryClient.prefetchQuery({ queryKey: queryKeys.sources(pid), queryFn: () => sourceApi.listByProject(pid) });
      else if (path === '/conflicts') void queryClient.prefetchQuery({ queryKey: queryKeys.conflicts(pid), queryFn: () => conflictApi.listByProject(pid) });
      else if (path === '/evidence') void queryClient.prefetchQuery({ queryKey: queryKeys.evidence(pid), queryFn: () => evidenceApi.list(pid) });
      else if (path === '/tasks') void queryClient.prefetchQuery({ queryKey: queryKeys.tasks(pid), queryFn: () => taskApi.list(pid) });
      else if (path === '/handovers') void queryClient.prefetchQuery({ queryKey: queryKeys.reports(pid), queryFn: () => handoverApi.list(pid) });
      else if (path === '/incoming-workspace') void queryClient.prefetchQuery({ queryKey: queryKeys.incomingWorkspace(pid, null), queryFn: () => employeeApi.getIncomingWorkspace(pid) });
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

  const handleLoadDemo = async () => {
    if (loadingDemo || purgingDemo) return;
    try {
      setLoadingDemo(true);
      setDemoNotice(null);
      const res = await demoApi.loadDemo();
      await refreshProjects();
      invalidateProjectScope(res.project_id);
      setSelectedProjectId(res.project_id);
      setDemoNotice({ text: 'Demo loaded' });
      setTimeout(() => setDemoNotice(null), 3500);
      navigate(`/projects/${res.project_id}`);
      onClose();
    } catch (err: any) {
      setDemoNotice({
        text: err?.response?.data?.detail || 'Load failed',
        isError: true,
      });
    } finally {
      setLoadingDemo(false);
    }
  };

  const handlePurgeDemo = async () => {
    if (purgingDemo || loadingDemo) return;
    if (!window.confirm('Remove synthetic demonstration project from your workspace?')) return;
    try {
      setPurgingDemo(true);
      setDemoNotice(null);
      const demoIds = projects.filter((p) => p.is_demo).map((p) => p.id);
      const wasDemoActive = Boolean(selectedProject?.is_demo);
      await demoApi.purgeDemo();
      for (const did of demoIds) {
        removeProjectFromCache(queryClient, did);
      }
      if (selectedProjectId && !demoIds.includes(selectedProjectId)) {
        invalidateProjectScope(selectedProjectId);
      } else {
        invalidateProjectScope(null);
      }
      const updated = await refreshProjects();
      if (wasDemoActive || (selectedProjectId && demoIds.includes(selectedProjectId))) {
        setSelectedProjectId(updated[0]?.id ?? null);
      }
      setDemoNotice({ text: 'Demo removed' });
      setTimeout(() => setDemoNotice(null), 3500);
      navigate('/projects');
      onClose();
    } catch (err: any) {
      setDemoNotice({
        text: err?.response?.data?.detail || 'Remove failed',
        isError: true,
      });
    } finally {
      setPurgingDemo(false);
    }
  };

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

        {/* Demo Sandbox Controls (hidden for Incoming Members or collapsed) */}
        {!isIncoming && !collapsed && (
          <div className="p-3 border-t border-slate-800 bg-slate-950/40">
            <div className="p-2.5 rounded-lg bg-slate-800/80 border border-slate-700/60 text-xs">
              <div className="flex items-center justify-between mb-1.5 gap-2">
                <span className="text-[11px] font-semibold text-slate-200 flex items-center gap-1.5">
                  <Layers className="w-3.5 h-3.5 text-teal-400" />
                  Sample Sandbox
                </span>
                {demoNotice && (
                  <span
                    className={`text-[10px] font-mono ${
                      demoNotice.isError ? 'text-rose-400' : 'text-teal-400'
                    }`}
                  >
                    {demoNotice.text}
                  </span>
                )}
              </div>
              <p className="text-[10px] text-slate-400 leading-tight mb-2.5">
                Isolated synthetic Smart Campus demo project for evaluation without touching real repos.
              </p>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={handleLoadDemo}
                  disabled={loadingDemo || purgingDemo}
                  className="flex-1 py-1 px-2 bg-teal-700 hover:bg-teal-600 text-white rounded text-[11px] font-medium transition-colors flex items-center justify-center gap-1 shadow-xs disabled:opacity-50"
                >
                  <Sparkles className="w-3 h-3" />
                  {loadingDemo ? 'Loading...' : 'Load Demo'}
                </button>
                <button
                  type="button"
                  onClick={handlePurgeDemo}
                  disabled={loadingDemo || purgingDemo}
                  title={purgingDemo ? 'Removing Demo Data...' : 'Purge Demo Data'}
                  aria-label="Purge Demo Data"
                  className="p-1 text-slate-400 hover:text-rose-400 rounded hover:bg-slate-700/50 transition-colors disabled:opacity-50"
                >
                  {purgingDemo ? <Loader2 className="w-3.5 h-3.5 animate-spin text-rose-400" /> : <Trash2 className="w-3.5 h-3.5" />}
                </button>
              </div>
            </div>
          </div>
        )}
      </aside>
    </>
  );
};
