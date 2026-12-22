import React, { useState, useEffect } from 'react';
import {
  Compass,
  CheckCircle2,
  Clock,
  Bug,
  Code2,
  AlertTriangle,
  FileCheck2,
  MessageSquareText,
  Sparkles,
  CheckSquare,
  Square,
  ShieldCheck,
  Award,
  Download,
  FileText,
  FileJson,
  MessageSquare,
  Edit3,
  Camera,
  RefreshCw,
} from 'lucide-react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { employeeApi, handoverApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import { Modal } from '../components/common/Modal';
import { SkeletonPassport } from '../components/common/Skeleton';
import { ContinuationActionItem, EmployeeHandoverItem } from '../types';

export const IncomingWorkspacePage: React.FC = () => {
  const { projects, selectedProjectId, setSelectedProjectId } = useProject();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const requestedHandoverId = searchParams.get('handoverId') ? Number(searchParams.get('handoverId')) : null;
  const [selectedHandoverId, setSelectedHandoverId] = useState<number | null>(requestedHandoverId);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  // Acknowledge modal
  const [showAcknowledgeModal, setShowAcknowledgeModal] = useState(false);
  const [ackComments, setAckComments] = useState('');
  const [ackError, setAckError] = useState<string | null>(null);

  // Complete handover confirmation modal
  const [showCompleteModal, setShowCompleteModal] = useState(false);
  const [completeComments, setCompleteComments] = useState('');
  const [completeError, setCompleteError] = useState<string | null>(null);

  // Snapshot viewer modal
  const [showSnapshotModal, setShowSnapshotModal] = useState(false);

  // Checklist task notes & comments modal
  const [activeTask, setActiveTask] = useState<ContinuationActionItem | null>(null);
  const [taskNotesDraft, setTaskNotesDraft] = useState('');
  const [newTaskComment, setNewTaskComment] = useState('');

  useEffect(() => {
    setSelectedHandoverId(requestedHandoverId);
    setActionError(null);
    setActionSuccess(null);
  }, [selectedProjectId, requestedHandoverId]);

  // 1. Handovers list for selector
  const handoversQuery = useQuery({
    queryKey: queryKeys.handovers(selectedProjectId),
    queryFn: ({ signal }) => employeeApi.listHandovers(selectedProjectId!, signal),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  // 2. Main Incoming Workspace payload
  const workspaceQuery = useQuery({
    queryKey: queryKeys.incomingWorkspace(selectedProjectId, selectedHandoverId),
    queryFn: ({ signal }) =>
      employeeApi.getIncomingWorkspace(selectedProjectId!, selectedHandoverId, signal),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  // 3. Snapshot details on demand
  const activeHandover: EmployeeHandoverItem | null = workspaceQuery.data?.handover || null;
  const snapshotDetailQuery = useQuery({
    queryKey: ['handoverSnapshot', activeHandover?.id],
    queryFn: () => employeeApi.getSnapshot(activeHandover!.id),
    enabled: showSnapshotModal && !!activeHandover?.id,
    staleTime: 120_000,
  });

  // 4. Task comments on demand
  const taskCommentsQuery = useQuery({
    queryKey: ['taskComments', activeTask?.id],
    queryFn: () => employeeApi.listActionComments(activeTask!.id),
    enabled: !!activeTask?.id,
  });

  const refreshWorkspace = async () => {
    if (!selectedProjectId) return;
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.incomingWorkspace(selectedProjectId, selectedHandoverId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.handovers(selectedProjectId) }),
      invalidateProjectScope(queryClient, selectedProjectId),
    ]);
  };

  // Acknowledge mutation
  const acknowledgeMutation = useMutation({
    mutationFn: async () => {
      if (!activeHandover) throw new Error('No active handover selected');
      return employeeApi.acknowledgeHandover(activeHandover.departing_employee_id, {
        handover_id: activeHandover.id,
        comments: ackComments,
      });
    },
    onSuccess: async () => {
      setShowAcknowledgeModal(false);
      setAckComments('');
      setAckError(null);
      setActionSuccess('Handover formally acknowledged and audit logged.');
      await refreshWorkspace();
    },
    onError: (err: any) => {
      setAckError(err?.response?.data?.detail || 'Failed to acknowledge handover.');
    },
  });

  // Complete mutation
  const completeMutation = useMutation({
    mutationFn: async () => {
      if (!activeHandover) throw new Error('No active handover selected');
      return employeeApi.completeHandover(
        activeHandover.id,
        completeComments.trim() || 'Onboarding verified and completed in Incoming Workspace'
      );
    },
    onSuccess: async () => {
      setShowCompleteModal(false);
      setCompleteComments('');
      setCompleteError(null);
      setActionSuccess('Handover marked COMPLETED. Responsibility transfer recorded.');
      await refreshWorkspace();
    },
    onError: (err: any) => {
      setCompleteError(err?.response?.data?.detail || 'Failed to complete handover.');
    },
  });

  // Checklist toggle mutation (refetches readiness live)
  const toggleChecklistMutation = useMutation({
    mutationFn: (actionId: number) => employeeApi.toggleAction(actionId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: queryKeys.incomingWorkspace(selectedProjectId, selectedHandoverId),
      });
      if (selectedProjectId) {
        queryClient.invalidateQueries({ queryKey: queryKeys.analytics(selectedProjectId) });
      }
    },
    onError: (err: any) => {
      setActionError(err?.response?.data?.detail || 'Failed to update checklist item.');
    },
  });

  // Save task notes
  const saveNotesMutation = useMutation({
    mutationFn: () => employeeApi.updateAction(activeTask!.id, { notes: taskNotesDraft }),
    onSuccess: async (updated) => {
      setActiveTask(updated);
      setActionSuccess('Task notes updated.');
      await queryClient.invalidateQueries({
        queryKey: queryKeys.incomingWorkspace(selectedProjectId, selectedHandoverId),
      });
    },
    onError: (err: any) => {
      setActionError(err?.response?.data?.detail || 'Failed to save task notes.');
    },
  });

  // Add comment to task
  const addCommentMutation = useMutation({
    mutationFn: () => employeeApi.addActionComment(activeTask!.id, newTaskComment.trim()),
    onSuccess: async () => {
      setNewTaskComment('');
      await queryClient.invalidateQueries({ queryKey: ['taskComments', activeTask?.id] });
    },
    onError: (err: any) => {
      setActionError(err?.response?.data?.detail || 'Failed to post comment.');
    },
  });

  const handleSelectHandover = (handoverId: number) => {
    setSelectedHandoverId(handoverId);
    const next = new URLSearchParams(searchParams);
    next.set('handoverId', String(handoverId));
    setSearchParams(next, { replace: true });
  };

  const handleOpenTaskModal = (item: ContinuationActionItem) => {
    setActiveTask(item);
    setTaskNotesDraft(item.notes || '');
    setNewTaskComment('');
  };

  const triggerDownload = async (fetcher: () => Promise<Blob>, filename: string) => {
    try {
      const blob = await fetcher();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err: any) {
      setActionError(err?.response?.data?.detail || `Failed to download ${filename}`);
    }
  };

  const handovers = handoversQuery.data || [];
  const ws = workspaceQuery.data;
  const passportData = ws?.passport || null;
  const approvedReports = ws?.approved_reports || [];
  const readiness = ws?.readiness;
  const snapshot = ws?.snapshot;
  const departingProfile = passportData?.employee;

  const directionValid = Boolean(
    activeHandover && departingProfile && activeHandover.departing_employee_id === departingProfile.id
  );
  const isAcknowledged = Boolean(
    activeHandover &&
      (activeHandover.status === 'ACKNOWLEDGED' || activeHandover.status === 'COMPLETED') &&
      activeHandover.acknowledged_at
  );
  const isCompleted = activeHandover?.status === 'COMPLETED';

  const continuationPlan = passportData?.continuation_plan || [];
  const completedCount = readiness?.tasks_completed ?? continuationPlan.filter((i) => i.is_completed).length;
  const totalCount = readiness?.tasks_total ?? continuationPlan.length;
  const progressPct = readiness?.task_completion_pct ?? (totalCount > 0 ? Math.round((completedCount / totalCount) * 100) : 0);
  const overallReadinessPct = readiness?.overall_readiness_pct ?? progressPct;

  return (
    <div className="space-y-6">
      {/* Top Banner */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-500/10 text-emerald-700 border border-emerald-500/30">
              Incoming Developer Workspace
            </span>
            <span className="text-xs text-slate-600 font-mono">Evidence-Grounded Transition</span>
          </div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight mt-1 flex items-center gap-2">
            <Compass className="w-7 h-7 text-emerald-600" />
            Project Continuity Hub
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            {activeHandover ? (
              <>
                Knowledge transfer from{' '}
                <strong>{activeHandover.departing_employee_name}</strong> (Departing) to{' '}
                <strong>{activeHandover.successor_employee_name || 'Incoming Engineer'}</strong> (Successor).
              </>
            ) : (
              'Select a project with an initiated employee handover to inspect transferred knowledge.'
            )}
          </p>
        </div>

        {/* Project & Handover Selectors */}
        <div className="flex flex-wrap items-center gap-3">
          <label htmlFor="ws-project-select" className="text-xs font-medium text-slate-600">
            Project:
          </label>
          <select
            id="ws-project-select"
            value={selectedProjectId || ''}
            onChange={(e) => setSelectedProjectId(Number(e.target.value))}
            className="bg-white text-slate-800 text-xs font-medium px-3 py-2 rounded-lg border border-slate-300 focus:outline-hidden focus:border-teal-500"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          {handovers.length > 0 && (
            <select
              aria-label="Select employee handover"
              value={activeHandover?.id || selectedHandoverId || ''}
              onChange={(e) => handleSelectHandover(Number(e.target.value))}
              className="bg-white text-slate-800 text-xs font-medium px-3 py-2 rounded-lg border border-slate-300 focus:outline-hidden focus:border-teal-500"
            >
              {handovers.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.departing_employee_name} {'\u2192'} {h.successor_employee_name || 'Unassigned'} ({h.status.replace(/_/g, ' ')})
                </option>
              ))}
            </select>
          )}
        </div>
      </div>

      {actionError && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-rose-800 text-xs flex items-center justify-between">
          <span>{actionError}</span>
          <button type="button" onClick={() => setActionError(null)} className="text-rose-700 font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {actionSuccess && (
        <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-emerald-800 text-xs flex items-center justify-between">
          <span>{actionSuccess}</span>
          <button type="button" onClick={() => setActionSuccess(null)} className="text-emerald-700 font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {workspaceQuery.isLoading ? (
        <SkeletonPassport />
      ) : workspaceQuery.isError ? (
        <div className="p-8 text-center bg-rose-50 border border-rose-200 rounded-2xl space-y-3">
          <p className="text-sm font-semibold text-rose-900">Failed to load Incoming Workspace</p>
          <p className="text-xs text-rose-700 max-w-md mx-auto">
            {(workspaceQuery.error as any)?.response?.data?.detail || 'An error occurred fetching handover package details.'}
          </p>
          <button
            type="button"
            onClick={() => workspaceQuery.refetch()}
            className="inline-flex items-center gap-1.5 px-4 py-2 bg-rose-700 hover:bg-rose-800 text-white text-xs font-semibold rounded-lg"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Retry
          </button>
        </div>
      ) : !activeHandover || !directionValid || !passportData ? (
        <div className="p-10 text-center bg-slate-900 border border-slate-800 rounded-2xl space-y-3">
          <p className="text-sm font-semibold text-white">No initiated employee handover found for this project</p>
          <p className="text-xs text-slate-400 max-w-md mx-auto">
            Open Employee Passports, select the departing contributor, designate a successor (even a newly joined team member with 0 commits), and click Initiate Handover.
          </p>
          <Link
            to={`/employees?projectId=${selectedProjectId || ''}`}
            className="inline-block px-4 py-2 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg"
          >
            Open Employee Passports
          </Link>
        </div>
      ) : (
        <>
          {/* Handover Direction & Lifecycle Hero Card */}
          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 relative overflow-hidden">
            <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-6">
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className="text-xs font-mono px-2.5 py-1 rounded bg-slate-800 text-slate-300">
                    Handover #{activeHandover.id}
                  </span>
                  {isCompleted ? (
                    <span className="px-2.5 py-1 rounded-full text-xs font-bold bg-teal-500/20 text-teal-300 border border-teal-500/30 flex items-center gap-1.5">
                      <Award className="w-3.5 h-3.5 text-teal-400" />
                      Handover Completed
                    </span>
                  ) : isAcknowledged ? (
                    <span className="px-2.5 py-1 rounded-full text-xs font-bold bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 flex items-center gap-1.5">
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                      Acknowledged by {activeHandover.acknowledged_by_name || 'Successor'}
                    </span>
                  ) : (
                    <span className="px-2.5 py-1 rounded-full text-xs font-bold bg-amber-500/20 text-amber-300 border border-amber-500/30 flex items-center gap-1.5">
                      <Clock className="w-3.5 h-3.5 text-amber-400" />
                      Pending Successor Acknowledgment ({activeHandover.status.replace(/_/g, ' ')})
                    </span>
                  )}

                  {snapshot && (
                    <button
                      type="button"
                      onClick={() => setShowSnapshotModal(true)}
                      className="px-2.5 py-1 rounded-full text-[11px] font-medium bg-sky-500/15 text-sky-300 border border-sky-500/30 hover:bg-sky-500/25 inline-flex items-center gap-1"
                    >
                      <Camera className="w-3 h-3" />
                      Snapshot Frozen {snapshot.created_at ? new Date(snapshot.created_at).toLocaleDateString() : ''}
                    </button>
                  )}
                </div>

                <h2 className="text-xl font-bold text-white">
                  {activeHandover.departing_employee_name} {'\u2192'} {activeHandover.successor_employee_name || 'Incoming Successor'}
                </h2>
                <p className="text-xs text-slate-400 max-w-2xl leading-relaxed">
                  {departingProfile?.contribution_summary ||
                    activeHandover.initiation_notes ||
                    `${activeHandover.departing_employee_name} (${activeHandover.departing_role_title || 'Contributor'}) transition package.`}
                </p>

                {/* Transferred Responsibilities Pills */}
                {departingProfile?.responsibilities && departingProfile.responsibilities.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5 pt-1">
                    <span className="text-[11px] text-slate-400 font-medium mr-1">Transferred Responsibilities:</span>
                    {departingProfile.responsibilities.map((resp, idx) => (
                      <span
                        key={idx}
                        className="text-[11px] font-medium px-2.5 py-0.5 rounded-full bg-teal-500/15 text-teal-300 border border-teal-500/30"
                      >
                        {resp}
                      </span>
                    ))}
                  </div>
                )}

                {approvedReports.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2 pt-2">
                    {approvedReports.map((rep) => (
                      <div key={rep.id} className="flex flex-wrap items-center gap-1.5 bg-slate-950/60 border border-slate-800 px-2.5 py-1 rounded-lg">
                        <span className="text-[11px] text-emerald-300 font-mono">
                          {rep.title} (v{rep.version})
                        </span>
                        <button
                          type="button"
                          onClick={() => triggerDownload(() => handoverApi.downloadPdf(rep.id), `Handover_v${rep.version}.pdf`)}
                          className="px-2 py-0.5 bg-emerald-700/40 hover:bg-emerald-700/60 border border-emerald-500/40 text-emerald-200 rounded text-[10px] font-semibold inline-flex items-center gap-1"
                        >
                          <Download className="w-3 h-3" /> PDF
                        </button>
                        <button
                          type="button"
                          onClick={() => triggerDownload(() => handoverApi.downloadMarkdown(rep.id), `Handover_v${rep.version}.md`)}
                          className="px-2 py-0.5 bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 rounded text-[10px] font-semibold inline-flex items-center gap-1"
                        >
                          <FileText className="w-3 h-3" /> MD
                        </button>
                        <button
                          type="button"
                          onClick={() => triggerDownload(() => handoverApi.downloadJson(rep.id), `Handover_v${rep.version}.json`)}
                          className="px-2 py-0.5 bg-slate-800 hover:bg-slate-700 border border-slate-700 text-sky-200 rounded text-[10px] font-semibold inline-flex items-center gap-1"
                        >
                          <FileJson className="w-3 h-3" /> JSON
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="flex flex-col sm:flex-row items-center gap-3 shrink-0">
                {!isAcknowledged ? (
                  <button
                    type="button"
                    onClick={() => {
                      setAckError(null);
                      setShowAcknowledgeModal(true);
                    }}
                    className="w-full sm:w-auto px-4 py-2.5 bg-emerald-700 hover:bg-emerald-600 text-white text-xs font-bold rounded-xl flex items-center justify-center gap-2 shadow-lg shadow-emerald-700/20 transition-all"
                  >
                    <FileCheck2 className="w-4 h-4" />
                    Sign & Acknowledge Handover
                  </button>
                ) : !isCompleted ? (
                  <button
                    type="button"
                    onClick={() => {
                      setCompleteError(null);
                      setShowCompleteModal(true);
                    }}
                    className="w-full sm:w-auto px-4 py-2.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-bold rounded-xl flex items-center justify-center gap-2 transition-all"
                  >
                    <Award className="w-4 h-4" />
                    Mark Handover Completed
                  </button>
                ) : (
                  <div className="p-3 bg-teal-950/40 border border-teal-800/40 rounded-xl text-left">
                    <div className="text-[10px] text-teal-400 uppercase font-bold">Completed</div>
                    <div className="text-xs font-mono text-slate-300">
                      {activeHandover.completed_at ? new Date(activeHandover.completed_at).toLocaleString() : 'Completed'}
                    </div>
                  </div>
                )}
                <button
                  type="button"
                  onClick={() =>
                    navigate(
                      `/ask-ai?projectId=${selectedProjectId || ''}&employeeId=${activeHandover.departing_employee_id}`
                    )
                  }
                  className="w-full sm:w-auto px-4 py-2.5 bg-slate-800 hover:bg-slate-700 text-teal-300 text-xs font-semibold rounded-xl border border-slate-700 flex items-center justify-center gap-2 transition-all"
                >
                  <MessageSquareText className="w-4 h-4 text-teal-400" />
                  Ask Project AI
                </button>
              </div>
            </div>

            {isAcknowledged && activeHandover.acknowledged_at && (
              <div className="mt-4 p-3 rounded-xl bg-emerald-950/30 border border-emerald-800/40 text-xs text-emerald-200 flex flex-wrap items-center justify-between gap-2">
                <span>
                  Acknowledged by <strong>{activeHandover.acknowledged_by_name || 'Successor'}</strong> on{' '}
                  {new Date(activeHandover.acknowledged_at).toLocaleString()}
                </span>
                {activeHandover.acknowledgement_comments && (
                  <span className="text-emerald-300/80 italic">"{activeHandover.acknowledgement_comments}"</span>
                )}
              </div>
            )}

            {/* Quick Counts + Live Readiness Meter */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-5">
              <div className="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
                <span className="text-[10px] uppercase text-slate-400 font-bold block">Departing Commits</span>
                <span className="text-base font-bold text-white">{passportData.commits.length}</span>
              </div>
              <div className="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
                <span className="text-[10px] uppercase text-slate-400 font-bold block">Bugs & Tech Debt</span>
                <span className="text-base font-bold text-amber-300">{passportData.bugs_and_debt.length}</span>
              </div>
              <div className="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
                <span className="text-[10px] uppercase text-slate-400 font-bold block">Active Blockers</span>
                <span className="text-base font-bold text-rose-300">{passportData.blockers.length}</span>
              </div>
              <div
                className="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800"
                title={readiness?.calculation_formula || 'Live readiness from task completion, ack, and report approval'}
              >
                <span className="text-[10px] uppercase text-slate-400 font-bold block">Overall Readiness</span>
                <span className="text-base font-bold text-teal-300">{overallReadinessPct}%</span>
                <span className="text-[10px] text-slate-400 ml-1">
                  ({completedCount}/{totalCount} tasks)
                </span>
              </div>
            </div>

            <div className="mt-4">
              <div className="flex items-center justify-between text-[11px] mb-1">
                <span className="text-slate-400">
                  Continuation Plan Completion ({completedCount}/{totalCount} tasks)
                </span>
                <span className="text-teal-400 font-mono font-bold">{progressPct}%</span>
              </div>
              <div className="w-full bg-slate-950 rounded-full h-2 overflow-hidden border border-slate-800">
                <div
                  className="bg-gradient-to-r from-teal-500 to-emerald-400 h-2 transition-all duration-300"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            {/* LEFT 2 COLS: Interactive Continuation Checklist */}
            <div className="lg:col-span-2 bg-slate-900 border border-slate-800 rounded-2xl p-6 space-y-5">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-base font-bold text-white flex items-center gap-2">
                    <Sparkles className="w-4 h-4 text-teal-400" />
                    Continuation Execution Plan
                  </h3>
                  <p className="text-xs text-slate-400">
                    Verify completion, annotate successor notes, and collaborate on transition tasks.
                  </p>
                </div>
                <Link
                  to={`/employees?projectId=${selectedProjectId}&employeeId=${activeHandover.departing_employee_id}`}
                  className="text-xs text-teal-400 hover:underline font-medium"
                >
                  Open Full Passport {'\u2192'}
                </Link>
              </div>

              {continuationPlan.length === 0 ? (
                <div className="p-8 text-center text-slate-400 text-xs bg-slate-950/60 rounded-xl border border-slate-800">
                  No continuation actions defined yet. Open Employee Passport and click Reconstruct (AI).
                </div>
              ) : (
                <div className="space-y-4">
                  {(['DAY_1', 'DAY_2_3', 'WEEK_1', 'DAY_30', 'DAY_60', 'DAY_90'] as const).map((phaseKey) => {
                    const items = continuationPlan.filter((i) => i.phase === phaseKey);
                    if (items.length === 0) return null;
                    const phaseTitle =
                      phaseKey === 'DAY_1'
                        ? 'Phase 1: Day 1 Urgent Setup & Access'
                        : phaseKey === 'DAY_2_3'
                        ? 'Phase 2: Day 2-3 Critical Bug Stabilization'
                        : phaseKey === 'WEEK_1'
                        ? 'Phase 3: Week 1 Production Architecture Ownership'
                        : phaseKey === 'DAY_30'
                        ? 'Phase 4: Day 30 First Sprint Completion'
                        : phaseKey === 'DAY_60'
                        ? 'Phase 5: Day 60 Component Refactoring & Resilience'
                        : 'Phase 6: Day 90+ Long-Term Strategic Continuation';

                    return (
                      <div key={phaseKey} className="space-y-2">
                        <div className="text-xs font-bold text-slate-300 uppercase tracking-wider border-b border-slate-800 pb-1 flex items-center justify-between">
                          <span>{phaseTitle}</span>
                          <span className="text-[10px] text-slate-400 font-mono">
                            {items.filter((i) => i.is_completed).length}/{items.length} Done
                          </span>
                        </div>
                        <div className="space-y-2">
                          {items.map((item) => (
                            <div
                              key={item.id}
                              className={`p-3 rounded-xl border transition-all flex items-start gap-3 ${
                                item.is_completed
                                  ? 'bg-teal-950/20 border-teal-800/40'
                                  : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                              }`}
                            >
                              <button
                                type="button"
                                aria-label={item.is_completed ? `Mark "${item.title}" incomplete` : `Mark "${item.title}" complete`}
                                disabled={toggleChecklistMutation.isPending}
                                onClick={() => toggleChecklistMutation.mutate(item.id)}
                                className="mt-0.5 text-teal-400 hover:text-teal-300 disabled:opacity-50"
                              >
                                {item.is_completed ? (
                                  <CheckSquare className="w-4 h-4 text-teal-400" />
                                ) : (
                                  <Square className="w-4 h-4 text-slate-400" />
                                )}
                              </button>
                              <div className="flex-1 min-w-0">
                                <div className="flex items-center justify-between gap-2">
                                  <span
                                    className={`text-xs font-semibold ${
                                      item.is_completed ? 'line-through text-slate-400' : 'text-slate-100'
                                    }`}
                                  >
                                    {item.title}
                                  </span>
                                  <div className="flex items-center gap-1.5 shrink-0">
                                    <span
                                      className={`text-[10px] px-2 py-0.5 rounded font-mono uppercase ${
                                        item.priority === 'critical'
                                          ? 'bg-rose-500/20 text-rose-300'
                                          : 'bg-slate-800 text-slate-300'
                                      }`}
                                    >
                                      {item.priority}
                                    </span>
                                    <button
                                      type="button"
                                      onClick={() => handleOpenTaskModal(item)}
                                      className="p-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white"
                                      title="Edit task notes & view comments"
                                    >
                                      <MessageSquare className="w-3 h-3" />
                                    </button>
                                  </div>
                                </div>
                                {item.description && (
                                  <p className="text-[11px] text-slate-400 mt-1">{item.description}</p>
                                )}
                                {item.notes && (
                                  <div className="mt-1.5 text-[11px] text-teal-300 bg-teal-950/30 border border-teal-800/40 rounded px-2 py-1">
                                    <strong>Successor Note:</strong> {item.notes}
                                  </div>
                                )}
                                {item.relevant_files && item.relevant_files.length > 0 && (
                                  <div className="mt-2 flex flex-wrap gap-1">
                                    {item.relevant_files.map((f, fi) => (
                                      <span
                                        key={fi}
                                        className="text-[10px] font-mono px-1.5 py-0.5 bg-slate-900 text-teal-300 rounded border border-slate-800"
                                      >
                                        {f}
                                      </span>
                                    ))}
                                  </div>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* RIGHT COL: Critical Bugs, APIs, Blockers, Gaps */}
            <div className="space-y-6">
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-bold text-white uppercase tracking-wider flex items-center gap-2">
                    <Bug className="w-4 h-4 text-amber-400" />
                    Bugs & Technical Debt ({passportData.bugs_and_debt.length})
                  </h3>
                </div>
                {passportData.bugs_and_debt.length === 0 ? (
                  <p className="text-xs text-slate-400">No bugs detected for this contributor.</p>
                ) : (
                  <div className="space-y-2.5">
                    {passportData.bugs_and_debt.map((bug) => (
                      <div key={bug.id} className="p-3 bg-slate-950/60 border border-slate-800 rounded-xl space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-bold text-slate-200">{bug.title}</span>
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 font-mono">
                            {bug.severity}
                          </span>
                        </div>
                        {bug.file_path && (
                          <div className="text-[10px] font-mono text-teal-400 truncate">
                            {bug.file_path}
                            {bug.line_number ? `:${bug.line_number}` : ''}
                          </div>
                        )}
                        <p className="text-[11px] text-slate-300">
                          {bug.recommended_next_action || bug.why_unresolved || bug.description}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-3">
                <h3 className="text-xs font-bold text-white uppercase tracking-wider flex items-center gap-2">
                  <Code2 className="w-4 h-4 text-sky-400" />
                  Owned API Endpoints ({passportData.api_endpoints.length})
                </h3>
                {passportData.api_endpoints.length === 0 ? (
                  <p className="text-xs text-slate-400">No API endpoints attributed.</p>
                ) : (
                  <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
                    {passportData.api_endpoints.map((apiItem) => (
                      <div key={apiItem.id} className="p-2.5 bg-slate-950/60 border border-slate-800 rounded-lg">
                        <div className="flex items-center justify-between">
                          <span className="font-mono text-xs text-slate-200 truncate">
                            <span className="text-teal-400 font-bold mr-1">{apiItem.method}</span>
                            {apiItem.endpoint_path}
                          </span>
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 shrink-0">
                            {apiItem.implementation_status}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-3">
                <h3 className="text-xs font-bold text-white uppercase tracking-wider flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 text-rose-400" />
                  Active Blockers ({passportData.blockers.length})
                </h3>
                {passportData.blockers.length === 0 ? (
                  <p className="text-xs text-slate-400">No unresolved blockers recorded.</p>
                ) : (
                  <div className="space-y-2">
                    {passportData.blockers.map((blocker) => (
                      <div key={blocker.id} className="p-3 bg-rose-950/20 border border-rose-800/40 rounded-xl space-y-1">
                        <div className="text-xs font-bold text-rose-200">{blocker.title}</div>
                        <p className="text-[11px] text-slate-300">{blocker.description}</p>
                        {blocker.required_assistance && (
                          <div className="text-[10px] text-rose-300 font-medium">
                            Action Required: {blocker.required_assistance}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {passportData.knowledge_gaps.length > 0 && (
                <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-3">
                  <h3 className="text-xs font-bold text-white uppercase tracking-wider flex items-center gap-2">
                    <ShieldCheck className="w-4 h-4 text-indigo-400" />
                    Knowledge Gaps ({passportData.knowledge_gaps.length})
                  </h3>
                  <div className="space-y-2">
                    {passportData.knowledge_gaps.map((gap) => (
                      <div key={gap.id} className="p-2.5 bg-slate-950/60 border border-slate-800 rounded-lg">
                        <div className="text-xs font-semibold text-indigo-300">{gap.title}</div>
                        <p className="text-[11px] text-slate-300 mt-0.5">{gap.description}</p>
                        {gap.affected_component && (
                          <div className="text-[10px] font-mono text-teal-400 mt-1">{gap.affected_component}</div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </>
      )}

      {/* Acknowledge Handover Modal */}
      <Modal
        isOpen={showAcknowledgeModal && !!activeHandover}
        onClose={() => setShowAcknowledgeModal(false)}
        title="Sign & Acknowledge Handover"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            acknowledgeMutation.mutate();
          }}
          className="space-y-4"
        >
          <p className="text-xs text-slate-600">
            Confirm that you ({activeHandover?.successor_employee_name || 'Incoming Engineer'}) have received and reviewed{' '}
            <strong>{activeHandover?.departing_employee_name}</strong>'s knowledge transfer package.
          </p>
          {ackError && (
            <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">{ackError}</div>
          )}
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Acknowledgment Comments (Optional)</label>
            <textarea
              value={ackComments}
              onChange={(e) => setAckComments(e.target.value)}
              rows={3}
              placeholder="e.g. Verified API contracts, credentials list, and Day-1 checklist."
              className="w-full text-xs p-2.5 rounded-lg border border-slate-300 focus:outline-none focus:border-teal-500"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={() => setShowAcknowledgeModal(false)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={acknowledgeMutation.isPending}
              className="px-4 py-1.5 bg-emerald-700 hover:bg-emerald-600 text-white text-xs font-semibold rounded-lg disabled:opacity-50"
            >
              {acknowledgeMutation.isPending ? 'Recording...' : 'Confirm Acknowledgment'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Complete Handover Confirmation Modal */}
      <Modal
        isOpen={showCompleteModal && !!activeHandover}
        onClose={() => setShowCompleteModal(false)}
        title="Complete Handover & Finalize Transfer"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            completeMutation.mutate();
          }}
          className="space-y-4"
        >
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg text-xs text-slate-700 space-y-1">
            <div>
              <strong>Checklist Progress:</strong> {completedCount} / {totalCount} items completed ({progressPct}%)
            </div>
            <div>
              <strong>Overall Readiness:</strong> {overallReadinessPct}%
            </div>
          </div>
          {completeError && (
            <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
              {completeError}
            </div>
          )}
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Completion Sign-off Note</label>
            <textarea
              value={completeComments}
              onChange={(e) => setCompleteComments(e.target.value)}
              rows={3}
              placeholder="Summarize sign-off notes or any ongoing follow-ups..."
              className="w-full text-xs p-2.5 rounded-lg border border-slate-300 focus:outline-none focus:border-teal-500"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={() => setShowCompleteModal(false)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={completeMutation.isPending}
              className="px-4 py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg disabled:opacity-50"
            >
              {completeMutation.isPending ? 'Completing...' : 'Mark Completed'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Snapshot Viewer Modal */}
      <Modal
        isOpen={showSnapshotModal}
        onClose={() => setShowSnapshotModal(false)}
        title={`Frozen Handover Snapshot #${activeHandover?.id || ''}`}
        maxWidth="2xl"
      >
        {snapshotDetailQuery.isLoading ? (
          <div className="py-8 text-center text-xs text-slate-500">Loading immutable snapshot...</div>
        ) : snapshotDetailQuery.data ? (
          <div className="space-y-3 text-xs">
            <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200 flex items-center justify-between">
              <span>
                <strong>Reason:</strong> {snapshotDetailQuery.data.snapshot_reason}
              </span>
              <span className="font-mono text-slate-500">
                {snapshotDetailQuery.data.created_at ? new Date(snapshotDetailQuery.data.created_at).toLocaleString() : ''}
              </span>
            </div>
            <pre className="p-3 bg-slate-900 text-teal-300 rounded-lg text-[11px] font-mono overflow-x-auto max-h-96">
              {JSON.stringify(snapshotDetailQuery.data.snapshot, null, 2)}
            </pre>
          </div>
        ) : (
          <p className="text-xs text-slate-500">No snapshot details available.</p>
        )}
      </Modal>

      {/* Task Notes & Comments Modal */}
      <Modal
        isOpen={!!activeTask}
        onClose={() => setActiveTask(null)}
        title={activeTask ? `Continuation Task: ${activeTask.title}` : 'Task Details'}
        maxWidth="xl"
      >
        {activeTask && (
          <div className="space-y-4">
            {activeTask.description && (
              <p className="text-xs text-slate-600 bg-slate-50 p-2.5 rounded-lg border border-slate-200">
                {activeTask.description}
              </p>
            )}

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1 flex items-center gap-1">
                <Edit3 className="w-3.5 h-3.5 text-teal-600" />
                Successor Notes
              </label>
              <textarea
                rows={2}
                value={taskNotesDraft}
                onChange={(e) => setTaskNotesDraft(e.target.value)}
                placeholder="Record verification results, credentials obtained, or follow-up steps..."
                className="w-full p-2.5 text-xs border border-slate-300 rounded-lg focus:outline-none focus:border-teal-500"
              />
              <div className="flex justify-end mt-1.5">
                <button
                  type="button"
                  disabled={saveNotesMutation.isPending}
                  onClick={() => saveNotesMutation.mutate()}
                  className="px-3 py-1 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold rounded-lg disabled:opacity-50"
                >
                  {saveNotesMutation.isPending ? 'Saving...' : 'Save Note'}
                </button>
              </div>
            </div>

            <div className="border-t border-slate-200 pt-3 space-y-2">
              <div className="text-xs font-bold text-slate-800">Task Comments</div>
              {taskCommentsQuery.isLoading ? (
                <div className="text-xs text-slate-500">Loading comments...</div>
              ) : (taskCommentsQuery.data || []).length === 0 ? (
                <div className="text-xs text-slate-400">No comments yet.</div>
              ) : (
                <div className="space-y-2 max-h-48 overflow-y-auto">
                  {(taskCommentsQuery.data || []).map((c: any) => (
                    <div key={c.id} className="p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-xs">
                      <div className="flex items-center justify-between text-[10px] text-slate-500 mb-1">
                        <span className="font-semibold text-slate-700">{c.author_name}</span>
                        <span>{c.created_at ? new Date(c.created_at).toLocaleString() : ''}</span>
                      </div>
                      <p className="text-slate-700">{c.comment}</p>
                    </div>
                  ))}
                </div>
              )}

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!newTaskComment.trim()) return;
                  addCommentMutation.mutate();
                }}
                className="flex gap-2 pt-1"
              >
                <input
                  type="text"
                  value={newTaskComment}
                  onChange={(e) => setNewTaskComment(e.target.value)}
                  placeholder="Add comment for team / manager..."
                  className="flex-1 px-3 py-1.5 text-xs border border-slate-300 rounded-lg focus:outline-none focus:border-teal-500"
                />
                <button
                  type="submit"
                  disabled={!newTaskComment.trim() || addCommentMutation.isPending}
                  className="px-3 py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg disabled:opacity-50"
                >
                  Post
                </button>
              </form>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};
