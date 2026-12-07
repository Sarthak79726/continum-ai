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
  Users
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { projectApi, sourceApi, documentApi, employeeApi, taskApi } from '../services/api';
import { Project, SourceConnection, ProjectDocument, EmployeeProfile, TaskItem } from '../types';

export const SourceIntegrationsPage: React.FC = () => {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<number | null>(null);
  const [sources, setSources] = useState<SourceConnection[]>([]);
  const [documents, setDocuments] = useState<ProjectDocument[]>([]);
  const [employees, setEmployees] = useState<EmployeeProfile[]>([]);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isSyncing, setIsSyncing] = useState(false);
  const [isConnecting, setIsConnecting] = useState(false);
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

  useEffect(() => {
    let active = true;
    projectApi.list().then((projs) => {
      if (!active) return;
      setProjects(projs);
      if (projs.length > 0) setSelectedProjectId(projs[0].id);
    }).catch((err) => {
      if (active) {
        console.error(err);
        setErrorMessage('Failed to load projects.');
      }
    });
    return () => {
      active = false;
    };
  }, []);

  const loadProjectIntegrationState = async (projId: number) => {
    const reqId = ++projectReqRef.current;
    setIsLoading(true);
    setErrorMessage(null);
    setSources([]);
    setDocuments([]);
    setEmployees([]);
    setTasks([]);

    try {
      const [srcRes, docRes, empRes, taskRes] = await Promise.all([
        sourceApi.listByProject(projId),
        documentApi.list(projId).catch(() => []),
        employeeApi.listByProject(projId).catch(() => []),
        taskApi.list(projId).catch(() => []),
      ]);
      if (reqId !== projectReqRef.current) return;
      setSources(srcRes);
      setDocuments(docRes);
      setEmployees(empRes);
      setTasks(taskRes);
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

  const handleSyncGitHub = async () => {
    if (!selectedProjectId) return;
    try {
      setIsSyncing(true);
      setErrorMessage(null);
      setStatusMessage(null);
      const res = await sourceApi.syncGitHub(selectedProjectId);
      const summary = `Synchronized ${res.repository}: ${res.synced_commits ?? 0} commits, ${res.synced_pull_requests ?? 0} PRs, ${res.contributors_discovered ?? 0} contributors.`;
      setStatusMessage(res.warning ? `${summary} Note: ${res.warning}` : summary);
      await loadProjectIntegrationState(selectedProjectId);
    } catch (err: any) {
      console.error(err);
      const detail = err?.response?.data?.detail;
      setErrorMessage(typeof detail === 'string' && detail ? detail : 'GitHub synchronization failed.');
      await loadProjectIntegrationState(selectedProjectId);
    } finally {
      setIsSyncing(false);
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
              const prsSynced = typeof meta.prs_synced === 'number' ? meta.prs_synced : 0;
              const contributorsCount = typeof meta.contributors_discovered === 'number' ? meta.contributors_discovered : employees.length;
              const branchCount = typeof meta.branch_count === 'number' ? meta.branch_count : 1;
              const syncWarning = meta.sync_warning || meta.last_error;

              return (
                <div key={src.id} className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4 hover:border-slate-700 transition-all shadow-xs">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <div className="w-10 h-10 rounded-xl bg-slate-800 border border-slate-700 flex items-center justify-center text-teal-400">
                        <GitBranch className="w-5 h-5" />
                      </div>
                      <div>
                        <h3 className="text-sm font-bold text-white">{src.connection_name}</h3>
                        <span className="text-[11px] text-slate-400 font-mono">
                          Branch: {src.branch || 'main'} ({branchCount} {branchCount === 1 ? 'branch' : 'branches'})
                        </span>
                      </div>
                    </div>
                    <span className={`text-[10px] px-2 py-0.5 rounded-full font-mono font-bold uppercase ${
                      src.sync_status === 'synced'
                        ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                        : src.sync_status === 'failed'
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

                  <div className="grid grid-cols-3 gap-2 text-xs">
                    <div className="p-2 bg-slate-950/60 rounded-lg border border-slate-800">
                      <span className="text-[10px] text-slate-500 uppercase font-bold block">Commits</span>
                      <span className="text-sm font-bold text-white mt-0.5 block">{commitsSynced}</span>
                    </div>
                    <div className="p-2 bg-slate-950/60 rounded-lg border border-slate-800">
                      <span className="text-[10px] text-slate-500 uppercase font-bold block">PRs</span>
                      <span className="text-sm font-bold text-purple-300 mt-0.5 block">{prsSynced}</span>
                    </div>
                    <div className="p-2 bg-slate-950/60 rounded-lg border border-slate-800">
                      <span className="text-[10px] text-slate-500 uppercase font-bold block">Contributors</span>
                      <span className="text-sm font-bold text-teal-300 mt-0.5 block">{contributorsCount}</span>
                    </div>
                  </div>

                  {syncWarning && (
                    <div className="p-2 rounded-lg bg-amber-950/30 border border-amber-700/40 text-[11px] text-amber-200 leading-relaxed">
                      {syncWarning}
                    </div>
                  )}

                  <div className="flex items-center justify-between pt-3 border-t border-slate-800 text-[11px] text-slate-400">
                    <span className="flex items-center gap-1">
                      <Clock className="w-3.5 h-3.5 text-slate-500" />
                      {src.last_synced_at ? new Date(src.last_synced_at).toLocaleString() : 'Never synced'}
                    </span>
                    <div className="flex items-center gap-2">
                      <Link
                        to="/employee-passport"
                        className="px-2 py-1 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg font-medium flex items-center gap-1"
                      >
                        <Users className="w-3 h-3 text-teal-400" />
                        Passports
                      </Link>
                      <button
                        onClick={handleSyncGitHub}
                        disabled={isSyncing}
                        className="px-2.5 py-1 bg-slate-800 hover:bg-slate-700 text-teal-300 rounded-lg font-semibold flex items-center gap-1 disabled:opacity-50 transition-colors"
                      >
                        <RefreshCw className={`w-3 h-3 ${isSyncing ? 'animate-spin' : ''}`} />
                        {isSyncing ? 'Syncing...' : 'Sync Now'}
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
              <Link to="/blueprint" className="text-slate-400 hover:text-white">
                View Tasks
              </Link>
              <Link to="/employee-passport" className="text-teal-400 hover:text-teal-300 font-semibold flex items-center gap-1">
                Employee Passports <ExternalLink className="w-3 h-3" />
              </Link>
            </div>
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
    </div>
  );
};
