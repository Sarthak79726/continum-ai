import dagre from '@dagrejs/dagre';
import { Edge, Node, Position } from '@xyflow/react';
import { GraphEdge, GraphNode } from '../../types';

export type GraphTheme = 'dark' | 'light';

export interface NodeVisualMeta {
  label: string;
  accentDark: string;
  bgDark: string;
  borderDark: string;
  accentLight: string;
  bgLight: string;
  borderLight: string;
  minimapColor: string;
}

const DEFAULT_META: NodeVisualMeta = {
  label: 'Asset',
  accentDark: 'text-slate-300',
  bgDark: 'bg-slate-900',
  borderDark: 'border-slate-700',
  accentLight: 'text-slate-700',
  bgLight: 'bg-white',
  borderLight: 'border-slate-300',
  minimapColor: '#64748b',
};

export const NODE_VISUAL_META: Record<string, NodeVisualMeta> = {
  project: {
    label: 'Project Root',
    accentDark: 'text-teal-300',
    bgDark: 'bg-teal-950/90',
    borderDark: 'border-teal-400',
    accentLight: 'text-teal-800',
    bgLight: 'bg-teal-50',
    borderLight: 'border-teal-500',
    minimapColor: '#14b8a6',
  },
  repository: {
    label: 'Repository',
    accentDark: 'text-cyan-300',
    bgDark: 'bg-slate-900',
    borderDark: 'border-cyan-500/70',
    accentLight: 'text-cyan-800',
    bgLight: 'bg-cyan-50',
    borderLight: 'border-cyan-400',
    minimapColor: '#06b6d4',
  },
  branch: {
    label: 'Branch',
    accentDark: 'text-cyan-300',
    bgDark: 'bg-slate-900',
    borderDark: 'border-cyan-700',
    accentLight: 'text-cyan-800',
    bgLight: 'bg-cyan-50/70',
    borderLight: 'border-cyan-300',
    minimapColor: '#22d3ee',
  },
  component: {
    label: 'Component',
    accentDark: 'text-indigo-300',
    bgDark: 'bg-indigo-950/85',
    borderDark: 'border-indigo-400',
    accentLight: 'text-indigo-800',
    bgLight: 'bg-indigo-50',
    borderLight: 'border-indigo-400',
    minimapColor: '#6366f1',
  },
  service: {
    label: 'Service',
    accentDark: 'text-indigo-300',
    bgDark: 'bg-indigo-950/70',
    borderDark: 'border-indigo-500/70',
    accentLight: 'text-indigo-800',
    bgLight: 'bg-indigo-50/80',
    borderLight: 'border-indigo-300',
    minimapColor: '#818cf8',
  },
  module: {
    label: 'Module',
    accentDark: 'text-blue-300',
    bgDark: 'bg-slate-900',
    borderDark: 'border-blue-500/70',
    accentLight: 'text-blue-800',
    bgLight: 'bg-blue-50',
    borderLight: 'border-blue-400',
    minimapColor: '#3b82f6',
  },
  source_file: {
    label: 'Source File',
    accentDark: 'text-slate-200',
    bgDark: 'bg-slate-900',
    borderDark: 'border-slate-600',
    accentLight: 'text-slate-800',
    bgLight: 'bg-slate-50',
    borderLight: 'border-slate-300',
    minimapColor: '#94a3b8',
  },
  class: {
    label: 'Class',
    accentDark: 'text-violet-300',
    bgDark: 'bg-slate-900',
    borderDark: 'border-violet-500/70',
    accentLight: 'text-violet-800',
    bgLight: 'bg-violet-50',
    borderLight: 'border-violet-400',
    minimapColor: '#8b5cf6',
  },
  function: {
    label: 'Function',
    accentDark: 'text-purple-300',
    bgDark: 'bg-slate-900',
    borderDark: 'border-purple-500/70',
    accentLight: 'text-purple-800',
    bgLight: 'bg-purple-50',
    borderLight: 'border-purple-400',
    minimapColor: '#a855f7',
  },
  api_endpoint: {
    label: 'API Endpoint',
    accentDark: 'text-emerald-300',
    bgDark: 'bg-emerald-950/75',
    borderDark: 'border-emerald-500',
    accentLight: 'text-emerald-900',
    bgLight: 'bg-emerald-50',
    borderLight: 'border-emerald-500',
    minimapColor: '#10b981',
  },
  database: {
    label: 'Database',
    accentDark: 'text-sky-300',
    bgDark: 'bg-sky-950/85',
    borderDark: 'border-sky-400',
    accentLight: 'text-sky-900',
    bgLight: 'bg-sky-50',
    borderLight: 'border-sky-500',
    minimapColor: '#0284c7',
  },
  database_table: {
    label: 'DB Table',
    accentDark: 'text-sky-200',
    bgDark: 'bg-slate-900',
    borderDark: 'border-sky-500/70',
    accentLight: 'text-sky-800',
    bgLight: 'bg-sky-50/80',
    borderLight: 'border-sky-400',
    minimapColor: '#38bdf8',
  },
  ml_model: {
    label: 'ML Model',
    accentDark: 'text-fuchsia-300',
    bgDark: 'bg-fuchsia-950/75',
    borderDark: 'border-fuchsia-500',
    accentLight: 'text-fuchsia-900',
    bgLight: 'bg-fuchsia-50',
    borderLight: 'border-fuchsia-400',
    minimapColor: '#d946ef',
  },
  dataset: {
    label: 'Dataset',
    accentDark: 'text-pink-300',
    bgDark: 'bg-slate-900',
    borderDark: 'border-pink-500/70',
    accentLight: 'text-pink-800',
    bgLight: 'bg-pink-50',
    borderLight: 'border-pink-400',
    minimapColor: '#ec4899',
  },
  dependency: {
    label: 'Dependency',
    accentDark: 'text-slate-300',
    bgDark: 'bg-slate-900',
    borderDark: 'border-slate-500',
    accentLight: 'text-slate-700',
    bgLight: 'bg-slate-100',
    borderLight: 'border-slate-400',
    minimapColor: '#64748b',
  },
  deployment: {
    label: 'Deployment',
    accentDark: 'text-cyan-300',
    bgDark: 'bg-cyan-950/80',
    borderDark: 'border-cyan-400',
    accentLight: 'text-cyan-900',
    bgLight: 'bg-cyan-50',
    borderLight: 'border-cyan-500',
    minimapColor: '#06b6d4',
  },
  contributor: {
    label: 'Contributor',
    accentDark: 'text-sky-300',
    bgDark: 'bg-sky-950/80',
    borderDark: 'border-sky-400',
    accentLight: 'text-sky-900',
    bgLight: 'bg-sky-50',
    borderLight: 'border-sky-500',
    minimapColor: '#0ea5e9',
  },
  person: {
    label: 'Team Member',
    accentDark: 'text-sky-300',
    bgDark: 'bg-sky-950/80',
    borderDark: 'border-sky-400',
    accentLight: 'text-sky-900',
    bgLight: 'bg-sky-50',
    borderLight: 'border-sky-500',
    minimapColor: '#0ea5e9',
  },
  successor: {
    label: 'Successor',
    accentDark: 'text-teal-300',
    bgDark: 'bg-teal-950/80',
    borderDark: 'border-teal-400',
    accentLight: 'text-teal-900',
    bgLight: 'bg-teal-50',
    borderLight: 'border-teal-500',
    minimapColor: '#14b8a6',
  },
  handover: {
    label: 'Handover',
    accentDark: 'text-teal-200',
    bgDark: 'bg-teal-950/90',
    borderDark: 'border-teal-400',
    accentLight: 'text-teal-900',
    bgLight: 'bg-teal-50',
    borderLight: 'border-teal-500',
    minimapColor: '#2dd4bf',
  },
  continuation_task: {
    label: 'Handover Task',
    accentDark: 'text-emerald-200',
    bgDark: 'bg-slate-900',
    borderDark: 'border-emerald-500/70',
    accentLight: 'text-emerald-900',
    bgLight: 'bg-emerald-50',
    borderLight: 'border-emerald-400',
    minimapColor: '#34d399',
  },
  decision: {
    label: 'Decision',
    accentDark: 'text-amber-300',
    bgDark: 'bg-amber-950/75',
    borderDark: 'border-amber-500',
    accentLight: 'text-amber-900',
    bgLight: 'bg-amber-50',
    borderLight: 'border-amber-500',
    minimapColor: '#f59e0b',
  },
  document: {
    label: 'Document',
    accentDark: 'text-amber-200',
    bgDark: 'bg-slate-900',
    borderDark: 'border-amber-600/60',
    accentLight: 'text-amber-900',
    bgLight: 'bg-amber-50/70',
    borderLight: 'border-amber-400',
    minimapColor: '#fbbf24',
  },
  commit: {
    label: 'Commit',
    accentDark: 'text-slate-300',
    bgDark: 'bg-slate-900',
    borderDark: 'border-slate-600',
    accentLight: 'text-slate-700',
    bgLight: 'bg-white',
    borderLight: 'border-slate-300',
    minimapColor: '#64748b',
  },
  pull_request: {
    label: 'Pull Request',
    accentDark: 'text-purple-300',
    bgDark: 'bg-purple-950/70',
    borderDark: 'border-purple-500',
    accentLight: 'text-purple-900',
    bgLight: 'bg-purple-50',
    borderLight: 'border-purple-400',
    minimapColor: '#a855f7',
  },
  issue: {
    label: 'Issue',
    accentDark: 'text-orange-300',
    bgDark: 'bg-orange-950/75',
    borderDark: 'border-orange-500',
    accentLight: 'text-orange-900',
    bgLight: 'bg-orange-50',
    borderLight: 'border-orange-400',
    minimapColor: '#f97316',
  },
  task: {
    label: 'Task',
    accentDark: 'text-slate-200',
    bgDark: 'bg-slate-900',
    borderDark: 'border-slate-600',
    accentLight: 'text-slate-800',
    bgLight: 'bg-white',
    borderLight: 'border-slate-300',
    minimapColor: '#475569',
  },
  confirmed_bug: {
    label: 'Confirmed Bug',
    accentDark: 'text-rose-300',
    bgDark: 'bg-rose-950/85',
    borderDark: 'border-rose-500',
    accentLight: 'text-rose-900',
    bgLight: 'bg-rose-50',
    borderLight: 'border-rose-500',
    minimapColor: '#f43f5e',
  },
  potential_bug: {
    label: 'Potential Issue',
    accentDark: 'text-orange-300',
    bgDark: 'bg-orange-950/75',
    borderDark: 'border-orange-500',
    accentLight: 'text-orange-900',
    bgLight: 'bg-orange-50',
    borderLight: 'border-orange-400',
    minimapColor: '#fb923c',
  },
  technical_debt: {
    label: 'Tech Debt',
    accentDark: 'text-amber-300',
    bgDark: 'bg-amber-950/70',
    borderDark: 'border-amber-500',
    accentLight: 'text-amber-900',
    bgLight: 'bg-amber-50',
    borderLight: 'border-amber-400',
    minimapColor: '#f59e0b',
  },
  blocker: {
    label: 'Blocker',
    accentDark: 'text-rose-300',
    bgDark: 'bg-rose-950/90',
    borderDark: 'border-rose-500',
    accentLight: 'text-rose-900',
    bgLight: 'bg-rose-50',
    borderLight: 'border-rose-600',
    minimapColor: '#e11d48',
  },
  knowledge_gap: {
    label: 'Knowledge Gap',
    accentDark: 'text-yellow-300',
    bgDark: 'bg-yellow-950/70',
    borderDark: 'border-yellow-500',
    accentLight: 'text-yellow-900',
    bgLight: 'bg-yellow-50',
    borderLight: 'border-yellow-500',
    minimapColor: '#eab308',
  },
  risk: {
    label: 'Risk',
    accentDark: 'text-rose-300',
    bgDark: 'bg-rose-950/80',
    borderDark: 'border-rose-500',
    accentLight: 'text-rose-900',
    bgLight: 'bg-rose-50',
    borderLight: 'border-rose-500',
    minimapColor: '#f43f5e',
  },
};

