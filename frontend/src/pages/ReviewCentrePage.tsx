import React, { useState } from 'react';
import {
  CheckCircle2,
  XCircle,
  Clock,
  FileCheck2,
  Download,
  Eye,
  Flag,
  ShieldAlert,
  Check,
  MessageSquare,
} from 'lucide-react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { reviewApi, handoverApi, evidenceApi, conflictApi } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import { HandoverReport, EvidenceItem, ConflictItem } from '../types';
import { Badge } from '../components/common/Badge';
import { Modal } from '../components/common/Modal';
import { EmptyState } from '../components/common/EmptyState';
import { SkeletonCardGrid } from '../components/common/Skeleton';

export const ReviewCentrePage: React.FC = () => {
  const { user } = useAuth();
  const { selectedProjectId } = useProject();
  const queryClient = useQueryClient();

  const [activeTab, setActiveTab] = useState<'pending' | 'flagged' | 'conflicts' | 'approved' | 'rejected'>('pending');
  const [reviewReport, setReviewReport] = useState<HandoverReport | null>(null);
  const [comments, setComments] = useState('');
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);
  const [newComment, setNewComment] = useState('');

  // Resolve conflict quick modal
  const [resolvingConflict, setResolvingConflict] = useState<ConflictItem | null>(null);
  const [conflictNotes, setConflictNotes] = useState('');

  const reviewsQuery = useQuery({
    queryKey: queryKeys.reviews(selectedProjectId),
    queryFn: () => reviewApi.listReviews(selectedProjectId),
    staleTime: 120_000,
  });

  const reportCommentsQuery = useQuery({
    queryKey: ['reportComments', reviewReport?.id],
    queryFn: () => handoverApi.listComments(reviewReport!.id),
    enabled: !!reviewReport?.id,
  });

  const refreshQueue = async () => {
    await queryClient.invalidateQueries({ queryKey: ['reviews'] });
    if (selectedProjectId) {
      await invalidateProjectScope(queryClient, selectedProjectId);
    }
  };

  const reportDecisionMutation = useMutation({
    mutationFn: async ({
      mode,
      reportId,
    }: {
      mode: 'approve' | 'reject' | 'request_changes' | 'reopen';
      reportId: number;
    }) => {
      if (mode === 'approve') return handoverApi.approve(reportId, comments || 'Verified and approved.');
      if (mode === 'request_changes') {
        if (!comments.trim()) throw new Error('Specify requested revisions in the comments field.');
        return handoverApi.requestChanges(reportId, comments.trim());
      }
      if (mode === 'reject') {
        if (!comments.trim()) throw new Error('Specify rejection rationale in the comments field.');
        return handoverApi.reject(reportId, comments.trim());
      }
      return handoverApi.reopen(reportId, comments || 'Reopened for updated verification.');
    },
    onSuccess: async () => {
      setActionError(null);
      setReviewReport(null);
      setComments('');
      setActionSuccess('Governance decision recorded.');
      await refreshQueue();
    },
    onError: (err: any) => {
      setActionError(err?.response?.data?.detail || err?.message || 'Action failed.');
    },
  });

  const addCommentMutation = useMutation({
    mutationFn: () => handoverApi.addComment(reviewReport!.id, newComment.trim()),
    onSuccess: async () => {
      setNewComment('');
      await queryClient.invalidateQueries({ queryKey: ['reportComments', reviewReport?.id] });
    },
  });

  const clearFlagMutation = useMutation({
    mutationFn: (ev: EvidenceItem) =>
      evidenceApi.updateStatus(ev.id, {
        verification_status: 'VERIFIED',
        verification_notes: 'Cleared by reviewer in Review Centre',
      }),
    onSuccess: async () => {
      setActionSuccess('Evidence claim verified.');
      await refreshQueue();
    },
  });

  const reverifyEvidenceMutation = useMutation({
    mutationFn: (evId: number) => evidenceApi.reverify(evId),
    onSuccess: async () => {
      await refreshQueue();
    },
  });

  const resolveConflictMutation = useMutation({
    mutationFn: () =>
      conflictApi.resolve(resolvingConflict!.id, {
        resolution_notes: conflictNotes.trim(),
      }),
    onSuccess: async () => {
      setResolvingConflict(null);
      setConflictNotes('');
      setActionSuccess('Conflict resolved.');
      await refreshQueue();
    },
  });

  const handleDownloadPdf = async (reportId: number) => {
    try {
      const blob = await handoverApi.downloadPdf(reportId);
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Handover_Report_${reportId}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err: any) {
      setActionError(err?.response?.data?.detail || 'Failed to download PDF.');
    }
  };

  const data = reviewsQuery.data || {
    pending: [],
    approved: [],
    rejected: [],
    flagged_evidence: [],
    open_conflicts: [],
    total_reviews: 0,
  };
  const flaggedList = data.flagged_evidence || [];
  const openConflicts = data.open_conflicts || [];
  const canSignOff = user?.role === 'ADMIN' || user?.role === 'PROJECT_MANAGER';

  const currentReports =
    activeTab === 'pending'
      ? data.pending
      : activeTab === 'approved'
      ? data.approved
      : activeTab === 'rejected'
      ? data.rejected
      : [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-xl font-bold text-slate-900 tracking-tight">Review Centre & Governance</h1>
        <p className="text-xs text-slate-600 mt-0.5">
          Unified governance queue across handover approvals, flagged evidence audits, and contradiction resolutions.
        </p>
      </div>

      {actionError && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-rose-800 text-xs flex items-center justify-between">
          <span>{actionError}</span>
          <button type="button" onClick={() => setActionError(null)} className="font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {actionSuccess && (
        <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-emerald-800 text-xs flex items-center justify-between">
          <span>{actionSuccess}</span>
          <button type="button" onClick={() => setActionSuccess(null)} className="font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {/* Multi-Queue Tabs */}
      <div className="flex flex-wrap border-b border-slate-200 text-xs font-semibold">
        <button
          type="button"
          onClick={() => setActiveTab('pending')}
          className={`pb-3 px-4 flex items-center gap-2 border-b-2 transition-colors ${
            activeTab === 'pending' ? 'border-amber-500 text-amber-800' : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <Clock className="w-4 h-4 text-amber-600" />
          Pending Approvals ({data.pending.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('flagged')}
          className={`pb-3 px-4 flex items-center gap-2 border-b-2 transition-colors ${
            activeTab === 'flagged' ? 'border-rose-500 text-rose-800' : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <Flag className="w-4 h-4 text-rose-600" />
          Flagged Evidence ({flaggedList.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('conflicts')}
          className={`pb-3 px-4 flex items-center gap-2 border-b-2 transition-colors ${
            activeTab === 'conflicts' ? 'border-orange-500 text-orange-800' : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <ShieldAlert className="w-4 h-4 text-orange-600" />
          Open Conflicts ({openConflicts.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('approved')}
          className={`pb-3 px-4 flex items-center gap-2 border-b-2 transition-colors ${
            activeTab === 'approved' ? 'border-emerald-500 text-emerald-800' : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <CheckCircle2 className="w-4 h-4 text-emerald-600" />
          Approved Reports ({data.approved.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('rejected')}
          className={`pb-3 px-4 flex items-center gap-2 border-b-2 transition-colors ${
            activeTab === 'rejected' ? 'border-rose-500 text-rose-800' : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <XCircle className="w-4 h-4 text-rose-600" />
          Returned / Rejected ({data.rejected.length})
        </button>
      </div>

      {/* Queue Contents */}
      {reviewsQuery.isLoading ? (
        <SkeletonCardGrid count={3} />
      ) : reviewsQuery.isError ? (
        <div className="p-8 text-center bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-800">
          Failed to fetch review queue.{' '}
          <button type="button" onClick={() => reviewsQuery.refetch()} className="underline font-semibold ml-1">
            Retry
          </button>
        </div>
      ) : activeTab === 'flagged' ? (
        flaggedList.length === 0 ? (
          <EmptyState
            icon={Flag}
            title="No flagged evidence claims"
            description="Claims flagged for verification or source discrepancy appear here for audit."
          />
        ) : (
          <div className="space-y-3">
            {flaggedList.map((ev) => (
              <div key={ev.id} className="bg-white p-5 rounded-xl border border-rose-200 shadow-xs space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-slate-900">{ev.claim_text}</div>
                    <div className="text-[11px] text-slate-600 mt-0.5">
                      Source: {ev.document_name} {ev.flagged_reason ? `\u2022 Reason: ${ev.flagged_reason}` : ''}
                    </div>
                  </div>
                  <Badge variant={ev.verification_status.toLowerCase() as any}>{ev.verification_status}</Badge>
                </div>
                <div className="p-2.5 bg-slate-50 border border-slate-200 rounded text-[11px] font-mono text-slate-700">
                  "{ev.source_snippet}"
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => reverifyEvidenceMutation.mutate(ev.id)}
                    className="px-3 py-1 text-xs font-semibold bg-slate-100 hover:bg-slate-200 text-slate-800 rounded-lg"
                  >
                    Reverify Chunk
                  </button>
                  {canSignOff && (
                    <button
                      type="button"
                      onClick={() => clearFlagMutation.mutate(ev)}
                      className="px-3 py-1 text-xs font-semibold bg-emerald-700 hover:bg-emerald-600 text-white rounded-lg"
                    >
                      Approve & Verify
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )
      ) : activeTab === 'conflicts' ? (
        openConflicts.length === 0 ? (
          <EmptyState
            icon={ShieldAlert}
            title="No open documentation vs code contradictions"
            description="Unresolved conflicts from Contradiction Radar appear here."
          />
        ) : (
          <div className="space-y-3">
            {openConflicts.map((c) => (
              <div key={c.id} className="bg-white p-5 rounded-xl border border-amber-200 shadow-xs space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-bold text-slate-900">{c.title}</h3>
                  <Badge variant="needs_review">{c.conflict_type}</Badge>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-[11px]">
                  <div className="p-2.5 bg-slate-50 border border-slate-200 rounded">
                    <div className="font-bold text-slate-700">Claim A ({c.source_a})</div>
                    <p className="text-slate-600 mt-0.5">{c.statement_a}</p>
                  </div>
                  <div className="p-2.5 bg-rose-50 border border-rose-200 rounded">
                    <div className="font-bold text-rose-800">Evidence B ({c.source_b})</div>
                    <p className="text-rose-900 mt-0.5">{c.statement_b}</p>
                  </div>
                </div>
                {canSignOff && (
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={() => {
                        setResolvingConflict(c);
                        setConflictNotes('');
                      }}
                      className="px-3 py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg"
                    >
                      Resolve Conflict
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )
      ) : currentReports.length === 0 ? (
        <EmptyState
          icon={FileCheck2}
          title={`No ${activeTab} handover reports`}
          description="Reports submitted by project teams appear here for governance review."
        />
      ) : (
        <div className="space-y-3">
          {currentReports.map((r) => (
            <div
              key={r.id}
              className="bg-white p-5 rounded-xl border border-slate-200 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4"
            >
              <div>
                <div className="flex items-center gap-2 mb-1">
                  <h3 className="text-sm font-bold text-slate-900">{r.title}</h3>
                  <Badge variant={r.status as any}>{r.status.toUpperCase()}</Badge>
                  <span className="text-[10px] text-slate-500 font-mono">v{r.version}</span>
                </div>
                <div className="text-xs text-slate-600 flex flex-wrap items-center gap-3">
                  <span>
                    Project: <strong className="text-slate-800">{r.project_name}</strong>
                  </span>
                  <span>{'\u2022'}</span>
                  <span>Submitted by: {r.creator_name}</span>
                  <span>{'\u2022'}</span>
                  <span>Date: {new Date(r.created_at).toLocaleDateString()}</span>
                </div>
                {r.reviews && r.reviews.length > 0 && (
                  <div className="mt-2.5 p-2 bg-slate-50 rounded-lg border border-slate-200 text-[11px] text-slate-700">
                    <span className="font-semibold text-slate-900">
                      Last Review ({r.reviews[0].reviewer_name}):
                    </span>{' '}
                    "{r.reviews[0].comments || r.reviews[0].action}"
                  </div>
                )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleDownloadPdf(r.id)}
                  className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-800 rounded-lg text-xs font-semibold flex items-center gap-1.5"
                >
                  <Download className="w-3.5 h-3.5" /> PDF
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setActionError(null);
                    setReviewReport(r);
                  }}
                  className="px-3.5 py-1.5 bg-teal-50 hover:bg-teal-100 text-teal-800 border border-teal-200 rounded-lg text-xs font-semibold flex items-center gap-1.5"
                >
                  <Eye className="w-3.5 h-3.5" /> Audit & Decide
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Review Report Modal */}
      <Modal
        isOpen={!!reviewReport}
        onClose={() => {
          setReviewReport(null);
          setComments('');
          setActionError(null);
        }}
        title={`Audit Handover Dossier: ${reviewReport?.title || ''}`}
        maxWidth="2xl"
      >
        {reviewReport && (
          <div className="space-y-4 text-xs">
            {actionError && (
              <div className="p-2.5 bg-rose-50 border border-rose-200 text-rose-800 rounded-lg">{actionError}</div>
            )}

            <div className="p-3 bg-slate-50 rounded-lg border border-slate-200 grid grid-cols-2 gap-2 text-slate-700">
              <div>
                <span className="font-semibold text-slate-900">Project:</span> {reviewReport.project_name}
              </div>
              <div>
                <span className="font-semibold text-slate-900">Version:</span> v{reviewReport.version}
              </div>
              <div>
                <span className="font-semibold text-slate-900">Author:</span> {reviewReport.creator_name}
              </div>
              <div>
                <span className="font-semibold text-slate-900">Status:</span> {reviewReport.status}
              </div>
            </div>

            <div className="max-h-56 overflow-y-auto space-y-2.5 border border-slate-200 rounded-lg p-3 bg-white">
              {Object.entries(reviewReport.report_content || {})
                .filter(([key, val]) => key !== 'metadata' && typeof val === 'object' && val !== null)
                .map(([key, sec]: [string, any]) => (
                  <div key={key} className="pb-2 border-b border-slate-100 last:border-b-0">
                    <div className="font-bold text-slate-900">{sec.title || key}</div>
                    {sec.purpose && <p className="text-slate-600 mt-0.5">{sec.purpose}</p>}
                    {sec.stack_summary && <p className="text-slate-600 mt-0.5 font-mono text-[11px]">{sec.stack_summary}</p>}
                    {Array.isArray(sec.items) && (
                      <div className="text-slate-600 mt-0.5">
                        {sec.items.length} structured item(s)
                      </div>
                    )}
                  </div>
                ))}
            </div>

            {/* Thread Comments */}
            <div className="border-t border-slate-200 pt-3 space-y-2">
              <div className="font-bold text-slate-800 flex items-center gap-1">
                <MessageSquare className="w-3.5 h-3.5 text-teal-700" />
                Discussion Thread ({(reportCommentsQuery.data || []).length})
              </div>
              <div className="space-y-1.5 max-h-32 overflow-y-auto">
                {(reportCommentsQuery.data || []).map((c: any) => (
                  <div key={c.id} className="p-2 bg-slate-50 border border-slate-200 rounded text-[11px]">
                    <span className="font-semibold text-slate-900">{c.author_name}:</span> {c.comment}
                  </div>
                ))}
              </div>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={newComment}
                  onChange={(e) => setNewComment(e.target.value)}
                  placeholder="Post reviewer discussion note..."
                  className="flex-1 px-2.5 py-1.5 border border-slate-300 rounded-lg"
                />
                <button
                  type="button"
                  disabled={!newComment.trim() || addCommentMutation.isPending}
                  onClick={() => addCommentMutation.mutate()}
                  className="px-3 py-1.5 bg-slate-900 text-white rounded-lg font-semibold disabled:opacity-50"
                >
                  Post
                </button>
              </div>
            </div>

            {canSignOff ? (
              <>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Governance Decision Comments
                  </label>
                  <textarea
                    rows={2}
                    value={comments}
                    onChange={(e) => setComments(e.target.value)}
                    placeholder="Specify sign-off verification remarks or changes requested..."
                    className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
                  />
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
                  <button
                    type="button"
                    onClick={() => handleDownloadPdf(reviewReport.id)}
                    className="px-3 py-1.5 text-xs text-slate-700 hover:text-slate-950 flex items-center gap-1"
                  >
                    <Download className="w-3.5 h-3.5" /> Inspect PDF Export
                  </button>
                  <div className="flex flex-wrap items-center gap-2">
                    {reviewReport.status === 'pending_review' ? (
                      <>
                        <button
                          type="button"
                          disabled={reportDecisionMutation.isPending}
                          onClick={() => reportDecisionMutation.mutate({ mode: 'request_changes', reportId: reviewReport.id })}
                          className="px-3 py-1.5 bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 rounded-lg font-semibold"
                        >
                          Request Changes
                        </button>
                        <button
                          type="button"
                          disabled={reportDecisionMutation.isPending}
                          onClick={() => reportDecisionMutation.mutate({ mode: 'reject', reportId: reviewReport.id })}
                          className="px-3 py-1.5 bg-rose-50 hover:bg-rose-100 text-rose-800 border border-rose-200 rounded-lg font-semibold"
                        >
                          Reject
                        </button>
                        <button
                          type="button"
                          disabled={reportDecisionMutation.isPending}
                          onClick={() => reportDecisionMutation.mutate({ mode: 'approve', reportId: reviewReport.id })}
                          className="px-4 py-1.5 bg-emerald-700 hover:bg-emerald-600 text-white rounded-lg font-semibold flex items-center gap-1"
                        >
                          <Check className="w-3.5 h-3.5" /> Approve
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        disabled={reportDecisionMutation.isPending}
                        onClick={() => reportDecisionMutation.mutate({ mode: 'reopen', reportId: reviewReport.id })}
                        className="px-4 py-1.5 bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 rounded-lg font-semibold"
                      >
                        Reopen for Review
                      </button>
                    )}
                  </div>
                </div>
              </>
            ) : (
              <div className="p-2.5 bg-slate-50 border border-slate-200 rounded text-slate-600">
                Sign-off approval/rejection is restricted to Project Managers and Admins.
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* Quick Conflict Resolve Modal */}
      <Modal
        isOpen={!!resolvingConflict}
        onClose={() => setResolvingConflict(null)}
        title={`Resolve Conflict: ${resolvingConflict?.title || ''}`}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            resolveConflictMutation.mutate();
          }}
          className="space-y-3"
        >
          <textarea
            rows={3}
            required
            value={conflictNotes}
            onChange={(e) => setConflictNotes(e.target.value)}
            placeholder="Record verification notes explaining truth..."
            className="w-full p-2.5 text-xs border border-slate-300 rounded-lg"
          />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setResolvingConflict(null)} className="px-3 py-1.5 text-xs text-slate-600">
              Cancel
            </button>
            <button type="submit" disabled={resolveConflictMutation.isPending} className="px-4 py-1.5 bg-teal-700 text-white text-xs font-semibold rounded-lg">
              Submit Resolution
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
