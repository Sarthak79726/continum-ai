import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  FolderGit2,
  FileText,
  CheckCircle,
  AlertTriangle,
  FileCheck2,
  ArrowUpRight,
  Sparkles,
  Layers,
  Plus,
  GitBranch,
  Users,
  GitCommitHorizontal,
  Server,
  Cpu,
  Bug,
  ShieldAlert,
  HelpCircle,
  RefreshCw,
  Info,
} from 'lucide-react';
import {
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
} from 'recharts';
import { analyticsApi, demoApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import { Badge } from '../components/common/Badge';
import { EmptyState } from '../components/common/EmptyState';
import { SkeletonDashboard } from '../components/common/Skeleton';

export const DashboardPage: React.FC = () => {
  const navigate = useNavigate();
  const { selectedProjectId, setSelectedProjectId, refreshProjects } = useProject();
  const [scopeSelectedOnly, setScopeSelectedOnly] = useState(false);
  const [loadingDemo, setLoadingDemo] = useState(false);
  const [demoErr, setDemoErr] = useState<string | null>(null);

  const effectiveScopeId = scopeSelectedOnly ? selectedProjectId : null;

  const {
    data: stats,
    isLoading,
    error,
    refetch,
    isFetching,
  } = useQuery({
    queryKey: queryKeys.dashboard(effectiveScopeId),
    queryFn: () => analyticsApi.getStats(effectiveScopeId),
    staleTime: 45_000,
  });

  const handleLoadDemo = async () => {
    try {
      setLoadingDemo(true);
      setDemoErr(null);
      const res = await demoApi.loadDemo();
      await refreshProjects();
      setSelectedProjectId(res.project_id);
      invalidateProjectScope(res.project_id);
      await refetch();
    } catch (err: any) {
      setDemoErr(err?.response?.data?.detail || 'Failed to initialize sample demo dataset.');
    } finally {
      setLoadingDemo(false);
    }
  };

  if (isLoading && !stats) {
    return <SkeletonDashboard />;
  }

  if (error) {
    return (
      <EmptyState
        icon={AlertTriangle}
        title="Unable to load Mission Control telemetry"
        description="The analytics endpoint did not respond cleanly. Verify your backend connection and retry."
        actionText="Retry Load"
        onAction={() => void refetch()}
      />
    );
  }

  const isWorkspaceEmpty = !stats || stats.total_projects === 0;

  const metricCards = stats
    ? [
        { label: 'Total / Active Projects', value: `${stats.total_projects} / ${stats.active_projects ?? stats.total_projects}`, sub: 'Click to manage workspaces', icon: FolderGit2, color: 'text-slate-600', to: '/projects' },
        { label: 'Connected Repositories', value: stats.connected_repos ?? 0, sub: 'Synced code sources', icon: GitBranch, color: 'text-teal-700', to: '/sources' },
        { label: 'Contributors', value: stats.contributors ?? 0, sub: 'Employee Passports', icon: Users, color: 'text-cyan-700', to: '/employees' },
        { label: 'Indexed Documents', value: stats.documents_processed, sub: 'Processed & embedded', icon: FileText, color: 'text-sky-700', to: '/documents' },
        { label: 'Synced Commits', value: stats.synced_commits ?? 0, sub: 'Attributed commit history', icon: GitCommitHorizontal, color: 'text-indigo-700', to: '/sources' },
        { label: 'Extracted APIs', value: stats.extracted_apis ?? 0, sub: 'Inspect API dependency view', icon: Server, color: 'text-teal-700', to: '/graph?view=apis' },
        { label: 'Tech Components', value: stats.identified_components ?? 0, sub: 'Architecture view nodes', icon: Cpu, color: 'text-emerald-700', to: '/graph?view=architecture' },
        { label: 'Confirmed Bugs', value: stats.confirmed_bugs ?? 0, sub: 'Unresolved confirmed defects', icon: Bug, color: 'text-rose-700', to: '/employees?tab=bugs' },
        { label: 'Potential Risks', value: stats.potential_risks ?? stats.identified_risks, sub: `${stats.identified_risks} project risks logged`, icon: AlertTriangle, color: 'text-amber-700', to: '/graph?view=risks' },
        { label: 'Active Blockers', value: stats.active_blockers ?? 0, sub: 'Open dependencies & blocks', icon: ShieldAlert, color: 'text-orange-700', to: '/conflicts' },
        { label: 'Knowledge Gaps', value: stats.knowledge_gaps ?? 0, sub: 'Tacit continuity risks', icon: HelpCircle, color: 'text-amber-700', to: '/employees?tab=blockers' },
        { label: 'Pending / Completed Handovers', value: `${stats.pending_handovers ?? 0} / ${stats.completed_handovers ?? 0}`, sub: 'Open Incoming Workspace', icon: FileCheck2, color: 'text-indigo-700', to: '/incoming-workspace' },
      ]
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 bg-white p-6 rounded-xl border border-slate-200 shadow-xs">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-bold text-slate-900 tracking-tight">Mission Control</h1>
            <span className="px-2 py-0.5 text-[10px] font-semibold bg-teal-50 text-teal-800 border border-teal-200 rounded-full">
              Evidence-Grounded Intelligence
            </span>
            {isFetching && (
              <span className="text-[11px] font-mono text-slate-500 flex items-center gap-1">
                <RefreshCw className="w-3 h-3 animate-spin" /> Refreshing
              </span>
            )}
          </div>
          <p className="text-xs text-slate-600 mt-1 max-w-2xl leading-relaxed">
            Real-time institutional continuity telemetry across source repositories, documents, contributors, evidence claims, and active employee handovers.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {selectedProjectId && (
            <button
              type="button"
              onClick={() => setScopeSelectedOnly((v) => !v)}
              className={`px-3 py-2 text-xs font-medium rounded-lg border transition-colors ${
                scopeSelectedOnly
                  ? 'bg-teal-50 border-teal-300 text-teal-800'
                  : 'bg-white border-slate-300 text-slate-700 hover:bg-slate-50'
              }`}
            >
              {scopeSelectedOnly ? 'Showing Active Project' : 'Showing All Projects'}
            </button>
          )}
          <button
            type="button"
            onClick={() => navigate('/projects?new=1')}
            className="px-3.5 py-2 text-xs font-semibold text-white bg-slate-900 hover:bg-slate-800 rounded-lg shadow-xs flex items-center gap-1.5 transition-colors"
          >
            <Plus className="w-3.5 h-3.5" />
            New Project
          </button>
          {isWorkspaceEmpty && (
            <button
              type="button"
              onClick={handleLoadDemo}
              disabled={loadingDemo}
              className="px-3.5 py-2 text-xs font-semibold text-teal-900 bg-teal-50 hover:bg-teal-100 border border-teal-200 rounded-lg shadow-xs flex items-center gap-1.5 transition-colors disabled:opacity-50"
            >
              <Sparkles className="w-3.5 h-3.5 text-teal-700" />
              {loadingDemo ? 'Initializing...' : 'Load Smart Campus Demo'}
            </button>
          )}
        </div>
      </div>

      {demoErr && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-800">
          {demoErr}
        </div>
      )}

      {isWorkspaceEmpty ? (
        <EmptyState
          icon={Layers}
          title="No projects in this workspace yet"
          description="Create a project and optionally paste a GitHub repository URL to start automated extraction, or load the isolated Smart Campus sample dataset."
          actionText="Create New Project"
          onAction={() => navigate('/projects?new=1')}
          secondaryActionText={loadingDemo ? 'Loading Demo...' : 'Load Sample Dataset'}
          onSecondaryAction={handleLoadDemo}
        />
      ) : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <button
              type="button"
              onClick={() => navigate('/incoming-workspace')}
              className="text-left bg-white p-4 rounded-xl border border-slate-200 hover:border-teal-400 shadow-xs transition-all group"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-700 flex items-center gap-1.5">
                  <CheckCircle className="w-4 h-4 text-emerald-700" />
                  Handover Readiness
                </span>
                <span className="text-lg font-bold text-slate-900 group-hover:text-teal-700">
                  {stats.handover_readiness_pct ?? 0}%
                </span>
              </div>
              <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden mt-2">
                <div
                  className="h-full bg-emerald-600 transition-all"
                  style={{ width: `${Math.min(100, stats.handover_readiness_pct ?? 0)}%` }}
                />
              </div>
              <p className="text-[11px] text-slate-600 mt-1.5 flex items-center gap-1">
                <Info className="w-3 h-3 shrink-0 text-slate-500" />
                {stats.readiness_formula || 'Derived from completed handovers and approved handover dossiers.'}
              </p>
            </button>

            <button
              type="button"
              onClick={() => navigate('/evidence')}
              className="text-left bg-white p-4 rounded-xl border border-slate-200 hover:border-teal-400 shadow-xs transition-all group"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-700 flex items-center gap-1.5">
                  <FileCheck2 className="w-4 h-4 text-teal-700" />
                  Evidence Coverage
                </span>
                <span className="text-lg font-bold text-slate-900 group-hover:text-teal-700">
                  {stats.evidence_coverage_pct ?? 0}%
                </span>
              </div>
              <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden mt-2">
                <div
                  className="h-full bg-teal-600 transition-all"
                  style={{ width: `${Math.min(100, stats.evidence_coverage_pct ?? 0)}%` }}
                />
              </div>
              <p className="text-[11px] text-slate-600 mt-1.5 flex items-center gap-1">
                <Info className="w-3 h-3 shrink-0 text-slate-500" />
                {stats.coverage_formula || 'VERIFIED claims divided by total Evidence Passport records.'}
              </p>
            </button>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6 gap-3">
            {metricCards.map((card) => {
              const Icon = card.icon;
              return (
                <button
                  key={card.label}
                  type="button"
                  onClick={() => navigate(card.to)}
                  className="text-left bg-white p-4 rounded-xl border border-slate-200 hover:border-teal-400 hover:shadow-sm transition-all group"
                >
                  <div className="flex items-center justify-between mb-1 gap-1">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-600 truncate">
                      {card.label}
                    </span>
                    <Icon className={`w-4 h-4 shrink-0 ${card.color}`} />
                  </div>
                  <div className="text-2xl font-bold text-slate-900 group-hover:text-teal-700 transition-colors">
                    {card.value}
                  </div>
                  <div className="text-[10px] text-slate-600 mt-1 truncate flex items-center justify-between">
                    <span className="truncate">{card.sub}</span>
                    <ArrowUpRight className="w-3 h-3 shrink-0 opacity-0 group-hover:opacity-100 text-teal-700" />
                  </div>
                </button>
              );
            })}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-xs">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                  Continuity Task Distribution
                </h3>
                <button
                  type="button"
                  onClick={() => navigate('/tasks')}
                  className="text-[11px] text-teal-700 hover:text-teal-900 font-medium"
                >
                  Open Blueprint →
                </button>
              </div>
              <div className="h-56 flex items-center justify-center">
                {(stats.task_completion_distribution || []).every((d) => d.value === 0) ? (
                  <div className="text-center text-xs text-slate-500 px-4">
                    No tasks extracted or created yet across selected projects.
                  </div>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={stats.task_completion_distribution || []}
                        innerRadius={58}
                        outerRadius={82}
                        paddingAngle={4}
                        dataKey="value"
                      >
                        {(stats.task_completion_distribution || []).map((entry, index) => (
                          <Cell key={`cell-${index}`} fill={entry.color} />
                        ))}
                      </Pie>
                      <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderRadius: '8px', color: '#fff', fontSize: '11px' }} />
                    </PieChart>
                  </ResponsiveContainer>
                )}
              </div>
              <div className="flex flex-wrap items-center justify-center gap-6 mt-2 text-xs">
                {(stats.task_completion_distribution || []).map((item) => (
                  <div key={item.name} className="flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-full" style={{ backgroundColor: item.color }} />
                    <span className="text-slate-700 font-medium">{item.name} ({item.value})</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-xs">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                  Risk & Blocker Severity
                </h3>
                <button
                  type="button"
                  onClick={() => navigate('/graph?view=risks')}
                  className="text-[11px] text-teal-700 hover:text-teal-900 font-medium"
                >
                  Risk Graph →
                </button>
              </div>
              <div className="h-56 flex items-center justify-center">
                {(stats.risk_severity_distribution || []).every((d) => d.count === 0) ? (
                  <div className="text-center text-xs text-slate-500 px-4">
                    No risks or blockers logged in selected projects.
                  </div>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={stats.risk_severity_distribution || []} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                      <XAxis dataKey="severity" tick={{ fontSize: 11, fill: '#475569' }} axisLine={false} tickLine={false} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#475569' }} axisLine={false} tickLine={false} />
                      <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderRadius: '8px', color: '#fff', fontSize: '11px' }} />
                      <Bar dataKey="count" fill="#0f766e" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </div>
              <div className="text-center text-[11px] text-slate-600 mt-2">
                Click above to trace high-priority technical risks in Knowledge Graph 2.0
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-xs space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">Upcoming Handovers</h3>
                <button type="button" onClick={() => navigate('/incoming-workspace')} className="text-xs text-teal-700 font-medium">
                  Workspace →
                </button>
              </div>
              {(stats.upcoming_handovers?.length ?? 0) === 0 ? (
                <div className="text-xs text-slate-500 py-3">No active or pending handovers.</div>
              ) : (
                <div className="space-y-2">
                  {stats.upcoming_handovers?.map((h: any) => (
                    <button
                      key={h.id}
                      type="button"
                      onClick={() => navigate(`/incoming-workspace?projectId=${h.project_id}&handoverId=${h.id}`)}
                      className="w-full text-left p-2.5 rounded-lg border border-slate-100 hover:border-teal-300 hover:bg-slate-50 transition-all"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-slate-900 truncate">
                          {h.departing_name} → {h.successor_name}
                        </span>
                        <Badge variant={h.status === 'ACKNOWLEDGED' ? 'approved' : 'pending'}>{h.status}</Badge>
                      </div>
                      <div className="text-[11px] text-slate-600 mt-0.5 truncate">{h.project_name}</div>
                    </button>
                  ))}
                </div>
              )}

              <div className="pt-2 border-t border-slate-100">
                <div className="flex items-center justify-between mb-2">
                  <h4 className="text-[11px] font-bold text-slate-900 uppercase tracking-wider">Contributor Concentration</h4>
                  <button type="button" onClick={() => navigate('/employees')} className="text-[11px] text-teal-700 font-medium">
                    Passports →
                  </button>
                </div>
                {(stats.contributor_concentration?.length ?? 0) === 0 ? (
                  <div className="text-xs text-slate-500">No contributor commit metrics indexed yet.</div>
                ) : (
                  <div className="space-y-2">
                    {stats.contributor_concentration?.slice(0, 4).map((c: any) => (
                      <div key={c.employee_id} className="text-xs space-y-1">
                        <div className="flex justify-between text-slate-800">
                          <span className="font-medium truncate">{c.name}</span>
                          <span className="font-mono text-slate-600">{c.commits} commits ({c.commit_share_pct}%)</span>
                        </div>
                        <div className="w-full h-1.5 bg-slate-100 rounded-full overflow-hidden">
                          <div className="h-full bg-teal-600" style={{ width: `${Math.min(100, c.commit_share_pct)}%` }} />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-xs space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">Recent Syncs & Risks</h3>
                <button type="button" onClick={() => navigate('/sources')} className="text-xs text-teal-700 font-medium">
                  Sources →
                </button>
              </div>
              {(stats.recent_synchronizations?.length ?? 0) === 0 ? (
                <div className="text-xs text-slate-500 py-2">No connected repositories synced yet.</div>
              ) : (
                <div className="space-y-2">
                  {stats.recent_synchronizations?.map((s: any) => (
                    <div key={s.id} className="flex items-center justify-between p-2 rounded-lg bg-slate-50 border border-slate-100 text-xs">
                      <span className="font-medium text-slate-900 truncate">{s.name}</span>
                      <Badge variant={s.sync_status === 'synced' || s.sync_status === 'synthetic_demo' ? 'synced' : s.sync_status === 'partial' ? 'partial' : 'failed'}>
                        {s.sync_status}
                      </Badge>
                    </div>
                  ))}
                </div>
              )}

              <div className="pt-2 border-t border-slate-100">
                <h4 className="text-[11px] font-bold text-slate-900 uppercase tracking-wider mb-2">High-Priority Risks</h4>
                {(stats.high_priority_risks?.length ?? 0) === 0 ? (
                  <div className="text-xs text-slate-500">No critical or high-severity risks flagged.</div>
                ) : (
                  <div className="space-y-2">
                    {stats.high_priority_risks?.slice(0, 3).map((rk: any) => (
                      <button
                        key={rk.id}
                        type="button"
                        onClick={() => navigate(`/projects/${rk.project_id}?tab=risks`)}
                        className="w-full text-left p-2 rounded-lg border border-rose-100 bg-rose-50/40 hover:bg-rose-50 transition-colors"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-slate-900 truncate">{rk.title}</span>
                          <Badge variant={rk.severity === 'critical' ? 'critical' : 'high'}>{rk.severity}</Badge>
                        </div>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>

            <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-xs space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">Recent Activity & Reviews</h3>
                <button type="button" onClick={() => navigate('/reviews')} className="text-xs text-teal-700 font-medium">
                  Review Centre →
                </button>
              </div>
              {(stats.activity_timeline || []).length === 0 ? (
                <div className="text-xs text-slate-500 py-4 text-center">No project audit events recorded yet.</div>
              ) : (
                <div className="space-y-2.5 max-h-72 overflow-y-auto pr-1">
                  {(stats.activity_timeline || []).map((act) => (
                    <div key={act.id} className="text-xs border-l-2 border-teal-600 pl-3 py-0.5">
                      <div className="font-semibold text-slate-900 leading-tight">{act.action}</div>
                      <div className="text-[11px] text-slate-600 truncate">{act.details}</div>
                      <div className="text-[10px] text-slate-500 mt-0.5">{act.created_at}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
};
