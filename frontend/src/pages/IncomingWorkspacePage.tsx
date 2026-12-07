import React, { useState, useEffect, useRef } from 'react';
import {
  Compass,
  CheckCircle2,
  Clock,
  AlertTriangle,
  Code2,
  GitCommit,
  Sparkles,
  CheckSquare,
  Square,
  FileCheck2,
  MessageSquareText,
  HelpCircle,
  Layers,
  Award
} from 'lucide-react';
import { Download, FileText } from 'lucide-react';
import { useNavigate, Link } from 'react-router-dom';
import { employeeApi, askAiApi, handoverApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import {
  EmployeeHandoverItem,
  EmployeePassportData,
  AskAIResponse,
  HandoverReport,
  IncomingWorkspaceData
} from '../types';
import {
  isWorkspacePassportMatchingDeparting,
  selectActiveHandover,
} from '../utils/passportHelpers';

export const IncomingWorkspacePage: React.FC = () => {
  const navigate = useNavigate();
  const { projects, selectedProjectId, setSelectedProjectId } = useProject();
  const [handovers, setHandovers] = useState<EmployeeHandoverItem[]>([]);
  const [selectedHandoverId, setSelectedHandoverId] = useState<number | null>(null);
  const [activeHandover, setActiveHandover] = useState<EmployeeHandoverItem | null>(null);
  const [passportData, setPassportData] = useState<EmployeePassportData | null>(null);
  const [approvedReports, setApprovedReports] = useState<HandoverReport[]>([]);
  const [readiness, setReadiness] = useState<IncomingWorkspaceData['readiness'] | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [workspaceError, setWorkspaceError] = useState<string | null>(null);

  // Explicit Acknowledgment Modal
  const [showAcknowledgeModal, setShowAcknowledgeModal] = useState(false);
  const [acknowledgeNotes, setAcknowledgeNotes] = useState('');
  const [isAcknowledging, setIsAcknowledging] = useState(false);
  const [isCompleting, setIsCompleting] = useState(false);

  // Inline Scoped Ask AI (strictly departing employee)
  const [quickQuestion, setQuickQuestion] = useState('');
  const [aiAnswer, setAiAnswer] = useState<AskAIResponse | null>(null);
  const [isAsking, setIsAsking] = useState(false);

  const projectReqRef = useRef(0);
  const workspaceReqRef = useRef(0);
  const workspaceAbortRef = useRef<AbortController | null>(null);

  // Load explicit directional handovers when project changes
  useEffect(() => {
    if (!selectedProjectId) return;
    const reqId = ++projectReqRef.current;
    workspaceAbortRef.current?.abort();
    setHandovers([]);
    setSelectedHandoverId(null);
    setActiveHandover(null);
    setPassportData(null);
    setApprovedReports([]);
    setAiAnswer(null);
    setWorkspaceError(null);
    setIsLoading(true);

    employeeApi
      .listHandovers(selectedProjectId)
      .then((list) => {
        if (reqId !== projectReqRef.current) return;
        setHandovers(list);
        const initial = selectActiveHandover(list);
        setSelectedHandoverId(initial ? initial.id : null);
        if (!initial) {
          setIsLoading(false);
        }
      })
      .catch((err: any) => {
        if (reqId !== projectReqRef.current) return;
        console.error(err);
        setWorkspaceError(err?.response?.data?.detail || 'Failed to load project handovers.');
        setIsLoading(false);
      });
  }, [selectedProjectId]);

  // Load departing employee workspace whenever selected handover changes
  const loadWorkspace = async (projId: number, handoverId: number) => {
    workspaceAbortRef.current?.abort();
    const controller = new AbortController();
    workspaceAbortRef.current = controller;
    const reqId = ++workspaceReqRef.current;

    setIsLoading(true);
    setPassportData(null);
    setActiveHandover(null);
    setApprovedReports([]);
    setAiAnswer(null);
    setWorkspaceError(null);

    try {
      const ws = await employeeApi.getIncomingWorkspace(projId, handoverId, controller.signal);
      if (reqId !== workspaceReqRef.current) return;
      setActiveHandover(ws.handover);
      setPassportData(ws.passport);
      setApprovedReports(ws.approved_reports || []);
      setReadiness(ws.readiness || null);
    } catch (err: any) {
      if (err?.name === 'CanceledError' || err?.code === 'ERR_CANCELED') return;
      if (reqId !== workspaceReqRef.current) return;
      console.error(err);
      setWorkspaceError(err?.response?.data?.detail || 'Failed to load departing contributor workspace.');
    } finally {
      if (reqId === workspaceReqRef.current) {
        setIsLoading(false);
      }
    }
  };

  useEffect(() => {
    if (!selectedProjectId || !selectedHandoverId) return;
    loadWorkspace(selectedProjectId, selectedHandoverId);
    return () => {
      workspaceAbortRef.current?.abort();
    };
  }, [selectedProjectId, selectedHandoverId]);

  const handleToggleChecklist = async (actionId: number) => {
    try {
      setWorkspaceError(null);
      const updated = await employeeApi.toggleAction(actionId);
      if (passportData) {
        setPassportData({
          ...passportData,
          continuation_plan: passportData.continuation_plan.map((item) =>
            item.id === actionId ? updated : item
          )
        });
      }
    } catch (err: any) {
      console.error(err);
      setWorkspaceError(err?.response?.data?.detail || 'Failed to update onboarding task.');
    }
  };

  const handleAcknowledge = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeHandover || !selectedProjectId) return;
    try {
      setIsAcknowledging(true);
      setWorkspaceError(null);
      await employeeApi.acknowledgeHandover(activeHandover.departing_employee_id, {
        handover_id: activeHandover.id,
        comments: acknowledgeNotes.trim() || undefined
      });
      setShowAcknowledgeModal(false);
      setAcknowledgeNotes('');
      const refreshedList = await employeeApi.listHandovers(selectedProjectId);
      setHandovers(refreshedList);
      await loadWorkspace(selectedProjectId, activeHandover.id);
    } catch (err: any) {
      console.error(err);
      setWorkspaceError(err?.response?.data?.detail || 'Failed to acknowledge handover.');
    } finally {
      setIsAcknowledging(false);
    }
  };

  const handleCompleteHandover = async () => {
    if (!activeHandover || !selectedProjectId) return;
    try {
      setIsCompleting(true);
      setWorkspaceError(null);
      await employeeApi.completeHandover(activeHandover.id, 'Onboarding tasks and knowledge transition completed.');
      const refreshedList = await employeeApi.listHandovers(selectedProjectId);
      setHandovers(refreshedList);
      await loadWorkspace(selectedProjectId, activeHandover.id);
    } catch (err: any) {
      console.error(err);
      setWorkspaceError(err?.response?.data?.detail || 'Failed to mark handover completed.');
    } finally {
      setIsCompleting(false);
    }
  };

  const handleQuickAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProjectId || !quickQuestion.trim() || !activeHandover) return;
    try {
      setIsAsking(true);
      setWorkspaceError(null);
      const res = await askAiApi.ask({
        project_id: selectedProjectId,
        question: quickQuestion,
        employee_id: activeHandover.departing_employee_id,
        role_scope: 'ALL'
      });
      setAiAnswer(res);
    } catch (err: any) {
      console.error(err);
      setWorkspaceError(err?.response?.data?.detail || 'Failed to query Project AI.');
    } finally {
      setIsAsking(false);
    }
  };

  const directionValid = isWorkspacePassportMatchingDeparting(activeHandover, passportData);
  const departingProfile = directionValid ? passportData?.employee : undefined;
  const completedActions = passportData?.continuation_plan.filter((i) => i.is_completed).length || 0;
  const totalActions = passportData?.continuation_plan.length || 0;
  const progressPercent = totalActions > 0 ? Math.round((completedActions / totalActions) * 100) : 0;

  const isAcknowledged = Boolean(
    activeHandover &&
      (activeHandover.status === 'ACKNOWLEDGED' || activeHandover.status === 'COMPLETED') &&
      activeHandover.acknowledged_at
  );
  const isCompleted = activeHandover?.status === 'COMPLETED';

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
          <label className="text-xs font-medium text-slate-600">Project:</label>
          <select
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
              value={selectedHandoverId || ''}
              onChange={(e) => setSelectedHandoverId(Number(e.target.value))}
              className="bg-white text-slate-800 text-xs font-medium px-3 py-2 rounded-lg border border-slate-300 focus:outline-hidden focus:border-teal-500"
            >
              {handovers.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.departing_employee_name} → {h.successor_employee_name || 'Unassigned'} ({h.status.replace(/_/g, ' ')})
                </option>
              ))}
            </select>
          )}
        </div>
      </div>

      {workspaceError && (
        <div className="p-3 bg-rose-500/10 border border-rose-500/40 rounded-xl text-rose-700 text-xs flex items-center justify-between">
          <span>{workspaceError}</span>
          <button onClick={() => setWorkspaceError(null)} className="text-rose-600 font-bold">✕</button>
        </div>
      )}

      {isLoading ? (
        <div className="p-16 text-center bg-slate-900 border border-slate-800 rounded-2xl text-slate-400">
          <div className="inline-block w-6 h-6 border-2 border-teal-500 border-t-transparent rounded-full animate-spin mb-2" />
          <p className="text-xs">Loading departing contributor knowledge and onboarding plan...</p>
        </div>
      ) : !activeHandover || !directionValid || !passportData ? (
        <div className="p-10 text-center bg-slate-900 border border-slate-800 rounded-2xl space-y-3">
          <p className="text-sm font-semibold text-white">No initiated employee handover found for this project</p>
          <p className="text-xs text-slate-400 max-w-md mx-auto">
            Open Employee Passports, select the departing contributor, designate a successor (even a newly joined team member with 0 commits), and click Initiate Handover.
          </p>
          <Link
            to={`/employees?projectId=${selectedProjectId || ''}`}
            className="inline-block px-4 py-2 bg-teal-600 hover:bg-teal-500 text-white text-xs font-semibold rounded-lg"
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
                </div>

                <h2 className="text-xl font-bold text-white">
                  {activeHandover.departing_employee_name} → {activeHandover.successor_employee_name || 'Incoming Successor'}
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
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <span className="text-[11px] text-emerald-300 font-mono">
                      Approved Dossier: {approvedReports[0].title} (v{approvedReports[0].version})
                    </span>
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          const blob = await handoverApi.downloadPdf(approvedReports[0].id);
                          const url = window.URL.createObjectURL(blob);
                          const a = document.createElement('a');
                          a.href = url;
                          a.download = `Handover_v${approvedReports[0].version}.pdf`;
                          document.body.appendChild(a);
                          a.click();
                          a.remove();
                        } catch (e: any) {
                          setWorkspaceError(e?.response?.data?.detail || 'Failed to download approved PDF.');
                        }
                      }}
                      className="px-2 py-0.5 bg-emerald-600/20 hover:bg-emerald-600/30 border border-emerald-500/40 text-emerald-200 rounded text-[10px] font-semibold inline-flex items-center gap-1"
                    >
                      <Download className="w-3 h-3" /> PDF
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          const blob = await handoverApi.downloadMarkdown(approvedReports[0].id);
                          const url = window.URL.createObjectURL(blob);
                          const a = document.createElement('a');
                          a.href = url;
                          a.download = `Handover_v${approvedReports[0].version}.md`;
                          document.body.appendChild(a);
                          a.click();
                          a.remove();
                        } catch (e: any) {
                          setWorkspaceError(e?.response?.data?.detail || 'Failed to download approved Markdown.');
                        }
                      }}
                      className="px-2 py-0.5 bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 rounded text-[10px] font-semibold inline-flex items-center gap-1"
                    >
                      <FileText className="w-3 h-3" /> MD
                    </button>
                  </div>
                )}
              </div>

              <div className="flex flex-col sm:flex-row items-center gap-3">
                {!isAcknowledged ? (
                  <button
                    onClick={() => setShowAcknowledgeModal(true)}
                    className="w-full sm:w-auto px-4 py-2.5 bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold rounded-xl flex items-center justify-center gap-2 shadow-lg shadow-emerald-600/20 transition-all"
                  >
                    <FileCheck2 className="w-4 h-4" />
                    Sign & Acknowledge Handover
                  </button>
                ) : !isCompleted ? (
                  <button
                    onClick={handleCompleteHandover}
                    disabled={isCompleting}
                    className="w-full sm:w-auto px-4 py-2.5 bg-teal-600 hover:bg-teal-500 text-white text-xs font-bold rounded-xl flex items-center justify-center gap-2 disabled:opacity-50 transition-all"
                  >
                    <Award className="w-4 h-4" />
                    {isCompleting ? 'Completing...' : 'Mark Handover Completed'}
                  </button>
                ) : (
                  <div className="p-3 bg-teal-950/30 border border-teal-800/40 rounded-xl text-left">
                    <div className="text-[10px] text-teal-400 uppercase font-bold">Completed</div>
                    <div className="text-xs font-mono text-slate-300">
                      {activeHandover.completed_at ? new Date(activeHandover.completed_at).toLocaleString() : 'Completed'}
                    </div>
                  </div>
                )}
                <button
                  onClick={() => navigate(`/ask-ai?projectId=${selectedProjectId || ''}&employeeId=${activeHandover.departing_employee_id}`)}
                  className="w-full sm:w-auto px-4 py-2.5 bg-slate-800 hover:bg-slate-700 text-teal-300 text-xs font-semibold rounded-xl border border-slate-700 flex items-center justify-center gap-2 transition-all"
                >
                  <MessageSquareText className="w-4 h-4 text-teal-400" />
                  Ask Project AI
                </button>
              </div>
            </div>

            {isAcknowledged && activeHandover.acknowledged_at && (
              <div className="mt-4 p-3 rounded-xl bg-emerald-950/20 border border-emerald-800/30 text-xs text-emerald-200 flex flex-wrap items-center justify-between gap-2">
                <span>
                  Acknowledged by <strong>{activeHandover.acknowledged_by_name || 'Successor'}</strong> on{' '}
                  {new Date(activeHandover.acknowledged_at).toLocaleString()}
                </span>
                {activeHandover.acknowledgement_comments && (
                  <span className="text-emerald-300/80 italic">"{activeHandover.acknowledgement_comments}"</span>
                )}
              </div>
            )}

            {/* Quick Counts + Progress Bar */}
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
                <span className="text-[10px] uppercase text-slate-400 font-bold block">Knowledge Gaps</span>
                <span className="text-base font-bold text-sky-300">{passportData.knowledge_gaps.length}</span>
              </div>
              <div className="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
                <span className="text-[10px] uppercase text-slate-400 font-bold block">Onboarding Tasks</span>
                <span className="text-base font-bold text-emerald-300">{completedActions}/{totalActions}</span>
              </div>
            </div>

            <div className="mt-4 pt-4 border-t border-slate-800/80 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-slate-300">
                  Explainable Takeover Readiness
                </span>
                <span className="font-mono text-teal-400 font-bold">
                  {readiness ? `${readiness.overall_readiness_pct}% Overall` : `${progressPercent}% Checklist`} ({completedActions}/{totalActions} tasks)
                </span>
              </div>
              <div className="w-full h-2 bg-slate-800 rounded-full overflow-hidden">
                <div
                  className="h-full bg-linear-to-r from-teal-500 to-emerald-400 rounded-full transition-all duration-500"
                  style={{ width: `${readiness ? readiness.overall_readiness_pct : progressPercent}%` }}
                />
              </div>
              {readiness && (
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                  <span>
                    Tasks: <strong className="text-slate-200">{readiness.task_completion_pct}%</strong> • Ack:{' '}
                    <strong className={readiness.has_acknowledged ? 'text-emerald-300' : 'text-amber-300'}>
                      {readiness.has_acknowledged ? 'Signed' : 'Pending'}
                    </strong>{' '}
                    • Formal Review:{' '}
                    <strong className={readiness.has_approved_handover ? 'text-emerald-300' : 'text-amber-300'}>
                      {readiness.has_approved_handover ? 'Approved' : 'Pending'}
                    </strong>
                  </span>
                  <span className="font-mono text-[10px] text-slate-500">{readiness.calculation_formula}</span>
                </div>
              )}
            </div>
          </div>

          {/* Main 2-Column Grid */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            {/* Left 2 Cols: Phased Checklist + Departing Commits */}
            <div className="lg:col-span-2 space-y-6">
              {/* Phased Checklist */}
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 space-y-6">
                <div>
                  <h3 className="text-base font-bold text-white flex items-center gap-2">
                    <CheckSquare className="w-5 h-5 text-teal-400" />
                    Personalized Continuation Checklist (from {activeHandover.departing_employee_name}'s Knowledge)
                  </h3>
                  <p className="text-xs text-slate-400">
                    Click items to record onboarding progress across {activeHandover.departing_employee_name}'s commits, bugs, APIs, and knowledge gaps.
                  </p>
                </div>

                {passportData.continuation_plan.length > 0 ? (
                  ['DAY_1', 'DAY_2_3', 'WEEK_1', 'DAY_30', 'DAY_60', 'DAY_90'].map((phaseKey) => {
                    const items = passportData.continuation_plan.filter((i) => i.phase === phaseKey);
                    if (items.length === 0) return null;
                    const phaseBadge =
                      phaseKey === 'DAY_1' ? 'Day 1 — Immediate Takeover' :
                      phaseKey === 'DAY_2_3' ? 'Days 2–3 — Bug Resolution & Verification' :
                      phaseKey === 'WEEK_1' ? 'Week 1 — APIs, Files & Knowledge Gaps' :
                      phaseKey === 'DAY_30' ? 'Day 30 — Risk Mitigation & Architecture' :
                      phaseKey === 'DAY_60' ? 'Day 60 — Cross-Service Reliability' :
                      'Day 90+ — Roadmap';

                    return (
                      <div key={phaseKey} className="space-y-3">
                        <div className="flex items-center justify-between bg-slate-950/70 px-3.5 py-2 rounded-lg border border-slate-800">
                          <span className="text-xs font-bold text-teal-300 font-mono">{phaseBadge}</span>
                          <span className="text-[10px] text-slate-400 font-mono">
                            {items.filter(i => i.is_completed).length}/{items.length} Completed
                          </span>
                        </div>

                        <div className="space-y-2">
                          {items.map((item) => (
                            <div
                              key={item.id}
                              onClick={() => handleToggleChecklist(item.id)}
                              className={`p-3.5 rounded-xl border transition-all cursor-pointer flex items-start gap-3.5 ${
                                item.is_completed
                                  ? 'bg-slate-950/40 border-teal-900/40 opacity-75'
                                  : 'bg-slate-950/90 border-slate-800 hover:border-slate-700 hover:bg-slate-900/60'
                              }`}
                            >
                              <button className="mt-0.5 text-teal-400">
                                {item.is_completed ? (
                                  <CheckSquare className="w-4 h-4 text-emerald-400" />
                                ) : (
                                  <Square className="w-4 h-4 text-slate-600" />
                                )}
                              </button>
                              <div className="flex-1">
                                <div className="flex items-center justify-between">
                                  <span className={`text-xs font-semibold ${item.is_completed ? 'line-through text-slate-500' : 'text-slate-200'}`}>
                                    {item.title}
                                  </span>
                                  <span className={`text-[10px] px-2 py-0.5 rounded font-mono uppercase font-bold ${
                                    item.priority === 'critical' ? 'bg-rose-500/20 text-rose-300' : 'bg-slate-800 text-slate-400'
                                  }`}>
                                    {item.priority}
                                  </span>
                                </div>
                                {item.description && (
                                  <p className="text-[11px] text-slate-400 mt-1 leading-relaxed">{item.description}</p>
                                )}
                                {item.evidence_snippet && (
                                  <div className="text-[10px] text-slate-500 font-mono mt-1">
                                    Evidence: {item.evidence_snippet}
                                  </div>
                                )}
                                {item.relevant_files && item.relevant_files.length > 0 && (
                                  <div className="mt-2 flex flex-wrap gap-1.5">
                                    {item.relevant_files.map((f, fi) => (
                                      <span key={fi} className="text-[10px] font-mono px-2 py-0.5 bg-slate-900 text-teal-300 rounded border border-slate-800">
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
                  })
                ) : (
                  <p className="text-xs text-slate-400">No continuation tasks generated yet.</p>
                )}
              </div>

              {/* Departing Contributor Commits */}
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 space-y-4">
                <div className="flex items-center justify-between">
                  <h3 className="text-base font-bold text-white flex items-center gap-2">
                    <GitCommit className="w-5 h-5 text-teal-400" />
                    {activeHandover.departing_employee_name}'s Imported Commits ({passportData.commits.length})
                  </h3>
                </div>
                {passportData.commits.length > 0 ? (
                  <div className="space-y-2 max-h-96 overflow-y-auto pr-1">
                    {passportData.commits.map((c) => (
                      <div key={c.id} className="p-3 bg-slate-950/70 border border-slate-800 rounded-xl text-xs space-y-1">
                        <div className="flex items-center justify-between">
                          <span className="font-mono text-teal-400 font-bold">{c.commit_hash.slice(0, 8)}</span>
                          <span className="text-[10px] text-slate-500 font-mono">
                            {c.timestamp ? new Date(c.timestamp).toLocaleDateString() : c.branch}
                          </span>
                        </div>
                        <p className="text-slate-200 font-medium">{c.message}</p>
                        {c.changed_files && c.changed_files.length > 0 && (
                          <div className="flex flex-wrap gap-1 pt-1">
                            {c.changed_files.slice(0, 5).map((fp, i) => (
                              <span key={i} className="text-[10px] font-mono px-1.5 py-0.5 bg-slate-900 text-slate-400 rounded border border-slate-800">
                                {fp}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-slate-400">No commits attributed to {activeHandover.departing_employee_name}.</p>
                )}
              </div>
            </div>

            {/* Right Col: Scoped AI, Bugs & Debt, Knowledge Gaps, APIs */}
            <div className="space-y-6">
              {/* Scoped Ask AI Box */}
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4">
                <div className="flex items-center gap-2 text-teal-400 text-xs font-bold uppercase tracking-wider">
                  <Sparkles className="w-4 h-4" />
                  Ask About {activeHandover.departing_employee_name}'s Codebase
                </div>
                <p className="text-xs text-slate-400">
                  Answers are strictly scoped to {activeHandover.departing_employee_name}'s commits, modules, bugs, and knowledge gaps.
                </p>

                <form onSubmit={handleQuickAsk} className="space-y-2">
                  <input
                    type="text"
                    value={quickQuestion}
                    onChange={(e) => setQuickQuestion(e.target.value)}
                    placeholder={`e.g. What bugs or modules did ${activeHandover.departing_employee_name} leave behind?`}
                    className="w-full bg-slate-800 text-slate-200 text-xs p-2.5 rounded-lg border border-slate-700 focus:outline-hidden focus:border-teal-500"
                  />
                  <button
                    type="submit"
                    disabled={isAsking || !quickQuestion.trim()}
                    className="w-full py-2 bg-teal-600 hover:bg-teal-500 text-white text-xs font-semibold rounded-lg flex items-center justify-center gap-1.5 disabled:opacity-50 transition-colors"
                  >
                    <Sparkles className={`w-3.5 h-3.5 ${isAsking ? 'animate-spin' : ''}`} />
                    {isAsking ? 'Consulting Project AI...' : 'Ask Continuity AI'}
                  </button>
                </form>

                {aiAnswer && (
                  <div className="p-3 bg-slate-950 rounded-xl border border-teal-500/30 text-xs space-y-2 animate-fadeIn">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-bold text-teal-400 uppercase">AI Answer</span>
                      <span className="text-[10px] px-2 py-0.5 rounded bg-teal-500/20 text-teal-300 font-mono font-bold">
                        {aiAnswer.confidence} Confidence
                      </span>
                    </div>
                    <p className="text-slate-300 leading-relaxed text-[11px] whitespace-pre-wrap">{aiAnswer.answer}</p>
                    {aiAnswer.citations.length > 0 && (
                      <div className="pt-2 border-t border-slate-800 text-[10px] text-slate-400">
                        <span className="font-semibold text-slate-300">Citations: </span>
                        {aiAnswer.citations.map((c, ci) => (
                          <span key={ci} className="text-teal-400 font-mono mr-2">[{c.reference}]</span>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Critical Bugs & Technical Debt */}
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-3">
                <div className="flex items-center gap-2 text-rose-400 text-xs font-bold uppercase tracking-wider">
                  <AlertTriangle className="w-4 h-4" />
                  Bugs & Technical Debt ({passportData.bugs_and_debt.length})
                </div>
                {passportData.bugs_and_debt.length > 0 ? (
                  passportData.bugs_and_debt.map((bug) => (
                    <div key={bug.id} className="p-3 bg-rose-950/20 border border-rose-900/30 rounded-xl text-xs space-y-1">
                      <div className="flex items-center justify-between font-bold gap-2">
                        <span className="text-rose-300">[{bug.issue_code}] {bug.title}</span>
                        <span className="text-[10px] px-1.5 py-0.5 bg-rose-500/20 text-rose-400 rounded uppercase shrink-0">
                          {bug.severity}
                        </span>
                      </div>
                      <div className="text-[11px] font-mono text-slate-400">
                        {bug.file_path || bug.affected_module}
                        {bug.line_number ? `:${bug.line_number}` : ''}
                      </div>
                      {bug.evidence_snippet && (
                        <div className="text-[10px] text-slate-400 italic">Evidence: {bug.evidence_snippet}</div>
                      )}
                      {bug.recommended_next_action && (
                        <p className="text-[11px] text-slate-300 mt-1">{bug.recommended_next_action}</p>
                      )}
                    </div>
                  ))
                ) : (
                  <p className="text-xs text-slate-400">No unresolved bug or debt findings recorded.</p>
                )}
              </div>

              {/* Knowledge Gaps */}
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-3">
                <div className="flex items-center gap-2 text-amber-400 text-xs font-bold uppercase tracking-wider">
                  <HelpCircle className="w-4 h-4" />
                  Knowledge Gaps ({passportData.knowledge_gaps.length})
                </div>
                {passportData.knowledge_gaps.length > 0 ? (
                  passportData.knowledge_gaps.map((gap) => (
                    <div key={gap.id} className="p-3 bg-amber-950/20 border border-amber-900/30 rounded-xl text-xs space-y-1">
                      <div className="flex items-center justify-between font-bold gap-2">
                        <span className="text-amber-300">{gap.title}</span>
                        <span className="text-[10px] px-1.5 py-0.5 bg-amber-500/20 text-amber-300 rounded uppercase shrink-0">
                          {gap.severity}
                        </span>
                      </div>
                      <div className="text-[10px] text-slate-400 font-mono">
                        {gap.affected_component || gap.category}
                      </div>
                      <p className="text-[11px] text-slate-300 leading-relaxed">{gap.description}</p>
                    </div>
                  ))
                ) : (
                  <p className="text-xs text-slate-400">No knowledge gaps documented.</p>
                )}
              </div>

              {/* Owned API Endpoints */}
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-3">
                <div className="flex items-center gap-2 text-sky-400 text-xs font-bold uppercase tracking-wider">
                  <Code2 className="w-4 h-4" />
                  Attributed API Endpoints ({passportData.api_endpoints.length})
                </div>
                {passportData.api_endpoints.length > 0 ? (
                  passportData.api_endpoints.map((api) => (
                    <div key={api.id} className="p-2.5 bg-slate-950 rounded-lg border border-slate-800 text-xs">
                      <div className="flex items-center gap-2">
                        <span className="text-[10px] font-mono font-bold px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300">
                          {api.method}
                        </span>
                        <span className="font-mono text-slate-200 text-[11px] font-bold">{api.endpoint_path}</span>
                      </div>
                      <p className="text-[11px] text-slate-400 mt-1">{api.description}</p>
                    </div>
                  ))
                ) : (
                  <p className="text-xs text-slate-400 flex items-center gap-1.5">
                    <Layers className="w-3.5 h-3.5 text-slate-500" />
                    No API endpoints attributed to {activeHandover.departing_employee_name}.
                  </p>
                )}
              </div>
            </div>
          </div>
        </>
      )}

      {/* Handover Sign-off Modal */}
      {showAcknowledgeModal && activeHandover && (
        <div className="fixed inset-0 bg-slate-950/80 backdrop-blur-xs flex items-center justify-center p-4 z-50 animate-fadeIn">
          <div className="bg-slate-900 border border-slate-800 rounded-2xl max-w-lg w-full p-6 shadow-2xl">
            <h3 className="text-lg font-bold text-white flex items-center gap-2">
              <FileCheck2 className="w-5 h-5 text-emerald-400" />
              Sign & Acknowledge Handover Receipt
            </h3>
            <p className="text-xs text-slate-400 mt-1">
              By confirming, <strong>{activeHandover.successor_employee_name || 'Incoming Engineer'}</strong> officially acknowledges receipt of transferred modules, commits, bugs, and knowledge gaps from <strong>{activeHandover.departing_employee_name}</strong>.
            </p>

            <form onSubmit={handleAcknowledge} className="mt-4 space-y-4">
              <div>
                <label className="text-xs font-medium text-slate-300">Acceptance Notes / Transition Remarks</label>
                <textarea
                  value={acknowledgeNotes}
                  onChange={(e) => setAcknowledgeNotes(e.target.value)}
                  placeholder="e.g. Reviewed ML Trainer, Models, and NLP Engine modules and continuation checklist..."
                  rows={4}
                  className="w-full mt-1.5 bg-slate-800 text-slate-200 text-xs p-3 rounded-lg border border-slate-700 focus:outline-hidden focus:border-teal-500"
                />
              </div>

              <div className="flex items-center justify-end gap-3 pt-3 border-t border-slate-800">
                <button
                  type="button"
                  onClick={() => setShowAcknowledgeModal(false)}
                  className="px-4 py-2 text-xs text-slate-400 hover:text-white"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isAcknowledging}
                  className="px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold rounded-lg shadow-sm flex items-center gap-1.5 disabled:opacity-50"
                >
                  {isAcknowledging ? 'Recording Signature...' : 'Confirm Sign-Off'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
