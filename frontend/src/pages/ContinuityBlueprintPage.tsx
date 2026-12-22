import React, { useState, useEffect } from 'react';
import {
  CheckCircle2,
  Sparkles,
  Plus,
  Filter,
  Search,
  CheckSquare,
  Trash2,
} from 'lucide-react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { taskApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import { TaskItem } from '../types';
import { Badge } from '../components/common/Badge';
import { Modal } from '../components/common/Modal';
import { SkeletonTable, SkeletonBlock } from '../components/common/Skeleton';
import { ContinuumSymbol } from '../components/common/BrandLogo';

export const ContinuityBlueprintPage: React.FC = () => {
  const { projects, selectedProjectId, setSelectedProjectId, loadingProjects } = useProject();
  const queryClient = useQueryClient();

  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  // Task creation/edit modal
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingTask, setEditingTask] = useState<TaskItem | null>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [statusVal, setStatusVal] = useState<'pending' | 'in_progress' | 'completed' | 'blocked'>('pending');
  const [priorityVal, setPriorityVal] = useState<'critical' | 'high' | 'medium' | 'low'>('medium');
  const [ownerVal, setOwnerVal] = useState('Incoming Member');
  const [formError, setFormError] = useState<string | null>(null);

  // Delete confirmation modal
  const [deleteTarget, setDeleteTarget] = useState<TaskItem | null>(null);

  useEffect(() => {
    setErrorBanner(null);
    setDeleteTarget(null);
    setIsModalOpen(false);
  }, [selectedProjectId]);

  const tasksQuery = useQuery({
    queryKey: queryKeys.tasks(selectedProjectId),
    queryFn: () => taskApi.list(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const refreshTasks = async () => {
    if (!selectedProjectId) return;
    await invalidateProjectScope(queryClient, selectedProjectId);
  };

  const saveTaskMutation = useMutation({
    mutationFn: async () => {
      if (editingTask) {
        return taskApi.update(editingTask.id, {
          title: title.trim(),
          description: description.trim(),
          status: statusVal,
          priority: priorityVal,
          owner: ownerVal.trim() || 'Incoming Member',
        });
      }
      return taskApi.create(selectedProjectId!, {
        title: title.trim(),
        description: description.trim(),
        status: statusVal,
        priority: priorityVal,
        owner: ownerVal.trim() || 'Incoming Member',
        is_recommendation: false,
      });
    },
    onSuccess: async () => {
      setIsModalOpen(false);
      setFormError(null);
      await refreshTasks();
    },
    onError: (err: any) => {
      setFormError(err?.response?.data?.detail || 'Failed to save continuity task.');
    },
  });

  const toggleMutation = useMutation({
    mutationFn: (task: TaskItem) =>
      taskApi.update(task.id, {
        status: task.status === 'completed' ? 'pending' : 'completed',
      }),
    onSuccess: async () => {
      await refreshTasks();
    },
    onError: (err: any) => {
      setErrorBanner(err?.response?.data?.detail || 'Failed to update task status.');
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (taskId: number) => taskApi.delete(taskId),
    onSuccess: async () => {
      setDeleteTarget(null);
      await refreshTasks();
    },
    onError: (err: any) => {
      setErrorBanner(err?.response?.data?.detail || 'Failed to delete task.');
      setDeleteTarget(null);
    },
  });

  const handleOpenCreate = () => {
    setEditingTask(null);
    setTitle('');
    setDescription('');
    setStatusVal('pending');
    setPriorityVal('high');
    setOwnerVal('Incoming Member');
    setFormError(null);
    setIsModalOpen(true);
  };

  const handleOpenEdit = (task: TaskItem) => {
    setEditingTask(task);
    setTitle(task.title);
    setDescription(task.description || '');
    setStatusVal(task.status);
    setPriorityVal(task.priority);
    setOwnerVal(task.owner);
    setFormError(null);
    setIsModalOpen(true);
  };

  const tasks = tasksQuery.data || [];
  const recommendations = tasks.filter((t) => t.is_recommendation);
  const regularTasks = tasks.filter((t) => !t.is_recommendation);

  const filteredTasks = regularTasks.filter((t) => {
    const q = search.toLowerCase();
    const matchesSearch =
      !q ||
      t.title.toLowerCase().includes(q) ||
      (t.description && t.description.toLowerCase().includes(q)) ||
      t.owner.toLowerCase().includes(q);
    const matchesStatus = statusFilter === 'all' || t.status === statusFilter;
    return matchesSearch && matchesStatus;
  });

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight">Continuity Blueprint</h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Actionable continuation plan connecting incoming employees directly to project momentum.
          </p>
        </div>

        {projects.length > 0 && (
          <div className="flex flex-wrap items-center gap-3">
            <select
              aria-label="Select project"
              value={selectedProjectId || ''}
              onChange={(e) => setSelectedProjectId(Number(e.target.value))}
              className="px-3 py-1.5 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500 font-semibold text-slate-800"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} {p.is_demo ? '(DEMO)' : ''}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={handleOpenCreate}
              disabled={!selectedProjectId}
              className="px-3 py-1.5 bg-slate-900 text-white rounded-lg text-xs font-semibold flex items-center gap-1 shadow-xs hover:bg-slate-800 disabled:opacity-50"
            >
              <Plus className="w-3.5 h-3.5" />
              Add Task
            </button>
          </div>
        )}
      </div>

      {errorBanner && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-rose-800 text-xs flex items-center justify-between">
          <span>{errorBanner}</span>
          <button type="button" onClick={() => setErrorBanner(null)} className="font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {/* Prioritized Recommended Continuation Sequence */}
      {tasksQuery.isLoading ? (
        <SkeletonBlock className="h-36 w-full rounded-xl" />
      ) : (
        recommendations.length > 0 && (
          <div className="bg-gradient-to-r from-teal-900 to-slate-900 text-white rounded-xl p-6 shadow-md border border-teal-800/50">
            <div className="flex items-center gap-2 mb-2">
              <ContinuumSymbol theme="dark" className="w-4 h-4 shrink-0" />
              <h3 className="text-xs font-bold uppercase tracking-wider text-teal-300">
                Continuity Blueprint — Prioritized Next Action Sequence
              </h3>
            </div>
            <p className="text-xs text-slate-300 mb-4 leading-relaxed">
              Priority actions derived from missing credentials, active blockers, and handover notes.
            </p>

            <div className="space-y-2.5">
              {recommendations.map((rec, idx) => {
                const done = rec.status === 'completed';
                return (
                  <div
                    key={rec.id}
                    className={`bg-white/10 hover:bg-white/15 backdrop-blur-xs p-3 rounded-lg border border-white/10 flex items-center justify-between gap-3 text-xs ${
                      done ? 'opacity-70' : ''
                    }`}
                  >
                    <div className="flex items-center gap-3">
                      <span className="w-5 h-5 rounded-full bg-teal-400 text-slate-950 font-bold flex items-center justify-center text-[10px] shrink-0">
                        {idx + 1}
                      </span>
                      <span className={`font-semibold ${done ? 'line-through text-slate-300' : 'text-white'}`}>
                        {rec.title}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge variant={done ? 'completed' : 'needs_review'}>
                        {done ? 'Done' : 'Incoming Priority'}
                      </Badge>
                      <button
                        type="button"
                        onClick={() => toggleMutation.mutate(rec)}
                        disabled={toggleMutation.isPending}
                        className={`p-1 rounded transition-colors ${
                          done ? 'text-emerald-300 hover:text-emerald-200' : 'text-slate-300 hover:text-teal-300'
                        }`}
                        title={done ? 'Reopen Action' : 'Mark Done'}
                      >
                        <CheckSquare className="w-4 h-4" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )
      )}

      {/* Search & Filter */}
      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            placeholder="Search tasks by title, owner, or description..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-4 py-2 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500"
          />
        </div>
        <div className="flex items-center gap-2">
          <Filter className="w-4 h-4 text-slate-500" />
          <select
            aria-label="Filter tasks by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-3 py-2 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500 text-slate-700"
          >
            <option value="all">All Statuses</option>
            <option value="pending">Pending</option>
            <option value="in_progress">In Progress</option>
            <option value="completed">Completed</option>
            <option value="blocked">Blocked</option>
          </select>
        </div>
      </div>

      {/* Task List Table */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-xs">
        <div className="px-5 py-3.5 border-b border-slate-100 flex items-center justify-between">
          <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
            Reconstructed Tasks & Workstreams ({filteredTasks.length})
          </h3>
          <span className="text-[11px] text-slate-600">Separated Facts & Evidence References</span>
        </div>

        {tasksQuery.isLoading || loadingProjects ? (
          <div className="p-4">
            <SkeletonTable rows={6} />
          </div>
        ) : tasksQuery.isError ? (
          <div className="p-8 text-center text-xs text-rose-700">
            Failed to load continuity blueprint.{' '}
            <button type="button" onClick={() => tasksQuery.refetch()} className="underline font-semibold ml-1">
              Retry
            </button>
          </div>
        ) : filteredTasks.length === 0 ? (
          <div className="text-center py-12 text-xs text-slate-600">
            No tasks match your search filter.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs min-w-[760px]">
              <thead className="bg-slate-50 text-slate-600 font-medium border-b border-slate-100">
                <tr>
                  <th className="px-5 py-3 w-10">Done</th>
                  <th className="px-4 py-3">Task Title & Description</th>
                  <th className="px-4 py-3">Owner</th>
                  <th className="px-4 py-3">Priority</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Evidence Source</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredTasks.map((t) => (
                  <tr key={t.id} className="hover:bg-slate-50/50">
                    <td className="px-5 py-3.5">
                      <button
                        type="button"
                        aria-label={`Toggle completion for ${t.title}`}
                        disabled={toggleMutation.isPending}
                        onClick={() => toggleMutation.mutate(t)}
                        className={`w-4 h-4 rounded border flex items-center justify-center transition-colors ${
                          t.status === 'completed'
                            ? 'bg-emerald-600 border-emerald-600 text-white'
                            : 'border-slate-300 hover:border-teal-500'
                        }`}
                      >
                        {t.status === 'completed' && <CheckCircle2 className="w-3.5 h-3.5" />}
                      </button>
                    </td>
                    <td className="px-4 py-3.5 font-semibold text-slate-900 max-w-sm">
                      <div>{t.title}</div>
                      {t.description && (
                        <div className="text-[11px] font-normal text-slate-600 mt-0.5 line-clamp-1">
                          {t.description}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3.5 text-slate-700 whitespace-nowrap font-medium">{t.owner}</td>
                    <td className="px-4 py-3.5 whitespace-nowrap">
                      <Badge variant={t.priority as any}>{t.priority.toUpperCase()}</Badge>
                    </td>
                    <td className="px-4 py-3.5 whitespace-nowrap">
                      <Badge variant={t.status as any}>{t.status.replace('_', ' ').toUpperCase()}</Badge>
                    </td>
                    <td className="px-4 py-3.5 text-slate-600 text-[11px] whitespace-nowrap">
                      {t.source_reference || 'Extracted Knowledge'}
                    </td>
                    <td className="px-4 py-3.5 text-right whitespace-nowrap space-x-1">
                      <button
                        type="button"
                        onClick={() => handleOpenEdit(t)}
                        className="px-2 py-1 text-slate-700 hover:text-slate-950 rounded hover:bg-slate-100 font-medium"
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        aria-label={`Delete task ${t.title}`}
                        onClick={() => setDeleteTarget(t)}
                        className="p-1 text-slate-500 hover:text-rose-700 rounded hover:bg-rose-50 inline-flex items-center"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Create / Edit Task Modal */}
      <Modal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        title={editingTask ? 'Edit Continuity Task' : 'Add Continuity Task'}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (title.trim()) saveTaskMutation.mutate();
          }}
          className="space-y-3"
        >
          {formError && (
            <div className="p-2.5 bg-rose-50 border border-rose-200 rounded-lg text-xs text-rose-800">{formError}</div>
          )}
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Title *</label>
            <input
              type="text"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Description</label>
            <textarea
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500"
            />
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Status</label>
              <select
                value={statusVal}
                onChange={(e) => setStatusVal(e.target.value as any)}
                className="w-full px-2 py-1.5 text-xs border border-slate-300 rounded-lg"
              >
                <option value="pending">Pending</option>
                <option value="in_progress">In Progress</option>
                <option value="completed">Completed</option>
                <option value="blocked">Blocked</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Priority</label>
              <select
                value={priorityVal}
                onChange={(e) => setPriorityVal(e.target.value as any)}
                className="w-full px-2 py-1.5 text-xs border border-slate-300 rounded-lg"
              >
                <option value="critical">Critical</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Owner</label>
              <input
                type="text"
                value={ownerVal}
                onChange={(e) => setOwnerVal(e.target.value)}
                className="w-full px-2 py-1.5 text-xs border border-slate-300 rounded-lg"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-3">
            <button
              type="button"
              onClick={() => setIsModalOpen(false)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saveTaskMutation.isPending}
              className="px-4 py-1.5 text-xs font-semibold text-white bg-slate-900 hover:bg-slate-800 rounded-lg disabled:opacity-50"
            >
              {saveTaskMutation.isPending ? 'Saving...' : editingTask ? 'Update Task' : 'Create Task'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Delete Confirmation Modal */}
      <Modal
        isOpen={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        title="Delete Continuity Task"
      >
        <div className="space-y-4">
          <p className="text-xs text-slate-700">
            Delete continuity task <strong>{deleteTarget?.title}</strong>?
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setDeleteTarget(null)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={deleteMutation.isPending}
              onClick={() => deleteTarget && deleteMutation.mutate(deleteTarget.id)}
              className="px-4 py-1.5 bg-rose-700 hover:bg-rose-800 text-white text-xs font-semibold rounded-lg"
            >
              {deleteMutation.isPending ? 'Deleting...' : 'Delete Task'}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
};
