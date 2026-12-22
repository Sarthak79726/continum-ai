import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Background,
  Controls,
  Edge,
  MarkerType,
  MiniMap,
  Node,
  Panel,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import {
  AlertCircle,
  ChevronsDownUp,
  ChevronsUpDown,
  Download,
  Maximize2,
  Minimize2,
  Moon,
  RefreshCw,
  RotateCcw,
  Search,
  Sun,
  X,
} from 'lucide-react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { graphApi } from '../../services/api';
import { queryKeys } from '../../lib/queryClient';
import {
  GraphEdge,
  GraphNode,
  GraphNodeInspection,
  GraphViewMode,
  KnowledgeGraphData,
} from '../../types';
import { CustomGraphNode } from './CustomGraphNode';
import {
  GraphTheme,
  downloadSvgAndPng,
  exportGraphToJson,
  getNodeVisualMeta,
  layoutWithDagre,
  traceGraphNeighborhood,
} from './graphLayout';
import { NodeInspectorDrawer } from './NodeInspectorDrawer';

const VIEW_TABS: { key: GraphViewMode; label: string }[] = [
  { key: 'overview', label: 'Project Overview' },
  { key: 'architecture', label: 'Architecture' },
  { key: 'contributors', label: 'Contributor Ownership' },
  { key: 'apis', label: 'API Dependencies' },
  { key: 'database', label: 'Database' },
  { key: 'risks', label: 'Risks & Tech Debt' },
  { key: 'handover', label: 'Handover Impact' },
  { key: 'timeline', label: 'Timeline' },
];

const nodeTypes = {
  continuumNode: CustomGraphNode,
};

interface KnowledgeGraphCanvasProps {
  projectId: number;
  projectName?: string;
  initialView?: GraphViewMode;
  initialContributorId?: number | null;
  compact?: boolean;
  heightClassName?: string;
  onOpenFullStudio?: () => void;
}

