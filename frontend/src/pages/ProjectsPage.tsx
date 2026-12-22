import React, { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  FolderGit2,
  Plus,
  Search,
  Filter,
  Trash2,
  Edit,
  Archive,
  ArchiveRestore,
  FileText,
  CheckCircle2,
  AlertTriangle,
  GitBranch,
  Users,
} from 'lucide-react';
import { projectApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope, removeProjectFromCache } from '../lib/queryClient';
import { Project } from '../types';
import { Badge } from '../components/common/Badge';
import { Modal } from '../components/common/Modal';
import { EmptyState } from '../components/common/EmptyState';
import { SkeletonCardGrid } from '../components/common/Skeleton';

export const ProjectsPage: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { refreshProjects, setSelectedProjectId, selectedProjectId } = useProject();

  const [search, setSearch] = useState(() => searchParams.get('q') || '');
  const [statusFilter, setStatusFilter] = useState('all');

  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingProject, setEditingProject] = useState<Project | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [projStatus, setProjStatus] = useState('active');
  const [githubUrl, setGithubUrl] = useState('');
  const [githubBranch, setGithubBranch] = useState('main');
  const [githubToken, setGithubToken] = useState('');
  const [autoSync, setAutoSync] = useState(true);
  const [modalError, setModalError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [deleteTarget, setDeleteTarget] = useState<Project | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [pageNotice, setPageNotice] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);

  const {
    data: projects = [],
    isLoading,
    error,
    refetch,
  } = useQuery({
    queryKey: queryKeys.projects,
    queryFn: projectApi.list,
    staleTime: 120_000,
  });

  useEffect(() => {
    const qParam = searchParams.get('q');
    if (qParam !== null && qParam !== search) {
      setSearch(qParam);
    }
    if (searchParams.get('new') === '1') {
      handleOpenCreate();
      const next = new URLSearchParams(searchParams);
      next.delete('new');
      setSearchParams(next, { replace: true });
    }
  }, [searchParams]);

  const parsedRepoHint = (() => {
    const raw = githubUrl.trim();
    if (!raw) return null;
    const cleaned = raw.replace(/^https?:\/\/(www\.)?github\.com\//i, '').replace(/\.git$/i, '').replace(/^\/+|\/+$/g, '');
    const parts = cleaned.split('/');
    if (parts.length >= 2 && parts[0] && parts[1]) {
      return `${parts[0]}/${parts[1]}`;
    }
    return null;
  })();

  const handleOpenCreate = () => {
    setEditingProject(null);
    setName('');
    setDescription('');
    setProjStatus('active');
    setGithubUrl('');
    setGithubBranch('main');
    setGithubToken('');
    setAutoSync(true);
    setModalError(null);
    setIsModalOpen(true);
  };

  const handleOpenEdit = (p: Project, e: React.MouseEvent) => {
    e.stopPropagation();
    setEditingProject(p);
    setName(p.name);
    setDescription(p.description || '');
    setProjStatus(p.status);
    setModalError(null);
    setIsModalOpen(true);
  };

  const handleArchiveToggle = async (p: Project, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      setPageError(null);
      if (p.status === 'archived') {
        await projectApi.unarchive(p.id);
        setPageNotice(`Restored '${p.name}' to active workspaces.`);
      } else {
        await projectApi.archive(p.id);
        setPageNotice(`Archived '${p.name}'.`);
      }
      await refreshProjects();
      invalidateProjectScope(p.id);
    } catch (err: any) {
      setPageError(err?.response?.data?.detail || 'Failed to update archive state.');
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget || deleting) return;
    const targetId = deleteTarget.id;
    const targetName = deleteTarget.name;
    const wasSelected = selectedProjectId === targetId;
    try {
      setDeleting(true);
      setDeleteError(null);
      setPageError(null);
      await projectApi.delete(targetId);
      setDeleteTarget(null);
      removeProjectFromCache(targetId);
      const updated = await refreshProjects();
      if (wasSelected) {
        setSelectedProjectId(updated[0]?.id ?? null);
      }
      setPageNotice(`Deleted project '${targetName}'.`);
    } catch (err: any) {
      const msg = err?.response?.data?.detail || 'Failed to delete project. Please retry.';
      setDeleteError(msg);
      setPageError(msg);
    } finally {
      setDeleting(false);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setModalError('Project name is required.');
      return;
    }
    if (!editingProject && githubUrl.trim() && !parsedRepoHint) {
      setModalError('Enter a valid GitHub URL or owner/repo format (e.g. https://github.com/owner/repo).');
      return;
    }

    try {
      setSubmitting(true);
      setModalError(null);
      if (editingProject) {
        await projectApi.update(editingProject.id, {
          name: name.trim(),
          description: description.trim() || undefined,
          status: projStatus,
        });
        await refreshProjects();
        invalidateProjectScope(editingProject.id);
        setIsModalOpen(false);
        setPageNotice(`Updated project '${name.trim()}'.`);
      } else {
        const created = await projectApi.create({
          name: name.trim(),
          description: description.trim() || undefined,
          status: projStatus,
          github_repo_url: githubUrl.trim() || undefined,
          github_branch: githubBranch.trim() || 'main',
          github_token: githubToken.trim() || undefined,
          auto_sync: Boolean(githubUrl.trim() && autoSync),
        });
        await refreshProjects();
        setSelectedProjectId(created.id);
        invalidateProjectScope(created.id);
        setIsModalOpen(false);
        if (created.sync_job_id) {
          setPageNotice(`Created '${created.name}' and queued background GitHub analysis (Job #${created.sync_job_id}).`);
        } else {
          setPageNotice(`Created project '${created.name}'.`);
        }
        navigate(`/projects/${created.id}`);
      }
    } catch (err: any) {
      setModalError(err?.response?.data?.detail || 'Failed to save project.');
    } finally {
      setSubmitting(false);
    }
  };

  const filteredProjects = projects.filter((p) => {
    const q = search.trim().toLowerCase();
    const matchesSearch =
      !q ||
      p.name.toLowerCase().includes(q) ||
      (p.description && p.description.toLowerCase().includes(q));
    const matchesStatus = statusFilter === 'all' || p.status === statusFilter;
    return matchesSearch && matchesStatus;
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight">Project Workspaces</h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Create projects with optional GitHub auto-ingestion, manage lifecycles, and inspect continuity architecture.
          </p>
        </div>
        <button
          type="button"
          onClick={handleOpenCreate}
          className="px-3.5 py-2 text-xs font-semibold text-white bg-slate-900 hover:bg-slate-800 rounded-lg shadow-xs flex items-center gap-1.5 transition-colors self-start"
        >
          <Plus className="w-3.5 h-3.5" />
          Create Project
        </button>
      </div>

      {pageNotice && (
        <div className="p-3 bg-teal-50 border border-teal-200 rounded-xl text-xs text-teal-900 flex items-center justify-between">
          <span>{pageNotice}</span>
          <button type="button" onClick={() => setPageNotice(null)} className="font-bold text-teal-700 hover:text-teal-950">✕</button>
        </div>
      )}

      {pageError && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-800 flex items-center justify-between">
          <span>{pageError}</span>
          <button type="button" onClick={() => setPageError(null)} className="font-bold text-rose-700">✕</button>
        </div>
      )}

      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            placeholder="Search projects by title or description..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-4 py-2 text-xs bg-white border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500/30 text-slate-900"
          />
        </div>
        <div className="flex items-center gap-2">
          <Filter className="w-4 h-4 text-slate-500" />
          <select
            aria-label="Filter projects by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-3 py-2 text-xs bg-white border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500/30 text-slate-800"
          >
            <option value="all">All Statuses</option>
            <option value="active">Active</option>
            <option value="completed">Completed</option>
            <option value="archived">Archived</option>
          </select>
        </div>
      </div>

      {isLoading ? (
        <SkeletonCardGrid count={6} />
      ) : error ? (
        <EmptyState
          icon={AlertTriangle}
          title="Could not load projects"
          description="Failed to fetch projects from the server."
          actionText="Retry"
          onAction={() => void refetch()}
        />
      ) : projects.length === 0 ? (
        <EmptyState
          icon={FolderGit2}
          title="No projects created yet"
          description="Create your first project workspace and connect a GitHub repository or upload institutional documentation."
          actionText="Create Project"
          onAction={handleOpenCreate}
        />
      ) : filteredProjects.length === 0 ? (
        <EmptyState
          icon={FolderGit2}
          title="No projects match your current filters"
          description="Clear or adjust your search query or status filter."
          actionText="Reset Filters"
          onAction={() => {
            setSearch('');
            setStatusFilter('all');
          }}
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredProjects.map((p) => (
            <div
              key={p.id}
              onClick={() => {
                setSelectedProjectId(p.id);
                navigate(`/projects/${p.id}`);
              }}
              className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs hover:shadow-md hover:border-teal-500/60 cursor-pointer transition-all flex flex-col justify-between group"
            >
              <div>
                <div className="flex items-start justify-between gap-2 mb-2">
                  <h3 className="text-sm font-semibold text-slate-900 group-hover:text-teal-700 transition-colors">
                    {p.name}
                  </h3>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {p.is_demo && <Badge variant="needs_review">DEMO</Badge>}
                    <Badge variant={p.status === 'active' ? 'active' : p.status === 'completed' ? 'completed' : 'default'}>
                      {p.status}
                    </Badge>
                  </div>
                </div>
                <p className="text-xs text-slate-600 line-clamp-2 leading-relaxed mb-4">
                  {p.description || 'No project description provided.'}
                </p>
              </div>

              <div className="pt-3 border-t border-slate-100 flex items-center justify-between text-xs text-slate-600">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="flex items-center gap-1" title="Documents">
                    <FileText className="w-3.5 h-3.5 text-slate-400" />
                    {p.document_count}
                  </span>
                  <span className="flex items-center gap-1" title="Contributors">
                    <Users className="w-3.5 h-3.5 text-slate-400" />
                    {p.employee_count ?? 0}
                  </span>
                  <span className="flex items-center gap-1" title="Connected Repositories">
                    <GitBranch className="w-3.5 h-3.5 text-slate-400" />
                    {p.source_count ?? 0}
                  </span>
                  <span className="flex items-center gap-1" title="Tasks">
                    <CheckCircle2 className="w-3.5 h-3.5 text-slate-400" />
                    {p.task_count}
                  </span>
                  <span className="flex items-center gap-1" title="Risks">
                    <AlertTriangle className="w-3.5 h-3.5 text-slate-400" />
                    {p.risk_count}
                  </span>
                </div>
                <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                  <button
                    type="button"
                    onClick={(e) => handleOpenEdit(p, e)}
                    className="p-1.5 text-slate-500 hover:text-slate-800 rounded hover:bg-slate-100"
                    title="Edit project"
                    aria-label="Edit project"
                  >
                    <Edit className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={(e) => handleArchiveToggle(p, e)}
                    className="p-1.5 text-slate-500 hover:text-amber-700 rounded hover:bg-slate-100"
                    title={p.status === 'archived' ? 'Restore project' : 'Archive project'}
                    aria-label={p.status === 'archived' ? 'Restore project' : 'Archive project'}
                  >
                    {p.status === 'archived' ? <ArchiveRestore className="w-3.5 h-3.5" /> : <Archive className="w-3.5 h-3.5" />}
                  </button>
                  <button
                    type="button"
                    disabled={deleting}
                    onClick={(e) => {
                      e.stopPropagation();
                      setDeleteError(null);
                      setDeleteTarget(p);
                    }}
                    className="p-1.5 text-slate-500 hover:text-rose-700 rounded hover:bg-slate-100 disabled:opacity-50"
                    title="Delete project"
                    aria-label="Delete project"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        title={editingProject ? 'Edit Project Details' : 'Create New Project Workspace'}
      >
        <form onSubmit={handleSave} className="space-y-4">
          {modalError && (
            <div className="p-2.5 bg-rose-50 border border-rose-200 rounded-lg text-xs text-rose-800">
              {modalError}
            </div>
          )}
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Project Name *</label>
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Smart Review Analyzer"
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500/40"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Description</label>
            <textarea
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Describe the scope, architecture, or handover objective..."
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500/40"
            />
          </div>

          {!editingProject && (
            <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-800 flex items-center gap-1.5">
                  <GitBranch className="w-3.5 h-3.5 text-teal-700" />
                  Optional GitHub Repository Auto-Sync
                </span>
                {parsedRepoHint && (
                  <span className="text-[11px] font-mono text-teal-700 bg-teal-50 px-2 py-0.5 rounded border border-teal-200">
                    {parsedRepoHint}
                  </span>
                )}
              </div>
              <input
                type="text"
                value={githubUrl}
                onChange={(e) => setGithubUrl(e.target.value)}
                placeholder="https://github.com/owner/repository"
                className="w-full px-3 py-2 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500/40"
              />
              {githubUrl.trim() && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-[11px] font-medium text-slate-600 mb-1">Branch</label>
                    <input
                      type="text"
                      value={githubBranch}
                      onChange={(e) => setGithubBranch(e.target.value)}
                      placeholder="main"
                      className="w-full px-2.5 py-1.5 text-xs bg-white border border-slate-300 rounded-lg"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-slate-600 mb-1">Optional PAT Fallback</label>
                    <input
                      type="password"
                      value={githubToken}
                      onChange={(e) => setGithubToken(e.target.value)}
                      placeholder="Not needed if GitHub App connected"
                      className="w-full px-2.5 py-1.5 text-xs bg-white border border-slate-300 rounded-lg"
                    />
                  </div>
                  <label className="sm:col-span-2 flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={autoSync}
                      onChange={(e) => setAutoSync(e.target.checked)}
                      className="rounded border-slate-300 text-teal-700 focus:ring-teal-600"
                    />
                    Synchronize repository & build Knowledge Graph in background immediately
                  </label>
                </div>
              )}
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Status</label>
            <select
              value={projStatus}
              onChange={(e) => setProjStatus(e.target.value)}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500/40"
            >
              <option value="active">Active</option>
              <option value="completed">Completed</option>
              <option value="archived">Archived</option>
            </select>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setIsModalOpen(false)}
              className="px-3.5 py-1.5 text-xs text-slate-700 hover:bg-slate-100 rounded-lg transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="px-4 py-1.5 text-xs font-semibold text-white bg-slate-900 hover:bg-slate-800 rounded-lg transition-colors disabled:opacity-50"
            >
              {submitting ? 'Saving...' : editingProject ? 'Update Project' : 'Create Project'}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        isOpen={!!deleteTarget}
        onClose={() => {
          if (!deleting) {
            setDeleteTarget(null);
            setDeleteError(null);
          }
        }}
        title="Confirm Project Deletion"
        maxWidth="sm"
      >
        <div className="space-y-4">
          {deleteError && (
            <div role="alert" className="p-2.5 bg-rose-50 border border-rose-200 rounded-lg text-xs text-rose-800">
              {deleteError}
            </div>
          )}
          <p className="text-xs text-slate-700 leading-relaxed">
            Delete <strong>{deleteTarget?.name}</strong> and permanently remove its documents, vector index, tasks, and handover packages?
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={deleting}
              onClick={() => {
                setDeleteTarget(null);
                setDeleteError(null);
              }}
              className="px-3.5 py-1.5 text-xs font-medium text-slate-700 bg-slate-100 hover:bg-slate-200 rounded-lg disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={deleting}
              onClick={handleConfirmDelete}
              className="px-4 py-1.5 text-xs font-semibold text-white bg-rose-700 hover:bg-rose-800 rounded-lg disabled:opacity-50"
            >
              {deleting ? 'Deleting...' : 'Delete Permanently'}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
};
