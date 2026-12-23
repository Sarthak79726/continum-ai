import React, { useState, useEffect, useRef } from 'react';
import {
  MessageSquareText,
  Send,
  Sparkles,
  FileText,
  UserCheck,
  AlertCircle,
  ShieldCheck,
  Lightbulb,
  BookOpen,
  Layers,
  Copy,
  Check,
  Square,
  RotateCcw,
  Trash2,
  Plus,
  ExternalLink,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { askAiApi, employeeApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys } from '../lib/queryClient';
import { SkeletonBlock } from '../components/common/Skeleton';
import { ContinuumSymbol } from '../components/common/BrandLogo';
import { AskCitation, EmployeeProfile } from '../types';

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  confidence?: 'HIGH' | 'MEDIUM' | 'LOW' | 'INSUFFICIENT_EVIDENCE';
  citations?: AskCitation[];
  missing_evidence_notice?: string | null;
  contradictions_noted?: string | null;
  diagnostic_details?: string | null;
  follow_ups?: string[];
  timestamp: Date;
}

const ROLE_SCOPES = [
  { id: 'BACKEND', label: 'Backend & APIs' },
  { id: 'FRONTEND', label: 'Frontend & UI' },
  { id: 'PRODUCT', label: 'Product & Architecture' },
  { id: 'ALL', label: 'All Domains' },
] as const;

