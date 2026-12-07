import React, { useState, useEffect, useRef } from 'react';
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
  Database
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { sourceApi, documentApi, employeeApi, taskApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { SourceConnection, ProjectDocument, EmployeeProfile, TaskItem } from '../types';

export const SourceIntegrationsPage: React.FC = () => {
  const { projects, selectedProjectId, setSelectedProjectId } = useProject();
  const [sources, setSources] = useState<SourceConnection[]>([]);
  const [documents, setDocuments] = useState<ProjectDocument[]>([]);
  const [employees, setEmployees] = useState<EmployeeProfile[]>([]);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [syncingSourceId, setSyncingSourceId] = useState<number | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);
  const [inventory, setInventory] = useState<any | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Connect Modal
  const [showConnectModal, setShowConnectModal] = useState(false);
  const [repoUrl, setRepoUrl] = useState('');
  const [repoOwner, setRepoOwner] = useState('');
  const [repoName, setRepoName] = useState('');
  const [repoBranch, setRepoBranch] = useState('main');
  const [githubToken, setGithubToken] = useState('');

  const projectReqRef = useRef(0);

  const loadProjectIntegrationState = async (projId: number) => {
    const reqId = ++projectReqRef.current;
    setIsLoading(true);
    setErrorMessage(null);
    setSources([]);
    setDocuments([]);
    setEmployees([]);
    setTasks([]);
    setInventory(null);

    try {
      const [srcRes, docRes, empRes, taskRes, invRes] = await Promise.all([
        sourceApi.listByProject(projId),
        documentApi.list(projId).catch(() => []),
        employeeApi.listByProject(projId).catch(() => []),
        taskApi.list(projId).catch(() => []),
        sourceApi.getInventory(projId).catch(() => null),
      ]);
      if (reqId !== projectReqRef.current) return;
      setSources(srcRes);
      setDocuments(docRes);
      setEmployees(empRes);
      setTasks(taskRes);
      setInventory(invRes);
    } catch (err: any) {
      if (reqId !== projectReqRef.current) return;
      console.error(err);
      const detail = err?.response?.data?.detail;
      setErrorMessage(typeof detail === 'string' && detail ? detail : 'Failed to load project source connections.');
    } finally {
      if (reqId === projectReqRef.current) {
        setIsLoading(false);
      }
    }
  };

  useEffect(() => {
    if (!selectedProjectId) return;
    loadProjectIntegrationState(selectedProjectId);
  }, [selectedProjectId]);

  const handleSyncSource = async (sourceId: number, targetBranch?: string) => {
    if (!selectedProjectId) return;
    try {
      setSyncingSourceId(sourceId);
      setErrorMessage(null);
      setStatusMessage(null);
      const res = await sourceApi.syncById(sourceId, targetBranch ? { branch: targetBranch } : {});
      const summary = `Synchronized ${res.repository} (${res.branch}): ${res.synced_commits ?? 0}/${res.commits_discovered ?? res.synced_commits ?? 0} commits, ${res.endpoints_discovered ?? 0} APIs discovered, ${res.contributors_discovered ?? 0} contributors.`;
      setStatusMessage(res.warning ? `${summary} Note: ${res.warning}` : summary);
      await loadProjectIntegrationState(selectedProjectId);
    } catch (err: any) {
      console.error(err);
      const detail = err?.response?.data?.detail;
      setErrorMessage(typeof detail === 'string' && detail ? detail : 'GitHub synchronization failed.');
      await loadProjectIntegrationState(selectedProjectId);
    } finally {
      setSyncingSourceId(null);
    }
  };

  const handleBranchChange = async (sourceId: number, newBranch: string) => {
    if (!selectedProjectId || !newBranch) return;
    try {
      await sourceApi.updateBranch(sourceId, newBranch);
      setStatusMessage(`Switched target branch to '${newBranch}'. Click Sync Now to index this branch.`);
      await loadProjectIntegrationState(selectedProjectId);
    } catch (err: any) {
      setErrorMessage(err?.response?.data?.detail || 'Failed to update branch.');
    }
  };

  const handleDisconnectSource = async (sourceId: number, name: string) => {
    if (!selectedProjectId || !window.confirm(`Disconnect '${name}' from this project?`)) return;
    try {
      await sourceApi.disconnect(sourceId);
      setStatusMessage(`Disconnected ${name}.`);
      await loadProjectIntegrationState(selectedProjectId);
    } catch (err: any) {
      setErrorMessage(err?.response?.data?.detail || 'Failed to disconnect source.');
    }
  };

  const handleConnectGitHub = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProjectId) return;
    try {
      setIsConnecting(true);
      setErrorMessage(null);
      setStatusMessage(null);
      const res = await sourceApi.connectGitHub(selectedProjectId, {
        repo_url: repoUrl.trim() || undefined,
        owner: repoOwner.trim() || undefined,
        repo: repoName.trim() || undefined,
        branch: repoBranch.trim() || undefined,
        token: githubToken.trim() || undefined,
      });
      setShowConnectModal(false);
      setGithubToken('');
      const summary = `Connected ${res.repository} (${res.branch || 'main'}): ${res.synced_commits ?? 0} commits, ${res.synced_pull_requests ?? 0} PRs, ${res.contributors_discovered ?? 0} contributors discovered.`;
      setStatusMessage(res.warning ? `${summary} Note: ${res.warning}` : summary);
      await loadProjectIntegrationState(selectedProjectId);
    } catch (err: any) {
      console.error(err);
      const detail = err?.response?.data?.detail;
      setErrorMessage(typeof detail === 'string' && detail ? detail : 'Failed to connect GitHub repository.');
    } finally {
      setIsConnecting(false);
    }
  };

  const selectedProject = projects.find((p) => p.id === selectedProjectId);
  const processedDocs = documents.filter((d) => d.processing_status === 'processed');
  const openTasksCount = tasks.filter((t) => t.status !== 'completed').length;
  const blockedTasksCount = tasks.filter((t) => t.status === 'blocked').length;

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-teal-500/10 text-teal-700 border border-teal-500/30">
              Multi-Source Ingestion
            </span>
            <span className="text-xs text-slate-600 font-mono">Continuous Institutional Synchronization</span>
          </div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight mt-1 flex items-center gap-2">
            <GitBranch className="w-7 h-7 text-teal-600" />
            Source Repository & Knowledge Connectors
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Connect code repositories, issue trackers, and document hubs to extract evidence and reconstruct contributor ownership.
          </p>
        </div>

        {/* Project Selector & Connect Button */}
        <div className="flex items-center gap-3">
          <select
            value={selectedProjectId || ''}
            onChange={(e) => setSelectedProjectId(Number(e.target.value))}
            className="bg-white text-slate-800 text-xs font-medium px-3 py-2 rounded-lg border border-slate-300 shadow-xs"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <button
            onClick={() => {
              setErrorMessage(null);
              setShowConnectModal(true);
            }}
            disabled={!selectedProjectId}
            className="px-3.5 py-2 bg-teal-600 hover:bg-teal-500 text-white text-xs font-semibold rounded-xl flex items-center gap-1.5 transition-all shadow-xs disabled:opacity-50"
          >
            <Plus className="w-4 h-4" />
            Connect Source
          </button>
        </div>
      </div>

      {errorMessage && (
        <div className="p-3 bg-rose-500/10 border border-rose-500/40 rounded-xl text-rose-700 text-xs flex items-center justify-between">
          <span className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
            {errorMessage}
          </span>
          <button onClick={() => setErrorMessage(null)} className="text-rose-600 hover:text-rose-900 font-bold">✕</button>
        </div>
      )}

      {statusMessage && (
        <div className="p-3 bg-teal-500/10 border border-teal-500/40 rounded-xl text-teal-800 text-xs flex items-center justify-between">
          <span>{statusMessage}</span>
          <button onClick={() => setStatusMessage(null)} className="text-teal-700 hover:text-teal-950 font-bold">✕</button>
        </div>
      )}

      {isLoading ? (
        <div className="p-12 text-center bg-slate-900 border border-slate-800 rounded-2xl text-slate-400 text-xs">
          Loading connected sources for {selectedProject?.name || 'project'}...
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
          {/* GitHub Card(s) */}
          {sources.length > 0 ? (
            sources.map((src) => {
              const meta = src.metadata_json || {};
              const commitsSynced = typeof meta.commits_synced === 'number' ? meta.commits_synced : 0;
              const commitsDiscovered = typeof meta.commits_discovered === 'number' ? meta.commits_discovered : commitsSynced;
              const prsSynced = typeof meta.prs_synced === 'number' ? meta.prs_synced : 0;
              const contributorsCount = typeof meta.contributors_discovered === 'number' ? meta.contributors_discovered : employees.length;
              const branchCount = typeof meta.branch_count === 'number' ? meta.branch_count : 1;
              const branchesList: string[] = Array.isArray(meta.branches) ? meta.branches : [src.branch || 'main'];
              const filesAnalyzed = typeof meta.code_files_analyzed === 'number' ? meta.code_files_analyzed : 0;
              const filesTotal = typeof meta.tree_file_count === 'number' ? meta.tree_file_count : 0;
              const syncWarning = meta.sync_warning || meta.last_error;
              const isCardSyncing = syncingSourceId === src.id;
              const isFailureStatus = ['failed', 'rate_limited', 'auth_failed'].includes(src.sync_status);

              return (
                <div key={src.id} className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4 hover:border-slate-700 transition-all shadow-xs">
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
                            onChange={(e) => handleBranchChange(src.id, e.target.value)}
                            className="bg-slate-800 text-[11px] text-slate-200 font-mono px-1.5 py-0.5 rounded border border-slate-700 focus:outline-hidden"
                          >
                            {!branchesList.includes(src.branch || 'main') && (
                              <option value={src.branch || 'main'}>{src.branch || 'main'}</option>
                            )}
                            {branchesList.map((b) => (
                              <option key={b} value={b}>{b}</option>
                            ))}
                          </select>
                          <span className="text-[10px] text-slate-400 font-mono">
                            ({branchCount} {branchCount === 1 ? 'branch' : 'branches'})
                          </span>
                        </div>
                      </div>
                    </div>
                    <span className={`text-[10px] px-2 py-0.5 rounded-full font-mono font-bold uppercase shrink-0 ${
                      src.sync_status === 'synced'
                        ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                        : isFailureStatus
                        ? 'bg-rose-500/20 text-rose-300 border border-rose-500/30'
                        : 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                    }`}>
                      {src.sync_status}
                    </span>
                  </div>

                  {src.repository_url && (
                    <a
                      href={src.repository_url}
                      target="_blank"
                      rel="noreferrer"
                      className="text-xs font-mono text-slate-400 hover:text-teal-300 bg-slate-950 p-2.5 rounded-lg border border-slate-800/80 break-all block"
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
                    <div className={`p-2 rounded-lg text-[11px] leading-relaxed border ${
                      isFailureStatus
                        ? 'bg-rose-950/40 border-rose-700/40 text-rose-200'
                        : 'bg-amber-950/30 border-amber-700/40 text-amber-200'
                    }`}>
                      {syncWarning}
                    </div>
                  )}

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-800 text-[11px] text-slate-400">
                    <span className="flex items-center gap-1">
                      <Clock className="w-3.5 h-3.5 text-slate-500" />
                      {src.last_synced_at ? new Date(src.last_synced_at).toLocaleString() : 'Never synced'}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <Link
                        to={`/employees?projectId=${selectedProjectId || ''}`}
                        className="px-2 py-1 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg font-medium flex items-center gap-1"
                      >
                        <Users className="w-3 h-3 text-teal-400" />
                        Passports
                      </Link>
                      <button
                        type="button"
                        onClick={() => handleSyncSource(src.id, src.branch)}
                        disabled={syncingSourceId !== null}
                        className="px-2.5 py-1 bg-slate-800 hover:bg-slate-700 text-teal-300 rounded-lg font-semibold flex items-center gap-1 disabled:opacity-50 transition-colors"
                      >
                        <RefreshCw className={`w-3 h-3 ${isCardSyncing ? 'animate-spin' : ''}`} />
                        {isCardSyncing ? 'Syncing...' : 'Sync Now'}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDisconnectSource(src.id, src.connection_name)}
                        title="Disconnect repository"
                        className="p-1 text-slate-400 hover:text-rose-400 rounded hover:bg-slate-800 transition-colors"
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
                <p className="text-xs text-slate-400 leading-relaxed">
                  Connect a public or private GitHub repository to ingest commit history, contributor identities, PRs, issues, and documentation.
                </p>
              </div>
              <button
                onClick={() => setShowConnectModal(true)}
                className="w-full py-2 bg-teal-600 hover:bg-teal-500 text-white rounded-lg text-xs font-semibold transition-colors"
              >
                Connect GitHub Repository
              </button>
            </div>
          )}

          {/* Project Documents Hub (Real Project Data) */}
          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4 hover:border-slate-700 transition-all shadow-xs flex flex-col justify-between">
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="w-10 h-10 rounded-xl bg-slate-800 border border-slate-700 flex items-center justify-center text-teal-400">
                    <FileText className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-sm font-bold text-white">Project Document Vault</h3>
                    <span className="text-[11px] text-slate-400 font-mono">PDF, DOCX, CSV, TXT, MD</span>
                  </div>
                </div>
                <span className={`text-[10px] px-2 py-0.5 rounded-full font-mono font-bold uppercase ${
                  processedDocs.length > 0
                    ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                    : 'bg-slate-800 text-slate-400 border border-slate-700'
                }`}>
                  {processedDocs.length > 0 ? 'Indexed' : 'Empty'}
                </span>
              </div>

              <p className="text-xs text-slate-400 leading-relaxed">
                {documents.length > 0
                  ? `${processedDocs.length} of ${documents.length} project documents and ingested repository files are chunked and indexed for grounded retrieval.`
                  : `No documents uploaded or indexed for ${selectedProject?.name || 'this project'} yet. Upload project documents or connect a GitHub repository.`}
              </p>

              <div className="p-2.5 bg-slate-950/60 rounded-lg border border-slate-800 text-xs flex items-center justify-between text-slate-300">
                <span>Indexed Files:</span>
                <span className="font-mono text-teal-400 font-bold">{documents.length}</span>
              </div>
            </div>

            <div className="pt-3 border-t border-slate-800 flex justify-end">
              <Link
                to="/documents"
                className="text-xs text-teal-400 hover:text-teal-300 font-semibold flex items-center gap-1"
              >
                Manage Documents <ExternalLink className="w-3 h-3" />
              </Link>
            </div>
          </div>

          {/* Issues, Tasks & Contributors Card (Real Project Data) */}
          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4 hover:border-slate-700 transition-all shadow-xs flex flex-col justify-between">
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="w-10 h-10 rounded-xl bg-slate-800 border border-slate-700 flex items-center justify-center text-sky-400">
                    <Layers className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-sm font-bold text-white">Contributors & Issue Tracker</h3>
                    <span className="text-[11px] text-slate-400 font-mono">Project Telemetry</span>
                  </div>
                </div>
                <span className={`text-[10px] px-2 py-0.5 rounded-full font-mono font-bold uppercase ${
                  employees.length > 0 || tasks.length > 0
                    ? 'bg-sky-500/20 text-sky-300 border border-sky-500/30'
                    : 'bg-slate-800 text-slate-400 border border-slate-700'
                }`}>
                  {employees.length > 0 || tasks.length > 0 ? 'Active' : 'Unlinked'}
                </span>
              </div>

              <p className="text-xs text-slate-400 leading-relaxed">
                {employees.length > 0 || tasks.length > 0
                  ? `${employees.length} contributor profiles discovered and ${tasks.length} project tasks/issues tracked (${openTasksCount} open, ${blockedTasksCount} blocked).`
                  : 'No external issue tracker or repository contributors linked yet. Connect a repository or add tasks in Continuity Blueprint.'}
              </p>

              <div className="p-2.5 bg-slate-950/60 rounded-lg border border-slate-800 text-xs flex items-center justify-between text-slate-300">
                <span>Contributor Profiles:</span>
                <span className="font-mono text-sky-400 font-bold">{employees.length}</span>
              </div>
            </div>

            <div className="pt-3 border-t border-slate-800 flex justify-between items-center text-xs">
              <Link to={`/tasks?projectId=${selectedProjectId || ''}`} className="text-slate-300 hover:text-white">
                View Tasks
              </Link>
              <Link to={`/employees?projectId=${selectedProjectId || ''}`} className="text-teal-400 hover:text-teal-300 font-semibold flex items-center gap-1">
                Employee Passports <ExternalLink className="w-3 h-3" />
              </Link>
            </div>
          </div>
        </div>
      )}

      {/* Deterministic Static & AST Repository Intelligence Inventory */}
      {!isLoading && inventory && (sources.length > 0 || inventory.endpoints?.length > 0 || inventory.schemas?.length > 0) && (
        <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-white flex items-center gap-2">
                <Code2 className="w-4 h-4 text-teal-400" />
                Static Code & AST Intelligence Inventory
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Parsed safely from repository source trees without executing untrusted repository code.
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
                <ul className="space-y-1 max-h-36 overflow-y-auto">
                  {inventory.endpoints.slice(0, 12).map((ep: any, idx: number) => (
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
                <ul className="space-y-1 max-h-36 overflow-y-auto">
                  {inventory.schemas.slice(0, 12).map((s: any, idx: number) => (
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
                <div className="text-[10px] font-mono text-slate-400 break-words">
                  Env names: {inventory.env_vars.slice(0, 10).join(', ')}
                </div>
              ) : (
                <p className="text-[11px] text-slate-400">No environment variable keys detected.</p>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Extensible Enterprise Connectors (Honest Not Connected Status) */}
      {!isLoading && (
        <div className="bg-white border border-slate-200 rounded-2xl p-5">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
              External Organization Connectors (Extensible Architecture)
            </h3>
            <span className="text-[11px] text-slate-500">Live OAuth credentials required to activate</span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
            {[
              { name: 'Jira / Linear', desc: 'Sprint tickets & blocker history' },
              { name: 'GitLab', desc: 'Merge requests & pipelines' },
              { name: 'Slack / MS Teams', desc: 'Incident & decision threads' },
              { name: 'Confluence / Notion / Drive', desc: 'Runbooks & architecture specs' },
            ].map((conn) => (
              <div key={conn.name} className="p-3 bg-slate-50 border border-slate-200 rounded-xl">
                <div className="flex items-center justify-between gap-1 mb-1">
                  <span className="font-semibold text-slate-800">{conn.name}</span>
                  <span className="text-[10px] font-mono px-1.5 py-0.5 bg-slate-200 text-slate-700 rounded">
                    Not Connected
                  </span>
                </div>
                <p className="text-[11px] text-slate-500">{conn.desc}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Connect Modal */}
      {showConnectModal && (
        <div className="fixed inset-0 bg-slate-950/80 backdrop-blur-xs flex items-center justify-center p-4 z-50 animate-fadeIn">
          <div className="bg-slate-900 border border-slate-800 rounded-2xl max-w-lg w-full p-6 shadow-2xl">
            <h3 className="text-lg font-bold text-white flex items-center gap-2">
              <GitBranch className="w-5 h-5 text-teal-400" />
              Connect GitHub Repository
            </h3>
            <p className="text-xs text-slate-400 mt-1">
              Paste a GitHub repository URL or enter owner and repository name to ingest contributors, commit history, PRs, issues, and code documentation.
            </p>

            <form onSubmit={handleConnectGitHub} className="mt-4 space-y-4">
              <div>
                <label className="text-xs font-medium text-slate-300">GitHub Repository URL (Optional if Owner/Repo filled)</label>
                <input
                  type="text"
                  value={repoUrl}
                  onChange={(e) => setRepoUrl(e.target.value)}
                  placeholder="https://github.com/owner/repository"
                  className="w-full mt-1.5 bg-slate-800 text-slate-200 text-xs p-2.5 rounded-lg border border-slate-700"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-medium text-slate-300">Repo Owner</label>
                  <input
                    type="text"
                    value={repoOwner}
                    onChange={(e) => setRepoOwner(e.target.value)}
                    placeholder="e.g. surajsingh4507-del"
                    required={!repoUrl.trim()}
                    className="w-full mt-1.5 bg-slate-800 text-slate-200 text-xs p-2.5 rounded-lg border border-slate-700"
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-slate-300">Repository Name</label>
                  <input
                    type="text"
                    value={repoName}
                    onChange={(e) => setRepoName(e.target.value)}
                    placeholder="e.g. Smart-Review-Analyzer"
                    required={!repoUrl.trim()}
                    className="w-full mt-1.5 bg-slate-800 text-slate-200 text-xs p-2.5 rounded-lg border border-slate-700"
                  />
                </div>
              </div>

              <div>
                <label className="text-xs font-medium text-slate-300">Branch</label>
                <input
                  type="text"
                  value={repoBranch}
                  onChange={(e) => setRepoBranch(e.target.value)}
                  placeholder="main"
                  className="w-full mt-1.5 bg-slate-800 text-slate-200 text-xs p-2.5 rounded-lg border border-slate-700"
                />
              </div>

              <div>
                <label className="text-xs font-medium text-slate-300">
                  GitHub Personal Access Token <span className="text-slate-500">(Optional for Public Repos; avoids 60/hr rate limit)</span>
                </label>
                <input
                  type="password"
                  value={githubToken}
                  onChange={(e) => setGithubToken(e.target.value)}
                  placeholder="ghp_xxxxxxxxxxxxxxxxxxxx"
                  className="w-full mt-1.5 bg-slate-800 text-slate-200 text-xs p-2.5 rounded-lg border border-slate-700"
                />
              </div>

              <div className="flex items-center justify-end gap-3 pt-3 border-t border-slate-800">
                <button
                  type="button"
                  onClick={() => setShowConnectModal(false)}
                  disabled={isConnecting}
                  className="px-4 py-2 text-xs text-slate-400 hover:text-white"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isConnecting}
                  className="px-4 py-2 bg-teal-600 hover:bg-teal-500 text-white text-xs font-semibold rounded-lg shadow-sm disabled:opacity-50"
                >
                  {isConnecting ? 'Connecting & Syncing...' : 'Connect & Synchronize'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Deterministic Static & AST Repository Intelligence Inventory */}
      {!isLoading && inventory && (sources.length > 0 || inventory.endpoints?.length > 0 || inventory.schemas?.length > 0) && (
        <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-white flex items-center gap-2">
                <Code2 className="w-4 h-4 text-teal-400" />
                Static Code & AST Intelligence Inventory
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Parsed safely from repository source trees without executing untrusted repository code.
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
                <ul className="space-y-1 max-h-36 overflow-y-auto">
                  {inventory.endpoints.slice(0, 12).map((ep: any, idx: number) => (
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
                <ul className="space-y-1 max-h-36 overflow-y-auto">
                  {inventory.schemas.slice(0, 12).map((s: any, idx: number) => (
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
                <div className="text-[10px] font-mono text-slate-400 break-words">
                  Env names: {inventory.env_vars.slice(0, 10).join(', ')}
                </div>
              ) : (
                <p className="text-[11px] text-slate-400">No environment variable keys detected.</p>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Extensible Enterprise Connectors (Honest Not Connected Status) */}
      {!isLoading && (
        <div className="bg-white border border-slate-200 rounded-2xl p-5">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
              External Organization Connectors (Extensible Architecture)
            </h3>
            <span className="text-[11px] text-slate-500">Live OAuth credentials required to activate</span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
            {[
              { name: 'Jira / Linear', desc: 'Sprint tickets & blocker history' },
              { name: 'GitLab', desc: 'Merge requests & pipelines' },
              { name: 'Slack / MS Teams', desc: 'Incident & decision threads' },
              { name: 'Confluence / Notion / Drive', desc: 'Runbooks & architecture specs' },
            ].map((conn) => (
              <div key={conn.name} className="p-3 bg-slate-50 border border-slate-200 rounded-xl">
                <div className="flex items-center justify-between gap-1 mb-1">
                  <span className="font-semibold text-slate-800">{conn.name}</span>
                  <span className="text-[10px] font-mono px-1.5 py-0.5 bg-slate-200 text-slate-700 rounded">
                    Not Connected
                  </span>
                </div>
                <p className="text-[11px] text-slate-500">{conn.desc}</p>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