export function getNodeVisualMeta(nodeType: string): NodeVisualMeta {
  return NODE_VISUAL_META[nodeType] || DEFAULT_META;
}

export function getConfidenceBadgeStyle(confidence?: string, theme: GraphTheme = 'dark'): string {
  const c = (confidence || 'VERIFIED').toUpperCase();
  if (c === 'VERIFIED') {
    return theme === 'dark'
      ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35'
      : 'bg-emerald-100 text-emerald-800 border-emerald-300';
  }
  if (c === 'AI-INFERRED') {
    return theme === 'dark'
      ? 'bg-amber-500/15 text-amber-300 border-amber-500/35'
      : 'bg-amber-100 text-amber-800 border-amber-300';
  }
  if (c === 'NEEDS INVESTIGATION') {
    return theme === 'dark'
      ? 'bg-orange-500/15 text-orange-300 border-orange-500/35'
      : 'bg-orange-100 text-orange-800 border-orange-300';
  }
  return theme === 'dark'
    ? 'bg-slate-700/60 text-slate-300 border-slate-600'
    : 'bg-slate-200 text-slate-700 border-slate-300';
}

export function traceGraphNeighborhood(
  startNodeId: string,
  edges: GraphEdge[],
  direction: 'both' | 'upstream' | 'downstream' = 'both',
  maxDepth: number = 4
): Set<string> {
  const visited = new Set<string>([startNodeId]);
  let frontier = [startNodeId];
  let depth = 0;

  while (frontier.length > 0 && depth < maxDepth) {
    const nextFrontier: string[] = [];
    for (const curr of frontier) {
      for (const e of edges) {
        if ((direction === 'both' || direction === 'downstream') && e.source === curr && !visited.has(e.target)) {
          visited.add(e.target);
          nextFrontier.push(e.target);
        }
        if ((direction === 'both' || direction === 'upstream') && e.target === curr && !visited.has(e.source)) {
          visited.add(e.source);
          nextFrontier.push(e.source);
        }
      }
    }
    frontier = nextFrontier;
    depth += 1;
  }
  return visited;
}

