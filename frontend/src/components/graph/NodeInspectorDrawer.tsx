import React from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowDownRight,
  ArrowUpLeft,
  ExternalLink,
  Focus,
  GitBranch,
  Layers,
  ShieldAlert,
  UserCheck,
  X,
} from 'lucide-react';
import { GraphNode, GraphNodeInspection } from '../../types';
import { GraphTheme, getConfidenceBadgeStyle, getNodeVisualMeta } from './graphLayout';

interface NodeInspectorDrawerProps {
  projectId: number;
  node: GraphNode;
  details: GraphNodeInspection | null;
  loading: boolean;
  theme: GraphTheme;
  traceDirection: 'off' | 'both' | 'upstream' | 'downstream';
  onSetTraceDirection: (dir: 'off' | 'both' | 'upstream' | 'downstream') => void;
  onSelectNodeById: (nodeId: string) => void;
  onFocusContributor?: (employeeId: number) => void;
  onClose: () => void;
}

export const NodeInspectorDrawer: React.FC<NodeInspectorDrawerProps> = ({
  projectId,
  node,
  details,
  loading,
  theme,
  traceDirection,
  onSetTraceDirection,
  onSelectNodeById,
  onFocusContributor,
  onClose,
}) => {
  const navigate = useNavigate();
  const meta = getNodeVisualMeta(node.type);
  const nd = node.data;
  const info = details?.metadata || nd.metadata || {};
  const confidence = details?.confidence || nd.confidence || 'VERIFIED';
  const sourceUrl = details?.source_url || nd.source_url;
  const evidenceRefs = details?.evidence_refs || nd.evidence_refs || [];

  const isDark = theme === 'dark';
  const panelCls = isDark
    ? 'bg-slate-900/95 border-slate-700 text-slate-200'
    : 'bg-white/95 border-slate-300 text-slate-800';
  const cardCls = isDark
    ? 'bg-slate-950/80 border-slate-800 text-slate-300'
    : 'bg-slate-50 border-slate-200 text-slate-700';
  const mutedCls = isDark ? 'text-slate-400' : 'text-slate-600';

  const isRiskType = ['confirmed_bug', 'potential_bug', 'technical_debt', 'blocker', 'knowledge_gap', 'risk', 'issue'].includes(node.type);
  const isContributor = node.type === 'contributor' || node.type === 'person' || node.type === 'successor';

  return (
    <aside className={`w-full sm:w-96 max-h-full overflow-y-auto rounded-xl border p-4 shadow-2xl backdrop-blur-md text-xs space-y-3.5 ${panelCls}`}>
      {/* Header */}
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 flex-wrap mb-1">
            <span className={`text-[10px] font-bold uppercase tracking-wider font-mono ${isDark ? meta.accentDark : meta.accentLight}`}>
              {meta.label}
            </span>
            <span className={`px-1.5 py-0.5 rounded text-[10px] font-mono border ${getConfidenceBadgeStyle(confidence, theme)}`}>
              {confidence}
            </span>
            {nd.severity && (
              <span className="px-1.5 py-0.5 rounded text-[10px] font-bold uppercase bg-rose-500/15 text-rose-400 border border-rose-500/30">
                {nd.severity}
              </span>
            )}
          </div>
          <h3 className={`text-sm font-bold leading-snug break-words ${isDark ? 'text-white' : 'text-slate-900'}`}>
            {nd.label}
          </h3>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close details panel"
          className={`p-1 rounded hover:bg-slate-500/20 ${mutedCls}`}
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      {/* Description */}
      <p className={`text-[11px] leading-relaxed ${mutedCls}`}>
        {details?.description || nd.details || 'Verified structural entity reconstructed from project sources.'}
      </p>

      {/* Trace & Action Buttons */}
      <div className="flex flex-wrap gap-1.5">
        <button
          type="button"
          onClick={() => onSetTraceDirection(traceDirection === 'both' ? 'off' : 'both')}
          className={`px-2 py-1 rounded-md text-[11px] font-medium border flex items-center gap-1 ${
            traceDirection === 'both'
              ? 'bg-teal-500 text-slate-950 border-teal-400'
              : `${cardCls} hover:border-teal-500/50`
          }`}
        >
          <Focus className="w-3 h-3" /> Trace Links
        </button>
        <button
          type="button"
          onClick={() => onSetTraceDirection(traceDirection === 'upstream' ? 'off' : 'upstream')}
          className={`px-2 py-1 rounded-md text-[11px] font-medium border flex items-center gap-1 ${
            traceDirection === 'upstream'
              ? 'bg-cyan-500 text-slate-950 border-cyan-400'
              : `${cardCls} hover:border-cyan-500/50`
          }`}
        >
          <ArrowUpLeft className="w-3 h-3" /> Upstream
        </button>
        <button
          type="button"
          onClick={() => onSetTraceDirection(traceDirection === 'downstream' ? 'off' : 'downstream')}
          className={`px-2 py-1 rounded-md text-[11px] font-medium border flex items-center gap-1 ${
            traceDirection === 'downstream'
              ? 'bg-cyan-500 text-slate-950 border-cyan-400'
              : `${cardCls} hover:border-cyan-500/50`
          }`}
        >
          <ArrowDownRight className="w-3 h-3" /> Downstream
        </button>
        {sourceUrl && (
          <a
            href={sourceUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="px-2 py-1 rounded-md text-[11px] font-medium border border-teal-500/40 text-teal-400 hover:bg-teal-500/10 flex items-center gap-1"
          >
            GitHub Source <ExternalLink className="w-3 h-3" />
          </a>
        )}
      </div>

      {/* COMPONENT DETAILS */}
      {node.type === 'component' && (
        <div className={`p-3 rounded-lg border space-y-2 ${cardCls}`}>
          <div className="font-semibold text-[11px] flex items-center gap-1.5">
            <Layers className="w-3.5 h-3.5 text-indigo-400" /> Component Architecture
          </div>
          {Array.isArray(info.files) && info.files.length > 0 && (
            <div>
              <div className={`text-[10px] uppercase font-semibold mb-1 ${mutedCls}`}>
                Source Files ({info.files.length})
              </div>
              <div className="flex flex-wrap gap-1">
                {info.files.map((fp: string) => (
                  <span key={fp} className="px-1.5 py-0.5 rounded bg-indigo-500/10 border border-indigo-500/20 font-mono text-[10px]">
                    {fp}
                  </span>
                ))}
              </div>
            </div>
          )}
          <div className="grid grid-cols-2 gap-2 text-[11px] pt-1">
            <div>Routes: <strong>{info.route_count ?? 0}</strong></div>
            <div>Functions: <strong>{info.function_count ?? 0}</strong></div>
          </div>
        </div>
      )}

      {/* API ENDPOINT DETAILS */}
      {node.type === 'api_endpoint' && (
        <div className={`p-3 rounded-lg border space-y-2 ${cardCls}`}>
          <div className="flex items-center justify-between">
            <span className="font-mono font-bold text-emerald-400">{info.method || 'GET'} {info.endpoint_path}</span>
            <span className="text-[10px] px-1.5 py-0.5 rounded border border-slate-700 font-mono">
              {info.auth_required ? 'Auth Required' : 'Public'}
            </span>
          </div>
          {Array.isArray(info.aliases) && info.aliases.length > 1 && (
            <div className="text-[10px]">
              <span className={mutedCls}>Route Aliases: </span>
              <span className="font-mono">{info.aliases.join(', ')}</span>
            </div>
          )}
          {info.file_path && (
            <div className="text-[10px] font-mono">
              Defined at: {info.file_path}{info.line_number ? `:${info.line_number}` : ''}
            </div>
          )}
          {info.test_coverage_status && (
            <div className="text-[10px]">
              Test Coverage: <strong className="font-mono">{info.test_coverage_status}</strong>
            </div>
          )}
          {Array.isArray(info.called_functions) && info.called_functions.length > 0 && (
            <div className="text-[10px]">
              <span className={mutedCls}>Called Functions: </span>
              <span className="font-mono">{info.called_functions.join(', ')}</span>
            </div>
          )}
          {info.response_structure?.model && (
            <div className="text-[10px]">
              <span className={mutedCls}>Response Schema: </span>
              <span className="font-mono">{info.response_structure.model}</span>
            </div>
          )}
          {info.request_body && Object.keys(info.request_body).length > 0 && (
            <pre className="text-[10px] font-mono p-2 rounded bg-black/30 overflow-x-auto">
              {JSON.stringify(info.request_body, null, 2)}
            </pre>
          )}
        </div>
      )}

      {/* CONTRIBUTOR / SUCCESSOR DETAILS */}
      {isContributor && (
        <div className={`p-3 rounded-lg border space-y-2 ${cardCls}`}>
          <div className="flex items-center justify-between text-[11px]">
            <span>{info.role_title || 'Contributor'} ({info.department || 'Engineering'})</span>
            {info.github_handle && <span className="font-mono text-sky-400">@{info.github_handle}</span>}
          </div>
          <div className="grid grid-cols-2 gap-2 text-[11px]">
            <div>Commits: <strong>{info.commit_count ?? 0}</strong></div>
            <div>PRs: <strong>{info.pr_count ?? 0}</strong></div>
          </div>
          {Array.isArray(info.responsibilities) && info.responsibilities.length > 0 && (
            <div>
              <div className={`text-[10px] uppercase font-semibold mb-1 ${mutedCls}`}>Observed Responsibilities</div>
              <div className="flex flex-wrap gap-1">
                {info.responsibilities.map((r: string) => (
                  <span key={r} className="px-1.5 py-0.5 rounded bg-sky-500/10 border border-sky-500/20 text-[10px]">
                    {r}
                  </span>
                ))}
              </div>
            </div>
          )}
          {Array.isArray(info.modified_files) && info.modified_files.length > 0 && (
            <div>
              <div className={`text-[10px] uppercase font-semibold mb-1 ${mutedCls}`}>Modified Files</div>
              <div className="space-y-1 max-h-28 overflow-y-auto">
                {info.modified_files.slice(0, 10).map((f: any) => (
                  <div key={f.path} className="flex items-center justify-between text-[10px] font-mono">
                    <span className="truncate">{f.path}</span>
                    <span className={mutedCls}>{f.commits}c</span>
                  </div>
                ))}
              </div>
            </div>
          )}
          {info.employee_id && (
            <div className="flex flex-wrap gap-1.5 pt-1">
              {onFocusContributor && (
                <button
                  type="button"
                  onClick={() => onFocusContributor(info.employee_id)}
                  className="px-2 py-1 rounded bg-sky-500/15 text-sky-400 border border-sky-500/30 text-[10px] font-semibold"
                >
                  Focus Contributor
                </button>
              )}
              <button
                type="button"
                onClick={() => navigate(`/employees?projectId=${projectId}&employeeId=${info.employee_id}`)}
                className="px-2 py-1 rounded bg-teal-500/15 text-teal-400 border border-teal-500/30 text-[10px] font-semibold flex items-center gap-1"
              >
                <UserCheck className="w-3 h-3" /> Open Passport / Handover
              </button>
            </div>
          )}
        </div>
      )}

      {/* RISK / BUG / DEBT DETAILS */}
      {isRiskType && (
        <div className={`p-3 rounded-lg border space-y-1.5 ${cardCls}`}>
          <div className="font-semibold text-[11px] flex items-center gap-1.5">
            <ShieldAlert className="w-3.5 h-3.5 text-rose-400" /> Risk & Grounding Analysis
          </div>
          {info.affected_module && (
            <div className="text-[10px]">Affected Component: <strong className="font-mono">{info.affected_module}</strong></div>
          )}
          {info.file_path && (
            <div className="text-[10px] font-mono">Location: {info.file_path}{info.line_number ? `:${info.line_number}` : ''}</div>
          )}
          {info.why_unresolved && (
            <div className="text-[10px]"><span className={mutedCls}>Why Open:</span> {info.why_unresolved}</div>
          )}
          {info.recommended_next_action && (
            <div className="text-[10px] text-teal-400">Next Action: {info.recommended_next_action}</div>
          )}
        </div>
      )}

      {/* DATABASE TABLE DETAILS */}
      {node.type === 'database_table' && Array.isArray(info.columns) && (
        <div className={`p-3 rounded-lg border space-y-1.5 ${cardCls}`}>
          <div className="text-[10px] uppercase font-semibold">Schema Columns ({info.columns.length})</div>
          <div className="space-y-1 max-h-32 overflow-y-auto font-mono text-[10px]">
            {info.columns.map((col: any, idx: number) => (
              <div key={idx} className="flex justify-between gap-2">
                <span>{col.name}{col.primary_key ? ' (PK)' : ''}</span>
                <span className={mutedCls}>{col.type}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Evidence References */}
      {evidenceRefs.length > 0 && (
        <div className={`p-2.5 rounded-lg border ${cardCls}`}>
          <div className="text-[10px] uppercase font-semibold text-teal-400 mb-1">Evidence Citations</div>
          <ul className="space-y-1 text-[10px] font-mono">
            {evidenceRefs.map((ref, idx) => (
              <li key={idx} className="break-words">• {ref}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Neighborhood Relationships (Lazy loaded via /nodes/{key}) */}
      <div className={`p-3 rounded-lg border space-y-2 ${cardCls}`}>
        <div className="text-[10px] uppercase font-semibold flex items-center gap-1.5">
          <GitBranch className="w-3 h-3 text-cyan-400" /> Connected Entities
        </div>
        {loading ? (
          <div className={`text-[10px] animate-pulse ${mutedCls}`}>Loading neighborhood relationships...</div>
        ) : (
          <>
            {(details?.incoming?.length || 0) > 0 && (
              <div>
                <div className={`text-[10px] font-semibold mb-1 ${mutedCls}`}>Incoming ({details?.incoming.length})</div>
                <div className="space-y-1 max-h-28 overflow-y-auto">
                  {details?.incoming.slice(0, 12).map((rel) => (
                    <button
                      key={rel.edge_id}
                      type="button"
                      onClick={() => onSelectNodeById(rel.node.id)}
                      className="w-full text-left px-2 py-1 rounded hover:bg-slate-500/15 flex items-center justify-between gap-2 text-[10px]"
                    >
                      <span className="truncate font-medium">{rel.node.label}</span>
                      <span className={`font-mono shrink-0 ${mutedCls}`}>{rel.label}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {(details?.outgoing?.length || 0) > 0 && (
              <div>
                <div className={`text-[10px] font-semibold mb-1 ${mutedCls}`}>Outgoing ({details?.outgoing.length})</div>
                <div className="space-y-1 max-h-28 overflow-y-auto">
                  {details?.outgoing.slice(0, 12).map((rel) => (
                    <button
                      key={rel.edge_id}
                      type="button"
                      onClick={() => onSelectNodeById(rel.node.id)}
                      className="w-full text-left px-2 py-1 rounded hover:bg-slate-500/15 flex items-center justify-between gap-2 text-[10px]"
                    >
                      <span className={`font-mono shrink-0 ${mutedCls}`}>{rel.label}</span>
                      <span className="truncate font-medium">{rel.node.label}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {(details?.incoming?.length || 0) === 0 && (details?.outgoing?.length || 0) === 0 && (
              <div className={`text-[10px] ${mutedCls}`}>No additional linked nodes recorded.</div>
            )}
          </>
        )}
      </div>
    </aside>
  );
};
