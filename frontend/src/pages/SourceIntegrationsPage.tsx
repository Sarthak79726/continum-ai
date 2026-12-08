import React, { useState, useEffect } from 'react';
import {
  GitBranch,
  FileText,
  Layers,
  RefreshCw,
  Plus,
  Clock,
  ExternalLink,
  AlertTriangle,
  Users,
  Trash2,
  Code2,
  Database,
  KeyRound,
  FolderGit2,
} from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { sourceApi, documentApi, employeeApi, taskApi, jobApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import { BackgroundJobItem, SourceConnection } from '../types';
import { EmptyState } from '../components/common/EmptyState';
import { Modal } from '../components/common/Modal';
import { SkeletonCardGrid } from '../components/common/Skeleton';

export const SourceIntegrationsPage: React.FC = () => {
  const navigate = useNavigate();
  const { projects, selectedProjectId, selectedProject, setSelectedProjectId, loadingProjects } = useProject();

  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Connect Modal
  const [showConnectModal, setShowConnectModal] = useState(false);
  const [repoUrl, setRepoUrl] = useState('');
  const [repoOwner, setRepoOwner] = useState('');
  const [repoName, setRepoName] = useState('');
  const [repoBranch, setRepoBranch] = useState('main');
  const [githubToken, setGithubToken] = useState('');
  const [connectError, setConnectError] = useState<string | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);

  // PAT Token Update Modal
  const [tokenTarget, setTokenTarget] = useState<SourceConnection | null>(null);
  const [newToken, setNewToken] = useState('');
  const [savingToken, setSavingToken] = useState(false);

  // Disconnect Confirmation Modal
  const [disconnectTarget, setDisconnectTarget] = useState<SourceConnection | null>(null);
  const [disconnecting, setDisconnecting] = useState(false);

  const { data: sources = [], isLoading: loadingSources, error: sourcesErr, refetch: refetchSources } = useQuery({
    queryKey: queryKeys.sources(selectedProjectId),
    queryFn: () => sourceApi.listByProject(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 30_000,
  });

  const { data: documents = [] } = useQuery({
    queryKey: queryKeys.documents(selectedProjectId),
    queryFn: () => documentApi.list(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 45_000,
  });

  const { data: employees = [] } = useQuery({
    queryKey: queryKeys.employees(selectedProjectId),
    queryFn: () => employeeApi.listByProject(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 45_000,
  });

  const { data: tasks = [] } = useQuery({
    queryKey: queryKeys.tasks(selectedProjectId),
    queryFn: () => taskApi.list(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 45_000,
  });

  const { data: inventory } = useQuery({
    queryKey: queryKeys.inventory(selectedProjectId),
    queryFn: () => sourceApi.getInventory(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 45_000,
  });

  // Poll active background sync job without freezing page navigation
  const { data: activeJob } = useQuery({
    queryKey: ['job', activeJobId],
    queryFn: () => jobApi.get(activeJobId!),
    enabled: !!activeJobId,
    refetchInterval: (query) => {
      const st = (query.state.data as BackgroundJobItem | undefined)?.status;
      return !st || st === 'queued' || st === 'running' ? 1800 : false;
    },
  });

  useEffect(() => {
    setActiveJobId(null);
    setStatusMessage(null);
    setErrorMessage(null);
  }, [selectedProjectId]);

  useEffect(() => {
    if (!activeJob) return;
    if (activeJob.status === 'completed' || activeJob.status === 'partial') {
      const r = activeJob.result_json || {};
      const summary = `Synchronized ${r.repository || 'repository'} (${r.branch || 'main'}): ${r.synced_commits ?? 0} commits, ${r.endpoints_discovered ?? 0} APIs, ${r.contributors_discovered ?? 0} contributors.`;
      setStatusMessage(r.warning ? `${summary} Note: ${r.warning}` : summary);
      invalidateProjectScope(selectedProjectId);
      void refetchSources();
      setActiveJobId(null);
    } else if (activeJob.status === 'failed') {
      setErrorMessage(activeJob.error_message || 'GitHub synchronization failed.');
      invalidateProjectScope(selectedProjectId);
      setActiveJobId(null);
    }
  }, [activeJob, selectedProjectId, refetchSources]);

  const handleSyncSource = async (sourceId: number, targetBranch?: string) => {
    if (!selectedProjectId) return;
    try {
      setErrorMessage(null);
      setStatusMessage(null);
      const res = await sourceApi.syncById(sourceId, targetBranch ? { branch: targetBranch } : {}, true);
      if (res.job_id) {
        setActiveJobId(res.job_id);
        setStatusMessage(`Background synchronization started (Job #${res.job_id}). You can continue navigating freely.`);
      }
      invalidateProjectScope(selectedProjectId);
    } catch (err: any) {
      setErrorMessage(err?.response?.data?.detail || 'Failed to queue GitHub synchronization.');
    }
  };

  const handleBranchChange = async (sourceId: number, newBranch: string) => {
    if (!selectedProjectId || !newBranch) return;
    try {
      await sourceApi.updateBranch(sourceId, newBranch);
      setStatusMessage(`Switched target branch to '${newBranch}'. Click Sync Now to index this branch.`);
      invalidateProjectScope(selectedProjectId);
      await refetchSources();
    } catch (err: any) {
      setErrorMessage(err?.response?.data?.detail || 'Failed to update branch.');
    }
  };

  const handleConfirmDisconnect = async () => {
    if (!disconnectTarget || !selectedProjectId) return;
    try {
      setDisconnecting(true);
      await sourceApi.disconnect(disconnectTarget.id);
      setStatusMessage(`Disconnected ${disconnectTarget.connection_name}.`);
      setDisconnectTarget(null);
      invalidateProjectScope(selectedProjectId);
      await refetchSources();
    } catch (err: any) {
      setErrorMessage(err?.response?.data?.detail || 'Failed to disconnect source.');
    } finally {
      setDisconnecting(false);
    }
  };

  const handleSaveToken = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tokenTarget) return;
    try {
      setSavingToken(true);
      const res = await sourceApi.updateToken(tokenTarget.id, newToken.trim() || null);
      setStatusMessage(
        res.auth_token_preview
          ? `Updated PAT credentials (${res.auth_token_preview}) for ${tokenTarget.connection_name}.`
          : `Cleared PAT credentials for ${tokenTarget.connection_name}.`
      );
      setTokenTarget(null);
      setNewToken('');
      invalidateProjectScope(selectedProjectId);
      await refetchSources();
    } catch (err: any) {
      setErrorMessage(err?.response?.data?.detail || 'Failed to update repository token.');
    } finally {
      setSavingToken(false);
    }
  };

  const handleConnectGitHub = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProjectId) return;
    try {
      setIsConnecting(true);
      setConnectError(null);
      setErrorMessage(null);
      const res = await sourceApi.connectGitHub(
        selectedProjectId,
        {
          repo_url: repoUrl.trim() || undefined,
          owner: repoOwner.trim() || undefined,
          repo: repoName.trim() || undefined,
          branch: repoBranch.trim() || undefined,
          token: githubToken.trim() || undefined,
        },
        true
      );
      setShowConnectModal(false);
      setRepoUrl('');
      setRepoOwner('');
      setRepoName('');
      setRepoBranch('main');
      setGithubToken('');
      if (res.job_id) {
        setActiveJobId(res.job_id);
        setStatusMessage(`Queued background ingestion for ${res.connection_name} (Job #${res.job_id}).`);
      }
      invalidateProjectScope(selectedProjectId);
    } catch (err: any) {
      setConnectError(err?.response?.data?.detail || 'Failed to connect GitHub repository.');
    } finally {
      setIsConnecting(false);
    }
  };

  const processedDocs = documents.filter((d) => d.processing_status === 'processed');
  const openTasksCount = tasks.filter((t) => t.status !== 'completed').length;
  const blockedTasksCount = tasks.filter((t) => t.status === 'blocked').length;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-teal-50 text-teal-800 border border-teal-200">
              Multi-Source Ingestion
            </span>
            <span className="text-xs text-slate-600 font-mono">Background Repository Sync</span>
          </div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight mt-1 flex items-center gap-2">
            <GitBranch className="w-6 h-6 text-teal-700" />
            Source Integrations & AST Discovery
          </h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Connect GitHub repositories with non-blocking sync, server-side encrypted PATs, and AST inventory extraction.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          {projects.length > 0 && (
            <select
              aria-label="Active workspace project"
              value={selectedProjectId || ''}
              onChange={(e) => setSelectedProjectId(Number(e.target.value))}
              className="bg-white text-slate-800 text-xs font-semibold px-3 py-2 rounded-lg border border-slate-300 shadow-xs"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={() => {
              setConnectError(null);
              setShowConnectModal(true);
            }}
            disabled={!selectedProjectId}
            className="px-3.5 py-2 bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold rounded-lg flex items-center gap-1.5 transition-all shadow-xs disabled:opacity-50"
          >
            <Plus className="w-4 h-4" />
            Connect Source
          </button>
        </div>
      </div>

      {activeJob && (activeJob.status === 'queued' || activeJob.status === 'running') && (
        <div className="p-4 bg-white border border-teal-200 rounded-xl shadow-xs space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-teal-900 flex items-center gap-2">
              <RefreshCw className="w-3.5 h-3.5 animate-spin text-teal-700" />
              {activeJob.current_step}
            </span>
            <span className="font-mono text-teal-700 font-bold">{activeJob.progress_pct}%</span>
          </div>
          <div className="w-full h-1.5 bg-slate-100 rounded-full overflow-hidden">
            <div className="h-full bg-teal-600 transition-all" style={{ width: `${activeJob.progress_pct}%` }} />
          </div>
        </div>
      )}

      {errorMessage && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-rose-800 text-xs flex items-center justify-between">
          <span className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-rose-700 shrink-0" />
            {errorMessage}
          </span>
          <button type="button" onClick={() => setErrorMessage(null)} className="font-bold text-rose-700">✕</button>
        </div>
      )}

      {statusMessage && (
        <div className="p-3 bg-teal-50 border border-teal-200 rounded-xl text-teal-900 text-xs flex items-center justify-between">
          <span>{statusMessage}</span>
          <button type="button" onClick={() => setStatusMessage(null)} className="font-bold text-teal-700">✕</button>
        </div>
      )}

      {!selectedProjectId && !loadingProjects ? (
        <EmptyState
          icon={FolderGit2}
          title="No project selected"
          description="Create or select a project workspace before connecting repositories."
          actionText="Create Project"
          onAction={() => navigate('/projects?new=1')}
        />
      ) : loadingSources ? (
        <SkeletonCardGrid count={3} />
      ) : sourcesErr ? (
        <EmptyState
          icon={AlertTriangle}
          title="Failed to load connected sources"
          description="Could not fetch repository integration state."
          actionText="Retry"
          onAction={() => void refetchSources()}
        />
      ) : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {sources.length > 0 ? (
              sources.map((src) => {
                const meta = src.metadata_json || {};
                const commitsSynced = typeof meta.commits_synced === 'number' ? meta.commits_synced : 0;
                const commitsDiscovered = typeof meta.commits_discovered === 'number' ? meta.commits_discovered : commitsSynced;
                const prsSynced = typeof meta.prs_synced === 'number' ? meta.prs_synced : 0;
                const contributorsCount = typeof meta.contributors_discovered === 'number' ? meta.contributors_discovered : employees.length;
                const branchesList: string[] = Array.isArray(meta.branches) ? meta.branches : [src.branch || 'main'];
                const filesAnalyzed = typeof meta.code_files_analyzed === 'number' ? meta.code_files_analyzed : 0;
                const filesTotal = typeof meta.tree_file_count === 'number' ? meta.tree_file_count : 0;
                const syncWarning = meta.sync_warning || meta.last_error;
                const isCardSyncing = Boolean(activeJobId && activeJob?.target_id === src.id);
                const isFailureStatus = ['failed', 'rate_limited', 'auth_failed'].includes(src.sync_status);

                return (
                  <div key={src.id} className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4 shadow-xs">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div className="w-10 h-10 rounded-xl bg-slate-800 border border-slate-700 flex items-center justify-center text-teal-400 shrink-0">
                          <GitBranch className="w-5 h-5" />
                        </div>
                        <div className="min-w-0">
                          <h3 className="text-sm font-bold text-white truncate">{src.connection_name}</h3>
                          <div className="flex items-center gap-1.5 mt-0.5">
                            <select
                              aria-label="Target branch"
                              value={src.branch || 'main'}
                              onChange={(e) => void handleBranchChange(src.id, e.target.value)}
                              className="bg-slate-800 text-[11px] text-slate-200 font-mono px-1.5 py-0.5 rounded border border-slate-700"
                            >
                              {!branchesList.includes(src.branch || 'main') && (
                                <option value={src.branch || 'main'}>{src.branch || 'main'}</option>
                              )}
                              {branchesList.map((b) => (
                                <option key={b} value={b}>{b}</option>
                              ))}
                            </select>
                            {src.auth_token_preview && (
                              <span className="text-[10px] font-mono text-teal-300">PAT {src.auth_token_preview}</span>
                            )}
                          </div>
                        </div>
                      </div>
                      <span
                        className={`text-[10px] px-2 py-0.5 rounded-full font-mono font-bold uppercase shrink-0 ${
                          src.sync_status === 'synced' || src.sync_status === 'synthetic_demo'
                            ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                            : isFailureStatus
                            ? 'bg-rose-500/20 text-rose-300 border border-rose-500/30'
                            : 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                        }`}
                      >
                        {src.sync_status}
                      </span>
                    </div>

                    {src.repository_url && (
                      <a
                        href={src.repository_url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-xs font-mono text-slate-300 hover:text-teal-300 bg-slate-950 p-2 rounded-lg border border-slate-800 break-all block"
                      >
                        {src.repository_url}
                      </a>
                    )}

                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                      <div className="p-2 bg-slate-950/60 rounded-lg border border-slate-800">
                        <span className="text-[10px] text-slate-400 uppercase font-bold block">Commits</span>
                        <span className="text-sm font-bold text-white mt-0.5 block">
                          {commitsSynced}{commitsDiscovered !== commitsSynced ? `/${commitsDiscovered}` : ''}
                        </span>
                      </div>
                      <div className="p-2 bg-slate-950/60 rounded-lg border border-slate-800">
                        <span className="text-[10px] text-slate-400 uppercase font-bold block">PRs</span>
                        <span className="text-sm font-bold text-purple-300 mt-0.5 block">{prsSynced}</span>
                      </div>
                      <div className="p-2 bg-slate-950/60 rounded-lg border border-slate-800">
                        <span className="text-[10px] text-slate-400 uppercase font-bold block">Contributors</span>
                        <span className="text-sm font-bold text-teal-300 mt-0.5 block">{contributorsCount}</span>
                      </div>
                      <div className="p-2 bg-slate-950/60 rounded-lg border border-slate-800">
                        <span className="text-[10px] text-slate-400 uppercase font-bold block">AST Files</span>
                        <span className="text-sm font-bold text-cyan-300 mt-0.5 block">
                          {filesAnalyzed}{filesTotal ? `/${filesTotal}` : ''}
                        </span>
                      </div>
                    </div>

                    {syncWarning && (
                      <div
                        className={`p-2 rounded-lg text-[11px] leading-relaxed border ${
                          isFailureStatus
                            ? 'bg-rose-950/50 border-rose-700/50 text-rose-200'
                            : 'bg-amber-950/40 border-amber-700/50 text-amber-200'
                        }`}
                      >
                        {syncWarning}
                      </div>
                    )}

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-800 text-[11px] text-slate-400">
                      <span className="flex items-center gap-1">
                        <Clock className="w-3.5 h-3.5 text-slate-500" />
                        {src.last_synced_at ? new Date(src.last_synced_at).toLocaleString() : 'Never synced'}
                      </span>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => { setTokenTarget(src); setNewToken(''); }}
                          title="Update GitHub PAT"
                          aria-label="Update GitHub PAT"
                          className="p-1.5 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-lg"
                        >
                          <KeyRound className="w-3 h-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleSyncSource(src.id, src.branch)}
                          disabled={isCardSyncing}
                          className="px-2.5 py-1 bg-slate-800 hover:bg-slate-700 text-teal-300 rounded-lg font-semibold flex items-center gap-1 disabled:opacity-50"
                        >
                          <RefreshCw className={`w-3 h-3 ${isCardSyncing ? 'animate-spin' : ''}`} />
                          {isCardSyncing ? 'Syncing...' : 'Sync Now'}
                        </button>
                        <button
                          type="button"
                          onClick={() => setDisconnectTarget(src)}
                          title="Disconnect repository"
                          aria-label="Disconnect repository"
                          className="p-1.5 text-slate-400 hover:text-rose-400 rounded-lg hover:bg-slate-800"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })
            ) : (
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-3 flex flex-col justify-between">
                <div className="space-y-2">
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-xl bg-slate-800 border border-slate-700 flex items-center justify-center text-teal-400">
                      <GitBranch className="w-5 h-5" />
                    </div>
                    <div>
                      <h4 className="text-sm font-bold text-white">GitHub Repository</h4>
                      <p className="text-[11px] text-slate-400">Not connected for {selectedProject?.name || 'this project'}</p>
                    </div>
                  </div>
                  <p className="text-xs text-slate-300 leading-relaxed">
                    Connect a public or private repository to ingest commit history, contributors, PRs, issues, APIs, and schemas.
                  </p>
                </div>
                <button
                  type="button"
                  disabled={!selectedProjectId}
                  onClick={() => { setConnectError(null); setShowConnectModal(true); }}
                  className="w-full py-2 bg-teal-700 hover:bg-teal-600 text-white rounded-lg text-xs font-semibold transition-colors disabled:opacity-50"
                >
                  Connect GitHub Repository
                </button>
              </div>
            )}

            {/* Document Vault Card */}
            <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4 flex flex-col justify-between">
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <div className="w-10 h-10 rounded-xl bg-slate-800 border border-slate-700 flex items-center justify-center text-teal-400">
                      <FileText className="w-5 h-5" />
                    </div>
                    <div>
                      <h3 className="text-sm font-bold text-white">Document Vault</h3>
                      <span className="text-[11px] text-slate-400 font-mono">PDF, DOCX, CSV, TXT, MD</span>
                    </div>
                  </div>
                </div>
                <p className="text-xs text-slate-300 leading-relaxed">
                  {documents.length > 0
                    ? `${processedDocs.length} of ${documents.length} project documents are chunked and vector indexed.`
                    : `No documents uploaded for ${selectedProject?.name || 'this project'} yet.`}
                </p>
              </div>
              <div className="pt-3 border-t border-slate-800 flex justify-end">
                <Link
                  to={`/documents?projectId=${selectedProjectId || ''}`}
                  className="text-xs text-teal-300 hover:text-teal-200 font-semibold flex items-center gap-1"
                >
                  Manage Documents <ExternalLink className="w-3 h-3" />
                </Link>
              </div>
            </div>

            {/* Contributor & Issue Tracker Card */}
            <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4 flex flex-col justify-between">
              <div className="space-y-3">
                <div className="flex items-center gap-2.5">
                  <div className="w-10 h-10 rounded-xl bg-slate-800 border border-slate-700 flex items-center justify-center text-sky-400">
                    <Layers className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-sm font-bold text-white">Contributors & Backlog</h3>
                    <span className="text-[11px] text-slate-400 font-mono">Persisted Telemetry</span>
                  </div>
                </div>
                <p className="text-xs text-slate-300 leading-relaxed">
                  {employees.length} contributor profile(s) and {tasks.length} tracked task(s) ({openTasksCount} open, {blockedTasksCount} blocked).
                </p>
              </div>
              <div className="pt-3 border-t border-slate-800 flex justify-between items-center text-xs">
                <Link to={`/tasks?projectId=${selectedProjectId || ''}`} className="text-slate-300 hover:text-white">
                  View Blueprint
                </Link>
                <Link to={`/employees?projectId=${selectedProjectId || ''}`} className="text-teal-300 hover:text-teal-200 font-semibold flex items-center gap-1">
                  <Users className="w-3.5 h-3.5" /> Employee Passports
                </Link>
              </div>
            </div>
          </div>

          {/* Static Code & AST Intelligence Inventory (rendered once cleanly) */}
          {inventory && (sources.length > 0 || inventory.endpoints?.length > 0 || inventory.schemas?.length > 0) && (
            <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-white flex items-center gap-2">
                    <Code2 className="w-4 h-4 text-teal-400" />
                    Static Code & AST Intelligence Inventory
                  </h3>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Extracted safely via Python AST, JS/TS, and SQL DDL static analysis without executing repository code.
                  </p>
                </div>
                {Array.isArray(inventory.analyzed_languages) && inventory.analyzed_languages.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {inventory.analyzed_languages.map((lang: string) => (
                      <span key={lang} className="px-2 py-0.5 bg-teal-500/15 text-teal-300 border border-teal-500/30 rounded-full text-[10px] font-mono">
                        {lang}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
                <div className="p-3 bg-slate-950/60 border border-slate-800 rounded-xl space-y-2">
                  <div className="font-semibold text-white flex items-center justify-between">
                    <span>Discovered APIs</span>
                    <span className="font-mono text-teal-300">{inventory.endpoints?.length || 0}</span>
                  </div>
                  {inventory.endpoints && inventory.endpoints.length > 0 ? (
                    <ul className="space-y-1 max-h-40 overflow-y-auto">
                      {inventory.endpoints.slice(0, 20).map((ep: any, idx: number) => (
                        <li key={idx} className="font-mono text-[11px] text-slate-300 truncate">
                          <span className="text-cyan-300 font-bold">{ep.method}</span> {ep.endpoint_path}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-[11px] text-slate-400">No supported HTTP routes detected in inspected files.</p>
                  )}
                </div>

                <div className="p-3 bg-slate-950/60 border border-slate-800 rounded-xl space-y-2">
                  <div className="font-semibold text-white flex items-center justify-between">
                    <span className="flex items-center gap-1.5"><Database className="w-3.5 h-3.5 text-amber-400" /> Database Schemas</span>
                    <span className="font-mono text-amber-300">{inventory.schemas?.length || 0}</span>
                  </div>
                  {inventory.schemas && inventory.schemas.length > 0 ? (
                    <ul className="space-y-1 max-h-40 overflow-y-auto">
                      {inventory.schemas.slice(0, 15).map((s: any, idx: number) => (
                        <li key={idx} className="font-mono text-[11px] text-slate-300 truncate">
                          {s.model_name} ({s.table_name})
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-[11px] text-slate-400">
                      {inventory.database_notice || 'No supported database schema detected in the inspected files.'}
                    </p>
                  )}
                </div>

                <div className="p-3 bg-slate-950/60 border border-slate-800 rounded-xl space-y-2">
                  <div className="font-semibold text-white flex items-center justify-between">
                    <span>Architecture & Env Keys</span>
                    <span className="font-mono text-sky-300">{inventory.env_vars?.length || 0}</span>
                  </div>
                  {inventory.architecture_layers?.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {inventory.architecture_layers.map((layer: string, idx: number) => (
                        <span key={idx} className="text-[10px] px-2 py-0.5 bg-slate-800 text-slate-200 rounded">
                          {layer}
                        </span>
                      ))}
                    </div>
                  )}
                  {inventory.env_vars?.length > 0 ? (
                    <div className="text-[10px] font-mono text-slate-300 break-words">
                      Env names: {inventory.env_vars.slice(0, 12).join(', ')}
                    </div>
                  ) : (
                    <p className="text-[11px] text-slate-400">No environment variable keys detected.</p>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Honest External Organization Connectors */}
          <div className="bg-white border border-slate-200 rounded-2xl p-5">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                External Organization Connectors
              </h3>
              <span className="text-[11px] text-slate-600">
                Requires organization OAuth / webhook configuration — no simulated connections shown
              </span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              {[
                { name: 'Jira / Linear', desc: 'Sprint tickets & blocker history' },
                { name: 'GitLab', desc: 'Merge requests & pipelines' },
                { name: 'Slack / MS Teams', desc: 'Incident & decision threads' },
                { name: 'Confluence / Notion / Drive', desc: 'Runbooks & architecture specs' },
              ].map((conn) => (
                <div key={conn.name} className="p-3 bg-slate-50 border border-slate-200 rounded-xl">
                  <div className="flex items-center justify-between gap-1 mb-1">
                    <span className="font-semibold text-slate-900">{conn.name}</span>
                    <span className="text-[10px] font-mono px-1.5 py-0.5 bg-slate-200 text-slate-700 rounded">
                      Unavailable / Not Connected
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-600">{conn.desc}</p>
                </div>
              ))}
            </div>
          </div>
        </>
      )}

      {/* Connect GitHub Repository Modal */}
      <Modal
        isOpen={showConnectModal}
        onClose={() => !isConnecting && setShowConnectModal(false)}
        title="Connect GitHub Repository"
      >
        <form onSubmit={handleConnectGitHub} className="space-y-4">
          {connectError && (
            <div className="p-2.5 bg-rose-50 border border-rose-200 rounded-lg text-xs text-rose-800">
              {connectError}
            </div>
          )}
          <div>
            <label className="text-xs font-semibold text-slate-700 block mb-1">GitHub Repository URL</label>
            <input
              type="text"
              value={repoUrl}
              onChange={(e) => setRepoUrl(e.target.value)}
              placeholder="https://github.com/owner/repository"
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500/40"
            />
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-semibold text-slate-700 block mb-1">Repo Owner</label>
              <input
                type="text"
                value={repoOwner}
                onChange={(e) => setRepoOwner(e.target.value)}
                placeholder="e.g. surajsingh4507-del"
                required={!repoUrl.trim()}
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-700 block mb-1">Repository Name</label>
              <input
                type="text"
                value={repoName}
                onChange={(e) => setRepoName(e.target.value)}
                placeholder="e.g. Smart-Review-Analyzer"
                required={!repoUrl.trim()}
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
              />
            </div>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-semibold text-slate-700 block mb-1">Branch</label>
              <input
                type="text"
                value={repoBranch}
                onChange={(e) => setRepoBranch(e.target.value)}
                placeholder="main"
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-700 block mb-1">GitHub PAT (Optional)</label>
              <input
                type="password"
                value={githubToken}
                onChange={(e) => setGithubToken(e.target.value)}
                placeholder="ghp_..."
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
              />
            </div>
          </div>
          <p className="text-[11px] text-slate-600">
            Tokens are encrypted server-side and never returned in API responses or logs. Sync runs asynchronously in the background.
          </p>
          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={() => setShowConnectModal(false)}
              disabled={isConnecting}
              className="px-3.5 py-1.5 text-xs text-slate-700 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isConnecting}
              className="px-4 py-1.5 bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold rounded-lg disabled:opacity-50"
            >
              {isConnecting ? 'Queueing Sync...' : 'Connect & Sync'}
            </button>
          </div>
        </form>
      </Modal>

      {/* PAT Update Modal */}
      <Modal
        isOpen={!!tokenTarget}
        onClose={() => !savingToken && setTokenTarget(null)}
        title={`Update GitHub Token: ${tokenTarget?.connection_name || ''}`}
        maxWidth="sm"
      >
        <form onSubmit={handleSaveToken} className="space-y-4">
          <p className="text-xs text-slate-600">
            Enter a new Personal Access Token (stored encrypted server-side) or leave blank to clear saved credentials.
          </p>
          <input
            type="password"
            value={newToken}
            onChange={(e) => setNewToken(e.target.value)}
            placeholder="ghp_xxxxxxxxxxxxxxxxxxxx"
            className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={savingToken}
              onClick={() => setTokenTarget(null)}
              className="px-3 py-1.5 text-xs text-slate-700 bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={savingToken}
              className="px-4 py-1.5 text-xs font-semibold text-white bg-slate-900 hover:bg-slate-800 rounded-lg disabled:opacity-50"
            >
              {savingToken ? 'Saving...' : 'Save Token'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Disconnect Confirmation Modal */}
      <Modal
        isOpen={!!disconnectTarget}
        onClose={() => !disconnecting && setDisconnectTarget(null)}
        title="Disconnect Repository"
        maxWidth="sm"
      >
        <div className="space-y-4">
          <p className="text-xs text-slate-700">
            Disconnect <strong>{disconnectTarget?.connection_name}</strong> from this project? Persisted commits and employee profiles remain preserved until re-synced.
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={disconnecting}
              onClick={() => setDisconnectTarget(null)}
              className="px-3 py-1.5 text-xs text-slate-700 bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={disconnecting}
              onClick={handleConfirmDisconnect}
              className="px-4 py-1.5 text-xs font-semibold text-white bg-rose-700 hover:bg-rose-800 rounded-lg disabled:opacity-50"
            >
              {disconnecting ? 'Disconnecting...' : 'Disconnect'}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
};