export function layoutWithDagre(
  nodes: Node[],
  edges: Edge[],
  direction: 'TB' | 'LR' = 'TB'
): Node[] {
  if (nodes.length === 0) return [];
  const g = new dagre.graphlib.Graph().setDefaultEdgeLabel(() => ({}));
  g.setGraph({
    rankdir: direction,
    nodesep: direction === 'TB' ? 42 : 34,
    ranksep: direction === 'TB' ? 86 : 110,
    edgesep: 24,
    marginx: 32,
    marginy: 32,
  });

  const widthForType = (t: string) => (t === 'project' || t === 'component' || t === 'handover' ? 248 : 224);
  const heightForType = (t: string) => (t === 'project' || t === 'component' ? 84 : 74);

  for (const n of nodes) {
    const nodeType = String((n.data as any)?.type || 'asset');
    g.setNode(n.id, { width: widthForType(nodeType), height: heightForType(nodeType) });
  }
  for (const e of edges) {
    if (g.hasNode(e.source) && g.hasNode(e.target)) {
      g.setEdge(e.source, e.target);
    }
  }

  dagre.layout(g);

  return nodes.map((n) => {
    const pos = g.node(n.id);
    const nodeType = String((n.data as any)?.type || 'asset');
    const w = widthForType(nodeType);
    const h = heightForType(nodeType);
    return {
      ...n,
      targetPosition: direction === 'LR' ? Position.Left : Position.Top,
      sourcePosition: direction === 'LR' ? Position.Right : Position.Bottom,
      position: pos
        ? { x: pos.x - w / 2, y: pos.y - h / 2 }
        : n.position,
    };
  });
}

