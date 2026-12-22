import React, { useState, useRef, useEffect } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import {
  FileText,
  Sparkles,
  Upload,
  CheckCircle2,
  Network,
  FileCheck2,
  ArrowRight,
  Plus,
  Trash2,
  Download,
  Eye,
  RefreshCw,
  GitFork,
  HelpCircle,
  Edit3,
  Archive,
  XCircle,
} from 'lucide-react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  projectApi,
  documentApi,
  aiApi,
  taskApi,
  handoverApi,
  evidenceApi,
  jobApi,
} from '../services/api';
import { queryKeys, invalidateProjectScope, removeProjectFromCache } from '../lib/queryClient';
import { useProject } from '../context/ProjectContext';
import {
  Project,
  ProjectDocument,
  TaskItem,
  EvidenceItem,
  HandoverReport,
  DocumentChunk,
} from '../types';
import { Badge } from '../components/common/Badge';
import { Modal } from '../components/common/Modal';
import { EmptyState } from '../components/common/EmptyState';
import { SkeletonDashboard } from '../components/common/Skeleton';
import { ContinuumSymbol } from '../components/common/BrandLogo';
import { KnowledgeGraphCanvas } from '../components/graph/KnowledgeGraphCanvas';

export const ProjectDetailPage: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const projectId = Number(id);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { selectedProjectId, setSelectedProjectId, refreshProjects } = useProject();

  const [activeTab, setActiveTab] = useState<
    'overview' | 'documents' | 'tasks' | 'decisions' | 'dependencies' | 'risks' | 'graph' | 'handovers'
  >('overview');

  // Keep global selector aligned when visiting /projects/:id directly
  useEffect(() => {
    if (projectId && !Number.isNaN(projectId) && selectedProjectId !== projectId) {
      setSelectedProjectId(projectId);
    }
  }, [projectId, selectedProjectId, setSelectedProjectId]);

  // Background Analysis Job state
  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [analyzeError, setAnalyzeError] = useState<string | null>(null);
  const [analyzeSuccess, setAnalyzeSuccess] = useState<string | null>(null);

  // Upload & Drag-Drop state
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadPct, setUploadPct] = useState(0);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  // Document modals
  const [inspectDoc, setInspectDoc] = useState<ProjectDocument | null>(null);
  const [docChunks, setDocChunks] = useState<DocumentChunk[]>([]);
  const [loadingChunks, setLoadingChunks] = useState(false);
  const [deleteDocTarget, setDeleteDocTarget] = useState<ProjectDocument | null>(null);

  // Task create/edit/delete modals
  const [isTaskModalOpen, setIsTaskModalOpen] = useState(false);
  const [editingTask, setEditingTask] = useState<TaskItem | null>(null);
  const [taskTitle, setTaskTitle] = useState('');
  const [taskDesc, setTaskDesc] = useState('');
  const [taskStatus, setTaskStatus] = useState<'pending' | 'in_progress' | 'completed' | 'blocked'>('pending');
  const [taskPriority, setTaskPriority] = useState<'critical' | 'high' | 'medium' | 'low'>('medium');
  const [taskOwner, setTaskOwner] = useState('');
  const [deleteTaskTarget, setDeleteTaskTarget] = useState<TaskItem | null>(null);

  // Project edit/delete modals
  const [showEditProjectModal, setShowEditProjectModal] = useState(false);
  const [editName, setEditName] = useState('');
  const [editDesc, setEditDesc] = useState('');
  const [showDeleteProjectModal, setShowDeleteProjectModal] = useState(false);

  const [generatingReport, setGeneratingReport] = useState(false);

  // Queries (core overview queries load immediately; tab lists load lazily when selected)
  const projectQuery = useQuery({
    queryKey: ['projectDetail', projectId],
    queryFn: () => projectApi.get(projectId),
    enabled: !!projectId && !Number.isNaN(projectId),
    staleTime: 120_000,
  });

  const overviewQuery = useQuery({
    queryKey: queryKeys.projectOverview(projectId),
    queryFn: () => projectApi.getOverview(projectId),
    enabled: !!projectId && !Number.isNaN(projectId),
    staleTime: 120_000,
  });

  const documentsQuery = useQuery({
    queryKey: queryKeys.documents(projectId),
    queryFn: () => documentApi.list(projectId),
    enabled: !!projectId && !Number.isNaN(projectId) && activeTab === 'documents',
    staleTime: 120_000,
  });

  const tasksQuery = useQuery({
    queryKey: queryKeys.tasks(projectId),
    queryFn: () => taskApi.list(projectId),
    enabled: !!projectId && !Number.isNaN(projectId) && activeTab === 'tasks',
    staleTime: 120_000,
  });

  const handoversQuery = useQuery({
    queryKey: queryKeys.handovers(projectId),
    queryFn: () => handoverApi.list(projectId),
    enabled: !!projectId && !Number.isNaN(projectId) && activeTab === 'handovers',
    staleTime: 120_000,
  });

  const knowledgeQuery = useQuery({
    queryKey: queryKeys.knowledge(projectId),
    queryFn: () => aiApi.getKnowledge(projectId).catch(() => ({ project_id: projectId, categories: {} })),
    enabled: !!projectId && !Number.isNaN(projectId),
    staleTime: 120_000,
  });

  // Poll active analysis job
  const activeJobQuery = useQuery({
    queryKey: ['job', activeJobId],
    queryFn: () => jobApi.get(activeJobId!),
    enabled: !!activeJobId,
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      return st === 'completed' || st === 'failed' || st === 'cancelled' ? false : 1500;
    },
  });

  useEffect(() => {
    const job = activeJobQuery.data;
    if (!job || !activeJobId) return;
    if (job.status === 'completed' || job.status === 'partial') {
      setActiveJobId(null);
      setAnalyzeSuccess('Knowledge reconstruction finished and indexed across modules.');
      invalidateProjectScope(queryClient, projectId);
      queryClient.invalidateQueries({ queryKey: queryKeys.projectOverview(projectId) });
    } else if (job.status === 'failed' || job.status === 'cancelled') {
      setActiveJobId(null);
      setAnalyzeError(job.error_message || `Analysis job ${job.status}.`);
    }
  }, [activeJobQuery.data, activeJobId]);

  const handleRunAnalysis = async () => {
    try {
      setAnalyzeError(null);
      setAnalyzeSuccess(null);
      const res = await aiApi.analyseProject(projectId, true);
      if (res.job_id) {
        setActiveJobId(res.job_id);
      } else {
        setAnalyzeSuccess('Reconstruction complete!');
        await invalidateProjectScope(queryClient, projectId);
      }
    } catch (err: any) {
      setAnalyzeError(err?.response?.data?.detail || 'Analysis failed. Ensure at least one processed document or source exists.');
    }
  };

  const uploadFilesList = async (files: FileList | File[]) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setUploadPct(0);
    setUploadError(null);
    const formData = new FormData();
    for (let i = 0; i < files.length; i++) {
      formData.append('files', files[i]);
    }
    try {
      await documentApi.upload(projectId, formData, (pct) => setUploadPct(pct));
      await invalidateProjectScope(queryClient, projectId);
      if (fileInputRef.current) fileInputRef.current.value = '';
    } catch (err: any) {
      setUploadError(err?.response?.data?.detail || 'Failed to upload files.');
    } finally {
      setUploading(false);
    }
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) uploadFilesList(e.target.files);
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      uploadFilesList(e.dataTransfer.files);
    }
  };

  const confirmDeleteDocMutation = useMutation({
    mutationFn: (docId: number) => documentApi.delete(docId),
    onSuccess: async () => {
      setDeleteDocTarget(null);
      await invalidateProjectScope(queryClient, projectId);
    },
    onError: (err: any) => {
      setUploadError(err?.response?.data?.detail || 'Failed to delete document.');
    },
  });

  const handleInspectChunks = async (doc: ProjectDocument) => {
    setInspectDoc(doc);
    setLoadingChunks(true);
    try {
      const chunks = await documentApi.getChunks(doc.id);
      setDocChunks(chunks);
    } catch {
      setDocChunks([]);
    } finally {
      setLoadingChunks(false);
    }
  };

  const handleDownloadDocument = async (doc: ProjectDocument) => {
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
      setUploadError(err?.response?.data?.detail || 'Failed to download document.');
    }
  };

  const openCreateTask = () => {
    setEditingTask(null);
    setTaskTitle('');
    setTaskDesc('');
    setTaskStatus('pending');
    setTaskPriority('medium');
    setTaskOwner('');
    setIsTaskModalOpen(true);
  };

  const openEditTask = (t: TaskItem) => {
    setEditingTask(t);
    setTaskTitle(t.title);
    setTaskDesc(t.description || '');
    setTaskStatus(t.status);
    setTaskPriority(t.priority);
    setTaskOwner(t.owner || '');
    setIsTaskModalOpen(true);
  };

  const saveTaskMutation = useMutation({
    mutationFn: async () => {
      if (editingTask) {
        return taskApi.update(editingTask.id, {
          title: taskTitle.trim(),
          description: taskDesc.trim(),
          status: taskStatus,
          priority: taskPriority,
          owner: taskOwner.trim(),
        });
      }
      return taskApi.create(projectId, {
        title: taskTitle.trim(),
        description: taskDesc.trim(),
        status: taskStatus,
        priority: taskPriority,
        owner: taskOwner.trim() || 'Unassigned',
        is_recommendation: false,
      });
    },
    onSuccess: async () => {
      setIsTaskModalOpen(false);
      await invalidateProjectScope(queryClient, projectId);
    },
  });

  const deleteTaskMutation = useMutation({
    mutationFn: (taskId: number) => taskApi.delete(taskId),
    onSuccess: async () => {
      setDeleteTaskTarget(null);
      await invalidateProjectScope(queryClient, projectId);
    },
  });

  const handleTaskStatusChange = async (taskId: number, newStatus: TaskItem['status']) => {
    try {
      await taskApi.update(taskId, { status: newStatus });
      await invalidateProjectScope(queryClient, projectId);
    } catch (err: any) {
      setAnalyzeError(err?.response?.data?.detail || 'Failed to update task status.');
    }
  };

  const handleGenerateHandover = async (mode: 'incoming_member_view' | 'pm_view') => {
    try {
      setGeneratingReport(true);
      await handoverApi.generate(projectId, {
        title: `Knowledge Handover — ${projectQuery.data?.name || 'Project'} (v${(handoversQuery.data?.length || 0) + 1})`,
        view_mode: mode,
      });
      await invalidateProjectScope(queryClient, projectId);
      setActiveTab('handovers');
    } catch (err: any) {
      setAnalyzeError(err?.response?.data?.detail || 'Failed to generate handover dossier.');
    } finally {
      setGeneratingReport(false);
    }
  };

  const handleDownloadPdf = async (reportId: number) => {
    try {
      const blob = await handoverApi.downloadPdf(reportId);
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Continuum_Handover_Project_${projectId}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err: any) {
      setAnalyzeError(err?.response?.data?.detail || 'Failed to export PDF.');
    }
  };

  const updateProjectMutation = useMutation({
    mutationFn: () => projectApi.update(projectId, { name: editName.trim(), description: editDesc.trim() }),
    onSuccess: async () => {
      setShowEditProjectModal(false);
      await queryClient.invalidateQueries({ queryKey: ['projectDetail', projectId] });
      await queryClient.invalidateQueries({ queryKey: queryKeys.projects });
    },
  });

  const archiveToggleMutation = useMutation({
    mutationFn: (currentlyArchived: boolean) =>
      currentlyArchived ? projectApi.unarchive(projectId) : projectApi.archive(projectId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['projectDetail', projectId] });
      await queryClient.invalidateQueries({ queryKey: queryKeys.projects });
    },
  });

  const deleteProjectMutation = useMutation({
    mutationFn: () => projectApi.delete(projectId),
    onSuccess: async () => {
      const wasSelected = selectedProjectId === projectId;
      removeProjectFromCache(queryClient, projectId);
      const updated = await refreshProjects();
      if (wasSelected) {
        setSelectedProjectId(updated[0]?.id ?? null);
      }
      setShowDeleteProjectModal(false);
      navigate('/projects');
    },
  });

  if (projectQuery.isLoading) {
    return <SkeletonDashboard />;
  }

  const project: Project | undefined = projectQuery.data;
  if (projectQuery.isError || !project) {
    return (
      <div className="text-center py-12 bg-white rounded-xl border border-slate-200 p-8">
        <h2 className="text-base font-semibold text-slate-900">Project Not Found or Access Restricted</h2>
        <button
          type="button"
          onClick={() => navigate('/projects')}
          className="mt-3 px-4 py-2 bg-teal-700 text-white rounded-lg text-xs font-semibold"
        >
          Return to Projects
        </button>
      </div>
    );
  }

  const documents = documentsQuery.data || [];
  const tasks = tasksQuery.data || [];
  const handovers = handoversQuery.data || [];
  const knowledgeData: Record<string, any> = knowledgeQuery.data?.categories || {};
  const overviewBundle = overviewQuery.data;
  const documentsTotalCount = documentsQuery.data?.length ?? project.document_count ?? 0;
  const tasksTotalCount = tasksQuery.data?.length ?? project.task_count ?? 0;
  const evidenceTotalCount = overviewBundle?.evidence_total ?? 0;
  const handoversTotalCount = handoversQuery.data?.length ?? overviewBundle?.handovers_count ?? 0;

  const overview = knowledgeData?.overview?.content;
  const decisions = knowledgeData?.important_decisions?.content || [];
  const risks = knowledgeData?.risks_and_blockers?.content || [];
  const dependencies = knowledgeData?.dependencies?.content || [];
  const questions = knowledgeData?.unresolved_questions?.content || [];
  const isArchived = project.status === 'archived';
  const activeJob = activeJobQuery.data;

  return (
    <div className="space-y-6">
      {/* Project Banner & Action Bar */}
      <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-xs">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2 mb-1.5">
              <h1 className="text-xl font-bold text-slate-900 tracking-tight">{project.name}</h1>
              {project.is_demo && <Badge variant="needs_review">DEMO DATA</Badge>}
              <Badge variant={project.status === 'active' ? 'completed' : 'default'}>
                {project.status.toUpperCase()}
              </Badge>
            </div>
            <p className="text-xs text-slate-600 max-w-3xl leading-relaxed">
              {project.description || 'Knowledge transition workspace.'}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => {
                setEditName(project.name);
                setEditDesc(project.description || '');
                setShowEditProjectModal(true);
              }}
              className="px-3 py-2 text-xs font-medium text-slate-700 bg-slate-100 hover:bg-slate-200 rounded-lg inline-flex items-center gap-1"
            >
              <Edit3 className="w-3.5 h-3.5" /> Edit
            </button>
            <button
              type="button"
              onClick={() => archiveToggleMutation.mutate(isArchived)}
              disabled={archiveToggleMutation.isPending}
              className="px-3 py-2 text-xs font-medium text-slate-700 bg-slate-100 hover:bg-slate-200 rounded-lg inline-flex items-center gap-1"
            >
              <Archive className="w-3.5 h-3.5" /> {isArchived ? 'Unarchive' : 'Archive'}
            </button>
            {!project.is_demo && (
              <button
                type="button"
                onClick={() => setShowDeleteProjectModal(true)}
                className="px-3 py-2 text-xs font-medium text-rose-700 bg-rose-50 hover:bg-rose-100 border border-rose-200 rounded-lg inline-flex items-center gap-1"
              >
                <Trash2 className="w-3.5 h-3.5" /> Delete
              </button>
            )}
            <button
              type="button"
              onClick={handleRunAnalysis}
              disabled={!!activeJobId || (documentsTotalCount === 0 && !(overviewBundle?.counts?.sources > 0) && !(overviewBundle?.connected_repos?.length > 0))}
              className="px-4 py-2 text-xs font-semibold text-white bg-teal-700 hover:bg-teal-600 rounded-lg shadow-sm flex items-center gap-1.5 transition-all disabled:opacity-50"
              title="Run asynchronous project knowledge reconstruction"
            >
              <Sparkles className={`w-3.5 h-3.5 ${activeJobId ? 'animate-spin' : ''}`} />
              {activeJobId ? 'Analysing Knowledge...' : 'ANALYSE PROJECT'}
            </button>
          </div>
        </div>

        {/* Active Job Progress Bar */}
        {activeJob && (
          <div className="mt-4 p-3 bg-teal-50 border border-teal-200 rounded-lg text-xs text-teal-900 space-y-2 animate-fadeIn">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ContinuumSymbol theme="light" className="w-4 h-4 shrink-0" animateNodes />
                <span className="font-semibold">{activeJob.current_step || 'Reconstructing knowledge...'}</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="font-mono font-bold">{activeJob.progress_pct}%</span>
                <button
                  type="button"
                  onClick={() => jobApi.cancel(activeJob.id)}
                  className="text-rose-700 hover:underline font-semibold inline-flex items-center gap-0.5"
                >
                  <XCircle className="w-3.5 h-3.5" /> Cancel
                </button>
              </div>
            </div>
            <div className="w-full bg-teal-100 rounded-full h-1.5 overflow-hidden">
              <div className="bg-teal-600 h-1.5 transition-all" style={{ width: `${activeJob.progress_pct}%` }} />
            </div>
          </div>
        )}

        {analyzeSuccess && (
          <div className="mt-4 p-2.5 bg-emerald-50 border border-emerald-200 rounded-lg text-emerald-800 text-xs flex items-center justify-between animate-fadeIn">
            <span>{analyzeSuccess}</span>
            <button type="button" onClick={() => setAnalyzeSuccess(null)} className="font-bold">
              {'\u2715'}
            </button>
          </div>
        )}

        {analyzeError && (
          <div className="mt-4 p-2.5 bg-rose-50 border border-rose-200 rounded-lg text-rose-800 text-xs flex items-center justify-between animate-fadeIn">
            <span>{analyzeError}</span>
            <button type="button" onClick={() => setAnalyzeError(null)} className="font-bold">
              {'\u2715'}
            </button>
          </div>
        )}
      </div>

      {/* 8 Project Tabs */}
      <div className="border-b border-slate-200">
        <nav className="flex space-x-6 overflow-x-auto text-xs font-medium">
          {[
            { id: 'overview', label: '1. Overview' },
            { id: 'documents', label: `2. Documents (${documentsTotalCount})` },
            { id: 'tasks', label: `3. Tasks (${tasksTotalCount})` },
            { id: 'decisions', label: `4. Decisions (${decisions.length})` },
            { id: 'dependencies', label: `5. Dependencies (${dependencies.length})` },
            { id: 'risks', label: `6. Risks (${risks.length})` },
            { id: 'graph', label: '7. Knowledge Graph' },
            { id: 'handovers', label: `8. Handovers (${handoversTotalCount})` },
          ].map((tab) => (
            <button
              type="button"
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={`pb-3 px-1 border-b-2 transition-colors whitespace-nowrap ${
                activeTab === tab.id
                  ? 'border-teal-600 text-teal-700 font-semibold'
                  : 'border-transparent text-slate-600 hover:text-slate-900 hover:border-slate-300'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </nav>
      </div>

      {/* TAB 1: OVERVIEW */}
      {activeTab === 'overview' && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
          <div className="md:col-span-2 space-y-6">
            <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-xs space-y-4">
              <div>
                <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider mb-1">
                  System Purpose & Scope
                </h3>
                <p className="text-xs text-slate-600 leading-relaxed">
                  {overview?.project_purpose || project.description || 'Information awaiting AI reconstruction.'}
                </p>
              </div>

              <div>
                <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider mb-1">
                  Current Stage
                </h3>
                <Badge variant="in_progress">
                  {overview?.current_development_stage ||
                    (documentsTotalCount > 0 ? 'Sources Uploaded — Run AI Analysis' : 'Awaiting Project Evidence')}
                </Badge>
              </div>

              {overview?.main_objectives && overview.main_objectives.length > 0 && (
                <div>
                  <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider mb-1.5">
                    Verified Objectives
                  </h3>
                  <ul className="space-y-1 text-xs text-slate-600">
                    {overview.main_objectives.map((obj: string, i: number) => (
                      <li key={i} className="flex items-start gap-1.5">
                        <CheckCircle2 className="w-3.5 h-3.5 text-teal-600 shrink-0 mt-0.5" />
                        <span>{obj}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-xs space-y-4">
              <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                Extracted Architecture & Tech Stack
              </h3>
              <div className="flex flex-wrap gap-2">
                {overview?.important_technical_components && overview.important_technical_components.length > 0 ? (
                  overview.important_technical_components.map((comp: string, i: number) => (
                    <span
                      key={i}
                      className="px-2.5 py-1 bg-slate-100 text-slate-800 rounded-lg text-xs font-medium border border-slate-200"
                    >
                      {comp}
                    </span>
                  ))
                ) : (
                  <span className="text-xs text-slate-500">
                    No extracted technical components yet. Connect a repository or run ANALYSE PROJECT.
                  </span>
                )}
              </div>

              {overviewBundle && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-3 border-t border-slate-100 text-xs">
                  <div className="p-2.5 bg-slate-50 rounded-lg border border-slate-200">
                    <div className="text-[10px] text-slate-500 uppercase">Contributors</div>
                    <div className="font-bold text-slate-900 mt-0.5">{overviewBundle.counts?.employees ?? 0}</div>
                  </div>
                  <div className="p-2.5 bg-slate-50 rounded-lg border border-slate-200">
                    <div className="text-[10px] text-slate-500 uppercase">Connected Sources</div>
                    <div className="font-bold text-slate-900 mt-0.5">{overviewBundle.counts?.sources ?? 0}</div>
                  </div>
                  <div className="p-2.5 bg-slate-50 rounded-lg border border-slate-200">
                    <div className="text-[10px] text-slate-500 uppercase">Extracted APIs</div>
                    <div className="font-bold text-slate-900 mt-0.5">{overviewBundle.counts?.apis ?? 0}</div>
                  </div>
                  <div className="p-2.5 bg-slate-50 rounded-lg border border-slate-200">
                    <div className="text-[10px] text-slate-500 uppercase">Open Conflicts</div>
                    <div className="font-bold text-rose-700 mt-0.5">{overviewBundle.counts?.open_conflicts ?? 0}</div>
                  </div>
                </div>
              )}
            </div>
          </div>

          <div className="space-y-6">
            <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-xs">
              <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider mb-3">
                Handover Readiness
              </h3>
              <div className="space-y-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-slate-600">Documents Processed</span>
                  <span className="font-semibold text-slate-900">{documentsTotalCount}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-600">Extracted Claims</span>
                  <span className="font-semibold text-slate-900">{evidenceTotalCount}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-600">Tasks Reconstructed</span>
                  <span className="font-semibold text-slate-900">{tasksTotalCount}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-600">Identified Risks</span>
                  <span className="font-semibold text-rose-700">{risks.length}</span>
                </div>
              </div>

              <div className="pt-4 mt-4 border-t border-slate-100 space-y-2">
                <button
                  type="button"
                  disabled={generatingReport}
                  onClick={() => handleGenerateHandover('incoming_member_view')}
                  className="w-full py-2 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold rounded-lg flex items-center justify-center gap-1.5 transition-colors disabled:opacity-50"
                >
                  <FileCheck2 className="w-3.5 h-3.5" />
                  {generatingReport ? 'Generating Dossier...' : 'Generate Continuity Report'}
                </button>
                <Link
                  to={`/employees?projectId=${projectId}`}
                  className="w-full py-2 bg-teal-50 hover:bg-teal-100 text-teal-800 border border-teal-200 text-xs font-semibold rounded-lg flex items-center justify-center gap-1.5"
                >
                  Inspect Employee Passports <ArrowRight className="w-3.5 h-3.5" />
                </Link>
              </div>
            </div>

            {questions.length > 0 && (
              <div className="bg-amber-50/70 p-5 rounded-xl border border-amber-200">
                <div className="flex items-center gap-1.5 text-xs font-bold text-amber-900 uppercase tracking-wider mb-2">
                  <HelpCircle className="w-4 h-4 text-amber-700" />
                  Unresolved Ambiguities ({questions.length})
                </div>
                <div className="space-y-2">
                  {questions.map((q: any, i: number) => (
                    <div key={i} className="text-[11px] text-amber-900 leading-tight">
                      {'\u2022'} {q.question || q}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: DOCUMENTS & CHUNK VAULT */}
      {activeTab === 'documents' && (
        <div className="space-y-6">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
            className={`bg-white p-6 rounded-xl border-2 border-dashed transition-colors text-center ${
              isDragging ? 'border-teal-500 bg-teal-50/50' : 'border-slate-300 hover:border-teal-500'
            }`}
          >
            <input
              type="file"
              multiple
              accept=".pdf,.docx,.txt,.md,.json,.py,.js,.ts,.tsx,.jsx"
              ref={fileInputRef}
              onChange={handleFileUpload}
              className="hidden"
            />
            <Upload className="w-8 h-8 text-teal-700 mx-auto mb-2" />
            <h3 className="text-sm font-semibold text-slate-900 mb-1">
              {uploading ? `Uploading & Extracting (${uploadPct}%)...` : 'Drop Project Artifacts Here'}
            </h3>
            <p className="text-xs text-slate-600 mb-4 max-w-md mx-auto">
              Upload PDFs, DOCX specs, Markdown ADRs, or source notes. Chunks are indexed automatically for Ask AI & Evidence Grounding.
            </p>
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
              className="px-4 py-2 bg-slate-900 hover:bg-slate-800 text-white text-xs font-medium rounded-lg shadow-xs transition-all disabled:opacity-50"
            >
              {uploading ? 'Indexing Documents...' : 'Select Files'}
            </button>
            {uploadError && <p className="mt-2 text-xs text-rose-700">{uploadError}</p>}
          </div>

          {documents.length === 0 ? (
            <EmptyState
              icon={FileText}
              title="No Documents Indexed Yet"
              description="Upload architecture documents, runbooks, or meeting notes above."
            />
          ) : (
            <div className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-xs">
              <div className="px-5 py-3.5 border-b border-slate-200 bg-slate-50">
                <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                  Processed Knowledge Base ({documents.length} Artifacts)
                </h3>
              </div>
              <div className="divide-y divide-slate-200">
                {documents.map((doc) => (
                  <div key={doc.id} className="p-4 flex items-center justify-between hover:bg-slate-50 transition-colors">
                    <div className="flex items-center gap-3">
                      <div className="p-2 bg-slate-100 rounded-lg text-slate-700 font-mono text-xs uppercase font-bold">
                        {doc.file_type.replace('.', '')}
                      </div>
                      <div>
                        <h4 className="text-xs font-semibold text-slate-900">{doc.filename}</h4>
                        <div className="flex items-center gap-2 text-[11px] text-slate-600 mt-0.5">
                          <span>{(doc.file_size / 1024).toFixed(1)} KB</span>
                          <span>{'\u2022'}</span>
                          <span>{doc.chunk_count} Chunks</span>
                          <span>{'\u2022'}</span>
                          <Badge variant={doc.processing_status as any}>{doc.processing_status}</Badge>
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => handleInspectChunks(doc)}
                        className="px-2.5 py-1.5 text-xs text-teal-800 bg-teal-50 hover:bg-teal-100 rounded-md font-medium flex items-center gap-1"
                      >
                        <Eye className="w-3.5 h-3.5" /> Inspect Chunks
                      </button>
                      <button
                        type="button"
                        aria-label={`Download ${doc.filename}`}
                        onClick={() => handleDownloadDocument(doc)}
                        className="p-1.5 text-slate-600 hover:text-slate-900 hover:bg-slate-100 rounded-md"
                      >
                        <Download className="w-4 h-4" />
                      </button>
                      <button
                        type="button"
                        aria-label={`Delete ${doc.filename}`}
                        onClick={() => setDeleteDocTarget(doc)}
                        className="p-1.5 text-slate-500 hover:text-rose-700 hover:bg-rose-50 rounded-md"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 3: TASKS */}
      {activeTab === 'tasks' && (
        <div className="space-y-6">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
              Continuity Task Board ({tasks.length})
            </h3>
            <button
              type="button"
              onClick={openCreateTask}
              className="px-3 py-1.5 bg-slate-900 text-white rounded-lg text-xs font-semibold flex items-center gap-1 shadow-xs hover:bg-slate-800"
            >
              <Plus className="w-3.5 h-3.5" /> Add Task
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            {['completed', 'in_progress', 'pending', 'blocked'].map((statusKey) => {
              const columnTasks = tasks.filter((t) => t.status === statusKey);
              const colTitles: Record<string, string> = {
                completed: 'Completed (Verified)',
                in_progress: 'In Progress',
                pending: 'Pending Continuation',
                blocked: 'Blocked & Needs Credentials',
              };
              return (
                <div key={statusKey} className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
                  <div className="flex items-center justify-between mb-3 pb-2 border-b border-slate-100">
                    <span className="text-xs font-semibold text-slate-800">{colTitles[statusKey]}</span>
                    <span className="text-[11px] font-mono font-medium text-slate-500">{columnTasks.length}</span>
                  </div>
                  <div className="space-y-2.5">
                    {columnTasks.map((t) => (
                      <div
                        key={t.id}
                        className={`p-3 rounded-lg border text-xs transition-all ${
                          t.is_recommendation ? 'border-teal-200 bg-teal-50/30' : 'border-slate-200 bg-white'
                        }`}
                      >
                        <div className="flex items-start justify-between gap-1 mb-1.5">
                          <span className="font-semibold text-slate-900 leading-tight">{t.title}</span>
                          <Badge variant={t.priority as any}>{t.priority}</Badge>
                        </div>
                        {t.description && (
                          <p className="text-[11px] text-slate-600 line-clamp-2 leading-relaxed mb-2">{t.description}</p>
                        )}
                        <div className="flex items-center justify-between text-[10px] text-slate-600 pt-1.5 border-t border-slate-100 gap-1">
                          <span className="font-medium truncate">Owner: {t.owner}</span>
                          <div className="flex items-center gap-1">
                            <select
                              aria-label={`Change status for ${t.title}`}
                              value={t.status}
                              onChange={(e) => handleTaskStatusChange(t.id, e.target.value as any)}
                              className="bg-slate-50 border border-slate-200 rounded px-1 py-0.5 text-[10px] text-slate-700"
                            >
                              <option value="pending">Pending</option>
                              <option value="in_progress">In Progress</option>
                              <option value="completed">Completed</option>
                              <option value="blocked">Blocked</option>
                            </select>
                            <button
                              type="button"
                              aria-label={`Edit ${t.title}`}
                              onClick={() => openEditTask(t)}
                              className="p-1 text-slate-500 hover:text-slate-900"
                            >
                              <Edit3 className="w-3 h-3" />
                            </button>
                            <button
                              type="button"
                              aria-label={`Delete ${t.title}`}
                              onClick={() => setDeleteTaskTarget(t)}
                              className="p-1 text-slate-500 hover:text-rose-700"
                            >
                              <Trash2 className="w-3 h-3" />
                            </button>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* TAB 4: DECISIONS */}
      {activeTab === 'decisions' && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider mb-4">
            Recorded Architectural & Technical Decisions ({decisions.length})
          </h3>
          {decisions.length === 0 ? (
            <div className="text-xs text-slate-600 py-6 text-center">
              Click ANALYSE PROJECT to extract decisions from documentation and code history.
            </div>
          ) : (
            <div className="space-y-3">
              {decisions.map((d: any, idx: number) => (
                <div key={idx} className="p-4 rounded-lg border border-slate-200 bg-slate-50/50">
                  <div className="flex items-center justify-between mb-1">
                    <h4 className="text-xs font-semibold text-slate-900">{d.title}</h4>
                    <span className="text-[11px] text-slate-600 font-mono">{d.date_decided}</span>
                  </div>
                  <p className="text-xs text-slate-700 mb-2 leading-relaxed">{d.description}</p>
                  {d.reasoning && (
                    <div className="text-[11px] text-teal-900 bg-teal-50 p-2 rounded border border-teal-200">
                      <span className="font-semibold">Reasoning:</span> {d.reasoning}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 5: DEPENDENCIES */}
      {activeTab === 'dependencies' && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider mb-4">
            Task & Component Dependencies ({dependencies.length})
          </h3>
          {dependencies.length === 0 ? (
            <div className="text-xs text-slate-600 py-6 text-center">No explicit dependencies detected.</div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {dependencies.map((dep: any, idx: number) => (
                <div key={idx} className="p-3.5 rounded-lg border border-slate-200 bg-white flex items-center gap-3">
                  <GitFork className="w-5 h-5 text-teal-700 shrink-0" />
                  <div className="text-xs flex-1">
                    <div className="font-semibold text-slate-900">{dep.source_title}</div>
                    <div className="text-[11px] text-teal-800 flex items-center gap-1 my-0.5">
                      <ArrowRight className="w-3 h-3" /> depends on{' '}
                      <span className="font-semibold">{dep.target_title}</span>
                    </div>
                    {dep.dependency_explanation && (
                      <div className="text-[11px] text-slate-600">{dep.dependency_explanation}</div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 6: RISKS */}
      {activeTab === 'risks' && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider mb-4">
            Identified Risks & Blockers ({risks.length})
          </h3>
          {risks.length === 0 ? (
            <div className="text-xs text-slate-600 py-6 text-center">No risks flagged yet.</div>
          ) : (
            <div className="space-y-3">
              {risks.map((r: any, idx: number) => (
                <div key={idx} className="p-4 rounded-lg border border-rose-200 bg-rose-50/30">
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-xs font-bold text-rose-900">{r.title}</span>
                    <Badge variant={r.severity}>{String(r.severity || 'medium').toUpperCase()}</Badge>
                  </div>
                  <p className="text-xs text-slate-700 mb-2 leading-relaxed">{r.description}</p>
                  {r.suggested_resolution && (
                    <div className="text-[11px] text-slate-700 bg-white p-2 rounded border border-rose-100">
                      <span className="font-semibold text-rose-800">Suggested Resolution:</span> {r.suggested_resolution}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 7: KNOWLEDGE GRAPH */}
      {activeTab === 'graph' && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                Interactive Knowledge Graph 2.0
              </h3>
              <p className="text-[11px] text-slate-600">
                Architecture-first topology: Components, AST-extracted APIs, contributors, technical debt & handover impact
              </p>
            </div>
            <button
              type="button"
              onClick={() => navigate(`/graph?projectId=${projectId}`)}
              className="text-xs text-teal-700 hover:text-teal-800 font-semibold flex items-center gap-1"
            >
              Open Fullscreen Studio <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
          <KnowledgeGraphCanvas
            projectId={projectId}
            projectName={project.name}
            compact
            heightClassName="h-[520px]"
            onOpenFullStudio={() => navigate(`/graph?projectId=${projectId}`)}
          />
        </div>
      )}

      {/* TAB 8: HANDOVERS */}
      {activeTab === 'handovers' && (
        <div className="space-y-6">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
              Handover Dossiers & Transition Plans ({handovers.length})
            </h3>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={generatingReport}
                onClick={() => handleGenerateHandover('incoming_member_view')}
                className="px-3 py-1.5 bg-slate-900 text-white rounded-lg text-xs font-semibold flex items-center gap-1.5 hover:bg-slate-800 shadow-xs disabled:opacity-50"
              >
                <Plus className="w-3.5 h-3.5" />
                {generatingReport ? 'Generating...' : 'Generate Incoming Member View'}
              </button>
              <button
                type="button"
                disabled={generatingReport}
                onClick={() => handleGenerateHandover('pm_view')}
                className="px-3 py-1.5 bg-white border border-slate-300 text-slate-700 rounded-lg text-xs font-semibold flex items-center gap-1.5 hover:bg-slate-50 shadow-xs disabled:opacity-50"
              >
                PM Audit View
              </button>
            </div>
          </div>

          {handovers.length === 0 ? (
            <EmptyState
              icon={FileCheck2}
              title="No Handover Reports Generated"
              description="Generate an Incoming Member or PM Audit report to produce a complete 25-point PDF, Markdown, and JSON dossier."
            />
          ) : (
            <div className="space-y-3">
              {handovers.map((h) => (
                <div
                  key={h.id}
                  className="bg-white p-5 rounded-xl border border-slate-200 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4"
                >
                  <div>
                    <div className="flex items-center gap-2 mb-1">
                      <h4 className="text-xs font-bold text-slate-900">{h.title}</h4>
                      <Badge variant={h.status as any}>{h.status.toUpperCase()}</Badge>
                      <span className="text-[10px] text-slate-500 font-mono">v{h.version}</span>
                    </div>
                    <div className="text-[11px] text-slate-600 flex items-center gap-3">
                      <span>Generated by {h.creator_name}</span>
                      <span>{'\u2022'}</span>
                      <span>Mode: {h.view_mode.replace(/_/g, ' ').toUpperCase()}</span>
                      <span>{'\u2022'}</span>
                      <span>{new Date(h.created_at).toLocaleDateString()}</span>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleDownloadPdf(h.id)}
                      className="px-3 py-1.5 bg-teal-50 hover:bg-teal-100 text-teal-800 border border-teal-200 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors"
                    >
                      <Download className="w-3.5 h-3.5" /> Export PDF
                    </button>
                    <button
                      type="button"
                      onClick={() => navigate(`/handovers?projectId=${projectId}&reportId=${h.id}`)}
                      className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-800 rounded-lg text-xs font-semibold flex items-center gap-1 transition-colors"
                    >
                      Inspect Full Dossier <ArrowRight className="w-3 h-3" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Chunks Inspector Modal */}
      <Modal
        isOpen={!!inspectDoc}
        onClose={() => setInspectDoc(null)}
        title={`Extracted Chunks: ${inspectDoc?.filename || ''}`}
        maxWidth="2xl"
      >
        {loadingChunks ? (
          <div className="text-center py-8 text-xs text-slate-500 font-mono animate-pulse">
            Fetching indexed document chunks...
          </div>
        ) : (
          <div className="space-y-3">
            {docChunks.map((c) => (
              <div key={c.id} className="p-3 bg-slate-50 rounded-lg border border-slate-200 text-xs">
                <div className="flex items-center justify-between text-[10px] text-slate-500 mb-1.5 font-mono">
                  <span>Chunk Index #{c.chunk_index}</span>
                  <span>Page {c.page_number || 1}</span>
                </div>
                <p className="text-slate-800 leading-relaxed font-mono text-[11px] whitespace-pre-wrap">
                  {c.extracted_text}
                </p>
              </div>
            ))}
          </div>
        )}
      </Modal>

      {/* Delete Document Modal */}
      <Modal
        isOpen={!!deleteDocTarget}
        onClose={() => setDeleteDocTarget(null)}
        title="Delete Document Artifact"
      >
        <div className="space-y-4">
          <p className="text-xs text-slate-600">
            Delete <strong>{deleteDocTarget?.filename}</strong> and purge its chunks from AI retrieval?
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setDeleteDocTarget(null)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={confirmDeleteDocMutation.isPending}
              onClick={() => deleteDocTarget && confirmDeleteDocMutation.mutate(deleteDocTarget.id)}
              className="px-4 py-1.5 bg-rose-700 hover:bg-rose-800 text-white text-xs font-semibold rounded-lg"
            >
              {confirmDeleteDocMutation.isPending ? 'Deleting...' : 'Delete Document'}
            </button>
          </div>
        </div>
      </Modal>

      {/* Task Create / Edit Modal */}
      <Modal
        isOpen={isTaskModalOpen}
        onClose={() => setIsTaskModalOpen(false)}
        title={editingTask ? 'Edit Continuity Task' : 'Add Project Continuity Task'}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (taskTitle.trim()) saveTaskMutation.mutate();
          }}
          className="space-y-3"
        >
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Task Title *</label>
            <input
              type="text"
              required
              value={taskTitle}
              onChange={(e) => setTaskTitle(e.target.value)}
              placeholder="e.g. Complete payment gateway webhook verification"
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Description</label>
            <textarea
              rows={2}
              value={taskDesc}
              onChange={(e) => setTaskDesc(e.target.value)}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500"
            />
          </div>
          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Status</label>
              <select
                value={taskStatus}
                onChange={(e) => setTaskStatus(e.target.value as any)}
                className="w-full px-2 py-1.5 text-xs border border-slate-300 rounded-lg"
              >
                <option value="pending">Pending</option>
                <option value="in_progress">In Progress</option>
                <option value="completed">Completed</option>
                <option value="blocked">Blocked</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Priority</label>
              <select
                value={taskPriority}
                onChange={(e) => setTaskPriority(e.target.value as any)}
                className="w-full px-2 py-1.5 text-xs border border-slate-300 rounded-lg"
              >
                <option value="critical">Critical</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Owner</label>
              <input
                type="text"
                value={taskOwner}
                onChange={(e) => setTaskOwner(e.target.value)}
                className="w-full px-2 py-1.5 text-xs border border-slate-300 rounded-lg"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-3">
            <button
              type="button"
              onClick={() => setIsTaskModalOpen(false)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saveTaskMutation.isPending}
              className="px-4 py-1.5 text-xs font-semibold text-white bg-slate-900 hover:bg-slate-800 rounded-lg"
            >
              {saveTaskMutation.isPending ? 'Saving...' : 'Save Task'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Delete Task Modal */}
      <Modal
        isOpen={!!deleteTaskTarget}
        onClose={() => setDeleteTaskTarget(null)}
        title="Delete Task"
      >
        <div className="space-y-4">
          <p className="text-xs text-slate-600">
            Delete continuity task <strong>{deleteTaskTarget?.title}</strong>?
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setDeleteTaskTarget(null)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={deleteTaskMutation.isPending}
              onClick={() => deleteTaskTarget && deleteTaskMutation.mutate(deleteTaskTarget.id)}
              className="px-4 py-1.5 bg-rose-700 hover:bg-rose-800 text-white text-xs font-semibold rounded-lg"
            >
              Delete Task
            </button>
          </div>
        </div>
      </Modal>

      {/* Edit Project Modal */}
      <Modal
        isOpen={showEditProjectModal}
        onClose={() => setShowEditProjectModal(false)}
        title="Edit Project Details"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (editName.trim()) updateProjectMutation.mutate();
          }}
          className="space-y-3"
        >
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Project Name *</label>
            <input
              type="text"
              required
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Description</label>
            <textarea
              rows={3}
              value={editDesc}
              onChange={(e) => setEditDesc(e.target.value)}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setShowEditProjectModal(false)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={updateProjectMutation.isPending}
              className="px-4 py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg"
            >
              Save Changes
            </button>
          </div>
        </form>
      </Modal>

      {/* Delete Project Confirmation Modal */}
      <Modal
        isOpen={showDeleteProjectModal}
        onClose={() => !deleteProjectMutation.isPending && setShowDeleteProjectModal(false)}
        title="Confirm Project Deletion"
      >
        <div className="space-y-4">
          {deleteProjectMutation.isError && (
            <div role="alert" className="p-2.5 bg-rose-50 border border-rose-200 rounded-lg text-xs text-rose-800">
              {(deleteProjectMutation.error as any)?.response?.data?.detail || 'Failed to delete project. Please retry.'}
            </div>
          )}
          <p className="text-xs text-slate-700">
            Permanently delete <strong>{project.name}</strong> and all documents, passports, handovers, and knowledge graph nodes? This action cannot be undone.
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={deleteProjectMutation.isPending}
              onClick={() => setShowDeleteProjectModal(false)}
              className="px-3.5 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={deleteProjectMutation.isPending}
              onClick={() => {
                if (!deleteProjectMutation.isPending) {
                  deleteProjectMutation.mutate();
                }
              }}
              className="px-4 py-1.5 bg-rose-700 hover:bg-rose-800 text-white text-xs font-semibold rounded-lg disabled:opacity-50"
            >
              {deleteProjectMutation.isPending ? 'Deleting...' : 'Delete Permanently'}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
};