const GraphStudioInner: React.FC<KnowledgeGraphCanvasProps> = ({
  projectId,
  projectName,
  initialView = 'overview',
  initialContributorId = null,
  compact = false,
  heightClassName = 'h-[720px]',
  onOpenFullStudio,
}) => {
  const { fitView } = useReactFlow();
  const queryClient = useQueryClient();
  const containerRef = useRef<HTMLDivElement>(null);

  const [rebuilding, setRebuilding] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  // Interactive Controls State
  const [activeView, setActiveView] = useState<GraphViewMode>(initialView);
  const [layoutDir, setLayoutDir] = useState<'TB' | 'LR'>('TB');
  const [theme, setTheme] = useState<GraphTheme>('dark');
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [currentZoom, setCurrentZoom] = useState<number>(1);

  // Filters
  const [searchQuery, setSearchQuery] = useState('');
  const [nodeTypeFilter, setNodeTypeFilter] = useState<string>('all');
  const [contributorFilter, setContributorFilter] = useState<string>(
    initialContributorId ? String(initialContributorId) : 'all'
  );
  const [severityFilter, setSeverityFilter] = useState<string>('all');
  const [confidenceFilter, setConfidenceFilter] = useState<string>('all');
  const [collapsedComponents, setCollapsedComponents] = useState<Set<string>>(new Set());

  // Selection & Inspection
  const [selectedNode, setSelectedNode] = useState<GraphNode | null>(null);
  const [nodeDetails, setNodeDetails] = useState<GraphNodeInspection | null>(null);
  const [detailsLoading, setDetailsLoading] = useState(false);
  const [traceDirection, setTraceDirection] = useState<'off' | 'both' | 'upstream' | 'downstream'>('off');

  const contribParam = contributorFilter !== 'all' ? Number(contributorFilter) : null;

  const graphQuery = useQuery({
    queryKey: queryKeys.graph(projectId, activeView, contribParam),
    queryFn: () =>
      graphApi.getGraph(projectId, {
        view: activeView,
        contributor_id: contribParam ?? undefined,
      }),
    enabled: !!projectId,
    staleTime: 120_000,
  });

  const graphData: KnowledgeGraphData | null = graphQuery.data ?? null;
  const loading = graphQuery.isLoading && !graphData;
  const errorMsg =
    actionError ||
    (graphQuery.error
      ? ((graphQuery.error as any)?.response?.data?.detail || 'Failed to load project knowledge graph.')
      : null);

  useEffect(() => {
    setActiveView(initialView);
  }, [initialView]);

  useEffect(() => {
    setContributorFilter(initialContributorId ? String(initialContributorId) : 'all');
  }, [initialContributorId]);

  useEffect(() => {
    setSearchQuery('');
    setNodeTypeFilter('all');
    setSeverityFilter('all');
    setConfidenceFilter('all');
    setCollapsedComponents(new Set());
    setContributorFilter(initialContributorId ? String(initialContributorId) : 'all');
    setSelectedNode(null);
    setNodeDetails(null);
    setTraceDirection('off');
    setActionError(null);
  }, [projectId]);

  useEffect(() => {
    setSelectedNode(null);
    setNodeDetails(null);
    setTraceDirection('off');
    setActionError(null);
    if (activeView === 'contributors' || activeView === 'timeline') {
      setLayoutDir('LR');
    } else {
      setLayoutDir('TB');
    }
  }, [activeView, contributorFilter]);

  const handleRebuild = async () => {
    try {
      setRebuilding(true);
      setActionError(null);
      await graphApi.rebuildGraph(projectId);
      await queryClient.invalidateQueries({ queryKey: ['graph', projectId] });
      await graphQuery.refetch();
    } catch (err: any) {
      setActionError(err?.response?.data?.detail || 'Graph rebuild failed.');
    } finally {
      setRebuilding(false);
    }
  };

  const handleInspectNode = useCallback(
    async (gNode: GraphNode) => {
      setSelectedNode(gNode);
      setDetailsLoading(true);
      try {
        const det = await queryClient.fetchQuery({
          queryKey: ['graph-node', projectId, gNode.id],
          queryFn: () => graphApi.getNodeDetails(projectId, gNode.id),
          staleTime: 5 * 60_000,
        });
        setNodeDetails(det);
      } catch {
        setNodeDetails(null);
      } finally {
        setDetailsLoading(false);
      }
    },
    [projectId, queryClient]
  );

  const toggleCollapseComponent = useCallback((compId: string) => {
    setCollapsedComponents((prev) => {
      const next = new Set(prev);
      if (next.has(compId)) {
        next.delete(compId);
      } else {
        next.add(compId);
      }
      return next;
    });
  }, []);

  const collapseAllComponents = () => {
    const compIds = (graphData?.nodes || [])
      .filter((n) => n.type === 'component')
      .map((n) => n.id);
    setCollapsedComponents(new Set(compIds));
  };

  const expandAllComponents = () => {
    setCollapsedComponents(new Set());
  };

  const toggleFullscreen = () => {
    if (!containerRef.current) return;
    if (!document.fullscreenElement) {
      containerRef.current.requestFullscreen?.().catch(() => setIsFullscreen((v) => !v));
      setIsFullscreen(true);
    } else {
      document.exitFullscreen?.().catch(() => setIsFullscreen(false));
      setIsFullscreen(false);
    }
  };

  useEffect(() => {
    const onFsChange = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, []);

  // Compute visible raw nodes & edges after client-side filters + group collapse + trace highlight
  const { rfNodes, rfEdges, rawVisibleNodes, rawVisibleEdges } = useMemo(() => {
    const allRawNodes: GraphNode[] = graphData?.nodes || [];
    const allRawEdges: GraphEdge[] = graphData?.edges || [];

    // 1. Identify nodes hidden by collapsed component groups
    const hiddenChildCountByComp = new Map<string, number>();
    const hiddenIds = new Set<string>();
    allRawNodes.forEach((n) => {
      const parentRef = n.parent_id || n.data.parent_key;
      if (parentRef && parentRef.startsWith('comp_')) {
        hiddenChildCountByComp.set(parentRef, (hiddenChildCountByComp.get(parentRef) || 0) + 1);
        if (collapsedComponents.has(parentRef)) {
          hiddenIds.add(n.id);
        }
      }
    });

    // 2. Apply property filters
    const q = searchQuery.trim().toLowerCase();
    const hasFilter =
      Boolean(q) ||
      nodeTypeFilter !== 'all' ||
      severityFilter !== 'all' ||
      confidenceFilter !== 'all';

    const matchedIds = new Set<string>();
    allRawNodes.forEach((n) => {
      if (hiddenIds.has(n.id)) return;
      const typeOk = nodeTypeFilter === 'all' || n.type === nodeTypeFilter;
      const sevOk = severityFilter === 'all' || (n.data.severity || '').toLowerCase() === severityFilter;
      const confOk = confidenceFilter === 'all' || (n.data.confidence || 'VERIFIED') === confidenceFilter;
      const searchOk =
        !q ||
        n.data.label.toLowerCase().includes(q) ||
        (n.data.details || '').toLowerCase().includes(q) ||
        n.type.toLowerCase().includes(q) ||
        JSON.stringify(n.data.metadata || {}).toLowerCase().includes(q);
      if (typeOk && sevOk && confOk && searchOk) {
        matchedIds.add(n.id);
      }
    });

    const expandedIds = new Set<string>(matchedIds);
    if (hasFilter) {
      allRawEdges.forEach((e) => {
        if (!hiddenIds.has(e.source) && !hiddenIds.has(e.target)) {
          if (matchedIds.has(e.source)) expandedIds.add(e.target);
          if (matchedIds.has(e.target)) expandedIds.add(e.source);
        }
      });
    }

    const filteredNodes = allRawNodes.filter((n) => !hiddenIds.has(n.id) && expandedIds.has(n.id));
    const visibleIdSet = new Set(filteredNodes.map((n) => n.id));
    const filteredEdges = allRawEdges.filter((e) => visibleIdSet.has(e.source) && visibleIdSet.has(e.target));

    // 3. Trace highlighting neighborhood
    let tracedSet: Set<string> | null = null;
    if (selectedNode && traceDirection !== 'off' && visibleIdSet.has(selectedNode.id)) {
      tracedSet = traceGraphNeighborhood(selectedNode.id, filteredEdges, traceDirection);
    }

    const showLabelsGlobally = currentZoom >= 0.72;

    const mappedNodes: Node[] = filteredNodes.map((n) => ({
      id: n.id,
      type: 'continuumNode',
      position: n.position,
      data: {
        ...n.data,
        theme,
        collapsible: n.type === 'component' && (hiddenChildCountByComp.get(n.id) || 0) > 0,
        isCollapsed: collapsedComponents.has(n.id),
        hiddenChildrenCount: hiddenChildCountByComp.get(n.id) || 0,
        onToggleCollapse: toggleCollapseComponent,
        isDimmed: tracedSet ? !tracedSet.has(n.id) : false,
        isHighlighted: tracedSet ? tracedSet.has(n.id) : false,
      },
    }));

    const mappedEdges: Edge[] = filteredEdges.map((e) => {
      const touchesTrace = tracedSet ? tracedSet.has(e.source) && tracedSet.has(e.target) : true;
      const isSelectedEdge = selectedNode ? e.source === selectedNode.id || e.target === selectedNode.id : false;
      const showLabel = Boolean(e.label) && (showLabelsGlobally || isSelectedEdge || (tracedSet !== null && touchesTrace));
      const baseStroke = String(e.style?.stroke || (theme === 'dark' ? '#64748b' : '#475569'));

      return {
        id: e.id,
        source: e.source,
        target: e.target,
        type: 'smoothstep',
        label: showLabel ? e.label : undefined,
        animated: Boolean(e.animated) || isSelectedEdge,
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: baseStroke,
          width: 14,
          height: 14,
        },
        style: {
          ...e.style,
          stroke: baseStroke,
          opacity: tracedSet ? (touchesTrace ? 1 : 0.14) : 0.85,
        },
        labelStyle: {
          fill: theme === 'dark' ? '#cbd5e1' : '#1e293b',
          fontSize: 9,
          fontFamily: 'monospace',
          fontWeight: 600,
        },
        labelBgStyle: {
          fill: theme === 'dark' ? '#0f172a' : '#f8fafc',
          fillOpacity: 0.85,
        },
      };
    });

    const laidOut = layoutWithDagre(mappedNodes, mappedEdges, layoutDir);
    return {
      rfNodes: laidOut,
      rfEdges: mappedEdges,
      rawVisibleNodes: filteredNodes,
      rawVisibleEdges: filteredEdges,
    };
  }, [
    graphData,
    collapsedComponents,
    searchQuery,
    nodeTypeFilter,
    severityFilter,
    confidenceFilter,
    selectedNode,
    traceDirection,
    currentZoom,
    theme,
    layoutDir,
    toggleCollapseComponent,
  ]);

  // Fit view automatically whenever layout changes cleanly
  useEffect(() => {
    if (rfNodes.length === 0) return;
    const t = setTimeout(() => {
      fitView({ padding: 0.16, duration: 250 });
    }, 60);
    return () => clearTimeout(t);
  }, [activeView, layoutDir, projectId, rfNodes.length, fitView]);

  const handleSelectNodeById = (nodeId: string) => {
    const match = (graphData?.nodes || []).find((n) => n.id === nodeId);
    if (match) {
      handleInspectNode(match);
    }
  };

  const resetFiltersAndView = () => {
    setSearchQuery('');
    setNodeTypeFilter('all');
    setContributorFilter('all');
    setSeverityFilter('all');
    setConfidenceFilter('all');
    setCollapsedComponents(new Set());
    setTraceDirection('off');
    setSelectedNode(null);
    setTimeout(() => fitView({ padding: 0.16, duration: 250 }), 50);
  };

  const isDark = theme === 'dark';
  const shellBg = isDark ? 'bg-slate-950 border-slate-800 text-slate-200' : 'bg-slate-100 border-slate-300 text-slate-900';
  const barBg = isDark ? 'bg-slate-900/95 border-slate-800' : 'bg-white/95 border-slate-200';
  const inputCls = isDark
    ? 'bg-slate-950 border-slate-700 text-slate-200 placeholder:text-slate-500'
    : 'bg-slate-50 border-slate-300 text-slate-800 placeholder:text-slate-400';

  const summary = graphData?.summary || {};
  const coverage = graphData?.coverage || {};

  return (
    <div
      ref={containerRef}
      className={`flex flex-col rounded-2xl border overflow-hidden shadow-xl ${shellBg} ${
        isFullscreen ? 'fixed inset-0 z-50 h-screen rounded-none' : heightClassName
      }`}
    >
      {/* Top Toolbar: View Modes */}
      <div className={`px-3 py-2 border-b flex flex-wrap items-center justify-between gap-2 ${barBg}`}>
        <div className="flex items-center gap-1 overflow-x-auto pb-0.5">
          {VIEW_TABS.map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => setActiveView(tab.key)}
              className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold whitespace-nowrap transition-colors ${
                activeView === tab.key
                  ? 'bg-teal-500 text-slate-950 shadow-xs'
                  : isDark
                    ? 'text-slate-300 hover:bg-slate-800 hover:text-white'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {!compact && (
            <>
              <button
                type="button"
                onClick={handleRebuild}
                disabled={rebuilding}
                title="Rebuild Graph from Repository & Reconstructed Knowledge"
                className={`px-2.5 py-1 rounded-lg border text-[11px] font-semibold flex items-center gap-1 ${inputCls} hover:border-teal-500`}
              >
                <RefreshCw className={`w-3 h-3 ${rebuilding ? 'animate-spin' : ''}`} />
                {rebuilding ? 'Rebuilding...' : 'Rebuild'}
              </button>
              <button
                type="button"
                onClick={() => setLayoutDir((d) => (d === 'TB' ? 'LR' : 'TB'))}
                className={`px-2 py-1 rounded-lg border text-[11px] font-mono ${inputCls}`}
                title="Toggle Hierarchical Layout Direction"
              >
                {layoutDir === 'TB' ? 'Top-Down' : 'Left-Right'}
              </button>
            </>
          )}
          <button
            type="button"
            onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
            className={`p-1.5 rounded-lg border ${inputCls}`}
            title="Toggle Light / Dark Graph Theme"
          >
            {isDark ? <Sun className="w-3.5 h-3.5 text-amber-400" /> : <Moon className="w-3.5 h-3.5 text-slate-700" />}
          </button>
          <button
            type="button"
            onClick={toggleFullscreen}
            className={`p-1.5 rounded-lg border ${inputCls}`}
            title={isFullscreen ? 'Exit Fullscreen' : 'Fullscreen Graph'}
          >
            {isFullscreen ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
          </button>
          {onOpenFullStudio && (
            <button
              type="button"
              onClick={onOpenFullStudio}
              className="px-2.5 py-1 rounded-lg bg-teal-600 hover:bg-teal-500 text-white text-[11px] font-semibold"
            >
              Open Full Studio
            </button>
          )}
        </div>
      </div>

      {/* Filter & Export Strip */}
      {!compact && (
        <div className={`px-3 py-2 border-b flex flex-wrap items-center justify-between gap-2 text-[11px] ${barBg}`}>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search node, API, file..."
                className={`pl-8 pr-6 py-1 rounded-lg border w-44 focus:outline-hidden focus:border-teal-500 ${inputCls}`}
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery('')}
                  aria-label="Clear node search"
                  className={`absolute right-1.5 top-1/2 -translate-y-1/2 ${
                    isDark ? 'text-slate-400 hover:text-white' : 'text-slate-500 hover:text-slate-900'
                  }`}
                >
                  <X className="w-3 h-3" />
                </button>
              )}
            </div>

            <select
              value={nodeTypeFilter}
              onChange={(e) => setNodeTypeFilter(e.target.value)}
              className={`px-2 py-1 rounded-lg border ${inputCls}`}
              aria-label="Filter by node type"
            >
              <option value="all">All Types ({graphData?.filters?.node_types?.length || 0})</option>
              {(graphData?.filters?.node_types || []).map((nt) => (
                <option key={nt} value={nt}>
                  {getNodeVisualMeta(nt).label}
                </option>
              ))}
            </select>

            <select
              value={contributorFilter}
              onChange={(e) => setContributorFilter(e.target.value)}
              className={`px-2 py-1 rounded-lg border ${inputCls}`}
              aria-label="Filter by contributor"
            >
              <option value="all">All Contributors</option>
              {(graphData?.filters?.contributors || []).map((c) => (
                <option key={c.id} value={String(c.id)}>
                  {c.name}
                </option>
              ))}
            </select>

            <select
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className={`px-2 py-1 rounded-lg border ${inputCls}`}
              aria-label="Filter by risk severity"
            >
              <option value="all">All Severities</option>
              <option value="critical">Critical</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>

            <select
              value={confidenceFilter}
              onChange={(e) => setConfidenceFilter(e.target.value)}
              className={`px-2 py-1 rounded-lg border ${inputCls}`}
              aria-label="Filter by confidence"
            >
              <option value="all">All Confidence</option>
              <option value="VERIFIED">VERIFIED</option>
              <option value="AI-INFERRED">AI-INFERRED</option>
              <option value="NEEDS INVESTIGATION">NEEDS INVESTIGATION</option>
            </select>

            <button
              type="button"
              onClick={collapseAllComponents}
              className={`px-2 py-1 rounded-lg border flex items-center gap-1 ${inputCls}`}
              title="Collapse Component Groups"
            >
              <ChevronsDownUp className="w-3 h-3" /> Collapse
            </button>
            <button
              type="button"
              onClick={expandAllComponents}
              className={`px-2 py-1 rounded-lg border flex items-center gap-1 ${inputCls}`}
              title="Expand All Component Groups"
            >
              <ChevronsUpDown className="w-3 h-3" /> Expand
            </button>
            <button
              type="button"
              onClick={resetFiltersAndView}
              className={`px-2 py-1 rounded-lg border flex items-center gap-1 ${inputCls}`}
              title="Reset Filters & Fit View"
            >
              <RotateCcw className="w-3 h-3" /> Reset
            </button>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => downloadSvgAndPng(rfNodes, rfEdges, theme, 'png', activeView)}
              className={`px-2 py-1 rounded-lg border flex items-center gap-1 ${inputCls}`}
              title="Export Graph as PNG"
            >
              <Download className="w-3 h-3" /> PNG
            </button>
            <button
              type="button"
              onClick={() => downloadSvgAndPng(rfNodes, rfEdges, theme, 'svg', activeView)}
              className={`px-2 py-1 rounded-lg border flex items-center gap-1 ${inputCls}`}
              title="Export Graph as SVG"
            >
              <Download className="w-3 h-3" /> SVG
            </button>
            <button
              type="button"
              onClick={() => exportGraphToJson(rawVisibleNodes, rawVisibleEdges, activeView, projectName)}
              className={`px-2 py-1 rounded-lg border flex items-center gap-1 ${inputCls}`}
              title="Export Graph as Structured JSON"
            >
              <Download className="w-3 h-3" /> JSON
            </button>
          </div>
        </div>
      )}

      {/* Main Canvas + Inspector Container */}
      <div className="relative flex-1 min-h-0 flex">
        <div className="flex-1 h-full relative">
          {errorMsg && (
            <div className="absolute top-3 left-1/2 -translate-x-1/2 z-30 px-3 py-2 rounded-lg bg-rose-950/90 border border-rose-500/40 text-rose-200 text-xs flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          {loading ? (
            <div className="w-full h-full flex items-center justify-center text-xs font-mono text-teal-400 animate-pulse">
              Reconstructing Knowledge Graph 2.0 topology...
            </div>
          ) : rfNodes.length === 0 ? (
            <div className="w-full h-full flex flex-col items-center justify-center p-6 text-center max-w-md mx-auto space-y-2">
              <AlertCircle className="w-8 h-8 text-amber-400" />
              <div className={`text-sm font-semibold ${isDark ? 'text-white' : 'text-slate-900'}`}>
                {activeView === 'database' && coverage.database_notice
                  ? 'No Database Layer Detected'
                  : 'No matching entities in this graph view'}
              </div>
              <p className={`text-xs ${isDark ? 'text-slate-400' : 'text-slate-600'}`}>
                {activeView === 'database' && coverage.database_notice
                  ? coverage.database_notice
                  : 'Connect a repository, run Reconstruct AI, or reset your active filters to inspect nodes.'}
              </p>
              <button
                type="button"
                onClick={resetFiltersAndView}
                className="px-3 py-1.5 rounded-lg bg-teal-500 text-slate-950 text-xs font-semibold"
              >
                Reset View
              </button>
            </div>
          ) : (
            <ReactFlow
              nodes={rfNodes}
              edges={rfEdges}
              nodeTypes={nodeTypes}
              onNodeClick={(_evt, rfNode) => {
                const match = rawVisibleNodes.find((n) => n.id === rfNode.id);
                if (match) handleInspectNode(match);
              }}
              onPaneClick={() => {
                setSelectedNode(null);
                setTraceDirection('off');
              }}
              onMoveEnd={(_evt, vp) => setCurrentZoom(vp.zoom)}
              fitView
              fitViewOptions={{ padding: 0.16 }}
              minZoom={0.2}
              maxZoom={2.2}
              proOptions={{ hideAttribution: true }}
            >
              <Background
                color={isDark ? '#1e293b' : '#cbd5e1'}
                gap={20}
                size={1.2}
              />
              <Controls
                showInteractive={false}
                className={isDark ? '!bg-slate-900 !border-slate-700 !text-slate-200' : ''}
              />
              {!compact && (
                <MiniMap
                  pannable
                  zoomable
                  style={{
                    backgroundColor: isDark ? '#0f172a' : '#ffffff',
                    border: isDark ? '1px solid #334155' : '1px solid #cbd5e1',
                    borderRadius: 10,
                  }}
                  nodeColor={(n) => getNodeVisualMeta(String((n.data as any)?.type || '')).minimapColor}
                />
              )}

              {/* Coverage & Summary Overlay */}
              <Panel position="top-left">
                <div className={`px-3 py-1.5 rounded-lg border text-[10px] font-mono backdrop-blur-md flex flex-wrap items-center gap-3 ${barBg}`}>
                  <span>Nodes: <strong>{rawVisibleNodes.length}</strong>/{summary.total_nodes || rawVisibleNodes.length}</span>
                  <span>Edges: <strong>{rawVisibleEdges.length}</strong></span>
                  <span>Components: <strong>{summary.components ?? 0}</strong></span>
                  <span>APIs: <strong>{summary.api_endpoints ?? 0}</strong></span>
                  <span>Tables: <strong>{summary.database_tables ?? 0}</strong></span>
                  {typeof coverage.files_analyzed === 'number' && coverage.files_discovered ? (
                    <span className="text-teal-400">
                      Analyzed {coverage.files_analyzed}/{coverage.files_discovered} files
                    </span>
                  ) : null}
                </div>
              </Panel>

              {/* Limitations Banner if partial sync */}
              {Array.isArray(coverage.limitations) && coverage.limitations.length > 0 && (
                <Panel position="bottom-left">
                  <div className="max-w-md px-3 py-1.5 rounded-lg bg-amber-950/85 border border-amber-500/40 text-amber-200 text-[10px]">
                    <strong>Coverage Notice:</strong> {coverage.limitations[0]}
                  </div>
                </Panel>
              )}
            </ReactFlow>
          )}
        </div>

        {/* Detailed Contextual Node Inspector Drawer */}
        {selectedNode && (
          <div className="absolute top-3 right-3 bottom-3 z-30 flex">
            <NodeInspectorDrawer
              projectId={projectId}
              node={selectedNode}
              details={nodeDetails}
              loading={detailsLoading}
              theme={theme}
              traceDirection={traceDirection}
              onSetTraceDirection={setTraceDirection}
              onSelectNodeById={handleSelectNodeById}
              onFocusContributor={(empId) => {
                setActiveView('contributors');
                setContributorFilter(String(empId));
              }}
              onClose={() => {
                setSelectedNode(null);
                setTraceDirection('off');
              }}
            />
          </div>
        )}
      </div>
    </div>
  );
};

export const KnowledgeGraphCanvas: React.FC<KnowledgeGraphCanvasProps> = (props) => (
  <ReactFlowProvider>
    <GraphStudioInner {...props} />
  </ReactFlowProvider>
);