export function exportGraphToJson(nodes: GraphNode[], edges: GraphEdge[], view: string, projectName?: string): void {
  const payload = {
    exported_at: new Date().toISOString(),
    project: projectName || 'Continuum AI Project',
    view,
    nodes,
    edges,
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `knowledge-graph-${view}-${Date.now()}.json`;
  a.click();
  URL.revokeObjectURL(url);
}

export function exportGraphAsSvgString(nodes: Node[], edges: Edge[], theme: GraphTheme): string {
  if (nodes.length === 0) return '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200"></svg>';
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  nodes.forEach((n) => {
    minX = Math.min(minX, n.position.x);
    minY = Math.min(minY, n.position.y);
    maxX = Math.max(maxX, n.position.x + 250);
    maxY = Math.max(maxY, n.position.y + 90);
  });
  const pad = 40;
  const width = Math.max(400, maxX - minX + pad * 2);
  const height = Math.max(300, maxY - minY + pad * 2);
  const bg = theme === 'dark' ? '#020617' : '#f8fafc';
  const textCol = theme === 'dark' ? '#f8fafc' : '#0f172a';
  const cardBg = theme === 'dark' ? '#0f172a' : '#ffffff';

  const escapeXml = (s: string) =>
    String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

  const nodeMap = new Map(nodes.map((n) => [n.id, n]));
  const edgeEls = edges
    .map((e) => {
      const s = nodeMap.get(e.source);
      const t = nodeMap.get(e.target);
      if (!s || !t) return '';
      const x1 = s.position.x - minX + pad + 115;
      const y1 = s.position.y - minY + pad + 38;
      const x2 = t.position.x - minX + pad + 115;
      const y2 = t.position.y - minY + pad + 38;
      const stroke = String((e.style as any)?.stroke || '#64748b');
      return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${stroke}" stroke-width="1.6" />`;
    })
    .join('\n');

  const nodeEls = nodes
    .map((n) => {
      const x = n.position.x - minX + pad;
      const y = n.position.y - minY + pad;
      const d = n.data as any;
      const meta = getNodeVisualMeta(String(d?.type || 'asset'));
      const label = escapeXml(String(d?.label || n.id).slice(0, 32));
      const kind = escapeXml(meta.label);
      return `<g transform="translate(${x},${y})">
        <rect width="230" height="72" rx="10" fill="${cardBg}" stroke="${meta.minimapColor}" stroke-width="2" />
        <text x="12" y="22" font-family="sans-serif" font-size="10" font-weight="bold" fill="${meta.minimapColor}">${kind}</text>
        <text x="12" y="45" font-family="sans-serif" font-size="12" font-weight="600" fill="${textCol}">${label}</text>
      </g>`;
    })
    .join('\n');

  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">
    <rect width="100%" height="100%" fill="${bg}" />
    ${edgeEls}
    ${nodeEls}
  </svg>`;
}

export function downloadSvgAndPng(nodes: Node[], edges: Edge[], theme: GraphTheme, format: 'svg' | 'png', view: string): void {
  const svgStr = exportGraphAsSvgString(nodes, edges, theme);
  if (format === 'svg') {
    const blob = new Blob([svgStr], { type: 'image/svg+xml;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `knowledge-graph-${view}-${Date.now()}.svg`;
    a.click();
    URL.revokeObjectURL(url);
    return;
  }

  const img = new Image();
  const svgBlob = new Blob([svgStr], { type: 'image/svg+xml;charset=utf-8' });
  const url = URL.createObjectURL(svgBlob);
  img.onload = () => {
    const canvas = document.createElement('canvas');
    canvas.width = img.width || 1200;
    canvas.height = img.height || 800;
    const ctx = canvas.getContext('2d');
    if (ctx) {
      ctx.drawImage(img, 0, 0);
      canvas.toBlob((pngBlob) => {
        if (pngBlob) {
          const pngUrl = URL.createObjectURL(pngBlob);
          const a = document.createElement('a');
          a.href = pngUrl;
          a.download = `knowledge-graph-${view}-${Date.now()}.png`;
          a.click();
          URL.revokeObjectURL(pngUrl);
        }
      }, 'image/png');
    }
    URL.revokeObjectURL(url);
  };
  img.src = url;
}
