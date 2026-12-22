import React, { useState, useEffect } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ShieldAlert,
  Sparkles,
  UserPlus,
  Edit3,
  Ban,
  Columns,
  RotateCcw,
} from 'lucide-react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { conflictApi, teamApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import { Modal } from '../components/common/Modal';
import { SkeletonCardGrid } from '../components/common/Skeleton';
import { ConflictItem } from '../types';

export const ConflictsPage: React.FC = () => {
  const { projects, selectedProjectId, setSelectedProjectId } = useProject();
  const queryClient = useQueryClient();

  const [filterStatus, setFilterStatus] = useState<'all' | 'open' | 'resolved' | 'dismissed'>('all');
  const [conflictError, setConflictError] = useState<string | null>(null);
  const [conflictSuccess, setConflictSuccess] = useState<string | null>(null);

  // Modals
  const [resolvingConflict, setResolvingConflict] = useState<ConflictItem | null>(null);
  const [resolutionNotes, setResolutionNotes] = useState('');

  const [dismissingConflict, setDismissingConflict] = useState<ConflictItem | null>(null);
  const [dismissReason, setDismissReason] = useState('');

  const [editingConflict, setEditingConflict] = useState<ConflictItem | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editStatementA, setEditStatementA] = useState('');
  const [editStatementB, setEditStatementB] = useState('');

  const [comparingConflict, setComparingConflict] = useState<ConflictItem | null>(null);

  useEffect(() => {
    setConflictError(null);
    setConflictSuccess(null);
    setResolvingConflict(null);
    setDismissingConflict(null);
    setEditingConflict(null);
    setComparingConflict(null);
  }, [selectedProjectId]);

  const conflictsQuery = useQuery({
    queryKey: queryKeys.conflicts(selectedProjectId),
    queryFn: () => conflictApi.listByProject(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const membersQuery = useQuery({
    queryKey: queryKeys.teamMembers(selectedProjectId),
    queryFn: () => teamApi.listMembers(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const refreshConflicts = async () => {
    if (!selectedProjectId) return;
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.conflicts(selectedProjectId) }),
      invalidateProjectScope(queryClient, selectedProjectId),
    ]);
  };

  const scanMutation = useMutation({
    mutationFn: () => conflictApi.scan(selectedProjectId!),
    onSuccess: async (updated) => {
      setConflictError(null);
      setConflictSuccess(`Scanned project documents & repository history: ${updated.length} conflict(s) tracked.`);
      await refreshConflicts();
    },
    onError: (err: any) => {
      setConflictError(err?.response?.data?.detail || 'Failed to scan project artifacts for conflicts.');
    },
  });

  const resolveMutation = useMutation({
    mutationFn: () =>
      conflictApi.resolve(resolvingConflict!.id, {
        resolution_notes: resolutionNotes.trim(),
      }),
    onSuccess: async () => {
      setResolvingConflict(null);
      setResolutionNotes('');
      setConflictSuccess('Contradiction marked resolved.');
      await refreshConflicts();
    },
    onError: (err: any) => {
      setConflictError(err?.response?.data?.detail || 'Failed to resolve conflict.');
    },
  });

  const dismissMutation = useMutation({
    mutationFn: () => conflictApi.dismiss(dismissingConflict!.id, dismissReason.trim()),
    onSuccess: async () => {
      setDismissingConflict(null);
      setDismissReason('');
      setConflictSuccess('Contradiction dismissed.');
      await refreshConflicts();
    },
    onError: (err: any) => {
      setConflictError(err?.response?.data?.detail || 'Failed to dismiss conflict.');
    },
  });

  const updateMutation = useMutation({
    mutationFn: () =>
      conflictApi.update(editingConflict!.id, {
        title: editTitle.trim(),
        statement_a: editStatementA.trim(),
        statement_b: editStatementB.trim(),
      }),
    onSuccess: async () => {
      setEditingConflict(null);
      setConflictSuccess('Conflict record updated.');
      await refreshConflicts();
    },
    onError: (err: any) => {
      setConflictError(err?.response?.data?.detail || 'Failed to update conflict.');
    },
  });

  const assignMutation = useMutation({
    mutationFn: ({ id, userId }: { id: number; userId: number | null }) => conflictApi.assign(id, userId),
    onSuccess: async () => {
      await refreshConflicts();
    },
    onError: (err: any) => {
      setConflictError(err?.response?.data?.detail || 'Failed to assign reviewer.');
    },
  });

  const reopenMutation = useMutation({
    mutationFn: (id: number) => conflictApi.reopen(id),
    onSuccess: async () => {
      await refreshConflicts();
    },
    onError: (err: any) => {
      setConflictError(err?.response?.data?.detail || 'Failed to reopen conflict.');
    },
  });

  const conflicts = conflictsQuery.data || [];
  const members = membersQuery.data || [];

  const filtered = conflicts.filter((c) => {
    if (filterStatus === 'open') return c.resolution_status === 'open' || c.resolution_status === 'investigating';
    if (filterStatus === 'resolved') return c.resolution_status === 'resolved';
    if (filterStatus === 'dismissed') return c.resolution_status === 'dismissed';
    return true;
  });

  const openCount = conflicts.filter((c) => c.resolution_status === 'open' || c.resolution_status === 'investigating').length;
  const resolvedCount = conflicts.filter((c) => c.resolution_status === 'resolved').length;
  const dismissedCount = conflicts.filter((c) => c.resolution_status === 'dismissed').length;

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-rose-50 text-rose-700 border border-rose-200">
              Contradiction Intelligence
            </span>
            <span className="text-xs text-slate-600 font-mono">Documentation vs Code Integrity</span>
          </div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight mt-1 flex items-center gap-2">
            <ShieldAlert className="w-7 h-7 text-rose-600" />
            Artifact & Code Contradiction Radar
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Detects when PRD documents, tickets, or status updates conflict with commit history and code reality.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <select
            aria-label="Select project"
            value={selectedProjectId || ''}
            onChange={(e) => setSelectedProjectId(Number(e.target.value))}
            className="bg-white text-slate-800 text-xs font-semibold px-3 py-2 rounded-lg border border-slate-300"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => scanMutation.mutate()}
            disabled={!selectedProjectId || scanMutation.isPending}
            className="px-3.5 py-2 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold rounded-lg flex items-center gap-1.5 disabled:opacity-50"
          >
            <Sparkles className={`w-3.5 h-3.5 text-teal-400 ${scanMutation.isPending ? 'animate-spin' : ''}`} />
            {scanMutation.isPending ? 'Scanning...' : 'Scan Artifacts'}
          </button>
        </div>
      </div>

      {conflictError && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-rose-800 text-xs flex items-center justify-between">
          <span>{conflictError}</span>
          <button type="button" onClick={() => setConflictError(null)} className="font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {conflictSuccess && (
        <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-emerald-800 text-xs flex items-center justify-between">
          <span>{conflictSuccess}</span>
          <button type="button" onClick={() => setConflictSuccess(null)} className="font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {/* Summary Metrics */}
      <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
        <div className="bg-slate-900 border border-slate-800 rounded-2xl p-4 flex items-center justify-between">
          <div>
            <div className="text-[10px] text-slate-400 uppercase font-bold">Total Contradictions</div>
            <div className="text-xl font-bold text-white mt-1">{conflicts.length}</div>
          </div>
          <AlertTriangle className="w-6 h-6 text-slate-500" />
        </div>
        <div className="bg-slate-900 border border-slate-800 rounded-2xl p-4 flex items-center justify-between">
          <div>
            <div className="text-[10px] text-amber-400 uppercase font-bold">Open Conflicts</div>
            <div className="text-xl font-bold text-amber-300 mt-1">{openCount}</div>
          </div>
          <div className="w-3 h-3 rounded-full bg-amber-400" />
        </div>
        <div className="bg-slate-900 border border-slate-800 rounded-2xl p-4 flex items-center justify-between">
          <div>
            <div className="text-[10px] text-emerald-400 uppercase font-bold">Resolved by Lead</div>
            <div className="text-xl font-bold text-emerald-300 mt-1">{resolvedCount}</div>
          </div>
          <CheckCircle2 className="w-6 h-6 text-emerald-500/60" />
        </div>
        <div className="bg-slate-900 border border-slate-800 rounded-2xl p-4 flex items-center justify-between">
          <div>
            <div className="text-[10px] text-slate-400 uppercase font-bold">Dismissed</div>
            <div className="text-xl font-bold text-slate-300 mt-1">{dismissedCount}</div>
          </div>
          <Ban className="w-6 h-6 text-slate-600" />
        </div>
      </div>

      {/* Filter Tabs */}
      <div className="flex flex-wrap items-center gap-2 bg-slate-900 rounded-xl p-1.5 border border-slate-800 w-fit">
        {(['all', 'open', 'resolved', 'dismissed'] as const).map((st) => (
          <button
            type="button"
            key={st}
            onClick={() => setFilterStatus(st)}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all capitalize ${
              filterStatus === st ? 'bg-teal-700 text-white shadow-xs' : 'text-slate-300 hover:text-white hover:bg-slate-800'
            }`}
          >
            {st} ({st === 'all' ? conflicts.length : st === 'open' ? openCount : st === 'resolved' ? resolvedCount : dismissedCount})
          </button>
        ))}
      </div>

      {/* Conflicts List */}
      <div className="space-y-4">
        {conflictsQuery.isLoading ? (
          <SkeletonCardGrid count={3} />
        ) : conflictsQuery.isError ? (
          <div className="p-8 text-center bg-rose-50 border border-rose-200 rounded-2xl text-xs text-rose-800">
            Failed to load project conflicts.{' '}
            <button type="button" onClick={() => conflictsQuery.refetch()} className="underline font-semibold ml-1">
              Retry
            </button>
          </div>
        ) : filtered.length === 0 ? (
          <div className="p-8 text-center text-slate-400 bg-slate-900 border border-slate-800 rounded-2xl">
            <CheckCircle2 className="w-8 h-8 text-emerald-400 mx-auto mb-2 opacity-60" />
            <p className="text-xs">No contradictions found for the selected filter.</p>
          </div>
        ) : (
          filtered.map((c) => (
            <div key={c.id} className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4 shadow-xs">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span
                    className={`text-[10px] font-bold px-2 py-0.5 rounded-full uppercase ${
                      c.resolution_status === 'resolved'
                        ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                        : c.resolution_status === 'dismissed'
                        ? 'bg-slate-700 text-slate-300 border border-slate-600'
                        : 'bg-rose-500/20 text-rose-300 border border-rose-500/30'
                    }`}
                  >
                    {c.resolution_status}
                  </span>
                  <h3 className="text-sm font-bold text-white">{c.title}</h3>
                </div>
                <div className="flex items-center gap-2">
                  {c.assigned_to_name && (
                    <span className="text-[10px] text-teal-300 bg-teal-950/50 border border-teal-800/50 px-2 py-0.5 rounded">
                      Assigned: {c.assigned_to_name}
                    </span>
                  )}
                  <span className="text-[10px] font-mono text-slate-300 bg-slate-800 px-2 py-0.5 rounded">
                    Type: {c.conflict_type}
                  </span>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="bg-slate-950/70 p-3.5 rounded-xl border border-slate-800/80 space-y-2">
                  <div className="flex items-center justify-between text-[10px] font-bold text-slate-400 uppercase">
                    <span>Claim A (Document / Ticket)</span>
                    <span className="text-teal-400 font-mono truncate max-w-[160px]">{c.source_a}</span>
                  </div>
                  <p className="text-xs text-slate-200 leading-relaxed font-medium">"{c.statement_a}"</p>
                </div>

                <div className="bg-rose-950/20 p-3.5 rounded-xl border border-rose-900/30 space-y-2">
                  <div className="flex items-center justify-between text-[10px] font-bold text-rose-400 uppercase">
                    <span>Contradicting Evidence (Code / Git)</span>
                    <span className="text-rose-300 font-mono truncate max-w-[160px]">{c.source_b}</span>
                  </div>
                  <p className="text-xs text-rose-100 leading-relaxed font-medium">"{c.statement_b}"</p>
                </div>
              </div>

              {c.resolution_status === 'resolved' || c.resolution_status === 'dismissed' ? (
                <div className="p-3 bg-emerald-950/20 border border-emerald-800/30 rounded-xl text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-emerald-400 font-bold text-[10px] uppercase">
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      {c.resolution_status === 'dismissed' ? 'Dismissed' : `Resolved by ${c.resolved_by || 'Technical Lead'}`}
                    </div>
                    <button
                      type="button"
                      onClick={() => reopenMutation.mutate(c.id)}
                      className="text-[11px] font-semibold text-amber-300 hover:text-amber-200 inline-flex items-center gap-1"
                    >
                      <RotateCcw className="w-3 h-3" /> Reopen
                    </button>
                  </div>
                  <p className="text-slate-300 text-xs mt-1">{c.resolution_notes || c.dismissal_reason}</p>
                </div>
              ) : (
                <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-800">
                  <div className="flex items-center gap-2">
                    <label className="text-[11px] text-slate-400 inline-flex items-center gap-1">
                      <UserPlus className="w-3.5 h-3.5 text-teal-400" />
                      Owner:
                    </label>
                    <select
                      aria-label={`Assign conflict ${c.title}`}
                      value={c.assigned_to_user_id || ''}
                      onChange={(e) =>
                        assignMutation.mutate({
                          id: c.id,
                          userId: e.target.value ? Number(e.target.value) : null,
                        })
                      }
                      className="bg-slate-800 text-slate-200 text-xs px-2 py-1 rounded-lg border border-slate-700"
                    >
                      <option value="">Unassigned</option>
                      {members.map((m) => (
                        <option key={m.user_id} value={m.user_id}>
                          {m.name} ({m.role})
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setComparingConflict(c)}
                      className="px-2.5 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium rounded-lg border border-slate-700 inline-flex items-center gap-1"
                    >
                      <Columns className="w-3.5 h-3.5" /> Inspect Diff
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setEditingConflict(c);
                        setEditTitle(c.title);
                        setEditStatementA(c.statement_a);
                        setEditStatementB(c.statement_b);
                      }}
                      className="px-2.5 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium rounded-lg border border-slate-700 inline-flex items-center gap-1"
                    >
                      <Edit3 className="w-3.5 h-3.5" /> Edit
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setDismissingConflict(c);
                        setDismissReason('');
                      }}
                      className="px-2.5 py-1.5 bg-slate-800 hover:bg-rose-950/60 text-rose-300 text-xs font-medium rounded-lg border border-slate-700 inline-flex items-center gap-1"
                    >
                      <Ban className="w-3.5 h-3.5" /> Dismiss
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setResolvingConflict(c);
                        setResolutionNotes('');
                      }}
                      className="px-3.5 py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg transition-colors"
                    >
                      Resolve Contradiction
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {/* Resolution Modal */}
      <Modal
        isOpen={!!resolvingConflict}
        onClose={() => setResolvingConflict(null)}
        title="Resolve Contradiction"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            resolveMutation.mutate();
          }}
          className="space-y-4"
        >
          <p className="text-xs text-slate-600">
            Provide authoritative technical justification clarifying truth between <strong>{resolvingConflict?.source_a}</strong> and{' '}
            <strong>{resolvingConflict?.source_b}</strong>.
          </p>
          <textarea
            value={resolutionNotes}
            onChange={(e) => setResolutionNotes(e.target.value)}
            placeholder="e.g. Verified code reality in repository commits and updated linked documentation."
            rows={4}
            required
            className="w-full text-xs p-3 rounded-lg border border-slate-300 focus:outline-none focus:border-teal-500"
          />
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setResolvingConflict(null)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={resolveMutation.isPending}
              className="px-4 py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg"
            >
              {resolveMutation.isPending ? 'Recording...' : 'Submit Resolution'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Dismiss Modal */}
      <Modal
        isOpen={!!dismissingConflict}
        onClose={() => setDismissingConflict(null)}
        title="Dismiss Contradiction"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            dismissMutation.mutate();
          }}
          className="space-y-4"
        >
          <p className="text-xs text-slate-600">
            Record why <strong>{dismissingConflict?.title}</strong> is not a real discrepancy or is superseded.
          </p>
          <textarea
            value={dismissReason}
            onChange={(e) => setDismissReason(e.target.value)}
            placeholder="e.g. Legacy spec intentionally deprecated prior to Q4 cutover."
            rows={3}
            required
            className="w-full text-xs p-3 rounded-lg border border-slate-300 focus:outline-none focus:border-teal-500"
          />
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setDismissingConflict(null)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={dismissMutation.isPending}
              className="px-4 py-1.5 bg-rose-700 hover:bg-rose-800 text-white text-xs font-semibold rounded-lg"
            >
              Dismiss Conflict
            </button>
          </div>
        </form>
      </Modal>

      {/* Edit Conflict Modal */}
      <Modal
        isOpen={!!editingConflict}
        onClose={() => setEditingConflict(null)}
        title="Edit Conflict Details"
        maxWidth="xl"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            updateMutation.mutate();
          }}
          className="space-y-3"
        >
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Title</label>
            <input
              type="text"
              required
              value={editTitle}
              onChange={(e) => setEditTitle(e.target.value)}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Claim A ({editingConflict?.source_a})</label>
            <textarea
              rows={2}
              required
              value={editStatementA}
              onChange={(e) => setEditStatementA(e.target.value)}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Claim B ({editingConflict?.source_b})</label>
            <textarea
              rows={2}
              required
              value={editStatementB}
              onChange={(e) => setEditStatementB(e.target.value)}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setEditingConflict(null)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={updateMutation.isPending}
              className="px-4 py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg"
            >
              Save Update
            </button>
          </div>
        </form>
      </Modal>

      {/* Side-by-Side Comparison Modal */}
      <Modal
        isOpen={!!comparingConflict}
        onClose={() => setComparingConflict(null)}
        title={`Contradiction Comparison: ${comparingConflict?.title || ''}`}
        maxWidth="2xl"
      >
        {comparingConflict && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
              <div className="font-bold text-slate-700 uppercase text-[10px]">
                Claim A ({comparingConflict.source_a})
              </div>
              <p className="text-slate-800 leading-relaxed whitespace-pre-wrap">{comparingConflict.statement_a}</p>
            </div>
            <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 space-y-2">
              <div className="font-bold text-rose-800 uppercase text-[10px]">
                Evidence B ({comparingConflict.source_b})
              </div>
              <p className="text-rose-950 leading-relaxed whitespace-pre-wrap">{comparingConflict.statement_b}</p>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};
