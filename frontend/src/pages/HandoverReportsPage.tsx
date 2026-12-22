import React, { useState, useEffect } from 'react';
import {
  FileCheck2,
  Download,
  Plus,
  CheckCircle2,
  XCircle,
  FileText,
  FileJson,
  MessageSquare,
  RotateCcw,
  Check,
  AlertTriangle,
  Server,
} from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { handoverApi, employeeApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { useAuth } from '../context/AuthContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import { HandoverReport } from '../types';
import { Badge } from '../components/common/Badge';
import { EmptyState } from '../components/common/EmptyState';
import { Modal } from '../components/common/Modal';
import { SkeletonCardGrid } from '../components/common/Skeleton';
import { BrandLogo } from '../components/common/BrandLogo';

export const HandoverReportsPage: React.FC = () => {
  const { projects, selectedProjectId, setSelectedProjectId } = useProject();
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();

  const requestedReportId = searchParams.get('reportId') ? Number(searchParams.get('reportId')) : null;
  const [selectedReportId, setSelectedReportId] = useState<number | null>(requestedReportId);
  const [viewMode, setViewMode] = useState<'incoming_member_view' | 'pm_view'>('incoming_member_view');
  const [reportError, setReportError] = useState<string | null>(null);
  const [reportSuccess, setReportSuccess] = useState<string | null>(null);
  const [showAllEvidence, setShowAllEvidence] = useState(false);

  // Generate Modal
  const [showGenerateModal, setShowGenerateModal] = useState(false);
  const [genViewMode, setGenViewMode] = useState<'incoming_member_view' | 'pm_view'>('incoming_member_view');
  const [genDepartingId, setGenDepartingId] = useState<number | ''>('');
  const [genSuccessorId, setGenSuccessorId] = useState<number | ''>('');
  const [genTitle, setGenTitle] = useState('');

  // Reject / Request Changes Modals & Comments
  const [showRejectModal, setShowRejectModal] = useState(false);
  const [rejectReason, setRejectReason] = useState('');
  const [newComment, setNewComment] = useState('');

  useEffect(() => {
    setSelectedReportId(requestedReportId);
    setReportError(null);
    setReportSuccess(null);
    setShowRejectModal(false);
  }, [selectedProjectId, requestedReportId]);

  const reportsQuery = useQuery({
    queryKey: queryKeys.handovers(selectedProjectId),
    queryFn: () => handoverApi.list(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const employeesQuery = useQuery({
    queryKey: queryKeys.employees(selectedProjectId),
    queryFn: () => employeeApi.listByProject(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const reports = reportsQuery.data || [];
  const activeReport: HandoverReport | null =
    (selectedReportId ? reports.find((r) => r.id === selectedReportId) : null) || reports[0] || null;

  useEffect(() => {
    if (activeReport?.view_mode) {
      setViewMode(activeReport.view_mode);
    }
  }, [activeReport?.id]);

  const commentsQuery = useQuery({
    queryKey: ['reportComments', activeReport?.id],
    queryFn: () => handoverApi.listComments(activeReport!.id),
    enabled: !!activeReport?.id,
  });

  const refreshReports = async () => {
    if (!selectedProjectId) return;
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.handovers(selectedProjectId) }),
      invalidateProjectScope(queryClient, selectedProjectId),
    ]);
  };

  const generateMutation = useMutation({
    mutationFn: async (opts: {
      mode: 'incoming_member_view' | 'pm_view';
      departing_employee_id?: number;
      successor_employee_id?: number;
      title?: string;
    }) =>
      handoverApi.generate(selectedProjectId!, {
        title: opts.title?.trim() || `Knowledge Handover & Continuity Plan (v${reports.length + 1})`,
        view_mode: opts.mode,
        departing_employee_id: opts.departing_employee_id,
        successor_employee_id: opts.successor_employee_id,
      }),
    onSuccess: async (created) => {
      setShowGenerateModal(false);
      setGenTitle('');
      setReportError(null);
      setReportSuccess(`Generated ${created.title}`);
      await refreshReports();
      handleSelectReport(created);
    },
    onError: (err: any) => {
      setReportError(err?.response?.data?.detail || 'Failed to generate handover dossier.');
    },
  });

  const approveMutation = useMutation({
    mutationFn: () => handoverApi.approve(activeReport!.id, 'Inspected and approved by reviewer.'),
    onSuccess: async () => {
      setReportSuccess('Report officially approved.');
      await refreshReports();
    },
    onError: (err: any) => setReportError(err?.response?.data?.detail || 'Failed to approve report.'),
  });

  const requestChangesMutation = useMutation({
    mutationFn: () => handoverApi.requestChanges(activeReport!.id, rejectReason.trim()),
    onSuccess: async () => {
      setShowRejectModal(false);
      setRejectReason('');
      setReportSuccess('Returned report for requested changes.');
      await refreshReports();
    },
    onError: (err: any) => setReportError(err?.response?.data?.detail || 'Failed to request changes.'),
  });

  const reopenMutation = useMutation({
    mutationFn: () => handoverApi.reopen(activeReport!.id, 'Reopened for updated verification.'),
    onSuccess: async () => {
      setReportSuccess('Report reopened for review.');
      await refreshReports();
    },
    onError: (err: any) => setReportError(err?.response?.data?.detail || 'Failed to reopen report.'),
  });

  const addCommentMutation = useMutation({
    mutationFn: () => handoverApi.addComment(activeReport!.id, newComment.trim()),
    onSuccess: async () => {
      setNewComment('');
      await queryClient.invalidateQueries({ queryKey: ['reportComments', activeReport?.id] });
    },
    onError: (err: any) => setReportError(err?.response?.data?.detail || 'Failed to add comment.'),
  });

  const handleSelectReport = (r: HandoverReport) => {
    setSelectedReportId(r.id);
    setViewMode(r.view_mode || 'incoming_member_view');
    const next = new URLSearchParams(searchParams);
    next.set('reportId', String(r.id));
    setSearchParams(next, { replace: true });
  };

  const triggerDownload = async (fetcher: () => Promise<Blob>, filename: string) => {
    try {
      setReportError(null);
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
      setReportError(err?.response?.data?.detail || `Failed to export ${filename}.`);
    }
  };

  const content = activeReport?.report_content || {};
  const evidenceItems = content['13_supporting_evidence']?.items || [];
  const visibleEvidence = showAllEvidence ? evidenceItems : evidenceItems.slice(0, 15);
  const envSection = content['15_environment_and_deployment'];
  const limitsSection = content['16_analysis_limitations'];
  const canReview = user?.role === 'ADMIN' || user?.role === 'PROJECT_MANAGER';

  return (
    <div className="space-y-6">
      {/* Header and Project Select */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight">Handover Report Generator</h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Generates complete multi-section handover dossiers downloadable as PDF, Markdown, and JSON.
          </p>
        </div>

        {projects.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-medium text-slate-600">Active Project:</span>
            <select
              aria-label="Active project selector"
              value={selectedProjectId || ''}
              onChange={(e) => setSelectedProjectId(Number(e.target.value))}
              className="px-3 py-1.5 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500 font-semibold text-slate-800"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} {p.is_demo ? '(DEMO)' : ''}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => setShowGenerateModal(true)}
              disabled={!selectedProjectId || generateMutation.isPending}
              className="px-3 py-1.5 bg-teal-700 hover:bg-teal-600 text-white rounded-lg text-xs font-semibold flex items-center gap-1.5"
            >
              <Plus className="w-3.5 h-3.5" />
              New Dossier
            </button>
          </div>
        )}
      </div>

      {reportError && (
        <div className="p-3 bg-rose-50 border border-rose-200 text-rose-800 rounded-xl text-xs flex items-center justify-between">
          <span>{reportError}</span>
          <button type="button" onClick={() => setReportError(null)} className="font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {reportSuccess && (
        <div className="p-3 bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-xl text-xs flex items-center justify-between">
          <span>{reportSuccess}</span>
          <button type="button" onClick={() => setReportSuccess(null)} className="font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {reportsQuery.isLoading ? (
        <SkeletonCardGrid count={3} />
      ) : reportsQuery.isError ? (
        <div className="p-8 text-center bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-800">
          Failed to fetch handover reports.{' '}
          <button type="button" onClick={() => reportsQuery.refetch()} className="underline font-semibold ml-1">
            Retry
          </button>
        </div>
      ) : reports.length === 0 ? (
        <EmptyState
          icon={FileCheck2}
          title="No handover dossiers generated yet"
          description="Synthesize a complete 25-point evidence-backed handover report for the incoming developer."
          actionText="Generate Incoming Member View"
          onAction={() => generateMutation.mutate({ mode: 'incoming_member_view' })}
          secondaryActionText="Generate PM Audit View"
          onSecondaryAction={() => generateMutation.mutate({ mode: 'pm_view' })}
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
          {/* Reports History Sidebar */}
          <div className="lg:col-span-1 space-y-3">
            <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-xs">
              <div className="flex items-center justify-between mb-3">
                <span className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                  Versions ({reports.length})
                </span>
                <button
                  type="button"
                  onClick={() => setShowGenerateModal(true)}
                  className="p-1 text-teal-700 hover:text-teal-800 rounded hover:bg-teal-50"
                  title="Generate new dossier version"
                >
                  <Plus className="w-4 h-4" />
                </button>
              </div>

              <div className="space-y-2">
                {reports.map((r) => {
                  const isSelected = activeReport?.id === r.id;
                  return (
                    <button
                      type="button"
                      key={r.id}
                      onClick={() => handleSelectReport(r)}
                      className={`w-full text-left p-3 rounded-lg border text-xs transition-all ${
                        isSelected
                          ? 'border-teal-500 bg-teal-50/40 text-slate-950 font-semibold shadow-xs'
                          : 'border-slate-200 hover:border-slate-300 text-slate-700'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1 mb-1">
                        <span className="truncate">
                          v{r.version}: {r.title}
                        </span>
                        <Badge variant={r.status as any}>{r.status}</Badge>
                      </div>
                      <div className="text-[10px] text-slate-500 font-mono">
                        {new Date(r.created_at).toLocaleDateString()} {'\u2022'} {r.creator_name}
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          {/* Dossier Viewer */}
          <div className="lg:col-span-3 space-y-4">
            {activeReport && (
              <div className="bg-white rounded-xl border border-slate-200 p-6 shadow-xs space-y-6">
                {/* Action Bar */}
                <div className="flex flex-col xl:flex-row xl:items-center justify-between pb-4 border-b border-slate-200 gap-3">
                  <div>
                    <div className="mb-2">
                      <BrandLogo variant="full" theme="light" size="xs" showTagline />
                    </div>
                    <div className="flex items-center gap-2 mb-1">
                      <h2 className="text-base font-bold text-slate-900">{activeReport.title}</h2>
                      <Badge variant={activeReport.status as any}>{activeReport.status.toUpperCase()}</Badge>
                    </div>
                    <p className="text-[11px] text-slate-600 font-mono">
                      Generated {content.metadata?.generated_at ? new Date(content.metadata.generated_at).toLocaleString() : 'Recently'} by{' '}
                      {activeReport.creator_name}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <div className="flex bg-slate-100 p-0.5 rounded-lg border border-slate-200 text-xs">
                      <button
                        type="button"
                        onClick={() => setViewMode('incoming_member_view')}
                        className={`px-2.5 py-1 rounded font-medium transition-all ${
                          viewMode === 'incoming_member_view' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600 hover:text-slate-900'
                        }`}
                      >
                        Incoming Member View
                      </button>
                      <button
                        type="button"
                        onClick={() => setViewMode('pm_view')}
                        className={`px-2.5 py-1 rounded font-medium transition-all ${
                          viewMode === 'pm_view' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600 hover:text-slate-900'
                        }`}
                      >
                        PM Audit View
                      </button>
                    </div>

                    <button
                      type="button"
                      onClick={() => triggerDownload(() => handoverApi.downloadPdf(activeReport.id), `Continuum_Handover_v${activeReport.version}.pdf`)}
                      className="px-2.5 py-1.5 bg-teal-50 hover:bg-teal-100 text-teal-800 border border-teal-200 rounded-lg text-xs font-semibold flex items-center gap-1"
                    >
                      <Download className="w-3.5 h-3.5" /> PDF
                    </button>

                    <button
                      type="button"
                      onClick={() => triggerDownload(() => handoverApi.downloadMarkdown(activeReport.id), `Continuum_Handover_v${activeReport.version}.md`)}
                      className="px-2.5 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-200 rounded-lg text-xs font-semibold flex items-center gap-1"
                    >
                      <FileText className="w-3.5 h-3.5" /> Markdown
                    </button>

                    <button
                      type="button"
                      onClick={() => triggerDownload(() => handoverApi.downloadJson(activeReport.id), `Continuum_Handover_v${activeReport.version}.json`)}
                      className="px-2.5 py-1.5 bg-slate-100 hover:bg-slate-200 text-sky-800 border border-slate-200 rounded-lg text-xs font-semibold flex items-center gap-1"
                    >
                      <FileJson className="w-3.5 h-3.5" /> JSON
                    </button>

                    {canReview && activeReport.status === 'pending_review' && (
                      <>
                        <button
                          type="button"
                          disabled={approveMutation.isPending}
                          onClick={() => approveMutation.mutate()}
                          className="px-3 py-1.5 bg-emerald-700 hover:bg-emerald-600 text-white rounded-lg text-xs font-semibold flex items-center gap-1"
                        >
                          <Check className="w-3.5 h-3.5" /> Approve
                        </button>
                        <button
                          type="button"
                          onClick={() => setShowRejectModal(true)}
                          className="px-3 py-1.5 bg-rose-50 hover:bg-rose-100 text-rose-800 border border-rose-200 rounded-lg text-xs font-semibold flex items-center gap-1"
                        >
                          <XCircle className="w-3.5 h-3.5" /> Request Changes
                        </button>
                      </>
                    )}

                    {canReview && (activeReport.status === 'approved' || activeReport.status === 'rejected') && (
                      <button
                        type="button"
                        disabled={reopenMutation.isPending}
                        onClick={() => reopenMutation.mutate()}
                        className="px-3 py-1.5 bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 rounded-lg text-xs font-semibold inline-flex items-center gap-1"
                      >
                        <RotateCcw className="w-3.5 h-3.5" /> Reopen Review
                      </button>
                    )}
                  </div>
                </div>

                {showRejectModal && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (rejectReason.trim()) requestChangesMutation.mutate();
                    }}
                    className="p-3 bg-rose-50 border border-rose-200 rounded-lg space-y-2"
                  >
                    <label className="block text-xs font-semibold text-rose-900">Revision / Changes Requested Notes</label>
                    <input
                      type="text"
                      required
                      value={rejectReason}
                      onChange={(e) => setRejectReason(e.target.value)}
                      placeholder="Specify missing evidence or corrections needed..."
                      className="w-full px-3 py-1.5 text-xs bg-white border border-rose-300 rounded"
                    />
                    <div className="flex justify-end gap-2">
                      <button type="button" onClick={() => setShowRejectModal(false)} className="px-2.5 py-1 text-xs text-slate-600">
                        Cancel
                      </button>
                      <button type="submit" disabled={requestChangesMutation.isPending} className="px-3 py-1 bg-rose-700 text-white text-xs font-semibold rounded">
                        Send Back for Changes
                      </button>
                    </div>
                  </form>
                )}

                {/* Presentation Lens Header Banner */}
                <div className="px-3 py-2.5 rounded-lg bg-slate-50 border border-slate-200 text-[11px] text-slate-700 flex flex-wrap items-center justify-between gap-2">
                  <span>
                    Active Presentation Lens:{' '}
                    <strong className="text-slate-900">
                      {viewMode === 'incoming_member_view'
                        ? 'Incoming Developer Focus — Prioritizing Technical Stack, APIs, Environment, Bugs & Day-1 Plan'
                        : 'PM Governance Audit Lens — Prioritizing Deliverables, Team Ownership, Approval Trail & Risks'}
                    </strong>
                  </span>
                  {content.metadata?.departing_employee_name && (
                    <span className="font-mono text-teal-800 font-semibold">
                      {content.metadata.departing_employee_name} {'\u2192'} {content.metadata.successor_employee_name || 'Successor'}
                    </span>
                  )}
                </div>

                {/* PM Governance Audit Summary when pm_view */}
                {viewMode === 'pm_view' && (
                  <div className="p-4 bg-slate-900 text-white rounded-xl grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                    <div>
                      <div className="text-[10px] text-slate-400 uppercase">Completed Items</div>
                      <div className="text-base font-bold text-emerald-300">{(content['4_completed_work']?.items || []).length}</div>
                    </div>
                    <div>
                      <div className="text-[10px] text-slate-400 uppercase">Ongoing & Pending</div>
                      <div className="text-base font-bold text-amber-300">
                        {(content['5_ongoing_work']?.items || []).length + (content['6_pending_tasks']?.items || []).length}
                      </div>
                    </div>
                    <div>
                      <div className="text-[10px] text-slate-400 uppercase">Risks & Conflicts</div>
                      <div className="text-base font-bold text-rose-300">{(content['9_risks_and_blockers']?.items || []).length}</div>
                    </div>
                    <div>
                      <div className="text-[10px] text-slate-400 uppercase">Sign-off Status</div>
                      <div className="text-base font-bold text-teal-300">{activeReport.status.toUpperCase()}</div>
                    </div>
                  </div>
                )}

                {/* Incoming Developer Priority Banner when incoming_member_view */}
                {viewMode === 'incoming_member_view' && (content['12_recommended_next_actions']?.items || []).length > 0 && (
                  <div className="p-4 bg-gradient-to-r from-teal-50 to-cyan-50 rounded-lg border border-teal-200">
                    <h3 className="font-bold text-teal-900 mb-2 uppercase tracking-wider text-xs">
                      Priority Day-1 & Continuation Actions
                    </h3>
                    <div className="space-y-1.5 text-xs">
                      {(content['12_recommended_next_actions']?.items || []).map((action: string, i: number) => (
                        <div key={i} className="flex items-center gap-2 text-teal-950 font-medium text-[11px]">
                          <span className="w-4 h-4 rounded-full bg-teal-700 text-white text-[10px] flex items-center justify-center font-bold shrink-0">
                            {i + 1}
                          </span>
                          <span>{action}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* All Report Sections */}
                <div className="space-y-6 text-xs text-slate-800">
                  {/* 1. Project Overview */}
                  <div className="p-4 bg-slate-50 rounded-lg border border-slate-200">
                    <h3 className="font-bold mb-1.5 uppercase tracking-wider text-teal-800">
                      {content['1_project_overview']?.title || '1. Project Overview'}
                    </h3>
                    <p className="leading-relaxed text-slate-700">{content['1_project_overview']?.purpose || 'N/A'}</p>
                    <div className="mt-2 text-[11px] font-semibold text-slate-600">
                      Stage: {content['1_project_overview']?.stage || 'Active Handover'}
                    </div>
                  </div>

                  {/* 2. Objectives */}
                  <div>
                    <h3 className="font-bold mb-2 uppercase tracking-wider text-teal-800">
                      {content['2_project_objectives']?.title || '2. Project Objectives'}
                    </h3>
                    <ul className="space-y-1 pl-1">
                      {(content['2_project_objectives']?.objectives || []).map((obj: string, i: number) => (
                        <li key={i} className="flex items-center gap-2 text-slate-700">
                          <CheckCircle2 className="w-3.5 h-3.5 text-teal-600 shrink-0" />
                          <span>{obj}</span>
                        </li>
                      ))}
                    </ul>
                  </div>

                  {/* 3. Team Responsibilities */}
                  <div>
                    <h3 className="font-bold mb-2 uppercase tracking-wider text-teal-800">
                      {content['3_team_responsibilities']?.title || '3. Team Responsibilities'}
                    </h3>
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                      {(content['3_team_responsibilities']?.roles || []).map((r: any, i: number) => (
                        <div key={i} className="p-3 bg-white rounded-lg border border-slate-200">
                          <div className="font-bold text-slate-900">{r.role}</div>
                          <div className="text-[11px] text-teal-700 font-medium mb-1">{r.name}</div>
                          <div className="text-[11px] text-slate-600 leading-tight">{r.responsibility}</div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* 4 & 5 */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="p-4 bg-emerald-50/40 rounded-lg border border-emerald-200">
                      <h3 className="font-bold text-emerald-900 mb-2 uppercase tracking-wider">
                        {content['4_completed_work']?.title || '4. Completed Work'}
                      </h3>
                      <div className="space-y-2">
                        {(content['4_completed_work']?.items || []).map((item: any, i: number) => (
                          <div key={i} className="text-[11px] text-slate-700">
                            {'\u2022'} <span className="font-semibold text-slate-900">{item.title}</span> — {item.description}
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="p-4 bg-amber-50/40 rounded-lg border border-amber-200">
                      <h3 className="font-bold text-amber-900 mb-2 uppercase tracking-wider">
                        {content['5_ongoing_work']?.title || '5. Ongoing Work'}
                      </h3>
                      <div className="space-y-2">
                        {(content['5_ongoing_work']?.items || []).map((item: any, i: number) => (
                          <div key={i} className="text-[11px] text-slate-700">
                            {'\u2022'} <span className="font-semibold text-slate-900">{item.title}</span> ({item.priority})
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>

                  {/* 6 & 7 */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                      <h3 className="font-bold mb-2 uppercase tracking-wider text-teal-800">
                        {content['6_pending_tasks']?.title || '6. Pending Continuation Tasks'}
                      </h3>
                      <div className="space-y-2">
                        {(content['6_pending_tasks']?.items || []).map((item: any, i: number) => (
                          <div key={i} className="p-2.5 bg-slate-50 rounded border border-slate-200">
                            <span className="font-semibold text-slate-900">{item.title}</span>
                            <div className="text-[11px] text-slate-600 mt-0.5">{item.description}</div>
                          </div>
                        ))}
                      </div>
                    </div>

                    <div>
                      <h3 className="font-bold mb-2 uppercase tracking-wider text-teal-800">
                        {content['7_important_decisions']?.title || '7. Architecture Decisions'}
                      </h3>
                      <div className="space-y-2">
                        {(content['7_important_decisions']?.items || []).map((item: any, i: number) => (
                          <div key={i} className="p-2.5 bg-slate-50 rounded border border-slate-200">
                            <span className="font-semibold text-slate-900">{item.title}</span>
                            <div className="text-[11px] text-slate-600 mt-0.5">{item.reasoning}</div>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>

                  {/* 8. Technical Architecture */}
                  <div className="p-4 bg-slate-900 text-white rounded-lg space-y-2">
                    <h3 className="font-bold text-teal-400 uppercase tracking-wider">
                      {content['8_technical_architecture']?.title || '8. Architecture Summary'}
                    </h3>
                    <p className="text-[11px] text-slate-300 leading-relaxed font-mono">
                      {content['8_technical_architecture']?.stack_summary}
                    </p>
                  </div>

                  {/* 15. Environment & Deployment Setup */}
                  {envSection && (
                    <div className="p-4 bg-slate-50 border border-slate-200 rounded-lg space-y-2">
                      <h3 className="font-bold text-slate-900 uppercase tracking-wider flex items-center gap-1.5">
                        <Server className="w-3.5 h-3.5 text-teal-700" />
                        {envSection.title || '15. Environment Variables & Deployment Runbook'}
                      </h3>
                      {Array.isArray(envSection.environment_variables) && envSection.environment_variables.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {envSection.environment_variables.map((v: string, idx: number) => (
                            <span key={idx} className="px-2 py-0.5 bg-white border border-slate-300 rounded font-mono text-[10px]">
                              {v}
                            </span>
                          ))}
                        </div>
                      )}
                      {envSection.deployment_notes && <p className="text-[11px] text-slate-700">{envSection.deployment_notes}</p>}
                    </div>
                  )}

                  {/* 9 & 10 */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="p-4 bg-rose-50/40 rounded-lg border border-rose-200">
                      <h3 className="font-bold text-rose-900 mb-2 uppercase tracking-wider">
                        {content['9_risks_and_blockers']?.title || '9. Risks & Blockers'}
                      </h3>
                      <div className="space-y-2">
                        {(content['9_risks_and_blockers']?.items || []).map((r: any, i: number) => (
                          <div key={i} className="text-[11px] text-rose-900">
                            {'\u2022'} <span className="font-semibold">{r.title}</span>: {r.description}
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="p-4 bg-sky-50/40 rounded-lg border border-sky-200">
                      <h3 className="font-bold text-sky-900 mb-2 uppercase tracking-wider">
                        {content['10_dependencies']?.title || '10. Task Dependencies'}
                      </h3>
                      <div className="space-y-2">
                        {(content['10_dependencies']?.items || []).map((d: any, i: number) => (
                          <div key={i} className="text-[11px] text-sky-900">
                            {'\u2022'} <span className="font-semibold">{d.source}</span> {'\u2192'} depends on{' '}
                            <span className="font-semibold">{d.target}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>

                  {/* 11. Unresolved Questions */}
                  <div>
                    <h3 className="font-bold mb-2 uppercase tracking-wider text-teal-800">
                      {content['11_unresolved_questions']?.title || '11. Unresolved Questions & Contradictions'}
                    </h3>
                    <div className="space-y-1.5">
                      {(content['11_unresolved_questions']?.items || []).map((q: any, i: number) => (
                        <div key={i} className="p-2.5 bg-amber-50 rounded border border-amber-200 text-amber-900 text-[11px]">
                          {'\u2022'} <span className="font-semibold">{q.question || q}</span>: {q.details || 'Identified in source notes'}
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* 13. Supporting Evidence Passport (full toggleable) */}
                  <div>
                    <div className="flex items-center justify-between mb-2">
                      <h3 className="font-bold uppercase tracking-wider text-teal-800">
                        {content['13_supporting_evidence']?.title || '13. Supporting Evidence Passport'} ({evidenceItems.length})
                      </h3>
                      {evidenceItems.length > 15 && (
                        <button
                          type="button"
                          onClick={() => setShowAllEvidence((v) => !v)}
                          className="text-[11px] font-semibold text-teal-700 hover:underline"
                        >
                          {showAllEvidence ? 'Show first 15' : `Show all ${evidenceItems.length}`}
                        </button>
                      )}
                    </div>
                    <div className="space-y-2">
                      {visibleEvidence.map((ev: any, i: number) => (
                        <div key={i} className="p-2.5 bg-slate-50 rounded border border-slate-200 text-[11px]">
                          <div className="flex items-center justify-between mb-1">
                            <span className="font-semibold text-slate-900">{ev.claim}</span>
                            <Badge variant={ev.status?.toLowerCase() as any}>{ev.status}</Badge>
                          </div>
                          <div className="text-slate-600 font-mono italic text-[10px]">
                            "{ev.snippet}" — {ev.document} (P.{ev.page || 1})
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* 14. Source Documents & 16. Limitations */}
                  <div>
                    <h3 className="font-bold mb-2 uppercase tracking-wider text-teal-800">
                      {content['14_source_documents']?.title || '14. Source Documents'}
                    </h3>
                    <div className="flex flex-wrap gap-2">
                      {(content['14_source_documents']?.documents || []).map((doc: any, i: number) => (
                        <span key={i} className="px-3 py-1 bg-slate-100 rounded-lg text-[11px] font-mono text-slate-700 border border-slate-200">
                          {doc.filename} ({doc.type})
                        </span>
                      ))}
                    </div>
                  </div>

                  {limitsSection && (
                    <div className="p-4 bg-amber-50/50 border border-amber-200 rounded-lg space-y-1.5">
                      <h3 className="font-bold text-amber-900 uppercase tracking-wider flex items-center gap-1.5">
                        <AlertTriangle className="w-3.5 h-3.5 text-amber-700" />
                        {limitsSection.title || '16. Analysis Limitations & Coverage Notice'}
                      </h3>
                      {(limitsSection.items || []).map((lim: string, idx: number) => (
                        <div key={idx} className="text-[11px] text-amber-900">
                          {'\u2022'} {lim}
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Review Discussion Thread */}
                  <div className="border-t border-slate-200 pt-5 space-y-3">
                    <h3 className="font-bold text-slate-900 uppercase tracking-wider flex items-center gap-1.5">
                      <MessageSquare className="w-4 h-4 text-teal-700" />
                      Governance Review Comments ({(commentsQuery.data || []).length})
                    </h3>
                    <div className="space-y-2">
                      {(commentsQuery.data || []).map((c: any) => (
                        <div key={c.id} className="p-2.5 bg-slate-50 border border-slate-200 rounded-lg">
                          <div className="flex items-center justify-between text-[10px] text-slate-500 mb-1">
                            <span className="font-semibold text-slate-800">{c.author_name}</span>
                            <span>{c.created_at ? new Date(c.created_at).toLocaleString() : ''}</span>
                          </div>
                          <p className="text-slate-700 text-xs">{c.comment}</p>
                        </div>
                      ))}
                    </div>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (newComment.trim()) addCommentMutation.mutate();
                      }}
                      className="flex gap-2"
                    >
                      <input
                        type="text"
                        value={newComment}
                        onChange={(e) => setNewComment(e.target.value)}
                        placeholder="Add verification note or question on this dossier..."
                        className="flex-1 px-3 py-1.5 text-xs border border-slate-300 rounded-lg"
                      />
                      <button
                        type="submit"
                        disabled={!newComment.trim() || addCommentMutation.isPending}
                        className="px-3.5 py-1.5 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold rounded-lg disabled:opacity-50"
                      >
                        Post Comment
                      </button>
                    </form>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Generate Dossier Modal */}
      <Modal
        isOpen={showGenerateModal}
        onClose={() => setShowGenerateModal(false)}
        title="Generate Handover Dossier"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            generateMutation.mutate({
              mode: genViewMode,
              departing_employee_id: genDepartingId ? Number(genDepartingId) : undefined,
              successor_employee_id: genSuccessorId ? Number(genSuccessorId) : undefined,
              title: genTitle,
            });
          }}
          className="space-y-3"
        >
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Report Title (Optional)</label>
            <input
              type="text"
              value={genTitle}
              onChange={(e) => setGenTitle(e.target.value)}
              placeholder={`Knowledge Handover (v${reports.length + 1})`}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">View Mode</label>
              <select
                value={genViewMode}
                onChange={(e) => setGenViewMode(e.target.value as any)}
                className="w-full px-2.5 py-2 text-xs border border-slate-300 rounded-lg"
              >
                <option value="incoming_member_view">Incoming Member View</option>
                <option value="pm_view">PM Audit View</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Departing Contributor</label>
              <select
                value={genDepartingId}
                onChange={(e) => setGenDepartingId(Number(e.target.value) || '')}
                className="w-full px-2.5 py-2 text-xs border border-slate-300 rounded-lg"
              >
                <option value="">All Project Contributors</option>
                {(employeesQuery.data || []).map((emp) => (
                  <option key={emp.id} value={emp.id}>
                    {emp.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Successor Contributor (Optional)</label>
            <select
              value={genSuccessorId}
              onChange={(e) => setGenSuccessorId(Number(e.target.value) || '')}
              className="w-full px-2.5 py-2 text-xs border border-slate-300 rounded-lg"
            >
              <option value="">Auto / None Specified</option>
              {(employeesQuery.data || [])
                .filter((emp) => emp.id !== genDepartingId)
                .map((emp) => (
                  <option key={emp.id} value={emp.id}>
                    {emp.name}
                  </option>
                ))}
            </select>
          </div>
          <div className="flex justify-end gap-2 pt-3 border-t border-slate-100">
            <button
              type="button"
              onClick={() => setShowGenerateModal(false)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={generateMutation.isPending}
              className="px-4 py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg"
            >
              {generateMutation.isPending ? 'Generating...' : 'Generate Complete Dossier'}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
