import React, { useState, useEffect } from 'react';
import {
  Search,
  Filter,
  FileText,
  RefreshCw,
  Flag,
  ExternalLink,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { evidenceApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import { EvidenceItem } from '../types';
import { Badge } from '../components/common/Badge';
import { Modal } from '../components/common/Modal';
import { SkeletonTable } from '../components/common/Skeleton';

export const EvidencePassportPage: React.FC = () => {
  const { projects, selectedProjectId, setSelectedProjectId, loadingProjects } = useProject();
  const queryClient = useQueryClient();

  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [flaggedOnly, setFlaggedOnly] = useState(false);
  const [verifyNotice, setVerifyNotice] = useState<string | null>(null);
  const [errorNotice, setErrorNotice] = useState<string | null>(null);

  // Inspection & correction modal
  const [selectedItem, setSelectedItem] = useState<EvidenceItem | null>(null);
  const [editStatus, setEditStatus] = useState<string>('VERIFIED');
  const [editQuality, setEditQuality] = useState<string>('Direct Citation');
  const [editClaimText, setEditClaimText] = useState('');
  const [editNotes, setEditNotes] = useState('');

  // Flag modal
  const [flagTarget, setFlagTarget] = useState<EvidenceItem | null>(null);
  const [flagReason, setFlagReason] = useState('');

  useEffect(() => {
    setSelectedItem(null);
    setFlagTarget(null);
    setVerifyNotice(null);
    setErrorNotice(null);
  }, [selectedProjectId]);

  const evidenceQuery = useQuery({
    queryKey: queryKeys.evidence(selectedProjectId, { statusFilter, flaggedOnly }),
    queryFn: () =>
      evidenceApi.list(selectedProjectId!, {
        status_filter: statusFilter !== 'all' ? statusFilter : undefined,
        flagged_only: flaggedOnly || undefined,
      }),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const refreshAll = async () => {
    if (!selectedProjectId) return;
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['evidence', selectedProjectId] }),
      invalidateProjectScope(queryClient, selectedProjectId),
    ]);
  };

  const verifyStalenessMutation = useMutation({
    mutationFn: () => evidenceApi.verifyProject(selectedProjectId!),
    onSuccess: async (r) => {
      setErrorNotice(null);
      setVerifyNotice(
        `Checked ${r.total_checked} claim(s): ${r.verified} verified, ${r.stale_or_needs_review} stale or needing review.`
      );
      await refreshAll();
    },
    onError: (e: any) => {
      setErrorNotice(e?.response?.data?.detail || 'Evidence staleness check failed.');
    },
  });

  const reverifyOneMutation = useMutation({
    mutationFn: (id: number) => evidenceApi.reverify(id),
    onSuccess: async (updated) => {
      setVerifyNotice(`Reverified claim #${updated.id}: status is now ${updated.verification_status}.`);
      setSelectedItem(updated);
      await refreshAll();
    },
    onError: (e: any) => {
      setErrorNotice(e?.response?.data?.detail || 'Failed to reverify claim.');
    },
  });

  const saveAuditMutation = useMutation({
    mutationFn: () =>
      evidenceApi.updateStatus(selectedItem!.id, {
        verification_status: editStatus,
        quality_label: editQuality,
        claim_text: editClaimText.trim() || undefined,
        verification_notes: editNotes.trim() || undefined,
      }),
    onSuccess: async () => {
      setSelectedItem(null);
      setVerifyNotice('Audit decision saved.');
      await refreshAll();
    },
    onError: (e: any) => {
      setErrorNotice(e?.response?.data?.detail || 'Failed to save verification decision.');
    },
  });

  const flagMutation = useMutation({
    mutationFn: () => evidenceApi.flag(flagTarget!.id, flagReason.trim()),
    onSuccess: async () => {
      setFlagTarget(null);
      setFlagReason('');
      setVerifyNotice('Claim flagged for Manager Review.');
      await refreshAll();
    },
    onError: (e: any) => {
      setErrorNotice(e?.response?.data?.detail || 'Failed to flag claim.');
    },
  });

  const handleOpenInspect = (item: EvidenceItem) => {
    setSelectedItem(item);
    setEditStatus(item.verification_status);
    setEditQuality(item.quality_label);
    setEditClaimText(item.claim_text);
    setEditNotes(item.verification_notes || '');
  };

  const evidenceList = evidenceQuery.data || [];
  const filteredItems = evidenceList.filter((item) => {
    if (!search.trim()) return true;
    const q = search.toLowerCase();
    return (
      item.claim_text.toLowerCase().includes(q) ||
      item.source_snippet.toLowerCase().includes(q) ||
      item.document_name.toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight">Evidence Passport</h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Grounded epistemic verification linking every AI claim to its source text snippet.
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
              onClick={() => verifyStalenessMutation.mutate()}
              disabled={!selectedProjectId || verifyStalenessMutation.isPending}
              className="px-3 py-1.5 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold rounded-lg disabled:opacity-50 inline-flex items-center gap-1.5"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${verifyStalenessMutation.isPending ? 'animate-spin' : ''}`} />
              {verifyStalenessMutation.isPending ? 'Checking...' : 'Check Staleness'}
            </button>
          </div>
        )}
      </div>

      {verifyNotice && (
        <div className="p-3 bg-teal-50 border border-teal-200 text-teal-800 rounded-xl text-xs flex items-center justify-between">
          <span>{verifyNotice}</span>
          <button type="button" onClick={() => setVerifyNotice(null)} className="font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {errorNotice && (
        <div className="p-3 bg-rose-50 border border-rose-200 text-rose-800 rounded-xl text-xs flex items-center justify-between">
          <span>{errorNotice}</span>
          <button type="button" onClick={() => setErrorNotice(null)} className="font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {/* Search & Filter Bar */}
      <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            placeholder="Search claims, quotes, or document sources..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-4 py-2 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500"
          />
        </div>
        <div className="flex items-center gap-2">
          <Filter className="w-4 h-4 text-slate-500" />
          <select
            aria-label="Filter verification status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-3 py-2 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500 text-slate-700"
          >
            <option value="all">All Verification Statuses</option>
            <option value="VERIFIED">Verified (Direct Source)</option>
            <option value="NEEDS_REVIEW">Needs Review</option>
            <option value="CONFLICTING">Conflicting Discrepancy</option>
            <option value="UNVERIFIED">Unverified Claim</option>
          </select>
          <label className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-700 bg-white border border-slate-300 px-3 py-2 rounded-lg cursor-pointer">
            <input
              type="checkbox"
              checked={flaggedOnly}
              onChange={(e) => setFlaggedOnly(e.target.checked)}
              className="rounded border-slate-300 text-rose-600"
            />
            Flagged Only
          </label>
        </div>
      </div>

      {/* Evidence Table */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-xs">
        <div className="px-5 py-3.5 border-b border-slate-100 flex items-center justify-between">
          <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
            Claim Traceability Ledger ({filteredItems.length})
          </h3>
          <span className="text-[11px] text-slate-600 font-medium">
            {evidenceList.filter((i) => i.verification_status === 'VERIFIED').length} Verified / {evidenceList.length} Total
          </span>
        </div>

        {evidenceQuery.isLoading || loadingProjects ? (
          <div className="p-4">
            <SkeletonTable rows={6} />
          </div>
        ) : evidenceQuery.isError ? (
          <div className="p-8 text-center text-xs text-rose-700">
            Failed to load evidence ledger.{' '}
            <button type="button" onClick={() => evidenceQuery.refetch()} className="underline font-semibold ml-1">
              Retry
            </button>
          </div>
        ) : filteredItems.length === 0 ? (
          <div className="text-center py-12 text-xs text-slate-600">
            No claims match your filter. Run AI analysis or adjust search term.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs min-w-[760px]">
              <thead className="bg-slate-50 text-slate-600 font-medium border-b border-slate-100">
                <tr>
                  <th className="px-5 py-3">Extracted Claim Description</th>
                  <th className="px-4 py-3">Supporting Source</th>
                  <th className="px-4 py-3">Direct Grounded Quote Snippet</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Quality</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredItems.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-50/50">
                    <td className="px-5 py-3.5 font-semibold text-slate-900 max-w-xs">
                      <div className="flex items-start gap-1.5">
                        {item.flagged && (
                          <span title={item.flagged_reason || 'Flagged'} className="shrink-0 mt-0.5 inline-flex">
                            <Flag className="w-3.5 h-3.5 text-rose-600" />
                          </span>
                        )}
                        <span>{item.claim_text}</span>
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-slate-600 whitespace-nowrap">
                      <div className="flex items-center gap-1.5 font-medium">
                        <FileText className="w-3.5 h-3.5 text-slate-500" />
                        <span>{item.document_name}</span>
                      </div>
                      <div className="text-[10px] text-slate-500 font-mono">Page {item.page_number || 1}</div>
                    </td>
                    <td className="px-4 py-3.5 text-slate-700 max-w-md font-mono text-[11px]">
                      <div className="line-clamp-2 bg-slate-50 p-1.5 rounded border border-slate-200 italic">
                        "{item.source_snippet}"
                      </div>
                    </td>
                    <td className="px-4 py-3.5 whitespace-nowrap">
                      <Badge variant={item.verification_status.toLowerCase() as any}>
                        {item.verification_status.replace('_', ' ')}
                      </Badge>
                    </td>
                    <td className="px-4 py-3.5 whitespace-nowrap">
                      <span className="text-[11px] font-medium text-slate-700 bg-slate-100 px-2 py-0.5 rounded">
                        {item.quality_label}
                      </span>
                    </td>
                    <td className="px-4 py-3.5 text-right whitespace-nowrap space-x-1.5">
                      <button
                        type="button"
                        onClick={() => reverifyOneMutation.mutate(item.id)}
                        disabled={reverifyOneMutation.isPending}
                        className="px-2 py-1 text-xs font-medium text-slate-700 bg-slate-100 hover:bg-slate-200 rounded border border-slate-200"
                        title="Reverify against source chunks"
                      >
                        Reverify
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setFlagTarget(item);
                          setFlagReason('');
                        }}
                        className="px-2 py-1 text-xs font-medium text-rose-700 bg-rose-50 hover:bg-rose-100 rounded border border-rose-200"
                        title="Flag inaccurate claim"
                      >
                        Flag
                      </button>
                      <button
                        type="button"
                        onClick={() => handleOpenInspect(item)}
                        className="px-2.5 py-1 text-xs font-semibold text-teal-800 bg-teal-50 hover:bg-teal-100 rounded border border-teal-200"
                      >
                        Audit
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Inspection & Human Audit Modal */}
      <Modal
        isOpen={!!selectedItem}
        onClose={() => setSelectedItem(null)}
        title="Evidence Passport — Source Audit & Verification"
        maxWidth="xl"
      >
        {selectedItem && (
          <div className="space-y-4 text-xs">
            <div>
              <label className="text-[10px] font-bold text-slate-600 uppercase tracking-wider">
                Claim Under Review (Editable Correction)
              </label>
              <textarea
                rows={2}
                value={editClaimText}
                onChange={(e) => setEditClaimText(e.target.value)}
                className="w-full mt-1 p-2.5 border border-slate-300 rounded-lg text-xs text-slate-900"
              />
            </div>

            <div className="grid grid-cols-2 gap-3 p-3 bg-slate-50 rounded-lg border border-slate-200">
              <div>
                <span className="text-[10px] text-slate-500">Document Source:</span>
                <div className="font-semibold text-slate-800 flex items-center gap-2">
                  <span>{selectedItem.document_name}</span>
                  <Link
                    to={`/documents?projectId=${selectedProjectId || ''}`}
                    className="text-teal-700 hover:underline inline-flex items-center gap-0.5 text-[11px]"
                  >
                    Open Vault <ExternalLink className="w-3 h-3" />
                  </Link>
                </div>
              </div>
              <div>
                <span className="text-[10px] text-slate-500">Page Reference:</span>
                <div className="font-semibold text-slate-800">Page {selectedItem.page_number || 1}</div>
              </div>
            </div>

            <div>
              <span className="text-[10px] font-bold text-slate-600 uppercase tracking-wider">
                Direct Source Citation Snippet
              </span>
              <div className="p-3 bg-slate-950 text-slate-200 rounded-lg border border-slate-800 font-mono text-xs leading-relaxed mt-1">
                "{selectedItem.source_snippet}"
              </div>
            </div>

            <div className="pt-2 border-t border-slate-100 grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Human Verification Status</label>
                <select
                  value={editStatus}
                  onChange={(e) => setEditStatus(e.target.value)}
                  className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg text-xs"
                >
                  <option value="VERIFIED">VERIFIED</option>
                  <option value="NEEDS_REVIEW">NEEDS_REVIEW</option>
                  <option value="CONFLICTING">CONFLICTING</option>
                  <option value="UNVERIFIED">UNVERIFIED</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Evidence Quality Label</label>
                <select
                  value={editQuality}
                  onChange={(e) => setEditQuality(e.target.value)}
                  className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg text-xs"
                >
                  <option value="Direct Citation">Direct Citation</option>
                  <option value="Inferred">Inferred</option>
                  <option value="Conflicting">Conflicting</option>
                  <option value="Insufficient Context">Insufficient Context</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Verification Notes</label>
              <input
                type="text"
                value={editNotes}
                onChange={(e) => setEditNotes(e.target.value)}
                placeholder="Optional audit remarks..."
                className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg text-xs"
              />
            </div>

            <div className="flex items-center justify-between gap-2 pt-2">
              <button
                type="button"
                disabled={reverifyOneMutation.isPending}
                onClick={() => reverifyOneMutation.mutate(selectedItem.id)}
                className="px-3 py-1.5 bg-teal-50 hover:bg-teal-100 text-teal-800 border border-teal-200 font-semibold rounded-lg"
              >
                {reverifyOneMutation.isPending ? 'Checking...' : 'Reverify Now'}
              </button>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setSelectedItem(null)}
                  className="px-3 py-1.5 text-slate-600 hover:bg-slate-100 rounded-lg"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => saveAuditMutation.mutate()}
                  disabled={saveAuditMutation.isPending}
                  className="px-4 py-1.5 bg-slate-900 hover:bg-slate-800 text-white font-semibold rounded-lg shadow-xs disabled:opacity-50"
                >
                  {saveAuditMutation.isPending ? 'Updating...' : 'Save Audit Decision'}
                </button>
              </div>
            </div>
          </div>
        )}
      </Modal>

      {/* Flag Claim Modal */}
      <Modal
        isOpen={!!flagTarget}
        onClose={() => setFlagTarget(null)}
        title="Flag Claim for Review"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            flagMutation.mutate();
          }}
          className="space-y-4"
        >
          <p className="text-xs text-slate-600">
            Flag <strong>{flagTarget?.claim_text}</strong> for Manager / Reviewer attention.
          </p>
          <textarea
            rows={3}
            required
            value={flagReason}
            onChange={(e) => setFlagReason(e.target.value)}
            placeholder="Describe what appears inaccurate, outdated, or unsupported..."
            className="w-full p-2.5 text-xs border border-slate-300 rounded-lg"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setFlagTarget(null)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={flagMutation.isPending}
              className="px-4 py-1.5 bg-rose-700 hover:bg-rose-800 text-white text-xs font-semibold rounded-lg"
            >
              Submit Flag
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
