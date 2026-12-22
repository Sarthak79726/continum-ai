import React, { useState, useEffect, useRef } from 'react';
import {
  UserCheck,
  GitCommit,
  GitPullRequest,
  Code2,
  Database,
  Bug,
  AlertTriangle,
  Clock,
  Sparkles,
  ArrowRight,
  ShieldCheck,
  CheckCircle2,
  Search,
  CheckSquare,
  Square,
  FileText,
  UserPlus,
  Network,
  Edit3,
  Trash2,
  XCircle,
  RefreshCw,
} from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { employeeApi, handoverApi, jobApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import { formatForeignKeyReference, getActiveEmployeeFromPassport } from '../utils/passportHelpers';
import { Modal } from '../components/common/Modal';
import { SkeletonPassport } from '../components/common/Skeleton';
import { ContinuumSymbol } from '../components/common/BrandLogo';
import { EmployeeProfile, EmployeePassportData } from '../types';

export const EmployeePassportPage: React.FC = () => {
  const { projects, selectedProjectId, setSelectedProjectId } = useProject();
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();

  const requestedEmployeeId = searchParams.get('employeeId') ? Number(searchParams.get('employeeId')) : null;
  const activeProject = projects.find((p) => p.id === selectedProjectId);

  const [selectedEmployeeId, setSelectedEmployeeId] = useState<number | null>(requestedEmployeeId);
  const [activeTab, setActiveTab] = useState<
    'overview' | 'timeline' | 'code' | 'apis' | 'database' | 'bugs' | 'blockers' | 'checklist'
  >('overview');

  // Filters
  const [employeeSearch, setEmployeeSearch] = useState('');
  const [apiSearch, setApiSearch] = useState('');
  const [apiStatusFilter, setApiStatusFilter] = useState('ALL');
  const [bugFilter, setBugFilter] = useState('ALL');

  // Reconstruct Job State
  const [reconstructJobId, setReconstructJobId] = useState<number | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Handover Initiation Modal
  const [showInitiateModal, setShowInitiateModal] = useState(false);
  const [successorId, setSuccessorId] = useState<number | ''>('');
  const [handoverNotes, setHandoverNotes] = useState('');
  const [generateFormalReport, setGenerateFormalReport] = useState(true);
  const [initiateError, setInitiateError] = useState<string | null>(null);
  const [showInlineNewSuccessor, setShowInlineNewSuccessor] = useState(false);
  const [inlineSuccName, setInlineSuccName] = useState('');
  const [inlineSuccRole, setInlineSuccRole] = useState('Incoming Developer');
  const [inlineSuccEmail, setInlineSuccEmail] = useState('');

  // Add / Edit / Delete Employee Modals
  const [showAddEmployeeModal, setShowAddEmployeeModal] = useState(false);
  const [newEmpName, setNewEmpName] = useState('');
  const [newEmpEmail, setNewEmpEmail] = useState('');
  const [newEmpRole, setNewEmpRole] = useState('Incoming Software Engineer');
  const [newEmpDept, setNewEmpDept] = useState('Engineering');
  const [newEmpProjectRole, setNewEmpProjectRole] = useState<'INCOMING_MEMBER' | 'TEAM_MEMBER'>('INCOMING_MEMBER');
  const [modalFormError, setModalFormError] = useState<string | null>(null);

  const [editingEmployee, setEditingEmployee] = useState<EmployeeProfile | null>(null);
  const [editEmpName, setEditEmpName] = useState('');
  const [editEmpRole, setEditEmpRole] = useState('');
  const [editEmpDept, setEditEmpDept] = useState('');
  const [editEmpSummary, setEditEmpSummary] = useState('');

  const [deleteEmployeeTarget, setDeleteEmployeeTarget] = useState<EmployeeProfile | null>(null);

  // Reset per-project ephemeral filters when switching projects
  const prevProjectRef = useRef<number | null>(selectedProjectId);
  useEffect(() => {
    if (prevProjectRef.current !== selectedProjectId) {
      prevProjectRef.current = selectedProjectId;
      setSelectedEmployeeId(requestedEmployeeId);
      setReconstructJobId(null);
      setStatusMessage(null);
      setErrorMessage(null);
      setEmployeeSearch('');
      setApiSearch('');
      setBugFilter('ALL');
    }
  }, [selectedProjectId, requestedEmployeeId]);

  const employeesQuery = useQuery({
    queryKey: queryKeys.employees(selectedProjectId),
    queryFn: () => employeeApi.listByProject(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const employees: EmployeeProfile[] = employeesQuery.data || [];

  // Auto-select matching contributor cleanly when list arrives
  useEffect(() => {
    if (employees.length === 0) {
      if (selectedEmployeeId !== null) setSelectedEmployeeId(null);
      return;
    }
    const stillExists = selectedEmployeeId && employees.some((e) => e.id === selectedEmployeeId);
    if (!stillExists) {
      const matchedReq = requestedEmployeeId ? employees.find((e) => e.id === requestedEmployeeId) : undefined;
      const demoDefault = activeProject?.is_demo
        ? employees.find((e) => e.name.toLowerCase().includes('rahul'))
        : undefined;
      setSelectedEmployeeId((matchedReq || demoDefault || employees[0]).id);
    }
  }, [employees, requestedEmployeeId, activeProject?.is_demo]);

  const handleSelectEmployee = (empId: number) => {
    setSelectedEmployeeId(empId);
    const next = new URLSearchParams(searchParams);
    next.set('employeeId', String(empId));
    setSearchParams(next, { replace: true });
  };

  const passportQuery = useQuery({
    queryKey: queryKeys.passport(selectedEmployeeId),
    queryFn: ({ signal }) => employeeApi.getPassport(selectedEmployeeId!, signal),
    enabled: !!selectedEmployeeId && employees.some((e) => e.id === selectedEmployeeId),
    staleTime: 120_000,
  });

  // Poll active reconstruction background job
  const reconstructJobQuery = useQuery({
    queryKey: ['job', reconstructJobId],
    queryFn: () => jobApi.get(reconstructJobId!),
    enabled: !!reconstructJobId,
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      return st === 'completed' || st === 'failed' || st === 'cancelled' ? false : 1500;
    },
  });

  useEffect(() => {
    const job = reconstructJobQuery.data;
    if (!job || !reconstructJobId) return;
    if (job.status === 'completed' || job.status === 'partial') {
      setReconstructJobId(null);
      setStatusMessage('Knowledge Passport reconstructed from authorized repository and document sources.');
      if (selectedEmployeeId) {
        queryClient.invalidateQueries({ queryKey: queryKeys.passport(selectedEmployeeId) });
      }
      if (selectedProjectId) {
        invalidateProjectScope(queryClient, selectedProjectId);
      }
    } else if (job.status === 'failed' || job.status === 'cancelled') {
      setReconstructJobId(null);
      setErrorMessage(job.error_message || `Reconstruction job ${job.status}.`);
    }
  }, [reconstructJobQuery.data, reconstructJobId]);

  const handleReconstruct = async () => {
    if (!selectedEmployeeId) return;
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const jobRes = await employeeApi.reconstructAsync(selectedEmployeeId);
      setReconstructJobId(jobRes.job_id);
    } catch (err: any) {
      // Fallback to sync endpoint if async unavailable
      try {
        const data = await employeeApi.reconstruct(selectedEmployeeId);
        queryClient.setQueryData(queryKeys.passport(selectedEmployeeId), data);
        setStatusMessage('Knowledge Passport reconstructed from authorized sources.');
        if (selectedProjectId) invalidateProjectScope(queryClient, selectedProjectId);
      } catch (innerErr: any) {
        const detail = innerErr?.response?.data?.detail || err?.response?.data?.detail;
        setErrorMessage(detail || 'Reconstruction failed. Ensure repository sources or documents are attached.');
      }
    }
  };

  const toggleChecklistMutation = useMutation({
    mutationFn: (actionId: number) => employeeApi.toggleAction(actionId),
    onSuccess: async () => {
      if (selectedEmployeeId) {
        await queryClient.invalidateQueries({ queryKey: queryKeys.passport(selectedEmployeeId) });
      }
      if (selectedProjectId) {
        queryClient.invalidateQueries({ queryKey: queryKeys.analytics(selectedProjectId) });
      }
    },
    onError: (err: any) => {
      setErrorMessage(err?.response?.data?.detail || 'Failed to update checklist item.');
    },
  });

  const initiateHandoverMutation = useMutation({
    mutationFn: async () => {
      if (!selectedEmployeeId || !selectedProjectId) {
        throw new Error('Select a departing contributor first.');
      }
      if (showInlineNewSuccessor && inlineSuccName.trim()) {
        throw new Error('Click "Save & Select" to create the inline successor first, or clear the inline form.');
      }
      if (successorId === selectedEmployeeId) {
        throw new Error('Successor cannot be the exact same employee as the departing contributor.');
      }
      const res = await employeeApi.initiateHandover(selectedEmployeeId, {
        departing_employee_id: selectedEmployeeId,
        successor_id: successorId ? Number(successorId) : undefined,
        notes: handoverNotes,
      });
      if (generateFormalReport) {
        await handoverApi
          .generate(selectedProjectId, {
            title: `Knowledge Handover — ${passportData?.employee.name || 'Employee'} -> ${
              employees.find((emp) => emp.id === Number(successorId))?.name || 'Incoming Engineer'
            }`,
            view_mode: 'incoming_member_view',
            departing_employee_id: selectedEmployeeId,
            successor_employee_id: successorId ? Number(successorId) : undefined,
            handover_id: res?.data?.id,
          })
          .catch(() => null);
      }
      return res;
    },
    onSuccess: async () => {
      setShowInitiateModal(false);
      setInitiateError(null);
      setHandoverNotes('');
      setStatusMessage('Handover formally initiated and successor notified in Incoming Workspace.');
      if (selectedEmployeeId) {
        await queryClient.invalidateQueries({ queryKey: queryKeys.passport(selectedEmployeeId) });
      }
      if (selectedProjectId) {
        await invalidateProjectScope(queryClient, selectedProjectId);
      }
    },
    onError: (err: any) => {
      setInitiateError(err?.response?.data?.detail || err?.message || 'Failed to initiate handover.');
    },
  });

  const createEmployeeMutation = useMutation({
    mutationFn: () =>
      employeeApi.create(selectedProjectId!, {
        name: newEmpName.trim(),
        email: newEmpEmail.trim() || undefined,
        role_title: newEmpRole.trim(),
        department: newEmpDept.trim(),
        project_role: newEmpProjectRole,
        responsibilities: [newEmpRole.trim()],
      }),
    onSuccess: async (created) => {
      setShowAddEmployeeModal(false);
      setNewEmpName('');
      setNewEmpEmail('');
      setModalFormError(null);
      setStatusMessage(`Profile created for "${created.name}".`);
      await queryClient.invalidateQueries({ queryKey: queryKeys.employees(selectedProjectId) });
      handleSelectEmployee(created.id);
    },
    onError: (err: any) => {
      setModalFormError(err?.response?.data?.detail || 'Failed to create employee profile.');
    },
  });

  const handleSaveInlineSuccessor = async () => {
    if (!selectedProjectId || !inlineSuccName.trim()) return;
    try {
      setInitiateError(null);
      const created = await employeeApi.create(selectedProjectId, {
        name: inlineSuccName.trim(),
        email: inlineSuccEmail.trim() || undefined,
        role_title: inlineSuccRole.trim() || 'Incoming Developer',
        department: 'Engineering',
        project_role: 'INCOMING_MEMBER',
        responsibilities: ['Assigned Incoming Successor'],
      });
      await queryClient.invalidateQueries({ queryKey: queryKeys.employees(selectedProjectId) });
      setSuccessorId(created.id);
      setShowInlineNewSuccessor(false);
      setInlineSuccName('');
      setInlineSuccEmail('');
    } catch (err: any) {
      setInitiateError(err?.response?.data?.detail || 'Failed to add successor profile.');
    }
  };

  const updateEmployeeMutation = useMutation({
    mutationFn: () =>
      employeeApi.update(editingEmployee!.id, {
        name: editEmpName.trim(),
        role_title: editEmpRole.trim(),
        department: editEmpDept.trim(),
        contribution_summary: editEmpSummary.trim(),
      }),
    onSuccess: async () => {
      setEditingEmployee(null);
      setModalFormError(null);
      setStatusMessage('Contributor profile updated.');
      if (selectedEmployeeId) {
        await queryClient.invalidateQueries({ queryKey: queryKeys.passport(selectedEmployeeId) });
      }
      await queryClient.invalidateQueries({ queryKey: queryKeys.employees(selectedProjectId) });
    },
    onError: (err: any) => {
      setModalFormError(err?.response?.data?.detail || 'Failed to update profile.');
    },
  });

  const deleteEmployeeMutation = useMutation({
    mutationFn: (empId: number) => employeeApi.delete(empId),
    onSuccess: async () => {
      setDeleteEmployeeTarget(null);
      setSelectedEmployeeId(null);
      setStatusMessage('Contributor profile deleted.');
      if (selectedProjectId) {
        await invalidateProjectScope(queryClient, selectedProjectId);
      }
    },
    onError: (err: any) => {
      setErrorMessage(err?.response?.data?.detail || 'Failed to delete contributor profile.');
      setDeleteEmployeeTarget(null);
    },
  });

  const passportData: EmployeePassportData | null = passportQuery.data || null;
  const activeEmployee = getActiveEmployeeFromPassport(passportData, selectedEmployeeId);
  const isReconstructing = !!reconstructJobId;
  const reconstructJob = reconstructJobQuery.data;

  const filteredEmployees = employees.filter((emp) => {
    const q = employeeSearch.trim().toLowerCase();
    if (!q) return true;
    return (
      emp.name.toLowerCase().includes(q) ||
      (emp.role_title || '').toLowerCase().includes(q) ||
      (emp.employee_id_code || '').toLowerCase().includes(q)
    );
  });

  const filteredApis = (passportData?.api_endpoints || []).filter((apiItem) => {
    const matchesSearch =
      !apiSearch.trim() ||
      apiItem.endpoint_path.toLowerCase().includes(apiSearch.toLowerCase()) ||
      (apiItem.description || '').toLowerCase().includes(apiSearch.toLowerCase());
    const matchesStatus = apiStatusFilter === 'ALL' || apiItem.implementation_status === apiStatusFilter;
    return matchesSearch && matchesStatus;
  });

  const filteredBugs = (passportData?.bugs_and_debt || []).filter((bug) => {
    if (bugFilter === 'ALL') return true;
    return (bug.classification || '').toUpperCase().replace(/\s+/g, '_') === bugFilter;
  });

  const getBugBadgeStyle = (classification?: string) => {
    const norm = (classification || '').toUpperCase();
    if (norm.includes('CONFIRMED')) return 'bg-rose-500/20 text-rose-300 border border-rose-500/40';
    if (norm.includes('TECH')) return 'bg-violet-500/20 text-violet-300 border border-violet-500/40';
    if (norm.includes('RESOLVED')) return 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40';
    return 'bg-amber-500/20 text-amber-300 border border-amber-500/40';
  };

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-teal-500/10 text-teal-700 border border-teal-500/30">
              Continuity Intelligence
            </span>
            <span className="text-xs text-slate-600 font-mono">Evidence-Grounded Verification</span>
          </div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight mt-1 flex items-center gap-2">
            <UserCheck className="w-7 h-7 text-teal-600" />
            Employee Knowledge Passport
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Authoritative institutional memory passport reconstructing what departing engineers built, decided, left incomplete, and blocked.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <label htmlFor="emp-project-select" className="text-xs font-medium text-slate-600">
            Project:
          </label>
          <select
            id="emp-project-select"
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
          <button
            type="button"
            onClick={() => {
              setModalFormError(null);
              setShowAddEmployeeModal(true);
            }}
            disabled={!selectedProjectId}
            className="px-3 py-2 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold rounded-lg flex items-center gap-1.5 disabled:opacity-50"
          >
            <UserPlus className="w-3.5 h-3.5 text-teal-400" />
            Add Profile
          </button>
        </div>
      </div>

      {errorMessage && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-rose-800 text-xs flex items-center justify-between animate-fadeIn">
          <span>{errorMessage}</span>
          <button type="button" onClick={() => setErrorMessage(null)} className="text-rose-700 font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {statusMessage && (
        <div className="p-3 bg-teal-50 border border-teal-200 rounded-xl text-teal-800 text-xs flex items-center justify-between animate-fadeIn">
          <span>{statusMessage}</span>
          <button type="button" onClick={() => setStatusMessage(null)} className="text-teal-700 font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {/* Async Reconstruction Progress Bar */}
      {isReconstructing && reconstructJob && (
        <div className="p-3.5 bg-slate-900 border border-teal-500/40 rounded-xl text-xs text-slate-200 space-y-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <ContinuumSymbol theme="dark" className="w-4 h-4 shrink-0" animateNodes />
              <span className="font-semibold">
                Background Passport Reconstruction: {reconstructJob.current_step || 'Processing...'}
              </span>
            </div>
            <div className="flex items-center gap-3">
              <span className="font-mono text-teal-300 font-bold">{reconstructJob.progress_pct}%</span>
              <button
                type="button"
                onClick={() => jobApi.cancel(reconstructJob.id)}
                className="text-rose-400 hover:text-rose-300 font-semibold inline-flex items-center gap-1"
              >
                <XCircle className="w-3.5 h-3.5" /> Cancel
              </button>
            </div>
          </div>
          <div className="w-full bg-slate-800 rounded-full h-1.5 overflow-hidden">
            <div className="bg-teal-500 h-1.5 transition-all" style={{ width: `${reconstructJob.progress_pct}%` }} />
          </div>
        </div>
      )}

      {/* Contributor Filter + Selector Bar */}
      {employees.length > 4 && (
        <div className="relative max-w-xs">
          <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={employeeSearch}
            onChange={(e) => setEmployeeSearch(e.target.value)}
            placeholder="Filter contributors by name or role..."
            className="w-full pl-8 pr-3 py-1.5 text-xs bg-white border border-slate-300 rounded-lg focus:outline-hidden focus:border-teal-500"
          />
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        {filteredEmployees.map((emp) => {
          const isSelected = emp.id === selectedEmployeeId;
          const isDeparting = [
            'HANDOVER_INITIATED',
            'EVIDENCE_REVIEW',
            'PENDING_APPROVAL',
            'APPROVED',
            'SHARED',
            'IN_PROGRESS',
          ].includes(emp.handover_status);
          return (
            <button
              type="button"
              key={emp.id}
              onClick={() => handleSelectEmployee(emp.id)}
              className={`text-left p-3.5 rounded-xl border transition-all ${
                isSelected
                  ? 'bg-slate-800 border-teal-500/60 shadow-md shadow-teal-500/10'
                  : 'bg-slate-900/90 border-slate-800 hover:border-slate-700 hover:bg-slate-800/80'
              }`}
            >
              <div className="flex items-center justify-between">
                <div className="w-8 h-8 rounded-full bg-slate-700 flex items-center justify-center font-bold text-xs text-white">
                  {emp.name
                    .split(' ')
                    .filter(Boolean)
                    .map((n) => n[0])
                    .join('')
                    .slice(0, 2) || '?'}
                </div>
                <span
                  className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${
                    isDeparting
                      ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                      : emp.handover_status.includes('COMPLETED')
                      ? 'bg-teal-500/20 text-teal-300 border border-teal-500/30'
                      : 'bg-slate-800 text-slate-300'
                  }`}
                >
                  {emp.handover_status.replace(/_/g, ' ')}
                </span>
              </div>
              <div className="mt-2.5">
                <div className="text-xs font-semibold text-white">{emp.name}</div>
                <div className="text-[11px] text-slate-300 truncate">{emp.role_title}</div>
                <div className="text-[10px] text-slate-400 font-mono mt-0.5">{emp.employee_id_code}</div>
              </div>
            </button>
          );
        })}
      </div>

      {employeesQuery.isLoading || (selectedEmployeeId && passportQuery.isLoading) ? (
        <SkeletonPassport />
      ) : passportData && activeEmployee ? (
        <div className="space-y-6">
          {/* Employee Profile Hero Card */}
          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 relative overflow-hidden">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
              <div className="flex items-start gap-4">
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-br from-teal-500 to-cyan-600 flex items-center justify-center text-white text-xl font-bold shadow-lg shadow-teal-500/20 shrink-0">
                  {activeEmployee.name
                    .split(' ')
                    .filter(Boolean)
                    .map((n) => n[0])
                    .join('')
                    .slice(0, 2) || '?'}
                </div>
                <div>
                  <div className="flex flex-wrap items-center gap-2.5">
                    <h2 className="text-lg font-bold text-white">{activeEmployee.name}</h2>
                    <span className="text-xs font-mono text-slate-300 bg-slate-800 px-2 py-0.5 rounded">
                      {activeEmployee.employee_id_code}
                    </span>
                    <span className="text-xs text-slate-400">{'\u2022'} {activeEmployee.department}</span>
                  </div>
                  <p className="text-xs text-teal-300 font-medium mt-0.5">{activeEmployee.role_title}</p>
                  <p className="text-xs text-slate-300 mt-1 max-w-2xl">
                    {activeEmployee.contribution_summary || 'No summary recorded yet.'}
                  </p>
                  {activeEmployee.successor_name && (
                    <div className="mt-2 text-xs flex items-center gap-1.5 text-amber-300">
                      <UserPlus className="w-3.5 h-3.5" />
                      <span>
                        Assigned Successor: <strong>{activeEmployee.successor_name}</strong>
                      </span>
                    </div>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setEditEmpName(activeEmployee.name);
                    setEditEmpRole(activeEmployee.role_title);
                    setEditEmpDept(activeEmployee.department);
                    setEditEmpSummary(activeEmployee.contribution_summary || '');
                    setModalFormError(null);
                    setEditingEmployee(activeEmployee);
                  }}
                  className="p-2 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-xl border border-slate-700"
                  title="Edit contributor profile"
                >
                  <Edit3 className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setDeleteEmployeeTarget(activeEmployee)}
                  className="p-2 bg-slate-800 hover:bg-rose-950/60 text-slate-300 hover:text-rose-300 rounded-xl border border-slate-700"
                  title="Delete contributor profile"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
                <Link
                  to={`/graph?projectId=${selectedProjectId}&view=handover&contributorId=${activeEmployee.id}`}
                  className="px-3 py-2 bg-slate-800 hover:bg-slate-700 text-cyan-300 text-xs font-medium rounded-xl border border-slate-700 flex items-center gap-1.5 transition-all"
                >
                  <Network className="w-3.5 h-3.5" />
                  Inspect Graph
                </Link>
                <button
                  type="button"
                  onClick={handleReconstruct}
                  disabled={isReconstructing}
                  className="px-3 py-2 bg-slate-800 hover:bg-slate-700 text-teal-300 text-xs font-medium rounded-xl border border-slate-700 flex items-center gap-1.5 transition-all disabled:opacity-50"
                >
                  <Sparkles className={`w-3.5 h-3.5 ${isReconstructing ? 'animate-spin text-teal-400' : ''}`} />
                  {isReconstructing ? 'Reconstructing...' : 'Reconstruct (AI)'}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setInitiateError(null);
                    setShowInitiateModal(true);
                  }}
                  className="px-3.5 py-2 bg-teal-700 hover:bg-teal-600 text-white text-xs font-medium rounded-xl flex items-center gap-1.5 transition-all"
                >
                  <ArrowRight className="w-3.5 h-3.5" />
                  Initiate Handover
                </button>
              </div>
            </div>

            {/* Quick Metrics Bar */}
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 mt-5 pt-4 border-t border-slate-800/80">
              <div className="bg-slate-950/60 p-2.5 rounded-xl border border-slate-800">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Commits</div>
                <div className="text-base font-bold text-white mt-0.5 flex items-center gap-1">
                  <GitCommit className="w-4 h-4 text-teal-400" />
                  {passportData.commits.length}
                </div>
              </div>
              <div className="bg-slate-950/60 p-2.5 rounded-xl border border-slate-800">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Pull Requests</div>
                <div className="text-base font-bold text-white mt-0.5 flex items-center gap-1">
                  <GitPullRequest className="w-4 h-4 text-purple-400" />
                  {passportData.pull_requests.length}
                </div>
              </div>
              <div className="bg-slate-950/60 p-2.5 rounded-xl border border-slate-800">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">APIs Authored</div>
                <div className="text-base font-bold text-white mt-0.5 flex items-center gap-1">
                  <Code2 className="w-4 h-4 text-sky-400" />
                  {passportData.api_endpoints.length}
                </div>
              </div>
              <div className="bg-slate-950/60 p-2.5 rounded-xl border border-slate-800">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Bugs & Debt</div>
                <div className="text-base font-bold text-amber-300 mt-0.5 flex items-center gap-1">
                  <Bug className="w-4 h-4 text-amber-400" />
                  {passportData.bugs_and_debt.length}
                </div>
              </div>
              <div className="bg-slate-950/60 p-2.5 rounded-xl border border-slate-800">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Active Blockers</div>
                <div className="text-base font-bold text-rose-300 mt-0.5 flex items-center gap-1">
                  <AlertTriangle className="w-4 h-4 text-rose-400" />
                  {passportData.blockers.length}
                </div>
              </div>
              <div className="bg-slate-950/60 p-2.5 rounded-xl border border-slate-800">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Knowledge Gaps</div>
                <div className="text-base font-bold text-indigo-300 mt-0.5 flex items-center gap-1">
                  <ShieldCheck className="w-4 h-4 text-indigo-400" />
                  {passportData.knowledge_gaps.length}
                </div>
              </div>
            </div>
          </div>

          {/* Navigation Tabs */}
          <div className="flex items-center gap-1 overflow-x-auto bg-slate-900 rounded-xl p-1 border border-slate-800 text-xs font-medium">
            {[
              { id: 'overview', label: 'Overview', icon: FileText },
              { id: 'timeline', label: `Timeline (${passportData.timeline.length})`, icon: Clock },
              { id: 'code', label: `Commits & PRs (${passportData.commits.length + passportData.pull_requests.length})`, icon: GitCommit },
              { id: 'apis', label: `API Handover (${passportData.api_endpoints.length})`, icon: Code2 },
              { id: 'database', label: `Database (${passportData.schema_records.length})`, icon: Database },
              { id: 'bugs', label: `Bugs & Debt (${passportData.bugs_and_debt.length})`, icon: Bug },
              { id: 'blockers', label: `Blockers & Gaps (${passportData.blockers.length + passportData.knowledge_gaps.length})`, icon: AlertTriangle },
              { id: 'checklist', label: `Continuation Plan (${passportData.continuation_plan.length})`, icon: CheckSquare },
            ].map((tab) => {
              const Icon = tab.icon;
              const isActive = activeTab === tab.id;
              return (
                <button
                  type="button"
                  key={tab.id}
                  onClick={() => setActiveTab(tab.id as any)}
                  className={`flex items-center gap-2 px-3.5 py-2 rounded-lg transition-colors whitespace-nowrap ${
                    isActive
                      ? 'bg-slate-800 text-teal-300 border border-teal-500/40 font-semibold'
                      : 'text-slate-300 hover:text-white hover:bg-slate-800/60'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>

          {/* TAB 1: OVERVIEW */}
          {activeTab === 'overview' && (
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              <div className="lg:col-span-2 space-y-6">
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                  <h3 className="text-sm font-bold text-white mb-3">Core Scope & Responsibilities</h3>
                  <div className="flex flex-wrap gap-2">
                    {activeEmployee.responsibilities.map((r, i) => (
                      <span key={i} className="px-3 py-1 bg-slate-800 text-slate-200 rounded-lg text-xs border border-slate-700/80">
                        {r}
                      </span>
                    ))}
                  </div>
                </div>

                <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                  <h3 className="text-sm font-bold text-white mb-3">High-Impact Deliverables</h3>
                  {passportData.api_endpoints.length === 0 ? (
                    <p className="text-xs text-slate-400">No REST endpoints mapped to this contributor yet.</p>
                  ) : (
                    <div className="space-y-3">
                      {passportData.api_endpoints.slice(0, 4).map((apiItem) => (
                        <div key={apiItem.id} className="p-3 bg-slate-950/60 rounded-lg border border-slate-800 flex items-center justify-between gap-2">
                          <div className="flex items-center gap-3 min-w-0">
                            <span
                              className={`px-2 py-0.5 rounded text-[10px] font-bold font-mono shrink-0 ${
                                apiItem.method === 'GET'
                                  ? 'bg-sky-500/20 text-sky-400'
                                  : apiItem.method === 'POST'
                                  ? 'bg-emerald-500/20 text-emerald-400'
                                  : apiItem.method === 'PUT'
                                  ? 'bg-amber-500/20 text-amber-400'
                                  : 'bg-rose-500/20 text-rose-400'
                              }`}
                            >
                              {apiItem.method}
                            </span>
                            <div className="min-w-0">
                              <div className="text-xs font-mono font-medium text-slate-200 truncate">{apiItem.endpoint_path}</div>
                              <div className="text-[11px] text-slate-400 truncate">{apiItem.description}</div>
                            </div>
                          </div>
                          <span
                            className={`text-[10px] px-2 py-0.5 rounded-full font-semibold shrink-0 ${
                              apiItem.implementation_status === 'COMPLETED' ? 'bg-teal-500/20 text-teal-300' : 'bg-amber-500/20 text-amber-300'
                            }`}
                          >
                            {apiItem.implementation_status}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              <div className="space-y-6">
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                  <div className="flex items-center gap-2 text-rose-400 text-xs font-bold uppercase tracking-wider mb-3">
                    <AlertTriangle className="w-4 h-4" />
                    Immediate Day 1 Attention
                  </div>
                  <div className="space-y-3">
                    {passportData.bugs_and_debt.slice(0, 4).map((bug) => (
                      <div key={bug.id} className="p-3 bg-rose-950/20 border border-rose-900/30 rounded-lg">
                        <div className="flex items-center justify-between text-[10px] font-bold">
                          <span className="text-rose-300">{bug.classification}</span>
                          <span className="px-1.5 py-0.5 bg-rose-500/20 text-rose-300 rounded uppercase">{bug.severity}</span>
                        </div>
                        <div className="text-xs font-medium text-slate-200 mt-1">{bug.title}</div>
                        <p className="text-[11px] text-slate-400 mt-1">{bug.recommended_next_action}</p>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                  <div className="flex items-center gap-2 text-amber-400 text-xs font-bold uppercase tracking-wider mb-3">
                    <ShieldCheck className="w-4 h-4" />
                    Tacit Knowledge Gaps Identified
                  </div>
                  <p className="text-xs text-slate-400 leading-relaxed">
                    Identified <strong>{passportData.knowledge_gaps.length} areas</strong> where {activeEmployee.name} held concentrated context.
                  </p>
                  <div className="mt-3 space-y-2">
                    {passportData.knowledge_gaps.map((gap) => (
                      <div key={gap.id} className="text-xs text-slate-300 p-2 bg-slate-950/60 rounded border border-slate-800">
                        {'\u2022'} {gap.title}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* TAB 2: TIMELINE */}
          {activeTab === 'timeline' && (
            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
              <h3 className="text-sm font-bold text-white mb-4">Evidence-Verified Work Timeline</h3>
              <div className="relative border-l-2 border-slate-800 ml-4 space-y-6">
                {passportData.timeline.map((evt) => (
                  <div key={evt.id} className="relative pl-6">
                    <div className="absolute -left-1.5 top-1 w-3 h-3 rounded-full bg-teal-500 border-2 border-slate-900" />
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1">
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-bold text-white">{evt.title}</span>
                        <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono">
                          {evt.event_type}
                        </span>
                        <span
                          className={`text-[10px] px-2 py-0.5 rounded-full font-semibold ${
                            evt.verification_status === 'VERIFIED'
                              ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                              : 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                          }`}
                        >
                          {evt.verification_status}
                        </span>
                      </div>
                      <span className="text-[11px] text-slate-400 font-mono">{evt.timestamp}</span>
                    </div>
                    {evt.description && <p className="text-xs text-slate-300 mt-1">{evt.description}</p>}
                    {evt.source_reference && (
                      <div className="text-[10px] text-teal-400 font-mono mt-1">Source: {evt.source_reference}</div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* TAB 3: COMMITS & PRS */}
          {activeTab === 'code' && (
            <div className="space-y-6">
              <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                <h3 className="text-sm font-bold text-white mb-4 flex items-center gap-2">
                  <GitCommit className="w-4 h-4 text-teal-400" />
                  Authored Commits ({passportData.commits.length})
                </h3>
                <div className="space-y-2">
                  {passportData.commits.map((c) => (
                    <div
                      key={c.id}
                      className="p-3 bg-slate-950/60 rounded-lg border border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-2"
                    >
                      <div className="flex items-start gap-3">
                        <span className="font-mono text-xs text-teal-300 font-bold bg-teal-500/10 px-2 py-1 rounded border border-teal-500/20">
                          {c.commit_hash.slice(0, 7)}
                        </span>
                        <div>
                          <div className="text-xs font-semibold text-slate-200">{c.message}</div>
                          <div className="text-[11px] text-slate-400 font-mono mt-0.5">
                            Branch: {c.branch} {'\u2022'} {c.changed_files?.length || 0} files (+{c.insertions || 0} / -{c.deletions || 0})
                          </div>
                        </div>
                      </div>
                      <span className="text-[10px] text-slate-400 font-mono whitespace-nowrap">
                        {c.timestamp ? new Date(c.timestamp).toLocaleDateString() : 'Recent'}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                <h3 className="text-sm font-bold text-white mb-4 flex items-center gap-2">
                  <GitPullRequest className="w-4 h-4 text-purple-400" />
                  Pull Requests Authored ({passportData.pull_requests.length})
                </h3>
                <div className="space-y-3">
                  {passportData.pull_requests.map((pr) => (
                    <div key={pr.id} className="p-3.5 bg-slate-950/60 rounded-lg border border-slate-800">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-mono font-bold text-purple-400">PR #{pr.pr_number}</span>
                          <h4 className="text-xs font-bold text-slate-200">{pr.title}</h4>
                        </div>
                        <span
                          className={`text-[10px] px-2 py-0.5 rounded-full font-semibold uppercase ${
                            pr.is_merged ? 'bg-purple-500/20 text-purple-300 border border-purple-500/30' : 'bg-emerald-500/20 text-emerald-300'
                          }`}
                        >
                          {pr.is_merged ? 'MERGED' : 'OPEN'}
                        </span>
                      </div>
                      <p className="text-xs text-slate-400 mt-1.5">{pr.description}</p>
                      <div className="flex flex-wrap items-center gap-3 mt-2 pt-2 border-t border-slate-800/80 text-[10px] text-slate-400">
                        <span>
                          Base: <strong className="text-slate-300">{pr.target_branch}</strong>
                        </span>
                        <span>
                          Head: <strong className="text-slate-300">{pr.source_branch}</strong>
                        </span>
                        {pr.review_notes && <span className="text-teal-400 font-mono">{pr.review_notes}</span>}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* TAB 4: API HANDOVER */}
          {activeTab === 'apis' && (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <h3 className="text-sm font-bold text-white">
                  Full API Endpoints Inventory ({filteredApis.length}/{passportData.api_endpoints.length})
                </h3>
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={apiSearch}
                    onChange={(e) => setApiSearch(e.target.value)}
                    placeholder="Filter route path..."
                    className="px-2.5 py-1.5 bg-slate-900 border border-slate-700 rounded-lg text-xs text-slate-200"
                  />
                  <select
                    value={apiStatusFilter}
                    onChange={(e) => setApiStatusFilter(e.target.value)}
                    className="px-2.5 py-1.5 bg-slate-900 border border-slate-700 rounded-lg text-xs text-slate-200"
                  >
                    <option value="ALL">All Statuses</option>
                    <option value="COMPLETED">Completed</option>
                    <option value="PARTIALLY_IMPLEMENTED">Partial</option>
                    <option value="NEEDS_TESTING">Needs Testing</option>
                  </select>
                </div>
              </div>
              <div className="space-y-3">
                {filteredApis.map((apiItem) => {
                  const payloadObj =
                    apiItem.request_body && Object.keys(apiItem.request_body).length > 0
                      ? apiItem.request_body
                      : apiItem.request_params && Object.keys(apiItem.request_params).length > 0
                      ? apiItem.request_params
                      : null;
                  return (
                    <div key={apiItem.id} className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div className="flex items-center gap-3">
                          <span
                            className={`px-2.5 py-1 rounded text-xs font-mono font-bold ${
                              apiItem.method === 'GET'
                                ? 'bg-sky-500/20 text-sky-400'
                                : apiItem.method === 'POST'
                                ? 'bg-emerald-500/20 text-emerald-400'
                                : apiItem.method === 'PUT'
                                ? 'bg-amber-500/20 text-amber-400'
                                : 'bg-rose-500/20 text-rose-400'
                            }`}
                          >
                            {apiItem.method}
                          </span>
                          <span className="font-mono text-sm font-bold text-white">{apiItem.endpoint_path}</span>
                        </div>
                        <div className="flex items-center gap-2">
                          {apiItem.auth_required && (
                            <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono">
                              Auth Required
                            </span>
                          )}
                          <span
                            className={`text-[10px] px-2.5 py-0.5 rounded-full font-bold uppercase ${
                              apiItem.implementation_status === 'COMPLETED'
                                ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                                : 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                            }`}
                          >
                            {apiItem.implementation_status}
                          </span>
                        </div>
                      </div>
                      <p className="text-xs text-slate-300 mt-2">{apiItem.description}</p>
                      {payloadObj && (
                        <div className="mt-3">
                          <div className="text-[10px] text-slate-400 uppercase font-semibold mb-1">Request Payload Schema</div>
                          <pre className="bg-slate-950 p-2.5 rounded-lg text-[11px] text-teal-300 font-mono overflow-x-auto border border-slate-800">
                            {JSON.stringify(payloadObj, null, 2)}
                          </pre>
                        </div>
                      )}
                      {apiItem.frontend_callers && apiItem.frontend_callers.length > 0 && (
                        <div className="mt-2 text-[11px] text-slate-400">
                          <strong>Downstream Callers:</strong> {apiItem.frontend_callers.join(', ')}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* TAB 5: DATABASE */}
          {activeTab === 'database' && (
            <div className="space-y-4">
              <h3 className="text-sm font-bold text-white">Database Schemas & Storage Architecture</h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {passportData.schema_records.map((schema) => (
                  <div key={schema.id} className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <Database className="w-4 h-4 text-teal-400" />
                        <span className="text-xs font-mono font-bold text-white">{schema.table_name}</span>
                      </div>
                      <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono">
                        {schema.model_name}
                      </span>
                    </div>
                    <p className="text-xs text-slate-400 mt-2">{schema.description}</p>
                    {schema.migration_script && (
                      <div className="mt-2 text-[10px] font-mono text-teal-400 bg-slate-950 p-1.5 rounded border border-slate-800">
                        Migration: {schema.migration_script}
                      </div>
                    )}
                    {schema.columns && schema.columns.length > 0 && (
                      <div className="mt-2 text-[11px] text-slate-300">
                        <strong>Key Columns:</strong> {schema.columns.map((c) => c.name).join(', ')}
                      </div>
                    )}
                    {schema.foreign_keys && schema.foreign_keys.length > 0 && (
                      <div className="mt-1.5 text-[11px] text-slate-400">
                        <strong>Foreign Keys:</strong>{' '}
                        {schema.foreign_keys.map((fk) => formatForeignKeyReference(fk)).filter(Boolean).join(', ')}
                      </div>
                    )}
                    {schema.indexes && schema.indexes.length > 0 && (
                      <div className="mt-1 text-[11px] text-slate-400">
                        <strong>Indexes:</strong> {schema.indexes.join(', ')}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* TAB 6: BUGS & DEBT */}
          {activeTab === 'bugs' && (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-bold text-white">Unresolved Bugs & Technical Debt</h3>
                  <p className="text-xs text-slate-400">Authoritative classification separating active defects from code debt</p>
                </div>
                <select
                  aria-label="Filter bugs by classification"
                  value={bugFilter}
                  onChange={(e) => setBugFilter(e.target.value)}
                  className="px-3 py-1.5 bg-slate-900 border border-slate-700 rounded-lg text-xs text-slate-200"
                >
                  <option value="ALL">All Classifications ({passportData.bugs_and_debt.length})</option>
                  <option value="CONFIRMED_UNRESOLVED">Confirmed Unresolved</option>
                  <option value="TECH_DEBT">Technical Debt</option>
                  <option value="POTENTIAL_BUG">Potential Bug</option>
                  <option value="NEEDS_INVESTIGATION">Needs Investigation</option>
                  <option value="RESOLVED">Resolved</option>
                </select>
              </div>

              <div className="space-y-4">
                {filteredBugs.map((bug) => (
                  <div key={bug.id} className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full uppercase ${getBugBadgeStyle(bug.classification)}`}>
                          {bug.classification}
                        </span>
                        <h4 className="text-sm font-bold text-white">{bug.title}</h4>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-[10px] px-2 py-0.5 rounded bg-rose-500/10 text-rose-400 font-mono uppercase font-bold">
                          {bug.severity} Severity
                        </span>
                        <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono">
                          Confidence: {bug.confidence_level}
                        </span>
                      </div>
                    </div>
                    <p className="text-xs text-slate-300 mt-2">{bug.description}</p>
                    {bug.file_path && (
                      <div className="mt-2 text-xs font-mono text-teal-400 flex items-center gap-1.5">
                        <Code2 className="w-3.5 h-3.5" />
                        <span>
                          {bug.file_path}
                          {bug.line_number ? `:${bug.line_number}` : ''}
                        </span>
                      </div>
                    )}
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mt-4 pt-3 border-t border-slate-800">
                      <div className="p-2.5 bg-slate-950/60 rounded-lg border border-slate-800">
                        <div className="text-[10px] font-semibold text-slate-400 uppercase">Investigation Performed</div>
                        <p className="text-xs text-slate-300 mt-1">{bug.investigation_performed || 'None documented'}</p>
                      </div>
                      <div className="p-2.5 bg-slate-950/60 rounded-lg border border-slate-800">
                        <div className="text-[10px] font-semibold text-slate-400 uppercase">Why Unresolved</div>
                        <p className="text-xs text-amber-300 mt-1">{bug.why_unresolved || 'Pending investigation'}</p>
                      </div>
                      <div className="p-2.5 bg-slate-950/60 rounded-lg border border-slate-800">
                        <div className="text-[10px] font-semibold text-teal-400 uppercase">Recommended Next Action</div>
                        <p className="text-xs text-teal-200 mt-1">{bug.recommended_next_action || 'Inspect linked commits and files'}</p>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* TAB 7: BLOCKERS & GAPS */}
          {activeTab === 'blockers' && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                <h3 className="text-sm font-bold text-white mb-4 flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 text-rose-400" />
                  Active Blockers ({passportData.blockers.length})
                </h3>
                <div className="space-y-3">
                  {passportData.blockers.map((b) => (
                    <div key={b.id} className="p-3.5 bg-rose-950/20 border border-rose-900/30 rounded-lg">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-slate-200">{b.title}</span>
                        <span className="text-[10px] px-2 py-0.5 rounded bg-rose-500/20 text-rose-300 font-semibold uppercase">
                          {b.status}
                        </span>
                      </div>
                      <p className="text-xs text-slate-300 mt-1">{b.description}</p>
                      {b.external_dependency && (
                        <div className="mt-2 text-[10px] text-amber-400">
                          <strong>Dependency:</strong> {b.external_dependency}
                        </div>
                      )}
                      {b.required_assistance && (
                        <div className="text-[10px] text-slate-300 mt-0.5">
                          <strong>Action Required:</strong> {b.required_assistance}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                <h3 className="text-sm font-bold text-white mb-4 flex items-center gap-2">
                  <ShieldCheck className="w-4 h-4 text-indigo-400" />
                  Identified Tacit Knowledge Gaps ({passportData.knowledge_gaps.length})
                </h3>
                <div className="space-y-3">
                  {passportData.knowledge_gaps.map((g) => (
                    <div key={g.id} className="p-3.5 bg-slate-950/60 border border-slate-800 rounded-lg">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-slate-200">{g.title}</span>
                        <span className="text-[10px] px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-300 font-semibold uppercase">
                          {g.severity}
                        </span>
                      </div>
                      <p className="text-xs text-slate-300 mt-1">{g.description}</p>
                      {g.affected_component && (
                        <div className="mt-2 text-[10px] text-teal-400 font-mono">
                          Affected Component: {g.affected_component}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* TAB 8: CONTINUATION PLAN */}
          {activeTab === 'checklist' && (
            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-6">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-white">Successor Continuation Action Plan</h3>
                  <p className="text-xs text-slate-400">Structured phased tasks for seamless project takeover</p>
                </div>
                <div className="text-xs text-teal-400 font-mono">
                  {passportData.continuation_plan.filter((i) => i.is_completed).length} / {passportData.continuation_plan.length} Completed
                </div>
              </div>

              {(['DAY_1', 'DAY_2_3', 'WEEK_1', 'DAY_30', 'DAY_60', 'DAY_90'] as const).map((phaseKey) => {
                const items = passportData.continuation_plan.filter((i) => i.phase === phaseKey);
                if (items.length === 0) return null;
                const phaseTitle =
                  phaseKey === 'DAY_1'
                    ? 'Phase 1: Day 1 Immediate Onboarding'
                    : phaseKey === 'DAY_2_3'
                    ? 'Phase 2: Days 2-3 Bug Resolution & Pipeline Setup'
                    : phaseKey === 'WEEK_1'
                    ? 'Phase 3: Week 1 Integration & Feature Continuation'
                    : phaseKey === 'DAY_30'
                    ? 'Phase 4: Day 30 Architectural Review & Ownership'
                    : phaseKey === 'DAY_60'
                    ? 'Phase 5: Day 60 Cross-Service Reliability'
                    : 'Phase 6: Day 90+ Long-Term Architectural Roadmap';

                return (
                  <div key={phaseKey} className="space-y-3">
                    <div className="text-xs font-bold text-slate-300 uppercase tracking-wider border-b border-slate-800 pb-1.5 flex items-center justify-between">
                      <span>{phaseTitle}</span>
                      <span className="text-[10px] text-slate-400 font-mono font-normal">
                        {items.filter((i) => i.is_completed).length}/{items.length} Done
                      </span>
                    </div>
                    <div className="space-y-2">
                      {items.map((item) => (
                        <div
                          key={item.id}
                          className={`p-3 rounded-lg border transition-all flex items-start gap-3 ${
                            item.is_completed ? 'bg-teal-950/20 border-teal-800/40' : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                          }`}
                        >
                          <button
                            type="button"
                            aria-label={`Toggle ${item.title}`}
                            onClick={() => toggleChecklistMutation.mutate(item.id)}
                            className="mt-0.5 text-teal-400 hover:text-teal-300"
                          >
                            {item.is_completed ? (
                              <CheckSquare className="w-4 h-4 text-teal-400" />
                            ) : (
                              <Square className="w-4 h-4 text-slate-500" />
                            )}
                          </button>
                          <div className="flex-1">
                            <div className="flex items-center justify-between">
                              <span className={`text-xs font-semibold ${item.is_completed ? 'line-through text-slate-400' : 'text-slate-200'}`}>
                                {item.title}
                              </span>
                              <span
                                className={`text-[10px] px-2 py-0.5 rounded font-mono uppercase ${
                                  item.priority === 'critical' ? 'bg-rose-500/20 text-rose-300' : 'bg-slate-800 text-slate-300'
                                }`}
                              >
                                {item.priority}
                              </span>
                            </div>
                            {item.description && <p className="text-[11px] text-slate-400 mt-1">{item.description}</p>}
                            {item.relevant_files && item.relevant_files.length > 0 && (
                              <div className="mt-2 flex flex-wrap gap-1">
                                {item.relevant_files.map((f, fi) => (
                                  <span key={fi} className="text-[10px] font-mono px-1.5 py-0.5 bg-slate-900 text-teal-300 rounded border border-slate-800">
                                    {f}
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ) : selectedEmployeeId && passportQuery.isError ? (
        <div className="p-10 text-center bg-rose-50 border border-rose-200 rounded-2xl space-y-3">
          <p className="text-sm font-semibold text-rose-800">Failed to load Employee Knowledge Passport</p>
          <p className="text-xs text-rose-700 max-w-md mx-auto">
            {(passportQuery.error as any)?.response?.data?.detail || 'Server failed while building employee passport.'}
          </p>
          <button
            type="button"
            onClick={() => passportQuery.refetch()}
            className="px-4 py-1.5 rounded-lg bg-rose-700 hover:bg-rose-800 text-white text-xs font-medium"
          >
            Retry Loading Passport
          </button>
        </div>
      ) : employees.length === 0 ? (
        <div className="p-10 text-center bg-slate-900 border border-slate-800 rounded-2xl space-y-3">
          <p className="text-sm font-semibold text-white">No contributor profiles found for this project</p>
          <p className="text-xs text-slate-400 max-w-md mx-auto">
            Connect and synchronize a GitHub repository in Project Sources to automatically discover repository contributors, or add an employee profile manually.
          </p>
          <div className="flex items-center justify-center gap-3 pt-1">
            <Link to={`/sources?projectId=${selectedProjectId || ''}`} className="px-4 py-2 rounded-lg bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold">
              Go to Project Sources
            </Link>
            <button
              type="button"
              onClick={() => setShowAddEmployeeModal(true)}
              className="px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 text-xs font-semibold"
            >
              Add Profile Manually
            </button>
          </div>
        </div>
      ) : null}

      {/* Modal: Initiate Handover */}
      <Modal
        isOpen={showInitiateModal}
        onClose={() => setShowInitiateModal(false)}
        title="Initiate Formal Employee Handover"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            initiateHandoverMutation.mutate();
          }}
          className="space-y-4"
        >
          <p className="text-xs text-slate-600">
            Assign <strong>{activeEmployee?.name}</strong>'s technical responsibilities, APIs, and open tasks to an incoming successor.
          </p>
          {initiateError && (
            <div className="p-2.5 bg-rose-50 border border-rose-200 text-rose-800 text-xs rounded-lg">{initiateError}</div>
          )}
          <div>
            <div className="flex items-center justify-between">
              <label className="text-xs font-semibold text-slate-700">Designate Successor</label>
              <button
                type="button"
                onClick={() => setShowInlineNewSuccessor(!showInlineNewSuccessor)}
                className="text-[11px] text-teal-700 hover:underline font-medium"
              >
                {showInlineNewSuccessor ? 'Cancel inline profile' : '+ Create Incoming Employee'}
              </button>
            </div>
            {showInlineNewSuccessor ? (
              <div className="mt-2 p-3 rounded-xl bg-slate-50 border border-teal-200 space-y-2.5">
                <input
                  type="text"
                  placeholder="Incoming Employee Name *"
                  value={inlineSuccName}
                  onChange={(e) => setInlineSuccName(e.target.value)}
                  className="w-full text-xs p-2 rounded border border-slate-300"
                />
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="text"
                    placeholder="Role Title"
                    value={inlineSuccRole}
                    onChange={(e) => setInlineSuccRole(e.target.value)}
                    className="w-full text-xs p-2 rounded border border-slate-300"
                  />
                  <input
                    type="email"
                    placeholder="Work Email (optional)"
                    value={inlineSuccEmail}
                    onChange={(e) => setInlineSuccEmail(e.target.value)}
                    className="w-full text-xs p-2 rounded border border-slate-300"
                  />
                </div>
                <button
                  type="button"
                  onClick={handleSaveInlineSuccessor}
                  className="w-full py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg"
                >
                  Save & Select Incoming Employee
                </button>
              </div>
            ) : (
              <select
                value={successorId}
                onChange={(e) => setSuccessorId(Number(e.target.value) || '')}
                required
                className="w-full mt-1.5 text-xs p-2.5 rounded-lg border border-slate-300"
              >
                <option value="">-- Select Incoming Successor --</option>
                {employees
                  .filter((e) => e.id !== selectedEmployeeId)
                  .map((emp) => (
                    <option key={emp.id} value={emp.id}>
                      {emp.name} ({emp.role_title})
                    </option>
                  ))}
              </select>
            )}
          </div>
          <div>
            <label className="text-xs font-semibold text-slate-700">Executive Handover Context</label>
            <textarea
              value={handoverNotes}
              onChange={(e) => setHandoverNotes(e.target.value)}
              rows={3}
              placeholder="Outline key transition priorities, staging credentials, or deployment caveats..."
              className="w-full mt-1.5 text-xs p-2.5 rounded-lg border border-slate-300"
            />
          </div>
          <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={generateFormalReport}
              onChange={(e) => setGenerateFormalReport(e.target.checked)}
              className="rounded border-slate-300 text-teal-600"
            />
            Generate formal 25-point PDF & JSON Handover Dossier automatically
          </label>
          <div className="flex justify-end gap-2 pt-3 border-t border-slate-100">
            <button
              type="button"
              onClick={() => setShowInitiateModal(false)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={initiateHandoverMutation.isPending}
              className="px-4 py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg disabled:opacity-50"
            >
              {initiateHandoverMutation.isPending ? 'Initiating...' : 'Confirm Handover'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Modal: Add Employee */}
      <Modal
        isOpen={showAddEmployeeModal}
        onClose={() => setShowAddEmployeeModal(false)}
        title="Add Employee / Incoming Successor Profile"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            createEmployeeMutation.mutate();
          }}
          className="space-y-3"
        >
          {modalFormError && (
            <div className="p-2.5 bg-rose-50 border border-rose-200 text-rose-800 text-xs rounded-lg">{modalFormError}</div>
          )}
          <div>
            <label className="text-xs font-semibold text-slate-700">Full Name *</label>
            <input
              type="text"
              required
              value={newEmpName}
              onChange={(e) => setNewEmpName(e.target.value)}
              placeholder="e.g. Incoming Engineer"
              className="w-full mt-1 p-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-slate-700">Role Title *</label>
            <input
              type="text"
              required
              value={newEmpRole}
              onChange={(e) => setNewEmpRole(e.target.value)}
              className="w-full mt-1 p-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-slate-700">Work Email (Optional)</label>
            <input
              type="email"
              value={newEmpEmail}
              onChange={(e) => setNewEmpEmail(e.target.value)}
              placeholder="developer@company.com"
              className="w-full mt-1 p-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="text-xs font-semibold text-slate-700">Department</label>
              <input
                type="text"
                value={newEmpDept}
                onChange={(e) => setNewEmpDept(e.target.value)}
                className="w-full mt-1 p-2 text-xs border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-700">Project Access Role</label>
              <select
                value={newEmpProjectRole}
                onChange={(e) => setNewEmpProjectRole(e.target.value as any)}
                className="w-full mt-1 p-2 text-xs border border-slate-300 rounded-lg"
              >
                <option value="INCOMING_MEMBER">Incoming Member (Successor)</option>
                <option value="TEAM_MEMBER">Team Member</option>
              </select>
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-3 border-t border-slate-100">
            <button
              type="button"
              onClick={() => setShowAddEmployeeModal(false)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={createEmployeeMutation.isPending}
              className="px-4 py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg disabled:opacity-50"
            >
              {createEmployeeMutation.isPending ? 'Saving...' : 'Create Profile'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Modal: Edit Employee */}
      <Modal
        isOpen={!!editingEmployee}
        onClose={() => setEditingEmployee(null)}
        title={`Edit Contributor: ${editingEmployee?.name || ''}`}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            updateEmployeeMutation.mutate();
          }}
          className="space-y-3"
        >
          {modalFormError && (
            <div className="p-2.5 bg-rose-50 border border-rose-200 text-rose-800 text-xs rounded-lg">{modalFormError}</div>
          )}
          <div>
            <label className="text-xs font-semibold text-slate-700">Full Name</label>
            <input
              type="text"
              required
              value={editEmpName}
              onChange={(e) => setEditEmpName(e.target.value)}
              className="w-full mt-1 p-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="text-xs font-semibold text-slate-700">Role Title</label>
              <input
                type="text"
                required
                value={editEmpRole}
                onChange={(e) => setEditEmpRole(e.target.value)}
                className="w-full mt-1 p-2 text-xs border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-700">Department</label>
              <input
                type="text"
                value={editEmpDept}
                onChange={(e) => setEditEmpDept(e.target.value)}
                className="w-full mt-1 p-2 text-xs border border-slate-300 rounded-lg"
              />
            </div>
          </div>
          <div>
            <label className="text-xs font-semibold text-slate-700">Contribution Summary</label>
            <textarea
              rows={3}
              value={editEmpSummary}
              onChange={(e) => setEditEmpSummary(e.target.value)}
              className="w-full mt-1 p-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setEditingEmployee(null)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={updateEmployeeMutation.isPending}
              className="px-4 py-1.5 bg-teal-700 hover:bg-teal-600 text-white text-xs font-semibold rounded-lg"
            >
              Save Profile
            </button>
          </div>
        </form>
      </Modal>

      {/* Modal: Delete Employee */}
      <Modal
        isOpen={!!deleteEmployeeTarget}
        onClose={() => setDeleteEmployeeTarget(null)}
        title="Delete Contributor Profile"
      >
        <div className="space-y-4">
          <p className="text-xs text-slate-700">
            Delete contributor profile for <strong>{deleteEmployeeTarget?.name}</strong>? Associated handovers or continuation checklists may be affected.
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setDeleteEmployeeTarget(null)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={deleteEmployeeMutation.isPending}
              onClick={() => deleteEmployeeTarget && deleteEmployeeMutation.mutate(deleteEmployeeTarget.id)}
              className="px-4 py-1.5 bg-rose-700 hover:bg-rose-800 text-white text-xs font-semibold rounded-lg"
            >
              Delete Profile
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
};