export const AskProjectAIPage: React.FC = () => {
  const { projects, selectedProjectId, setSelectedProjectId } = useProject();
  const queryClient = useQueryClient();

  const [selectedEmployeeId, setSelectedEmployeeId] = useState<number | undefined>(undefined);
  const [roleScope, setRoleScope] = useState<string>('ALL');
  const [activeConversationId, setActiveConversationId] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState('');
  const [isAsking, setIsAsking] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const chatEndRef = useRef<HTMLDivElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const activeProjectRef = useRef<number | null>(selectedProjectId);
  const inFlightRef = useRef<boolean>(false);

  useEffect(() => {
    activeProjectRef.current = selectedProjectId;
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setIsAsking(false);
    setAskError(null);
    setSelectedEmployeeId(undefined);
    setActiveConversationId(null);
    setMessages([]);
  }, [selectedProjectId]);

  const employeesQuery = useQuery({
    queryKey: queryKeys.employees(selectedProjectId),
    queryFn: () => employeeApi.listByProject(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const conversationsQuery = useQuery({
    queryKey: queryKeys.askAiConversations(selectedProjectId),
    queryFn: () => askAiApi.listConversations(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const employees: EmployeeProfile[] = employeesQuery.data || [];
  const conversations = conversationsQuery.data || [];

  // Hydrate latest thread on load when messages are empty and not manually started fresh
  const [startedFresh, setStartedFresh] = useState(false);
  useEffect(() => {
    setStartedFresh(false);
  }, [selectedProjectId]);

  useEffect(() => {
    if (!startedFresh && activeConversationId === null && messages.length === 0 && conversations.length > 0) {
      const latest = conversations[0];
      loadConversationThread(latest);
    }
  }, [conversations, startedFresh, activeConversationId, messages.length]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
    };
  }, []);

  const loadConversationThread = (conv: any) => {
    setActiveConversationId(conv.id);
    if (conv.employee_id) {
      setSelectedEmployeeId(conv.employee_id);
    }
    const hydrated: ChatMessage[] = (conv.messages || []).map((m: any) => ({
      id: `db-${m.id}`,
      role: m.role === 'user' ? 'user' : 'assistant',
      content: m.content,
      confidence: m.confidence,
      citations: m.citations || [],
      follow_ups: m.follow_ups || [],
      timestamp: m.created_at ? new Date(m.created_at) : new Date(),
    }));
    setMessages(hydrated);
    setAskError(null);
  };

  const handleNewThread = () => {
    setStartedFresh(true);
    setActiveConversationId(null);
    setMessages([]);
    setAskError(null);
  };

  const handleDeleteThread = async (convId: number) => {
    try {
      await askAiApi.deleteConversation(convId);
      if (activeConversationId === convId) {
        setActiveConversationId(null);
        setMessages([]);
        setStartedFresh(true);
      }
      queryClient.invalidateQueries({ queryKey: queryKeys.askAiConversations(selectedProjectId) });
    } catch (err: any) {
      setAskError(err?.response?.data?.detail || 'Failed to delete conversation thread.');
    }
  };

  const handleStopRequest = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setIsAsking(false);
  };

  const handleCopy = async (msgId: string, content: string) => {
    try {
      await navigator.clipboard.writeText(content);
      setCopiedId(msgId);
      setTimeout(() => setCopiedId((prev) => (prev === msgId ? null : prev)), 1500);
    } catch {
      // Clipboard may be unavailable in test environments
    }
  };

  const submitQuestion = async (qText: string, appendUserMessage = true) => {
    if (!selectedProjectId || !qText.trim() || isAsking || inFlightRef.current) return;
    const reqProjectId = selectedProjectId;
    inFlightRef.current = true;
    const tClientStart = typeof performance !== 'undefined' ? performance.now() : Date.now();

    if (appendUserMessage) {
      const userMsg: ChatMessage = {
        id: Date.now().toString(),
        role: 'user',
        content: qText.trim(),
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, userMsg]);
      setQuestion('');
    }

    setIsAsking(true);
    setAskError(null);

    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const res = await askAiApi.ask(
        {
          project_id: reqProjectId,
          question: qText.trim(),
          employee_id: selectedEmployeeId,
          role_scope: roleScope,
        },
        {
          conversationId: activeConversationId ?? undefined,
          signal: controller.signal,
        }
      );

      if (activeProjectRef.current !== reqProjectId) return;
      const clientDurationMs = Math.round(
        (typeof performance !== 'undefined' ? performance.now() : Date.now()) - tClientStart
      );
      if (typeof console !== 'undefined' && console.info) {
        console.info('[AskAI Client]', {
          project_id: reqProjectId,
          client_duration_ms: clientDurationMs,
          llm_status: res.evidence_coverage?.llm_request_status,
          stage_timings_ms: res.evidence_coverage?.stage_timings_ms,
        });
      }

      const aiMsg: ChatMessage = {
        id: (Date.now() + 1).toString(),
        role: 'assistant',
        content: res.answer,
        confidence: res.confidence,
        citations: res.citations,
        missing_evidence_notice: res.missing_evidence_notice,
        contradictions_noted: res.contradictions_noted,
        diagnostic_details: res.diagnostic_details,
        follow_ups: res.recommended_follow_ups,
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, aiMsg]);

      // Refresh persisted threads non-fatally so thread-list hiccups never hide a successful answer
      try {
        const updatedThreads = await queryClient.fetchQuery({
          queryKey: queryKeys.askAiConversations(reqProjectId),
          queryFn: () => askAiApi.listConversations(reqProjectId),
        });
        if (activeConversationId === null && updatedThreads && updatedThreads.length > 0) {
          setActiveConversationId(updatedThreads[0].id);
          setStartedFresh(false);
        }
      } catch {
        // Answer is already rendered cleanly; sidebar thread sync can catch up on next visit
      }
    } catch (err: any) {
      if (err?.name === 'CanceledError' || err?.code === 'ERR_CANCELED') {
        return;
      }
      if (activeProjectRef.current === reqProjectId) {
        const clientDurationMs = Math.round(
          (typeof performance !== 'undefined' ? performance.now() : Date.now()) - tClientStart
        );
        const backendDetail = err?.response?.data?.detail;
        const status = err?.response?.status;
        let friendlyError = backendDetail;
        if (!friendlyError) {
          if (err?.code === 'ECONNABORTED' || err?.code === 'ETIMEDOUT') {
            friendlyError = `AI request timed out after ${Math.round(clientDurationMs / 1000)}s waiting for backend response. Please retry.`;
          } else if (status && [502, 503, 504].includes(status)) {
            friendlyError = `Backend AI service returned HTTP ${status} after ${Math.round(clientDurationMs / 1000)}s. Please retry in a moment.`;
          } else if (!err?.response) {
            friendlyError = 'Network error reaching the AI backend. Please verify connection and retry.';
          } else {
            friendlyError = `AI query failed (HTTP ${status || 'unknown'}). Please verify project evidence or AI settings.`;
          }
        }
        setAskError(friendlyError);
      }
    } finally {
      inFlightRef.current = false;
      if (activeProjectRef.current === reqProjectId) {
        setIsAsking(false);
      }
      abortControllerRef.current = null;
    }
  };

  const handleRegenerate = () => {
    const lastUserMsg = [...messages].reverse().find((m) => m.role === 'user');
    if (lastUserMsg) {
      submitQuestion(lastUserMsg.content, false);
    }
  };

  const handleSend = (e: React.FormEvent) => {
    e.preventDefault();
    submitQuestion(question, true);
  };

  const getCitationRoute = (cit: AskCitation): string => {
    const st = (cit.source_type || '').toLowerCase();
    const pid = selectedProjectId || '';
    if (st.includes('commit') || st.includes('pr') || st.includes('pull') || st.includes('source')) {
      return `/sources?projectId=${pid}`;
    }
    if (st.includes('api') || st.includes('bug') || st.includes('schema') || st.includes('employee')) {
      return `/employees?projectId=${pid}${selectedEmployeeId ? `&employeeId=${selectedEmployeeId}` : ''}`;
    }
    if (st.includes('graph') || st.includes('component')) {
      return `/graph?projectId=${pid}`;
    }
    return `/documents?projectId=${pid}`;
  };

  const firstName = (name?: string | null) => {
    const parts = (name || '').trim().split(/\s+/);
    return parts[0] || 'Contributor';
  };

  const firstRoleWord = (role?: string | null) => {
    const parts = (role || '').trim().split(/\s+/);
    return parts[0] || 'Engineering';
  };

  const selectedEmp = employees.find((e) => e.id === selectedEmployeeId);
  const starterPrompts = selectedEmp
    ? [
        `What did ${selectedEmp.name} work on recently before handover?`,
        `Which critical bugs or technical debt items remain unresolved for ${firstName(selectedEmp.name)}?`,
        `Explain the API contracts & schemas ${firstName(selectedEmp.name)} built.`,
        `What are the biggest handover blockers and knowledge gaps I need to watch out for?`,
      ]
    : [
        'Explain this project architecture and component boundaries.',
        'What are the major architectural decisions and reasoning behind them?',
        'What are the top unresolved bugs, blockers, and deployment risks?',
        'Give me an incoming developer onboarding walkthrough.',
      ];

  return (
    <div className="min-h-[640px] lg:h-[calc(100vh-120px)] flex flex-col gap-4 min-w-0">
      {/* Header */}
      <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-3 shrink-0 min-w-0">
        <div>
          <div className="flex items-center gap-2">
            <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-teal-500/10 text-teal-700 border border-teal-500/30">
              Evidence-Grounded Assistant
            </span>
            <span className="text-xs text-slate-600 font-mono">Anti-Hallucination Policy Active</span>
          </div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight mt-1 flex items-center gap-2">
            <MessageSquareText className="w-7 h-7 text-teal-600" />
            Ask Your Project AI
          </h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Conversational continuity advisor trained on documents, commits, PRs, schemas, and contributor decisions.
          </p>
        </div>

        {/* Selectors */}
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Project selector"
            value={selectedProjectId || ''}
            onChange={(e) => setSelectedProjectId(Number(e.target.value))}
            className="bg-white text-slate-800 text-xs font-medium px-3 py-2 rounded-lg border border-slate-300 focus:outline-hidden focus:border-teal-500"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>

          <select
            aria-label="Role focus scope"
            value={roleScope}
            onChange={(e) => setRoleScope(e.target.value)}
            className="bg-white text-slate-800 text-xs font-medium px-3 py-2 rounded-lg border border-slate-300 focus:outline-hidden focus:border-teal-500"
          >
            {ROLE_SCOPES.map((s) => (
              <option key={s.id} value={s.id}>
                Scope: {s.label}
              </option>
            ))}
          </select>

          <select
            aria-label="Employee contributor scope"
            value={selectedEmployeeId || ''}
            onChange={(e) => setSelectedEmployeeId(e.target.value ? Number(e.target.value) : undefined)}
            className="bg-white text-slate-800 text-xs font-medium px-3 py-2 rounded-lg border border-slate-300 focus:outline-hidden focus:border-teal-500"
          >
            <option value="">Scope: Whole Project</option>
            {employees.map((e) => (
              <option key={e.id} value={e.id}>
                Contributor: {e.name} ({firstRoleWord(e.role_title)})
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Main Split Container */}
      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-4 gap-4">
        {/* Left Sidebar: Saved Threads + Quick Prompts */}
        <div className="hidden lg:flex flex-col bg-slate-900 border border-slate-800 rounded-2xl p-4 gap-4 min-h-0 overflow-y-auto">
          <div>
            <div className="flex items-center justify-between mb-2">
              <div className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-1.5">
                <MessageSquareText className="w-3.5 h-3.5 text-teal-400" />
                Threads ({conversations.length})
              </div>
              <button
                type="button"
                onClick={handleNewThread}
                className="px-2 py-1 bg-teal-700 hover:bg-teal-600 text-white text-[10px] font-semibold rounded-md flex items-center gap-1"
              >
                <Plus className="w-3 h-3" /> New
              </button>
            </div>
            {conversationsQuery.isLoading ? (
              <div className="space-y-1.5">
                <SkeletonBlock className="h-7 w-full" />
                <SkeletonBlock className="h-7 w-4/5" />
              </div>
            ) : conversations.length === 0 ? (
              <p className="text-[11px] text-slate-400">No saved conversations yet. Ask a question to begin.</p>
            ) : (
              <div className="space-y-1 max-h-40 overflow-y-auto pr-1">
                {conversations.map((conv: any) => (
                  <div
                    key={conv.id}
                    className={`flex items-center justify-between gap-1 px-2.5 py-1.5 rounded-lg text-[11px] border transition-colors ${
                      activeConversationId === conv.id
                        ? 'bg-teal-950/50 border-teal-500/40 text-teal-200'
                        : 'bg-slate-950/60 border-slate-800 text-slate-300 hover:border-slate-700'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setStartedFresh(false);
                        loadConversationThread(conv);
                      }}
                      className="flex-1 text-left truncate"
                    >
                      {conv.title || `Thread #${conv.id}`}
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete thread ${conv.title}`}
                      onClick={() => handleDeleteThread(conv.id)}
                      className="text-slate-400 hover:text-rose-400 p-0.5 shrink-0"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="border-t border-slate-800 pt-3">
            <div className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-1.5 mb-2">
              <Lightbulb className="w-3.5 h-3.5 text-amber-400" />
              Suggested Questions
            </div>
            <div className="space-y-2">
              {starterPrompts.map((p, i) => (
                <button
                  type="button"
                  key={i}
                  onClick={() => submitQuestion(p)}
                  disabled={isAsking}
                  className="w-full text-left p-2.5 rounded-xl bg-slate-950/60 hover:bg-slate-800 border border-slate-800 hover:border-teal-500/30 text-xs text-slate-300 hover:text-white transition-all leading-relaxed disabled:opacity-50"
                >
                  "{p}"
                </button>
              ))}
            </div>
          </div>

          {employeesQuery.isLoading ? (
            <div className="mt-auto space-y-2">
              <SkeletonBlock className="h-16 w-full" />
            </div>
          ) : (
            <div className="mt-auto p-3 rounded-xl bg-slate-950/80 border border-slate-800/80 space-y-1.5">
              <div className="text-[11px] font-bold text-teal-400 flex items-center gap-1">
                <ShieldCheck className="w-3.5 h-3.5" /> Grounding Guarantee
              </div>
              <p className="text-[11px] text-slate-400 leading-relaxed">
                Every factual claim carries verifiable citations. If evidence is absent, the AI declares what is missing rather than guessing.
              </p>
            </div>
          )}
        </div>

        {/* Right Main Chat Area */}
        <div className="lg:col-span-3 flex flex-col bg-slate-900 border border-slate-800 rounded-2xl overflow-hidden shadow-xl">
          {/* Chat Thread */}
          <div className="flex-1 overflow-y-auto p-5 space-y-6">
            {messages.length === 0 ? (
              <div className="h-full flex flex-col items-center justify-center text-center max-w-md mx-auto space-y-4">
                <div className="w-16 h-16 rounded-2xl bg-teal-500/10 border border-teal-500/30 flex items-center justify-center">
                  <ContinuumSymbol theme="dark" className="w-10 h-10" />
                </div>
                <h3 className="text-lg font-bold text-white">Query Institutional Memory</h3>
                <p className="text-xs text-slate-400 leading-relaxed">
                  Ask how features were implemented, why architecture decisions were made, or inspect a departing developer's unfinished handover details.
                </p>
                <div className="grid grid-cols-1 gap-2 w-full lg:hidden">
                  {starterPrompts.slice(0, 2).map((p, i) => (
                    <button
                      type="button"
                      key={i}
                      onClick={() => submitQuestion(p)}
                      className="text-left p-2.5 rounded-xl bg-slate-950/80 border border-slate-800 text-xs text-slate-300"
                    >
                      "{p}"
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((msg, msgIndex) => (
                <div key={msg.id} className={`flex flex-col ${msg.role === 'user' ? 'items-end' : 'items-start'}`}>
                  <div
                    className={`max-w-[85%] rounded-2xl p-4 ${
                      msg.role === 'user'
                        ? 'bg-teal-700 text-white rounded-br-sm'
                        : 'bg-slate-800 border border-slate-700 text-slate-200 rounded-bl-sm space-y-3'
                    }`}
                  >
                    {/* Header metadata & Copy/Regenerate for AI */}
                    {msg.role === 'assistant' && (
                      <div className="flex items-center justify-between gap-4 border-b border-slate-700 pb-2">
                        <div className="flex items-center gap-2 text-xs font-bold text-teal-400">
                          <ContinuumSymbol theme="dark" className="w-4 h-4 shrink-0" />
                          <span>Continuum AI</span>
                        </div>
                        <div className="flex items-center gap-2">
                          {msg.confidence && (
                            <span
                              className={`text-[10px] font-mono px-2 py-0.5 rounded-full font-bold ${
                                msg.confidence === 'HIGH'
                                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                                  : msg.confidence === 'MEDIUM'
                                  ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                                  : 'bg-rose-500/20 text-rose-300 border border-rose-500/30'
                              }`}
                            >
                              CONFIDENCE: {msg.confidence}
                            </span>
                          )}
                          <button
                            type="button"
                            aria-label="Copy answer"
                            onClick={() => handleCopy(msg.id, msg.content)}
                            className="p-1 rounded bg-slate-900 hover:bg-slate-700 text-slate-300 hover:text-white"
                            title="Copy answer"
                          >
                            {copiedId === msg.id ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                          </button>
                          {msgIndex === messages.length - 1 && !isAsking && (
                            <button
                              type="button"
                              aria-label="Regenerate response"
                              onClick={handleRegenerate}
                              className="p-1 rounded bg-slate-900 hover:bg-slate-700 text-slate-300 hover:text-white"
                              title="Regenerate response"
                            >
                              <RotateCcw className="w-3 h-3" />
                            </button>
                          )}
                        </div>
                      </div>
                    )}

                    {/* Text Body */}
                    <div className="text-xs leading-relaxed font-sans space-y-2 break-words">
                      {msg.content.split('\n').map((line, lIdx) => {
                        const trimmed = line.trim();
                        if (trimmed.startsWith('### ')) {
                          return (
                            <h4 key={lIdx} className="text-xs font-bold uppercase tracking-wider text-teal-400 pt-2 first:pt-0">
                              {trimmed.slice(4)}
                            </h4>
                          );
                        }
                        if (trimmed.startsWith('- ')) {
                          return (
                            <div key={lIdx} className="pl-3 border-l border-slate-700/80 text-slate-200 whitespace-pre-wrap">
                              {trimmed.slice(2)}
                            </div>
                          );
                        }
                        if (!trimmed) return <div key={lIdx} className="h-1" />;
                        return <p key={lIdx} className="whitespace-pre-wrap">{line}</p>;
                      })}
                    </div>
                    {msg.diagnostic_details && (
                      <details className="mt-2.5 text-[11px] text-slate-400 bg-slate-950/70 border border-slate-800 rounded-lg px-2.5 py-1.5">
                        <summary className="cursor-pointer font-medium text-slate-300 select-none">
                          Technical Diagnostics & Retrieval Coverage
                        </summary>
                        <p className="mt-1 font-mono text-[10px] text-slate-400 break-words">{msg.diagnostic_details}</p>
                      </details>
                    )}

                    {/* Missing Evidence Notice */}
                    {msg.missing_evidence_notice && (
                      <div className="p-2.5 bg-amber-950/40 border border-amber-800/50 rounded-xl text-[11px] text-amber-200 flex items-start gap-2">
                        <AlertCircle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                        <span>
                          <strong>Missing Evidence Notice:</strong> {msg.missing_evidence_notice}
                        </span>
                      </div>
                    )}

                    {/* Contradictions Noted */}
                    {msg.contradictions_noted && (
                      <div className="p-2.5 bg-rose-950/40 border border-rose-800/50 rounded-xl text-[11px] text-rose-200 flex items-start gap-2">
                        <Layers className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
                        <span>
                          <strong>Contradictions Identified:</strong> {msg.contradictions_noted}
                        </span>
                      </div>
                    )}

                    {/* Clickable Grounded Citations */}
                    {msg.citations && msg.citations.length > 0 && (
                      <div className="pt-2 border-t border-slate-700 space-y-1.5">
                        <div className="text-[10px] font-bold text-slate-400 uppercase flex items-center gap-1">
                          <BookOpen className="w-3 h-3" /> Grounded Citations ({msg.citations.length})
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {msg.citations.map((cit, ci) => (
                            <Link
                              key={ci}
                              to={getCitationRoute(cit)}
                              className="text-[10px] px-2 py-1 rounded bg-slate-900 hover:bg-slate-950 border border-slate-700 hover:border-teal-500/50 text-teal-300 font-mono inline-flex items-center gap-1"
                              title={cit.quote_snippet || cit.reference}
                            >
                              {cit.source_type === 'document' ? (
                                <FileText className="w-3 h-3 text-sky-400" />
                              ) : (
                                <UserCheck className="w-3 h-3 text-teal-400" />
                              )}
                              <span>
                                {cit.title} ({cit.reference})
                              </span>
                              <ExternalLink className="w-2.5 h-2.5 opacity-75" />
                            </Link>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Follow Ups */}
                    {msg.follow_ups && msg.follow_ups.length > 0 && (
                      <div className="pt-2 border-t border-slate-700 flex flex-wrap gap-1.5">
                        {msg.follow_ups.map((fu, fi) => (
                          <button
                            type="button"
                            key={fi}
                            onClick={() => submitQuestion(fu)}
                            disabled={isAsking}
                            className="text-[11px] px-2.5 py-1 rounded-full bg-slate-900 hover:bg-slate-700 border border-slate-700 text-slate-300 hover:text-white transition-all"
                          >
                            {'\u21b3'} {fu}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ))
            )}

            {isAsking && (
              <div className="flex items-center gap-2.5 text-xs text-teal-300 p-2">
                <ContinuumSymbol theme="dark" className="w-4 h-4 shrink-0" animateNodes />
                <span>Retrieving project chunks, git history, and evidence records...</span>
              </div>
            )}

            {askError && (
              <div className="p-3 bg-rose-950/60 border border-rose-700/50 rounded-xl text-rose-200 text-xs flex items-center justify-between">
                <span>{askError}</span>
                <button type="button" onClick={() => setAskError(null)} className="text-rose-300 font-bold">
                  {'\u2715'}
                </button>
              </div>
            )}
            <div ref={chatEndRef} />
          </div>

          {/* Input Box */}
          <form onSubmit={handleSend} className="p-4 bg-slate-950 border-t border-slate-800 flex items-center gap-3">
            <input
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder={`Ask about ${selectedEmp ? selectedEmp.name + "'s code & decisions" : 'project architecture & continuity'}...`}
              disabled={isAsking || !selectedProjectId}
              className="flex-1 bg-slate-900 text-white text-xs p-3 rounded-xl border border-slate-800 placeholder-slate-400 focus:outline-hidden focus:border-teal-500 transition-all"
            />
            {isAsking ? (
              <button
                type="button"
                onClick={handleStopRequest}
                className="px-4 py-3 bg-rose-700 hover:bg-rose-600 text-white text-xs font-bold rounded-xl flex items-center gap-1.5 transition-all"
              >
                <Square className="w-3.5 h-3.5 fill-current" />
                Stop
              </button>
            ) : (
              <button
                type="submit"
                disabled={!question.trim() || !selectedProjectId}
                className="px-4 py-3 bg-teal-700 hover:bg-teal-600 text-white text-xs font-bold rounded-xl flex items-center gap-1.5 disabled:opacity-50 transition-all shadow-sm"
              >
                <Send className="w-3.5 h-3.5" />
                Ask AI
              </button>
            )}
          </form>
        </div>
      </div>
    </div>
  );
};
