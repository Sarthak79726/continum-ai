import React, { useState, useEffect, useMemo, useRef } from 'react';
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
  ShieldCheck,
  Lock,
  Globe,
  CheckSquare,
  Square,
  SlidersHorizontal,
  Unlink,
  Search,
  ChevronDown,
  ChevronUp,
} from 'lucide-react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { sourceApi, documentApi, employeeApi, taskApi, jobApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import {
  BackgroundJobItem,
  GitHubAppInstallationItem,
  GitHubAppRepoCandidate,
  SourceConnection,
} from '../types';
import { EmptyState } from '../components/common/EmptyState';
import { Modal } from '../components/common/Modal';
import { SkeletonCardGrid } from '../components/common/Skeleton';

export const SourceIntegrationsPage: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const { projects, selectedProjectId, selectedProject, setSelectedProjectId, loadingProjects } = useProject();

  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // GitHub App Onboarding & Repo Selector State
  const [launchingGitHubApp, setLaunchingGitHubApp] = useState(false);
  const [completingCallback, setCompletingCallback] = useState(false);
  const [selectorInstallation, setSelectorInstallation] = useState<GitHubAppInstallationItem | null>(null);
  const [availableRepos, setAvailableRepos] = useState<GitHubAppRepoCandidate[]>([]);
  const [loadingRepos, setLoadingRepos] = useState(false);
  const [repoSearch, setRepoSearch] = useState('');
  const [selectedRepoNames, setSelectedRepoNames] = useState<Record<string, boolean>>({});
  const [importRetentionPolicy, setImportRetentionPolicy] = useState<'preserve_snapshots' | 'purge_on_revoke'>('preserve_snapshots');
  const [importingRepos, setImportingRepos] = useState(false);
  const [disconnectAppTarget, setDisconnectAppTarget] = useState<GitHubAppInstallationItem | null>(null);
  const [disconnectingApp, setDisconnectingApp] = useState(false);

  // Public URL / Optional Advanced PAT Connect Modal
  const [showConnectModal, setShowConnectModal] = useState(false);
  const [showAdvancedPat, setShowAdvancedPat] = useState(false);
  const [repoUrl, setRepoUrl] = useState('');
  const [repoOwner, setRepoOwner] = useState('');
  const [repoName, setRepoName] = useState('');
  const [repoBranch, setRepoBranch] = useState('main');
  const [githubToken, setGithubToken] = useState('');
  const [connectError, setConnectError] = useState<string | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);

  // Optional PAT Token Update Modal (Advanced fallback)
  const [tokenTarget, setTokenTarget] = useState<SourceConnection | null>(null);
  const [newToken, setNewToken] = useState('');
  const [savingToken, setSavingToken] = useState(false);

  // Disconnect Repository Confirmation Modal
  const [disconnectTarget, setDisconnectTarget] = useState<SourceConnection | null>(null);
  const [disconnecting, setDisconnecting] = useState(false);

  const {
    data: githubAppData,
    refetch: refetchGitHubApp,
  } = useQuery({
    queryKey: ['github-app-status'],
    queryFn: () => sourceApi.getGitHubAppStatus(),
    staleTime: 120_000,
  });

  const { data: sources = [], isLoading: loadingSources, error: sourcesErr, refetch: refetchSources } = useQuery({
    queryKey: queryKeys.sources(selectedProjectId),
    queryFn: () => sourceApi.listByProject(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const { data: documents = [] } = useQuery({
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

  const { data: tasks = [] } = useQuery({
    queryKey: queryKeys.tasks(selectedProjectId),
    queryFn: () => taskApi.list(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const { data: inventory } = useQuery({
    queryKey: queryKeys.inventory(selectedProjectId),
    queryFn: () => sourceApi.getInventory(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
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

  const prevProjectIdRef = useRef<number | null>(selectedProjectId);
  const processedCallbackRef = useRef<string | null>(null);

  useEffect(() => {
    const prev = prevProjectIdRef.current;
    prevProjectIdRef.current = selectedProjectId;
    if (prev !== null && selectedProjectId !== null && prev !== selectedProjectId) {
      setActiveJobId(null);
      setStatusMessage(null);
      setErrorMessage(null);
    }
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

  const openRepositorySelector = async (inst: GitHubAppInstallationItem, preloadedRepos?: GitHubAppRepoCandidate[]) => {
    setSelectorInstallation(inst);
    setSelectedRepoNames({});
    setRepoSearch('');
    if (preloadedRepos && preloadedRepos.length > 0) {
      setAvailableRepos(preloadedRepos);
      return;
    }
    try {
      setLoadingRepos(true);
      const data = await sourceApi.listInstallationRepos(inst.id, true, 1);
      setAvailableRepos(data.repositories || []);
    } catch (err: any) {
      setErrorMessage(err?.response?.data?.detail || 'Failed to load repositories from GitHub App installation.');
      setSelectorInstallation(null);
    } finally {
      setLoadingRepos(false);
    }
  };

  // Handle GitHub App installation / OAuth callback query params (?installation_id=...&state=... or ?code=...&state=...)
  useEffect(() => {
    const instIdRaw = searchParams.get('installation_id');
    const stateTok = searchParams.get('state');
    const setupAction = searchParams.get('setup_action') || undefined;
    const code = searchParams.get('code') || undefined;
    if (!instIdRaw && !code) return;

    const instIdNum = instIdRaw ? Number(instIdRaw) : undefined;
    if (instIdRaw && (!Number.isFinite(instIdNum) || (instIdNum ?? 0) <= 0)) return;

    const callbackKey = `${instIdNum ?? 'nocid'}:${stateTok || 'nostate'}:${code ? 'hascode' : 'nocode'}:${setupAction || ''}`;

    // If GitHub redirected without CSRF state (e.g. Setup URL triggered on installation update),
    // never trust installation_id alone: refresh if already owned, trigger state-bound OAuth verification if enabled,
    // or show actionable setup instructions.
    if (!stateTok) {
      if (!githubAppData) return;
      if (processedCallbackRef.current === callbackKey) return;
      processedCallbackRef.current = callbackKey;
      setSearchParams({}, { replace: true });
      const existing = instIdNum
        ? (githubAppData.installations || []).find(
            (i: GitHubAppInstallationItem) => Number(i.installation_id) === instIdNum
          )
        : undefined;
      if (existing) {
        setStatusMessage(`Refreshed repositories for GitHub installation '${existing.account_login}'.`);
        void openRepositorySelector(existing);
      } else if (githubAppData.github_app?.oauth_user_verification_configured) {
        setStatusMessage('Verifying your GitHub installation ownership via GitHub OAuth...');
        void handleConnectGitHubApp('oauth');
      } else {
        setErrorMessage(
          instIdNum
            ? `GitHub redirected back with installation #${instIdNum} (${setupAction || 'update'}) without a security state token, and GitHub User OAuth verification (GITHUB_APP_CLIENT_ID / GITHUB_APP_CLIENT_SECRET) is not configured on the backend. Continuum AI will not trust an unverified installation_id. Enable OAuth credentials on the backend or check "Redirect on update" on GitHub.`
            : 'GitHub redirected back without a security state token. Please start again from Connect GitHub.'
        );
      }
      return;
    }

    if (processedCallbackRef.current === callbackKey || completingCallback) return;
    processedCallbackRef.current = callbackKey;

    setCompletingCallback(true);
    setErrorMessage(null);

    sourceApi
      .completeGitHubAppCallback({
        installation_id: instIdNum,
        state: stateTok,
        setup_action: setupAction,
        code,
      })
      .then(async (res) => {
        setSearchParams({}, { replace: true });
        if (res.project_id && res.project_id !== selectedProjectId) {
          prevProjectIdRef.current = res.project_id;
          setSelectedProjectId(res.project_id);
        }
        await queryClient.invalidateQueries({ queryKey: ['github-app-status'] });
        await refetchGitHubApp();
        const linkedCount = Array.isArray(res.installations) ? res.installations.length : 1;
        setStatusMessage(
          linkedCount > 1
            ? `Connected ${linkedCount} GitHub App installations. Select repositories below to import.`
            : `Connected GitHub ${res.installation?.account_type === 'Organization' ? 'organization' : 'account'} '${res.installation?.account_login}'. Select repositories below to import.`
        );
        if (res.installation) {
          await openRepositorySelector(res.installation, res.repositories || []);
        }
      })
      .catch((err: any) => {
        setSearchParams({}, { replace: true });
        setErrorMessage(err?.response?.data?.detail || 'GitHub App authorization verification failed.');
      })
      .finally(() => {
        setCompletingCallback(false);
      });
  }, [searchParams, githubAppData]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleConnectGitHubApp = async (mode: 'auto' | 'install' | 'oauth' = 'auto') => {
    try {
      setLaunchingGitHubApp(true);
      setErrorMessage(null);
      const res = await sourceApi.createGitHubAppInstallUrl({
        project_id: selectedProjectId || undefined,
        redirect_path: '/sources',
        mode,
      });
      if (res.install_url) {
        window.location.assign(res.install_url);
      }
    } catch (err: any) {
      setErrorMessage(
        err?.response?.data?.detail ||
          'GitHub App is not configured on the backend yet. Configure GITHUB_APP_ID, GITHUB_APP_SLUG, and GITHUB_APP_PRIVATE_KEY, or use Import Repository URL below.'
      );
      setLaunchingGitHubApp(false);
    }
  };

  const handleImportSelectedRepos = async () => {
    if (!selectorInstallation || !selectedProjectId) return;
    const chosen = availableRepos.filter((r) => selectedRepoNames[r.full_name]);
    if (chosen.length === 0) return;

    try {
      setImportingRepos(true);
      setErrorMessage(null);
      const res = await sourceApi.importGitHubAppRepos(
        selectedProjectId,
        {
          installation_db_id: selectorInstallation.id,
          repositories: chosen.map((r) => ({
            owner: r.owner,
            repo: r.name,
            branch: r.default_branch || 'main',
          })),
          retention_policy: importRetentionPolicy,
        },
        true
      );
      setSelectorInstallation(null);
      setSelectedRepoNames({});
      if (res.job_id) {
        setActiveJobId(res.job_id);
      }
      setStatusMessage(
        `Queued GitHub App import for ${res.imported_count} repository(ies) under '${selectorInstallation.account_login}'.`
      );
      invalidateProjectScope(selectedProjectId);
      await refetchSources();
    } catch (err: any) {
      setErrorMessage(err?.response?.data?.detail || 'Failed to import selected GitHub repositories.');
    } finally {
      setImportingRepos(false);
    }
  };

  const handleDisconnectAppInstallation = async () => {
    if (!disconnectAppTarget) return;
    try {
      setDisconnectingApp(true);
      await sourceApi.disconnectGitHubAppInstallation(disconnectAppTarget.id);
      setStatusMessage(`Disconnected GitHub App installation '${disconnectAppTarget.account_login}'.`);
      setDisconnectAppTarget(null);
      await refetchGitHubApp();
      invalidateProjectScope(selectedProjectId);
      await refetchSources();
    } catch (err: any) {
      setErrorMessage(err?.response?.data?.detail || 'Failed to disconnect GitHub App installation.');
    } finally {
      setDisconnectingApp(false);
    }
  };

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

  const handleResumeSource = async (sourceId: number) => {
    if (!selectedProjectId) return;
    try {
      setErrorMessage(null);
      setStatusMessage(null);
      const res = await sourceApi.resumeSync(sourceId, true);
      if (res.job_id) {
        setActiveJobId(res.job_id);
        setStatusMessage(`Resumed unfinished synchronization (Job #${res.job_id}).`);
      }
      invalidateProjectScope(selectedProjectId);
    } catch (err: any) {
      setErrorMessage(err?.response?.data?.detail || 'Failed to resume GitHub synchronization.');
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

  const handleRetentionChange = async (sourceId: number, nextPolicy: string) => {
    if (!selectedProjectId) return;
    try {
      await sourceApi.updateRetentionPolicy(sourceId, nextPolicy);
      setStatusMessage(`Updated revocation retention policy to '${nextPolicy}'.`);
      await refetchSources();
    } catch (err: any) {
      setErrorMessage(err?.response?.data?.detail || 'Failed to update retention policy.');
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
          ? `Updated optional PAT credentials (${res.auth_token_preview}) for ${tokenTarget.connection_name}.`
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
      setShowAdvancedPat(false);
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

  const filteredCandidateRepos = useMemo(() => {
    const q = repoSearch.trim().toLowerCase();
    if (!q) return availableRepos;
    return availableRepos.filter(
      (r) =>
        r.full_name.toLowerCase().includes(q) ||
        (r.description || '').toLowerCase().includes(q) ||
        (r.language || '').toLowerCase().includes(q)
    );
  }, [availableRepos, repoSearch]);

  const selectedRepoCount = Object.values(selectedRepoNames).filter(Boolean).length;
  const appConfig = githubAppData?.github_app;
  const installations: GitHubAppInstallationItem[] = githubAppData?.installations || [];

  const processedDocs = documents.filter((d) => d.processing_status === 'processed');
  const openTasksCount = tasks.filter((t) => t.status !== 'completed').length;
  const blockedTasksCount = tasks.filter((t) => t.status === 'blocked').length;

  return (
    <div className="space-y-6">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-teal-50 text-teal-800 border border-teal-200">
              GitHub App & AST Ingestion
            </span>
            <span className="text-xs text-slate-600 font-mono">
              {appConfig?.configured ? 'Short-Lived Installation Tokens' : 'Public URL & Optional Fallback'}
            </span>
          </div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight mt-1 flex items-center gap-2">
            <GitBranch className="w-6 h-6 text-teal-700" />
            Source Integrations & Repository Onboarding
          </h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Authorize your personal account or GitHub organization via the GitHub App to import public or private repositories with automatic webhooks and short-lived tokens.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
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
            onClick={() => void handleConnectGitHubApp()}
            disabled={launchingGitHubApp || completingCallback}
            className="px-3.5 py-2 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold rounded-lg flex items-center gap-1.5 transition-all shadow-xs disabled:opacity-50"
          >
            <ShieldCheck className="w-4 h-4 text-teal-400" />
            {launchingGitHubApp ? 'Redirecting to GitHub...' : 'Connect GitHub'}
          </button>
          <button
            type="button"
            onClick={() => {
              setConnectError(null);
              setShowAdvancedPat(false);
              setShowConnectModal(true);
            }}
            disabled={!selectedProjectId}
            className="px-3.5 py-2 bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold rounded-lg flex items-center gap-1.5 transition-all shadow-xs disabled:opacity-50"
          >
            <Plus className="w-4 h-4" />
            Import Repository URL
          </button>
        </div>
      </div>

      {/* GitHub App Connected Accounts & Organizations */}
      <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-teal-700" />
              GitHub App Installations
            </h2>
            <p className="text-xs text-slate-600 mt-0.5">
              Read-only repository permissions, automatic token renewal, and real-time webhook synchronization without manual PAT setup.
            </p>
          </div>
          {appConfig && (
            <span
              className={`text-[11px] font-mono px-2.5 py-1 rounded-full border font-semibold ${
                appConfig.configured && appConfig.jwt_signing_ready !== false
                  ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                  : appConfig.configured && appConfig.jwt_signing_ready === false
                  ? 'bg-rose-50 text-rose-800 border-rose-200'
                  : 'bg-amber-50 text-amber-800 border-amber-200'
              }`}
            >
              {!appConfig.configured
                ? 'GitHub App Env Unconfigured'
                : appConfig.jwt_signing_ready === false
                ? `Invalid Private Key (${appConfig.key_diagnostic || 'malformed'})`
                : `App Ready (${appConfig.app_slug})`}
            </span>
          )}
        </div>

        {appConfig?.configured && appConfig?.jwt_signing_ready === false && (
          <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-rose-900 text-xs space-y-1">
            <div className="font-semibold flex items-center gap-1.5">
              <AlertTriangle className="w-4 h-4 text-rose-700 shrink-0" />
              Backend GITHUB_APP_PRIVATE_KEY failed RSA PEM validation ({appConfig.key_diagnostic}).
            </div>
            <p className="text-rose-800">
              In GitHub App Settings → General → Private keys, generate/download the <code>.pem</code> file and paste its full contents (beginning with <code>-----BEGIN RSA PRIVATE KEY-----</code>) into Render&apos;s <code>GITHUB_APP_PRIVATE_KEY</code> environment variable.
            </p>
          </div>
        )}

        {completingCallback && (
          <div className="p-3 bg-teal-50 border border-teal-200 rounded-xl text-teal-900 text-xs flex items-center gap-2">
            <RefreshCw className="w-4 h-4 animate-spin text-teal-700" />
            Verifying GitHub App installation and loading accessible repositories...
          </div>
        )}

        {installations.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {installations.map((inst) => (
              <div
                key={inst.id}
                className="p-4 bg-slate-50 border border-slate-200 rounded-xl flex flex-col justify-between gap-3"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3 min-w-0">
                    {inst.account_avatar_url ? (
                      <img
                        src={inst.account_avatar_url}
                        alt={inst.account_login}
                        className="w-9 h-9 rounded-lg border border-slate-300 shrink-0"
                      />
                    ) : (
                      <div className="w-9 h-9 rounded-lg bg-slate-200 flex items-center justify-center text-slate-700 font-bold text-xs shrink-0">
                        {inst.account_login.slice(0, 2).toUpperCase()}
                      </div>
                    )}
                    <div className="min-w-0">
                      <div className="text-sm font-bold text-slate-900 truncate">{inst.account_login}</div>
                      <div className="text-[11px] text-slate-600 flex items-center gap-1.5">
                        <span>{inst.account_type === 'Organization' ? 'GitHub Organization' : 'Personal Account'}</span>
                        <span>·</span>
                        <span className="font-mono">
                          {inst.repository_selection === 'all' ? 'All repositories' : `${inst.repo_count} selected repo(s)`}
                        </span>
                      </div>
                    </div>
                  </div>
                  <span
                    className={`text-[10px] font-mono font-bold uppercase px-2 py-0.5 rounded-full border shrink-0 ${
                      inst.status === 'active'
                        ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                        : 'bg-rose-50 text-rose-800 border-rose-200'
                    }`}
                  >
                    {inst.status}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-200">
                  <button
                    type="button"
                    disabled={!selectedProjectId || inst.status !== 'active'}
                    onClick={() => void openRepositorySelector(inst)}
                    className="px-3 py-1.5 bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold rounded-lg flex items-center gap-1.5 disabled:opacity-50"
                  >
                    <CheckSquare className="w-3.5 h-3.5" />
                    Select Repositories
                  </button>
                  <a
                    href={
                      inst.account_type === 'Organization'
                        ? `https://github.com/organizations/${inst.account_login}/settings/installations/${inst.installation_id}`
                        : `https://github.com/settings/installations/${inst.installation_id}`
                    }
                    target="_blank"
                    rel="noreferrer"
                    className="px-3 py-1.5 bg-white hover:bg-slate-100 text-slate-700 border border-slate-300 text-xs font-semibold rounded-lg flex items-center gap-1.5"
                  >
                    <SlidersHorizontal className="w-3.5 h-3.5" />
                    Manage Repository Access
                    <ExternalLink className="w-3 h-3" />
                  </a>
                  <button
                    type="button"
                    onClick={() => setDisconnectAppTarget(inst)}
                    className="ml-auto px-2.5 py-1.5 text-rose-700 hover:bg-rose-50 rounded-lg text-xs font-semibold flex items-center gap-1"
                  >
                    <Unlink className="w-3.5 h-3.5" />
                    Disconnect GitHub
                  </button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="p-4 bg-slate-50 border border-dashed border-slate-300 rounded-xl flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="text-xs text-slate-700 space-y-1">
              <div className="font-semibold text-slate-900">No GitHub App installation connected to your account yet.</div>
              <p className="text-slate-600">
                Click <strong>Connect GitHub</strong> to install the app and select repositories — no manual PAT required. Public repositories can also be imported directly by URL.
              </p>
              {appConfig?.configured && appConfig?.jwt_signing_ready !== false && (
                <p className="text-[11px] text-slate-600">
                  {appConfig?.oauth_user_verification_configured
                    ? 'Already installed the app on GitHub? Click Link Existing Installation to verify ownership via GitHub OAuth and sync your selected repositories.'
                    : 'Already installed on GitHub? If clicking Save on GitHub Configure does not redirect back, enable "Redirect on update" with Setup URL in GitHub App settings, or configure GITHUB_APP_CLIENT_ID and GITHUB_APP_CLIENT_SECRET on the backend for OAuth linking.'}
                </p>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
              {appConfig?.oauth_user_verification_configured && (
                <button
                  type="button"
                  onClick={() => void handleConnectGitHubApp('oauth')}
                  disabled={launchingGitHubApp || completingCallback}
                  className="px-3 py-2 bg-white hover:bg-slate-100 text-slate-800 border border-slate-300 text-xs font-semibold rounded-lg flex items-center gap-1.5 disabled:opacity-50"
                >
                  <RefreshCw className="w-3.5 h-3.5 text-teal-700" />
                  Link Existing Installation
                </button>
              )}
              <button
                type="button"
                onClick={() => void handleConnectGitHubApp('install')}
                disabled={launchingGitHubApp || completingCallback}
                className="px-3.5 py-2 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold rounded-lg flex items-center gap-1.5 disabled:opacity-50"
              >
                <ShieldCheck className="w-4 h-4 text-teal-400" />
                Connect GitHub
              </button>
            </div>
          </div>
        )}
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
                const isFailureStatus = ['failed', 'rate_limited', 'auth_failed', 'access_revoked'].includes(src.sync_status);
                const authMethod = src.auth_method || meta.auth_method || (src.installation_id ? 'github_app' : (src.auth_token_preview && src.auth_token_preview !== 'PUBLIC_NO_TOKEN' ? 'pat' : 'public'));
                const rateRemaining = meta.rate_limit_remaining;
                const rateLimit = meta.rate_limit_limit;
                const diffCoverage = meta.commit_diff_coverage;

                return (
                  <div key={src.id} className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-4 shadow-xs">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div className="w-10 h-10 rounded-xl bg-slate-800 border border-slate-700 flex items-center justify-center text-teal-400 shrink-0">
                          <GitBranch className="w-5 h-5" />
                        </div>
                        <div className="min-w-0">
                          <h3 className="text-sm font-bold text-white truncate">{src.connection_name}</h3>
                          <div className="flex flex-wrap items-center gap-1.5 mt-0.5">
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
                            <span
                              className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${
                                authMethod === 'github_app'
                                  ? 'bg-teal-500/15 text-teal-300 border-teal-500/30'
                                  : authMethod === 'pat'
                                  ? 'bg-sky-500/15 text-sky-300 border-sky-500/30'
                                  : 'bg-slate-800 text-slate-300 border-slate-700'
                              }`}
                            >
                              {authMethod === 'github_app' ? 'GitHub App' : authMethod === 'pat' ? `PAT ${src.auth_token_preview || ''}` : 'Public API'}
                            </span>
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

                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                      {typeof rateRemaining === 'number' && (
                        <span className="font-mono">
                          Rate limit: {rateRemaining}{rateLimit ? `/${rateLimit}` : ''}
                        </span>
                      )}
                      <select
                        aria-label="Revocation retention policy"
                        value={src.retention_policy || 'preserve_snapshots'}
                        onChange={(e) => void handleRetentionChange(src.id, e.target.value)}
                        className="bg-slate-950 text-[10px] text-slate-300 border border-slate-800 rounded px-2 py-0.5"
                      >
                        <option value="preserve_snapshots">Retain verified snapshots on revoke</option>
                        <option value="purge_on_revoke">Purge repo artifacts on revoke</option>
                      </select>
                    </div>

                    {diffCoverage && typeof diffCoverage.coverage_pct === 'number' && (
                      <div className="space-y-1">
                        <div className="flex items-center justify-between text-[10px] font-mono text-slate-400">
                          <span>Diff Evidence Coverage</span>
                          <span>
                            {diffCoverage.inspected}/{diffCoverage.total} commits ({diffCoverage.coverage_pct}%)
                          </span>
                        </div>
                        <div className="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
                          <div
                            className={`h-full transition-all ${diffCoverage.resumable ? 'bg-amber-400' : 'bg-emerald-400'}`}
                            style={{ width: `${Math.min(100, Math.max(0, diffCoverage.coverage_pct))}%` }}
                          />
                        </div>
                      </div>
                    )}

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
                          title="Advanced: Optional GitHub PAT fallback"
                          aria-label="Optional GitHub PAT fallback"
                          className="p-1.5 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-lg"
                        >
                          <KeyRound className="w-3 h-3" />
                        </button>
                        {diffCoverage?.resumable && src.sync_status !== 'access_revoked' && (
                          <button
                            type="button"
                            onClick={() => void handleResumeSource(src.id)}
                            disabled={isCardSyncing}
                            className="px-2.5 py-1 bg-amber-500/20 hover:bg-amber-500/30 text-amber-200 border border-amber-500/30 rounded-lg font-semibold disabled:opacity-50"
                          >
                            Resume ({diffCoverage.remaining} left)
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleSyncSource(src.id, src.branch)}
                          disabled={isCardSyncing}
                          className="px-2.5 py-1 bg-slate-800 hover:bg-slate-700 text-teal-300 rounded-lg font-semibold flex items-center gap-1 disabled:opacity-50"
                        >
                          <RefreshCw className={`w-3 h-3 ${isCardSyncing ? 'animate-spin' : ''}`} />
                          {isCardSyncing ? 'Syncing...' : 'Synchronize Now'}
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
                    Connect via GitHub App to select personal or organization repositories cleanly, or import any public repository URL.
                  </p>
                </div>
                <div className="flex flex-col gap-2">
                  <button
                    type="button"
                    disabled={!selectedProjectId || launchingGitHubApp}
                    onClick={() => void handleConnectGitHubApp()}
                    className="w-full py-2 bg-teal-700 hover:bg-teal-600 text-white rounded-lg text-xs font-semibold transition-colors disabled:opacity-50"
                  >
                    Connect GitHub App
                  </button>
                  <button
                    type="button"
                    disabled={!selectedProjectId}
                    onClick={() => { setConnectError(null); setShowConnectModal(true); }}
                    className="w-full py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg text-xs font-medium transition-colors disabled:opacity-50"
                  >
                    Import Public Repository URL
                  </button>
                </div>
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

          {/* Static Code & AST Intelligence Inventory */}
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

      {/* GitHub App Multi-Repository Selector Modal */}
      <Modal
        isOpen={!!selectorInstallation}
        onClose={() => !importingRepos && setSelectorInstallation(null)}
        title={`Select Repositories — ${selectorInstallation?.account_login || ''}`}
      >
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
            <span>
              Importing into project: <strong className="text-slate-900">{selectedProject?.name || `#${selectedProjectId}`}</strong>
            </span>
            <span className="font-mono text-[11px]">
              {availableRepos.length} authorized repo(s)
            </span>
          </div>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              value={repoSearch}
              onChange={(e) => setRepoSearch(e.target.value)}
              placeholder="Filter repositories by name, language, or description..."
              className="w-full pl-8 pr-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500/40"
            />
          </div>

          <div className="max-h-72 overflow-y-auto border border-slate-200 rounded-xl divide-y divide-slate-100">
            {loadingRepos ? (
              <div className="p-6 text-center text-xs text-slate-500">Loading authorized repositories...</div>
            ) : filteredCandidateRepos.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-500">
                No matching repositories found for this installation.
              </div>
            ) : (
              filteredCandidateRepos.map((repoItem) => {
                const checked = !!selectedRepoNames[repoItem.full_name];
                return (
                  <button
                    key={repoItem.full_name}
                    type="button"
                    onClick={() =>
                      setSelectedRepoNames((prev) => ({ ...prev, [repoItem.full_name]: !checked }))
                    }
                    className={`w-full text-left p-3 flex items-start gap-3 transition-colors ${
                      checked ? 'bg-teal-50/70' : 'hover:bg-slate-50'
                    }`}
                  >
                    {checked ? (
                      <CheckSquare className="w-4 h-4 text-teal-700 mt-0.5 shrink-0" />
                    ) : (
                      <Square className="w-4 h-4 text-slate-400 mt-0.5 shrink-0" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-bold text-slate-900 font-mono">{repoItem.full_name}</span>
                        <span
                          className={`inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded font-medium ${
                            repoItem.private
                              ? 'bg-amber-100 text-amber-800'
                              : 'bg-slate-100 text-slate-700'
                          }`}
                        >
                          {repoItem.private ? <Lock className="w-2.5 h-2.5" /> : <Globe className="w-2.5 h-2.5" />}
                          {repoItem.private ? 'Private' : 'Public'}
                        </span>
                        {repoItem.language && (
                          <span className="text-[10px] text-slate-500 font-mono">{repoItem.language}</span>
                        )}
                      </div>
                      {repoItem.description && (
                        <p className="text-[11px] text-slate-600 mt-0.5 truncate">{repoItem.description}</p>
                      )}
                    </div>
                    <span className="text-[10px] font-mono text-slate-500 shrink-0">
                      {repoItem.default_branch || 'main'}
                    </span>
                  </button>
                );
              })
            )}
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-slate-700 mb-1">
              Revocation Retention Policy
            </label>
            <select
              value={importRetentionPolicy}
              onChange={(e) => setImportRetentionPolicy(e.target.value as 'preserve_snapshots' | 'purge_on_revoke')}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg bg-white"
            >
              <option value="preserve_snapshots">Preserve verified handover snapshots if GitHub access is revoked</option>
              <option value="purge_on_revoke">Purge synced repository files & commits automatically upon revocation</option>
            </select>
          </div>

          <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-100">
            <span className="text-xs text-slate-600">{selectedRepoCount} selected</span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={importingRepos}
                onClick={() => setSelectorInstallation(null)}
                className="px-3.5 py-1.5 text-xs text-slate-700 hover:bg-slate-100 rounded-lg"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={importingRepos || selectedRepoCount === 0}
                onClick={() => void handleImportSelectedRepos()}
                className="px-4 py-1.5 bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold rounded-lg disabled:opacity-50"
              >
                {importingRepos ? 'Importing...' : `Import ${selectedRepoCount || ''} Selected`}
              </button>
            </div>
          </div>
        </div>
      </Modal>

      {/* Import Public Repository URL / Optional PAT Fallback Modal */}
      <Modal
        isOpen={showConnectModal}
        onClose={() => !isConnecting && setShowConnectModal(false)}
        title="Import GitHub Repository by URL"
      >
        <form onSubmit={handleConnectGitHub} className="space-y-4">
          {connectError && (
            <div className="p-2.5 bg-rose-50 border border-rose-200 rounded-lg text-xs text-rose-800">
              {connectError}
            </div>
          )}
          <div className="p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-[11px] text-slate-700">
            Public repositories import cleanly without a token. If you connected your GitHub App above, private repositories matching that installation also authenticate automatically.
          </div>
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
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="text-xs font-semibold text-slate-700 block mb-1">Repo Owner</label>
              <input
                type="text"
                value={repoOwner}
                onChange={(e) => setRepoOwner(e.target.value)}
                placeholder="e.g. Sarthak79726"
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
                placeholder="e.g. continum-ai"
                required={!repoUrl.trim()}
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
              />
            </div>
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
          </div>

          <div className="border border-slate-200 rounded-lg overflow-hidden">
            <button
              type="button"
              onClick={() => setShowAdvancedPat((prev) => !prev)}
              className="w-full px-3 py-2 bg-slate-50 text-left text-[11px] font-semibold text-slate-700 flex items-center justify-between hover:bg-slate-100"
            >
              <span className="flex items-center gap-1.5">
                <KeyRound className="w-3.5 h-3.5 text-slate-500" />
                Advanced Fallback: Optional Manual Personal Access Token
              </span>
              {showAdvancedPat ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
            </button>
            {showAdvancedPat && (
              <div className="p-3 bg-white space-y-1.5 border-t border-slate-200">
                <input
                  type="password"
                  value={githubToken}
                  onChange={(e) => setGithubToken(e.target.value)}
                  placeholder="Optional fallback PAT (ghp_...)"
                  className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
                />
                <p className="text-[11px] text-slate-500">
                  Only needed if accessing a private repository outside your authorized GitHub App installation. Encrypted server-side.
                </p>
              </div>
            )}
          </div>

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
              {isConnecting ? 'Queueing Sync...' : 'Import & Sync'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Optional PAT Update Modal (Advanced Fallback) */}
      <Modal
        isOpen={!!tokenTarget}
        onClose={() => !savingToken && setTokenTarget(null)}
        title={`Optional PAT Fallback: ${tokenTarget?.connection_name || ''}`}
        maxWidth="sm"
      >
        <form onSubmit={handleSaveToken} className="space-y-4">
          <p className="text-xs text-slate-600">
            Advanced fallback only: enter a Personal Access Token (stored encrypted server-side) or leave blank to clear saved PAT credentials.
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
              {savingToken ? 'Saving...' : 'Save Fallback PAT'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Disconnect Repository Modal */}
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

      {/* Disconnect GitHub App Installation Modal */}
      <Modal
        isOpen={!!disconnectAppTarget}
        onClose={() => !disconnectingApp && setDisconnectAppTarget(null)}
        title="Disconnect GitHub App Installation"
        maxWidth="sm"
      >
        <div className="space-y-4">
          <p className="text-xs text-slate-700">
            Disconnect <strong>{disconnectAppTarget?.account_login}</strong> from Continuum AI? Stored installation tokens will be cleared immediately and linked repositories will respect their configured retention policy.
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={disconnectingApp}
              onClick={() => setDisconnectAppTarget(null)}
              className="px-3 py-1.5 text-xs text-slate-700 bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={disconnectingApp}
              onClick={() => void handleDisconnectAppInstallation()}
              className="px-4 py-1.5 text-xs font-semibold text-white bg-rose-700 hover:bg-rose-800 rounded-lg disabled:opacity-50"
            >
              {disconnectingApp ? 'Disconnecting...' : 'Disconnect GitHub'}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
};
