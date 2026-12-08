import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { Layers, ShieldCheck } from 'lucide-react';
import { useProject } from '../context/ProjectContext';
import { EmptyState } from '../components/common/EmptyState';
import { KnowledgeGraphCanvas } from '../components/graph/KnowledgeGraphCanvas';
import { GraphViewMode } from '../types';

export const KnowledgeGraphPage: React.FC = () => {
  const { projects, selectedProjectId, setSelectedProjectId } = useProject();
  const [searchParams] = useSearchParams();

  const initialView = (searchParams.get('view') as GraphViewMode) || 'overview';
  const contribParam = searchParams.get('contributorId');
  const initialContributorId = contribParam ? Number(contribParam) : null;
  const urlProjectId = searchParams.get('projectId');
  const effectiveProjectId = selectedProjectId ?? (urlProjectId ? Number(urlProjectId) : null);
  const activeProject = projects.find((p) => p.id === effectiveProjectId);

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <span className="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wider bg-teal-500/15 text-teal-700 border border-teal-500/30 flex items-center gap-1">
              <ShieldCheck className="w-3 h-3" /> Knowledge Graph 2.0
            </span>
            <span className="text-[11px] font-mono text-slate-500">
              Evidence-Grounded Architecture & Handover Intelligence
            </span>
          </div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight">
            Institutional Knowledge & Architecture Graph
          </h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Explore real system components, AST-extracted APIs, module imports, contributor ownership, technical debt, and successor handover impact.
          </p>
        </div>

        {projects.length > 0 && (
          <div className="flex items-center gap-3">
            <select
              value={effectiveProjectId || ''}
              onChange={(e) => setSelectedProjectId(Number(e.target.value))}
              aria-label="Select project for Knowledge Graph"
              className="px-3 py-1.5 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500 font-semibold text-slate-800"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} {p.is_demo ? '(DEMO)' : ''}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {/* Main Graph Studio */}
      {effectiveProjectId ? (
        <KnowledgeGraphCanvas
          projectId={effectiveProjectId}
          projectName={activeProject?.name}
          initialView={initialView}
          initialContributorId={initialContributorId}
          heightClassName="h-[calc(100vh-220px)] min-h-[560px]"
        />
      ) : (
        <EmptyState
          icon={Layers}
          title="No Project Selected"
          description="Select or create a project and connect a GitHub repository or documents to visualize its Knowledge Graph 2.0."
        />
      )}
    </div>
  );
};
