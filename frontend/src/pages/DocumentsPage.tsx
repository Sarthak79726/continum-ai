import React, { useState, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  FileText,
  Upload,
  Trash2,
  Eye,
  FolderGit2,
  Download,
  RefreshCw,
  Search,
  Filter,
  AlertTriangle,
  Tag,
} from 'lucide-react';
import { documentApi, employeeApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import { ProjectDocument, DocumentChunk } from '../types';
import { Badge } from '../components/common/Badge';
import { Modal } from '../components/common/Modal';
import { EmptyState } from '../components/common/EmptyState';
import { SkeletonTable } from '../components/common/Skeleton';

const CATEGORIES = ['general', 'architecture', 'api_spec', 'meeting_notes', 'runbook', 'deployment', 'requirements'];

export const DocumentsPage: React.FC = () => {
  const navigate = useNavigate();
  const { projects, selectedProjectId, setSelectedProjectId, loadingProjects } = useProject();

  const fileInputRef = useRef<HTMLInputElement>(null);
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');

  const [uploadCategory, setUploadCategory] = useState('general');
  const [uploadContributorId, setUploadContributorId] = useState<string>('');
  const [uploading, setUploading] = useState(false);
  const [uploadPct, setUploadPct] = useState<number>(0);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [reindexingId, setReindexingId] = useState<number | null>(null);

  const [inspectDoc, setInspectDoc] = useState<ProjectDocument | null>(null);
  const [inspectTab, setInspectTab] = useState<'preview' | 'chunks'>('preview');
  const [previewText, setPreviewText] = useState('');
  const [docChunks, setDocChunks] = useState<DocumentChunk[]>([]);
  const [loadingInspector, setLoadingInspector] = useState(false);

  const [deleteTarget, setDeleteTarget] = useState<ProjectDocument | null>(null);
  const [deleting, setDeleting] = useState(false);

  const {
    data: documents = [],
    isLoading,
    error,
    refetch,
  } = useQuery({
    queryKey: queryKeys.documents(selectedProjectId),
    queryFn: () => documentApi.list(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const { data: employees = [] } = useQuery({
    queryKey: queryKeys.employees(selectedProjectId),
    queryFn: () => employeeApi.listByProject(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const handleFilesSelected = async (files: FileList | null) => {
    if (!selectedProjectId || !files || files.length === 0) return;
    setUploading(true);
    setUploadPct(0);
    setActionError(null);
    setActionNotice(null);

    const formData = new FormData();
    for (let i = 0; i < files.length; i++) {
      formData.append('files', files[i]);
    }
    formData.append('category', uploadCategory);
    if (uploadContributorId) {
      formData.append('contributor_id', uploadContributorId);
    }

    try {
      const res = await documentApi.upload(selectedProjectId, formData, setUploadPct);
      invalidateProjectScope(selectedProjectId);
      await refetch();
      if (fileInputRef.current) fileInputRef.current.value = '';
      const failedCount = res.filter((d) => d.processing_status === 'failed').length;
      if (failedCount > 0) {
        setActionError(`${failedCount} file(s) uploaded but failed extraction/indexing. Inspect or retry Reindex.`);
      } else {
        setActionNotice(`Indexed ${res.length} document(s) into semantic vector search.`);
      }
    } catch (err: any) {
      setActionError(err?.response?.data?.detail || 'Failed to upload files.');
    } finally {
      setUploading(false);
    }
  };

  const handleReindex = async (doc: ProjectDocument) => {
    if (!selectedProjectId) return;
    try {
      setReindexingId(doc.id);
      setActionError(null);
      const updated = await documentApi.reindex(doc.id);
      invalidateProjectScope(selectedProjectId);
      await refetch();
      if (updated.processing_status === 'failed') {
        setActionError(updated.error_message || `Reindex failed for ${doc.filename}.`);
      } else {
        setActionNotice(`Reindexed '${doc.filename}' (${updated.chunk_count} chunks).`);
      }
    } catch (err: any) {
      setActionError(err?.response?.data?.detail || 'Reindex failed.');
    } finally {
      setReindexingId(null);
    }
  };

  const handleCategoryChange = async (doc: ProjectDocument, newCat: string) => {
    if (!selectedProjectId) return;
    try {
      await documentApi.updateMetadata(doc.id, { category: newCat });
      invalidateProjectScope(selectedProjectId);
      await refetch();
    } catch (err: any) {
      setActionError(err?.response?.data?.detail || 'Failed to update category.');
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget || !selectedProjectId) return;
    try {
      setDeleting(true);
      await documentApi.delete(deleteTarget.id);
      setDeleteTarget(null);
      invalidateProjectScope(selectedProjectId);
      await refetch();
      setActionNotice(`Removed '${deleteTarget.filename}'.`);
    } catch (err: any) {
      setActionError(err?.response?.data?.detail || 'Failed to delete document.');
    } finally {
      setDeleting(false);
    }
  };

  const handleOpenInspect = async (doc: ProjectDocument) => {
    setInspectDoc(doc);
    setInspectTab('preview');
    setLoadingInspector(true);
    setPreviewText(doc.preview_text || '');
    setDocChunks([]);
    try {
      const [prev, chunks] = await Promise.all([
        documentApi.preview(doc.id).catch(() => null),
        documentApi.getChunks(doc.id).catch(() => []),
      ]);
      if (prev?.preview_text) setPreviewText(prev.preview_text);
      setDocChunks(chunks);
    } finally {
      setLoadingInspector(false);
    }
  };

  const handleDownload = async (doc: ProjectDocument) => {
    try {
      const blob = await documentApi.download(doc.id);
      const url = window.URL.createObjectURL(new Blob([blob]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', doc.filename);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (err: any) {
      setActionError(err?.response?.data?.detail || 'Failed to download document.');
    }
  };

  const filteredDocs = documents.filter((d) => {
    const q = search.trim().toLowerCase();
    const matchesQ =
      !q ||
      d.filename.toLowerCase().includes(q) ||
      (d.preview_text || '').toLowerCase().includes(q);
    const matchesCat = categoryFilter === 'all' || (d.category || 'general') === categoryFilter;
    const matchesStatus = statusFilter === 'all' || d.processing_status === statusFilter;
    return matchesQ && matchesCat && matchesStatus;
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight">Documents Vault</h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Upload, preview, categorize, search, and reindex PDF, DOCX, TXT, Markdown, and CSV institutional artifacts.
          </p>
        </div>

        {projects.length > 0 && (
          <div className="flex items-center gap-2">
            <span className="text-xs font-medium text-slate-700">Active Workspace:</span>
            <select
              aria-label="Active workspace"
              value={selectedProjectId || ''}
              onChange={(e) => setSelectedProjectId(Number(e.target.value))}
              className="px-3 py-1.5 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500/30 font-semibold text-slate-900"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} {p.is_demo ? '(DEMO)' : ''}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {actionNotice && (
        <div className="p-3 bg-teal-50 border border-teal-200 rounded-xl text-xs text-teal-900 flex items-center justify-between">
          <span>{actionNotice}</span>
          <button type="button" onClick={() => setActionNotice(null)} className="font-bold text-teal-700">✕</button>
        </div>
      )}

      {actionError && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-800 flex items-center justify-between">
          <span>{actionError}</span>
          <button type="button" onClick={() => setActionError(null)} className="font-bold text-rose-700">✕</button>
        </div>
      )}

      {projects.length === 0 && !loadingProjects ? (
        <EmptyState
          icon={FolderGit2}
          title="No projects available"
          description="Create a project first before uploading source documentation."
          actionText="Create Project"
          onAction={() => navigate('/projects?new=1')}
        />
      ) : (
        <>
          <div
            onDragOver={(e) => {
              e.preventDefault();
              e.stopPropagation();
            }}
            onDrop={(e) => {
              e.preventDefault();
              e.stopPropagation();
              handleFilesSelected(e.dataTransfer?.files || null);
            }}
            className="bg-white p-5 rounded-xl border-2 border-dashed border-slate-300 hover:border-teal-600 transition-colors shadow-xs space-y-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-3 text-xs border-b border-slate-100 pb-3">
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-1.5 text-slate-700 font-medium">
                  <Tag className="w-3.5 h-3.5 text-teal-700" />
                  Category:
                  <select
                    value={uploadCategory}
                    onChange={(e) => setUploadCategory(e.target.value)}
                    className="px-2 py-1 bg-slate-50 border border-slate-200 rounded text-xs text-slate-800"
                  >
                    {CATEGORIES.map((c) => (
                      <option key={c} value={c}>{c.replace(/_/g, ' ')}</option>
                    ))}
                  </select>
                </label>
                {employees.length > 0 && (
                  <label className="flex items-center gap-1.5 text-slate-700 font-medium">
                    Contributor:
                    <select
                      value={uploadContributorId}
                      onChange={(e) => setUploadContributorId(e.target.value)}
                      className="px-2 py-1 bg-slate-50 border border-slate-200 rounded text-xs text-slate-800"
                    >
                      <option value="">Project-wide</option>
                      {employees.map((emp) => (
                        <option key={emp.id} value={emp.id}>{emp.name}</option>
                      ))}
                    </select>
                  </label>
                )}
              </div>
              <span className="text-[11px] text-slate-500">Supports PDF, DOCX, TXT, MD, CSV (max 20 MB each)</span>
            </div>

            <input
              type="file"
              ref={fileInputRef}
              multiple
              accept=".pdf,.docx,.txt,.csv,.md"
              onChange={(e) => void handleFilesSelected(e.target.files)}
              className="hidden"
              id="main-doc-upload"
            />
            <label htmlFor="main-doc-upload" className="cursor-pointer flex flex-col items-center py-2 text-center">
              <div className="w-11 h-11 rounded-full bg-teal-50 flex items-center justify-center text-teal-700 mb-2 border border-teal-100">
                <Upload className="w-5 h-5" />
              </div>
              <span className="text-xs font-semibold text-slate-900">
                Drag and drop multiple files or click to browse
              </span>
            </label>

            {uploading && (
              <div className="space-y-1.5 max-w-md mx-auto">
                <div className="text-xs text-teal-800 font-medium text-center">
                  Uploading & vector-indexing... {uploadPct}%
                </div>
                <div className="w-full h-1.5 bg-slate-100 rounded-full overflow-hidden">
                  <div className="h-full bg-teal-600 transition-all" style={{ width: `${uploadPct}%` }} />
                </div>
              </div>
            )}
          </div>

          <div className="flex flex-col sm:flex-row gap-3">
            <div className="relative flex-1">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search filenames or document preview text..."
                className="w-full pl-9 pr-4 py-2 text-xs bg-white border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500/30"
              />
            </div>
            <div className="flex items-center gap-2">
              <Filter className="w-4 h-4 text-slate-500" />
              <select
                aria-label="Filter by category"
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="px-3 py-2 text-xs bg-white border border-slate-200 rounded-lg text-slate-800"
              >
                <option value="all">All Categories</option>
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>{c.replace(/_/g, ' ')}</option>
                ))}
              </select>
              <select
                aria-label="Filter by indexing status"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="px-3 py-2 text-xs bg-white border border-slate-200 rounded-lg text-slate-800"
              >
                <option value="all">All Statuses</option>
                <option value="processed">Processed</option>
                <option value="processing">Processing</option>
                <option value="failed">Failed</option>
              </select>
            </div>
          </div>

          {isLoading || loadingProjects ? (
            <SkeletonTable rows={5} cols={6} />
          ) : error ? (
            <EmptyState
              icon={AlertTriangle}
              title="Failed to load documents"
              description="Could not retrieve document metadata for this project."
              actionText="Retry"
              onAction={() => void refetch()}
            />
          ) : filteredDocs.length === 0 ? (
            <EmptyState
              icon={FileText}
              title={documents.length === 0 ? 'No documents uploaded yet' : 'No matching documents'}
              description={
                documents.length === 0
                  ? 'Upload architecture specs, runbooks, meeting notes, or CSV backlogs above.'
                  : 'Clear search or status filters to see all documents.'
              }
              actionText={documents.length > 0 ? 'Reset Filters' : undefined}
              onAction={documents.length > 0 ? () => { setSearch(''); setCategoryFilter('all'); setStatusFilter('all'); } : undefined}
            />
          ) : (
            <div className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-xs">
              <div className="px-5 py-3.5 border-b border-slate-100 flex items-center justify-between">
                <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                  Ingested Documents ({filteredDocs.length})
                </h3>
                <span className="text-[11px] text-slate-600 font-mono">
                  {documents.filter((d) => d.processing_status === 'processed').length} Indexed
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs min-w-[720px]">
                  <thead className="bg-slate-50 text-slate-700 font-semibold border-b border-slate-200">
                    <tr>
                      <th className="px-5 py-2.5">File Name</th>
                      <th className="px-3 py-2.5">Category</th>
                      <th className="px-3 py-2.5">Ver / Format</th>
                      <th className="px-3 py-2.5">Chunks</th>
                      <th className="px-3 py-2.5">Size</th>
                      <th className="px-3 py-2.5">Status</th>
                      <th className="px-4 py-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filteredDocs.map((doc) => (
                      <tr key={doc.id} className="hover:bg-slate-50/70">
                        <td className="px-5 py-3 font-semibold text-slate-900">
                          <button
                            type="button"
                            onClick={() => void handleOpenInspect(doc)}
                            className="flex items-center gap-2 text-left hover:text-teal-700"
                          >
                            <FileText className="w-4 h-4 text-slate-500 shrink-0" />
                            <span className="truncate max-w-[230px]">{doc.filename}</span>
                          </button>
                        </td>
                        <td className="px-3 py-3">
                          <select
                            aria-label={`Category for ${doc.filename}`}
                            value={doc.category || 'general'}
                            onChange={(e) => void handleCategoryChange(doc, e.target.value)}
                            className="px-2 py-1 text-[11px] bg-slate-50 border border-slate-200 rounded text-slate-700"
                          >
                            {CATEGORIES.map((c) => (
                              <option key={c} value={c}>{c.replace(/_/g, ' ')}</option>
                            ))}
                          </select>
                        </td>
                        <td className="px-3 py-3 uppercase text-slate-600 font-mono text-[11px]">
                          v{doc.version || 1} • {doc.file_type}
                        </td>
                        <td className="px-3 py-3 text-slate-800">{doc.chunk_count}</td>
                        <td className="px-3 py-3 text-slate-600">{(doc.file_size / 1024).toFixed(1)} KB</td>
                        <td className="px-3 py-3">
                          <Badge
                            variant={
                              doc.processing_status === 'processed'
                                ? 'verified'
                                : doc.processing_status === 'failed'
                                ? 'failed'
                                : 'needs_review'
                            }
                          >
                            {doc.processing_status}
                          </Badge>
                          {doc.processing_status === 'failed' && doc.error_message && (
                            <div className="text-[11px] text-rose-700 mt-1 max-w-[200px] truncate" title={doc.error_message}>
                              {doc.error_message}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <div className="flex items-center justify-end gap-1">
                            <button
                              type="button"
                              onClick={() => void handleReindex(doc)}
                              disabled={reindexingId === doc.id}
                              className="p-1.5 text-slate-600 hover:text-teal-700 rounded hover:bg-slate-100 disabled:opacity-50"
                              title="Reindex Document"
                              aria-label="Reindex Document"
                            >
                              <RefreshCw className={`w-3.5 h-3.5 ${reindexingId === doc.id ? 'animate-spin' : ''}`} />
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleOpenInspect(doc)}
                              className="p-1.5 text-slate-600 hover:text-teal-700 rounded hover:bg-slate-100"
                              title="Preview & Inspect Chunks"
                              aria-label="Preview & Inspect Chunks"
                            >
                              <Eye className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleDownload(doc)}
                              className="p-1.5 text-slate-600 hover:text-teal-700 rounded hover:bg-slate-100"
                              title="Download Original File"
                              aria-label="Download Original File"
                            >
                              <Download className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeleteTarget(doc)}
                              className="p-1.5 text-slate-600 hover:text-rose-700 rounded hover:bg-slate-100"
                              title="Delete Document"
                              aria-label="Delete Document"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}

      <Modal
        isOpen={!!inspectDoc}
        onClose={() => setInspectDoc(null)}
        title={`Document Inspector: ${inspectDoc?.filename || ''}`}
        maxWidth="2xl"
      >
        <div className="space-y-4">
          <div className="flex items-center justify-between border-b border-slate-200 pb-2">
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setInspectTab('preview')}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${
                  inspectTab === 'preview' ? 'bg-slate-900 text-white' : 'bg-slate-100 text-slate-700'
                }`}
              >
                Document Preview
              </button>
              <button
                type="button"
                onClick={() => setInspectTab('chunks')}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${
                  inspectTab === 'chunks' ? 'bg-slate-900 text-white' : 'bg-slate-100 text-slate-700'
                }`}
              >
                Vector Chunks ({docChunks.length})
              </button>
            </div>
            {inspectDoc && (
              <button
                type="button"
                onClick={() => void handleDownload(inspectDoc)}
                className="px-3 py-1.5 text-xs font-medium text-teal-800 bg-teal-50 border border-teal-200 rounded-lg hover:bg-teal-100 flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" /> Download
              </button>
            )}
          </div>

          {loadingInspector ? (
            <div className="py-8 text-center text-xs text-slate-500 font-mono animate-pulse">
              Loading extracted document content...
            </div>
          ) : inspectTab === 'preview' ? (
            previewText ? (
              <pre className="p-4 bg-slate-50 border border-slate-200 rounded-lg text-xs font-mono text-slate-800 whitespace-pre-wrap leading-relaxed max-h-[55vh] overflow-y-auto">
                {previewText}
              </pre>
            ) : (
              <div className="py-8 text-center text-xs text-slate-500">No text preview available for this document.</div>
            )
          ) : docChunks.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">No extracted chunks stored for this document.</div>
          ) : (
            <div className="space-y-3 max-h-[55vh] overflow-y-auto">
              {docChunks.map((c) => (
                <div key={c.id} className="p-3 bg-slate-50 rounded-lg border border-slate-200 text-xs">
                  <div className="flex items-center justify-between text-[10px] text-slate-600 mb-1.5 font-mono">
                    <span>Chunk #{c.chunk_index}</span>
                    <span>Page {c.page_number || 1}</span>
                  </div>
                  <p className="text-slate-800 leading-relaxed font-mono text-[11px]">{c.extracted_text}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      </Modal>

      <Modal
        isOpen={!!deleteTarget}
        onClose={() => !deleting && setDeleteTarget(null)}
        title="Confirm Document Removal"
        maxWidth="sm"
      >
        <div className="space-y-4">
          <p className="text-xs text-slate-700 leading-relaxed">
            Delete <strong>{deleteTarget?.filename}</strong> and purge its chunks from semantic search?
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={deleting}
              onClick={() => setDeleteTarget(null)}
              className="px-3.5 py-1.5 text-xs font-medium text-slate-700 bg-slate-100 hover:bg-slate-200 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={deleting}
              onClick={handleConfirmDelete}
              className="px-4 py-1.5 text-xs font-semibold text-white bg-rose-700 hover:bg-rose-800 rounded-lg disabled:opacity-50"
            >
              {deleting ? 'Deleting...' : 'Delete'}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
};
