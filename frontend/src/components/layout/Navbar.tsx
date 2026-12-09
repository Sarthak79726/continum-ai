import React, { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { useAuth } from '../../context/AuthContext';
import { useProject } from '../../context/ProjectContext';
import { searchApi, jobApi } from '../../services/api';
import { queryKeys, invalidateProjectScope } from '../../lib/queryClient';
import { SearchResultItem, BackgroundJobItem } from '../../types';
import {
  Search,
  LogOut,
  ShieldCheck,
  Menu,
  FolderGit2,
  Activity,
  X,
  Loader2,
  CheckCircle2,
  AlertTriangle,
  XCircle,
} from 'lucide-react';
import { BrandLogo } from '../common/BrandLogo';

interface NavbarProps {
  onToggleSidebar: () => void;
}

export const Navbar: React.FC<NavbarProps> = ({ onToggleSidebar }) => {
  const { user, logout } = useAuth();
  const { projects, selectedProjectId, setSelectedProjectId, loadingProjects } = useProject();
  const navigate = useNavigate();

  // Global Debounced Search State
  const [searchQuery, setSearchQuery] = useState('');
  const [searchScopeAll, setSearchScopeAll] = useState(false);
  const [searchResults, setSearchResults] = useState<SearchResultItem[]>([]);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [activeIdx, setActiveIdx] = useState(-1);
  const searchBoxRef = useRef<HTMLDivElement>(null);

  // Background Jobs Tray State
  const [jobsOpen, setJobsOpen] = useState(false);
  const jobsBoxRef = useRef<HTMLDivElement>(null);
  const prevRunningRef = useRef<Set<number>>(new Set());

  const { data: jobs = [], refetch: refetchJobs } = useQuery({
    queryKey: queryKeys.jobs(selectedProjectId),
    queryFn: () => jobApi.list(null),
    refetchInterval: (query) => {
      const list = (query.state.data as BackgroundJobItem[] | undefined) || [];
      return list.some((j) => j.status === 'queued' || j.status === 'running') ? 2500 : false;
    },
    staleTime: 10_000,
  });

  const activeJobsCount = jobs.filter((j) => j.status === 'queued' || j.status === 'running').length;

  // Automatically invalidate project caches when a running job transitions to finished
  useEffect(() => {
    const runningNow = new Set(jobs.filter((j) => j.status === 'queued' || j.status === 'running').map((j) => j.id));
    for (const prevId of prevRunningRef.current) {
      if (!runningNow.has(prevId)) {
        const finished = jobs.find((j) => j.id === prevId);
        invalidateProjectScope(finished?.project_id ?? selectedProjectId);
      }
    }
    prevRunningRef.current = runningNow;
  }, [jobs, selectedProjectId]);

  // Outside click closes dropdowns
  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (searchBoxRef.current && !searchBoxRef.current.contains(e.target as Node)) {
        setSearchOpen(false);
      }
      if (jobsBoxRef.current && !jobsBoxRef.current.contains(e.target as Node)) {
        setJobsOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, []);

  // Debounced cross-entity search
  useEffect(() => {
    const q = searchQuery.trim();
    if (q.length < 2) {
      setSearchResults([]);
      setSearching(false);
      setSearchError(null);
      setActiveIdx(-1);
      return;
    }

    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        setSearching(true);
        setSearchError(null);
        const res = await searchApi.search(q, searchScopeAll ? null : selectedProjectId, controller.signal);
        setSearchResults(res.results || []);
        setActiveIdx(res.results?.length ? 0 : -1);
      } catch (err: any) {
        if (err?.name !== 'CanceledError' && err?.code !== 'ERR_CANCELED') {
          setSearchError('Search failed.');
        }
      } finally {
        setSearching(false);
      }
    }, 220);

    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [searchQuery, searchScopeAll, selectedProjectId]);

  const navigateToResult = (hit: SearchResultItem) => {
    setSearchOpen(false);
    setSearchQuery('');
    if (hit.project_id && hit.project_id !== selectedProjectId) {
      setSelectedProjectId(hit.project_id);
    }
    navigate(hit.route);
  };

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = searchQuery.trim();
    if (!q) return;
    if (searchOpen && activeIdx >= 0 && searchResults[activeIdx]) {
      navigateToResult(searchResults[activeIdx]);
      return;
    }
    if (searchResults.length > 0) {
      navigateToResult(searchResults[0]);
      return;
    }
    setSearchOpen(false);
    navigate(`/projects?q=${encodeURIComponent(q)}`);
  };

  const handleSearchKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (!searchOpen || searchResults.length === 0) {
      if (e.key === 'Escape') setSearchOpen(false);
      return;
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIdx((prev) => (prev + 1) % searchResults.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIdx((prev) => (prev - 1 + searchResults.length) % searchResults.length);
    } else if (e.key === 'Escape') {
      setSearchOpen(false);
    }
  };

  const handleCancelJob = async (jobId: number) => {
    try {
      await jobApi.cancel(jobId);
      await refetchJobs();
    } catch {
      // ignore cancel errors if already finished
    }
  };

  return (
    <header className="h-14 bg-white border-b border-slate-200 px-3 sm:px-6 flex items-center justify-between gap-3 sticky top-0 z-30">
      {/* Left: Mobile Menu Toggle + Mobile Brand Icon + Categorized Global Search */}
      <div className="flex items-center gap-2 sm:gap-3 flex-1 min-w-0 max-w-xl" ref={searchBoxRef}>
        <button
          type="button"
          onClick={onToggleSidebar}
          aria-label="Open navigation menu"
          className="md:hidden p-2 text-slate-600 hover:text-slate-900 hover:bg-slate-100 rounded-lg shrink-0"
        >
          <Menu className="w-5 h-5" />
        </button>
        <div className="md:hidden shrink-0">
          <BrandLogo variant="icon" theme="light" size="xs" to={user ? '/' : '/login'} />
        </div>

        <div className="relative flex-1 min-w-0">
          <form onSubmit={handleSearchSubmit} className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={searchQuery}
              onFocus={() => setSearchOpen(true)}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setSearchOpen(true);
              }}
              onKeyDown={handleSearchKeyDown}
              placeholder="Search contributors, APIs, files, components, claims..."
              aria-label="Global workspace search"
              className="w-full pl-9 pr-8 py-1.5 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500/40 focus:border-teal-600 focus:bg-white text-slate-900 placeholder:text-slate-500 transition-all"
            />
            {searchQuery && (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => {
                  setSearchQuery('');
                  setSearchResults([]);
                  setSearchOpen(false);
                }}
                className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700 p-0.5"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </form>

          {searchOpen && searchQuery.trim().length >= 2 && (
            <div className="absolute left-0 right-0 mt-1.5 bg-white border border-slate-200 rounded-xl shadow-xl overflow-hidden z-50 max-h-[70vh] flex flex-col">
              <div className="px-3 py-2 bg-slate-50 border-b border-slate-100 flex items-center justify-between gap-2 text-[11px]">
                <span className="font-semibold text-slate-700">
                  {searching ? 'Searching workspace...' : `${searchResults.length} match${searchResults.length === 1 ? '' : 'es'}`}
                </span>
                <button
                  type="button"
                  onClick={() => setSearchScopeAll((v) => !v)}
                  className="text-teal-700 hover:text-teal-900 font-medium underline underline-offset-2"
                >
                  {searchScopeAll ? 'Scope: All Projects' : 'Scope: Active Project'}
                </button>
              </div>
              <div className="overflow-y-auto divide-y divide-slate-100">
                {searchError && <div className="p-3 text-xs text-rose-700">{searchError}</div>}
                {!searching && !searchError && searchResults.length === 0 && (
                  <div className="p-4 text-xs text-slate-600 text-center">
                    No matching entities found. Press Enter to search projects list.
                  </div>
                )}
                {searchResults.map((hit, idx) => (
                  <button
                    key={`${hit.entity_type}-${hit.entity_id}-${idx}`}
                    type="button"
                    onClick={() => navigateToResult(hit)}
                    className={`w-full text-left px-3.5 py-2.5 flex items-start justify-between gap-3 transition-colors ${
                      idx === activeIdx ? 'bg-teal-50/80' : 'hover:bg-slate-50'
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="text-[10px] font-bold uppercase px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 border border-slate-200 shrink-0">
                          {hit.entity_type}
                        </span>
                        <span className="text-xs font-semibold text-slate-900 truncate">{hit.title}</span>
                      </div>
                      {(hit.subtitle || hit.snippet) && (
                        <div className="text-[11px] text-slate-600 truncate mt-0.5">
                          {hit.subtitle ? `${hit.subtitle} — ` : ''}
                          {hit.snippet}
                        </div>
                      )}
                    </div>
                    <span className="text-[10px] font-medium text-slate-500 shrink-0">{hit.project_name}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Right Controls */}
      <div className="flex items-center gap-2 sm:gap-3 shrink-0">
        {loadingProjects ? (
          <div className="hidden lg:block h-7 w-40 rounded-lg bg-slate-200/70 animate-pulse" />
        ) : (
          projects.length > 0 && (
            <div className="hidden lg:flex items-center gap-1.5 bg-slate-50 border border-slate-200 rounded-lg px-2 py-1">
              <FolderGit2 className="w-3.5 h-3.5 text-teal-700 shrink-0" />
              <select
                aria-label="Active workspace project"
                value={selectedProjectId || ''}
                onChange={(e) => setSelectedProjectId(Number(e.target.value))}
                className="bg-transparent text-xs font-medium text-slate-800 focus:outline-none max-w-[190px] truncate"
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}{p.is_demo ? ' (Demo)' : ''}
                  </option>
                ))}
              </select>
            </div>
          )
        )}

        {/* Background Jobs Monitor Popover */}
        <div className="relative" ref={jobsBoxRef}>
          <button
            type="button"
            onClick={() => {
              setJobsOpen((v) => !v);
              void refetchJobs();
            }}
            aria-label="Background jobs"
            title="View background sync & AI reconstruction jobs"
            className={`relative flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-medium transition-colors ${
              activeJobsCount > 0
                ? 'bg-teal-50 border-teal-200 text-teal-800'
                : 'bg-slate-50 border-slate-200 text-slate-700 hover:bg-slate-100'
            }`}
          >
            {activeJobsCount > 0 ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin text-teal-700" />
            ) : (
              <Activity className="w-3.5 h-3.5 text-slate-600" />
            )}
            <span className="hidden xl:inline">{activeJobsCount > 0 ? `${activeJobsCount} Running` : 'Jobs'}</span>
          </button>

          {jobsOpen && (
            <div className="absolute right-0 mt-1.5 w-80 sm:w-96 bg-white border border-slate-200 rounded-xl shadow-xl overflow-hidden z-50">
              <div className="px-3.5 py-2.5 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-900">Background Tasks & Syncs</span>
                <span className="text-[10px] text-slate-500">{jobs.length} recent</span>
              </div>
              <div className="max-h-72 overflow-y-auto divide-y divide-slate-100">
                {jobs.length === 0 ? (
                  <div className="p-4 text-xs text-slate-500 text-center">No recent background jobs.</div>
                ) : (
                  jobs.slice(0, 8).map((j) => (
                    <div key={j.id} className="p-3 space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 min-w-0">
                          {j.status === 'completed' ? (
                            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                          ) : j.status === 'failed' || j.status === 'cancelled' ? (
                            <XCircle className="w-3.5 h-3.5 text-rose-600 shrink-0" />
                          ) : j.status === 'partial' ? (
                            <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                          ) : (
                            <Loader2 className="w-3.5 h-3.5 animate-spin text-teal-700 shrink-0" />
                          )}
                          <span className="text-xs font-semibold text-slate-900 truncate">
                            {j.job_type.replace(/_/g, ' ')}
                          </span>
                        </div>
                        {(j.status === 'queued' || j.status === 'running') && (
                          <button
                            type="button"
                            onClick={() => handleCancelJob(j.id)}
                            className="text-[10px] font-medium text-rose-700 hover:underline"
                          >
                            Cancel
                          </button>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-600 truncate">{j.current_step}</div>
                      {(j.status === 'queued' || j.status === 'running') && (
                        <div className="w-full h-1.5 bg-slate-100 rounded-full overflow-hidden">
                          <div className="h-full bg-teal-600 transition-all" style={{ width: `${j.progress_pct}%` }} />
                        </div>
                      )}
                      {j.error_message && (
                        <div className="text-[10px] text-rose-700 truncate">{j.error_message}</div>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>

        <div className="hidden xl:flex items-center gap-1.5 px-2.5 py-1 bg-slate-50 border border-slate-200 rounded-full text-[11px] font-medium text-slate-700">
          <ShieldCheck className="w-3.5 h-3.5 text-teal-700" />
          <span>Evidence-Grounded</span>
        </div>

        <div className="h-4 w-px bg-slate-200 hidden sm:block" />

        {/* User Info & Role */}
        <div className="flex items-center gap-2">
          <div className="w-7 h-7 rounded-full bg-slate-900 text-white flex items-center justify-center text-xs font-semibold">
            {user?.name ? user.name.charAt(0).toUpperCase() : 'U'}
          </div>
          <div className="hidden sm:block text-left">
            <div className="text-xs font-semibold text-slate-900 leading-none">{user?.name || 'User'}</div>
            <div className="text-[10px] text-slate-600 font-mono mt-0.5">{user?.role || 'MEMBER'}</div>
          </div>
          <button
            type="button"
            onClick={logout}
            title="Sign out"
            aria-label="Sign out"
            className="p-1.5 text-slate-600 hover:text-rose-700 rounded-lg hover:bg-slate-100 transition-colors"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </div>
    </header>
  );
};
