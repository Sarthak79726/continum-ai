import React from 'react';
import { Handle, NodeProps, Position } from '@xyflow/react';
import {
  AlertTriangle,
  ArrowRightLeft,
  Box,
  Brain,
  Bug,
  CheckSquare,
  ChevronDown,
  ChevronRight,
  Cloud,
  Code2,
  Database,
  FileCode2,
  FileText,
  FolderGit2,
  GitBranch,
  GitCommit,
  GitPullRequest,
  HelpCircle,
  Layers,
  Package,
  Table2,
  User,
  UserCheck,
  Webhook,
} from 'lucide-react';
import { GraphTheme, getConfidenceBadgeStyle, getNodeVisualMeta } from './graphLayout';

export interface CustomNodeData extends Record<string, unknown> {
  label: string;
  type: string;
  status?: string;
  severity?: string;
  details?: string;
  confidence?: string;
  collapsible?: boolean;
  isCollapsed?: boolean;
  hiddenChildrenCount?: number;
  onToggleCollapse?: (nodeId: string) => void;
  theme?: GraphTheme;
  isDimmed?: boolean;
  isHighlighted?: boolean;
  metadata?: Record<string, any>;
}

function getTypeIcon(type: string) {
  const cls = 'w-3.5 h-3.5 shrink-0';
  switch (type) {
    case 'project':
      return <FolderGit2 className={cls} />;
    case 'repository':
      return <GitBranch className={cls} />;
    case 'branch':
      return <GitBranch className={cls} />;
    case 'component':
    case 'service':
      return <Layers className={cls} />;
    case 'module':
    case 'source_file':
      return <FileCode2 className={cls} />;
    case 'class':
    case 'function':
      return <Code2 className={cls} />;
    case 'api_endpoint':
      return <Webhook className={cls} />;
    case 'database':
      return <Database className={cls} />;
    case 'database_table':
      return <Table2 className={cls} />;
    case 'ml_model':
      return <Brain className={cls} />;
    case 'dataset':
      return <Box className={cls} />;
    case 'dependency':
      return <Package className={cls} />;
    case 'deployment':
      return <Cloud className={cls} />;
    case 'contributor':
    case 'person':
      return <User className={cls} />;
    case 'successor':
      return <UserCheck className={cls} />;
    case 'handover':
      return <ArrowRightLeft className={cls} />;
    case 'continuation_task':
    case 'task':
      return <CheckSquare className={cls} />;
    case 'decision':
    case 'document':
      return <FileText className={cls} />;
    case 'commit':
      return <GitCommit className={cls} />;
    case 'pull_request':
      return <GitPullRequest className={cls} />;
    case 'confirmed_bug':
    case 'potential_bug':
      return <Bug className={cls} />;
    case 'knowledge_gap':
      return <HelpCircle className={cls} />;
    case 'technical_debt':
    case 'blocker':
    case 'risk':
    case 'issue':
      return <AlertTriangle className={cls} />;
    default:
      return <Layers className={cls} />;
  }
}

export const CustomGraphNode: React.FC<NodeProps> = ({ data, id, selected, targetPosition, sourcePosition }) => {
  const d = data as CustomNodeData;
  const theme: GraphTheme = d.theme || 'dark';
  const meta = getNodeVisualMeta(d.type);

  const bgCls = theme === 'dark' ? meta.bgDark : meta.bgLight;
  const borderCls = theme === 'dark' ? meta.borderDark : meta.borderLight;
  const accentCls = theme === 'dark' ? meta.accentDark : meta.accentLight;
  const titleCls = theme === 'dark' ? 'text-slate-100' : 'text-slate-900';
  const subCls = theme === 'dark' ? 'text-slate-400' : 'text-slate-600';

  const confBadge = getConfidenceBadgeStyle(d.confidence, theme);
  const sev = (d.severity || '').toLowerCase();
  const sevBadge =
    sev === 'critical' || sev === 'high'
      ? theme === 'dark'
        ? 'bg-rose-500/20 text-rose-300 border-rose-500/40'
        : 'bg-rose-100 text-rose-800 border-rose-300'
      : '';

  return (
    <div
      title={`${meta.label}: ${d.label}${d.details ? `\n${d.details}` : ''}`}
      className={`w-[232px] rounded-xl border-2 px-3 py-2 shadow-md transition-all ${bgCls} ${borderCls} ${
        selected
          ? 'ring-2 ring-teal-400 shadow-teal-500/20 scale-[1.02]'
          : d.isHighlighted
            ? 'ring-2 ring-cyan-400/70'
            : ''
      } ${d.isDimmed ? 'opacity-25' : 'opacity-100'}`}
    >
      <Handle
        type="target"
        position={targetPosition || Position.Top}
        className="!w-2 !h-2 !bg-teal-400 !border-slate-900"
      />

      {/* Top Row: Type & Badges */}
      <div className="flex items-center justify-between gap-1 mb-1">
        <span className={`inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider truncate ${accentCls}`}>
          {getTypeIcon(d.type)}
          {meta.label}
        </span>
        <div className="flex items-center gap-1 shrink-0">
          {sevBadge && (
            <span className={`px-1.5 py-0.2 rounded text-[9px] font-bold uppercase border ${sevBadge}`}>
              {sev}
            </span>
          )}
          <span className={`px-1.5 py-0.2 rounded text-[9px] font-mono border ${confBadge}`}>
            {d.confidence === 'NEEDS INVESTIGATION' ? 'INVESTIGATE' : (d.confidence || 'VERIFIED')}
          </span>
        </div>
      </div>

      {/* Main Display Name */}
      <div className="flex items-center justify-between gap-1.5">
        <div className={`text-xs font-semibold leading-snug truncate ${titleCls}`}>
          {d.label}
        </div>
        {d.collapsible && d.onToggleCollapse && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              d.onToggleCollapse?.(id);
            }}
            title={d.isCollapsed ? 'Expand component details' : 'Collapse component children'}
            className={`p-0.5 rounded border text-[10px] flex items-center gap-0.5 shrink-0 ${
              theme === 'dark'
                ? 'border-slate-700 bg-slate-800 text-slate-300 hover:text-white'
                : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
            }`}
          >
            {d.isCollapsed ? <ChevronRight className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
            {d.isCollapsed && (d.hiddenChildrenCount || 0) > 0 && (
              <span className="px-1 font-mono text-[9px]">+{d.hiddenChildrenCount}</span>
            )}
          </button>
        )}
      </div>

      {/* Footer Micro-detail */}
      <div className={`text-[10px] mt-1 truncate font-mono ${subCls}`}>
        {d.status
          ? `Status: ${d.status}`
          : d.metadata?.file_path
            ? String(d.metadata.file_path)
            : d.metadata?.commit_count !== undefined
              ? `${d.metadata.commit_count} commits • ${d.metadata.pr_count || 0} PRs`
              : (d.details || '').slice(0, 42)}
      </div>

      <Handle
        type="source"
        position={sourcePosition || Position.Bottom}
        className="!w-2 !h-2 !bg-teal-400 !border-slate-900"
      />
    </div>
  );
};
