import React, { useState } from 'react';
import {
  Users2,
  UserPlus,
  ShieldCheck,
  Trash2,
  Shield,
  KeyRound,
  History,
} from 'lucide-react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { teamApi } from '../services/api';
import { useProject } from '../context/ProjectContext';
import { queryKeys, invalidateProjectScope } from '../lib/queryClient';
import { ProjectMember } from '../types';
import { Badge } from '../components/common/Badge';
import { Modal } from '../components/common/Modal';
import { SkeletonTable } from '../components/common/Skeleton';

export const TeamPage: React.FC = () => {
  const { projects, selectedProjectId, setSelectedProjectId, loadingProjects } = useProject();
  const queryClient = useQueryClient();

  const [activeTab, setActiveTab] = useState<'members' | 'audit'>('members');
  const [bannerError, setBannerError] = useState<string | null>(null);
  const [bannerSuccess, setBannerSuccess] = useState<string | null>(null);

  // Add/Invite Modal
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<'existing' | 'invite'>('existing');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState('TEAM_MEMBER');
  const [roleTitle, setRoleTitle] = useState('Incoming Software Engineer');
  const [createProfile, setCreateProfile] = useState(true);
  const [modalError, setModalError] = useState<string | null>(null);

  // Remove confirmation modal
  const [removeTarget, setRemoveTarget] = useState<ProjectMember | null>(null);

  const membersQuery = useQuery({
    queryKey: queryKeys.teamMembers(selectedProjectId),
    queryFn: () => teamApi.listMembers(selectedProjectId!),
    enabled: !!selectedProjectId,
    staleTime: 120_000,
  });

  const auditQuery = useQuery({
    queryKey: queryKeys.teamAudit(selectedProjectId),
    queryFn: () => teamApi.getAudit(selectedProjectId!),
    enabled: !!selectedProjectId && activeTab === 'audit',
    staleTime: 60_000,
  });

  const refreshTeam = async () => {
    if (!selectedProjectId) return;
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.teamMembers(selectedProjectId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.teamAudit(selectedProjectId) }),
      invalidateProjectScope(queryClient, selectedProjectId),
    ]);
  };

  const submitMemberMutation = useMutation({
    mutationFn: async () => {
      if (modalMode === 'invite') {
        return teamApi.inviteMember(selectedProjectId!, {
          name: name.trim(),
          email: email.trim(),
          password: password || undefined,
          role,
          role_title: roleTitle.trim() || undefined,
          create_employee_profile: createProfile,
        });
      }
      return teamApi.addMember(selectedProjectId!, { email: email.trim(), role });
    },
    onSuccess: async () => {
      setIsModalOpen(false);
      setModalError(null);
      setName('');
      setEmail('');
      setPassword('');
      setBannerSuccess(modalMode === 'invite' ? 'User invited & added to workspace.' : 'Team member added to workspace.');
      await refreshTeam();
    },
    onError: (err: any) => {
      setModalError(err?.response?.data?.detail || 'Failed to add member to project.');
    },
  });

  const updateRoleMutation = useMutation({
    mutationFn: ({ userId, nextRole }: { userId: number; nextRole: string }) =>
      teamApi.updateRole(selectedProjectId!, userId, nextRole),
    onSuccess: async () => {
      setBannerSuccess('Member role updated.');
      await refreshTeam();
    },
    onError: (err: any) => {
      setBannerError(err?.response?.data?.detail || 'Failed to update member role.');
    },
  });

  const removeMemberMutation = useMutation({
    mutationFn: (userId: number) => teamApi.removeMember(selectedProjectId!, userId),
    onSuccess: async () => {
      setRemoveTarget(null);
      setBannerSuccess('Member removed from workspace.');
      await refreshTeam();
    },
    onError: (err: any) => {
      setBannerError(err?.response?.data?.detail || 'Failed to remove member.');
      setRemoveTarget(null);
    },
  });

  const members = membersQuery.data || [];
  const auditLogs = auditQuery.data || [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight">Team & Access Governance</h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Project-scoped Role-Based Access Control (RBAC), successor invitations, and audit trail.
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
              onClick={() => {
                setModalError(null);
                setModalMode('existing');
                setIsModalOpen(true);
              }}
              disabled={!selectedProjectId}
              className="px-3 py-1.5 bg-slate-900 text-white rounded-lg text-xs font-semibold flex items-center gap-1 shadow-xs hover:bg-slate-800 disabled:opacity-50"
            >
              <UserPlus className="w-3.5 h-3.5" />
              Add / Invite Member
            </button>
          </div>
        )}
      </div>

      {bannerError && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-rose-800 text-xs flex items-center justify-between">
          <span>{bannerError}</span>
          <button type="button" onClick={() => setBannerError(null)} className="font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {bannerSuccess && (
        <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-emerald-800 text-xs flex items-center justify-between">
          <span>{bannerSuccess}</span>
          <button type="button" onClick={() => setBannerSuccess(null)} className="font-bold">
            {'\u2715'}
          </button>
        </div>
      )}

      {/* Role Definitions Cards */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
        <div className="p-4 bg-white rounded-xl border border-slate-200 shadow-xs">
          <div className="flex items-center gap-1.5 font-bold text-slate-900 text-xs mb-1">
            <Shield className="w-3.5 h-3.5 text-teal-600" /> ADMIN
          </div>
          <p className="text-[11px] text-slate-600 leading-tight">
            Global visibility across repositories, audit trails, and system settings.
          </p>
        </div>
        <div className="p-4 bg-white rounded-xl border border-slate-200 shadow-xs">
          <div className="flex items-center gap-1.5 font-bold text-slate-900 text-xs mb-1">
            <ShieldCheck className="w-3.5 h-3.5 text-sky-600" /> PROJECT MANAGER
          </div>
          <p className="text-[11px] text-slate-600 leading-tight">
            Triggers AI reconstruction, manages team access, and officially approves reports.
          </p>
        </div>
        <div className="p-4 bg-white rounded-xl border border-slate-200 shadow-xs">
          <div className="flex items-center gap-1.5 font-bold text-slate-900 text-xs mb-1">
            <Users2 className="w-3.5 h-3.5 text-indigo-600" /> TEAM MEMBER
          </div>
          <p className="text-[11px] text-slate-600 leading-tight">
            Uploads artifacts, inspects evidence passport, and updates tasks.
          </p>
        </div>
        <div className="p-4 bg-white rounded-xl border border-slate-200 shadow-xs">
          <div className="flex items-center gap-1.5 font-bold text-slate-900 text-xs mb-1">
            <KeyRound className="w-3.5 h-3.5 text-emerald-600" /> INCOMING MEMBER
          </div>
          <p className="text-[11px] text-slate-600 leading-tight">
            Continuation recipient: signs handover acknowledgment & tracks onboarding checklist.
          </p>
        </div>
      </div>

      {/* Tabs: Members vs Audit */}
      <div className="flex border-b border-slate-200 text-xs font-semibold">
        <button
          type="button"
          onClick={() => setActiveTab('members')}
          className={`pb-2.5 px-4 flex items-center gap-1.5 border-b-2 ${
            activeTab === 'members' ? 'border-teal-600 text-teal-800' : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <Users2 className="w-3.5 h-3.5" /> Workspace Members ({members.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('audit')}
          className={`pb-2.5 px-4 flex items-center gap-1.5 border-b-2 ${
            activeTab === 'audit' ? 'border-teal-600 text-teal-800' : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <History className="w-3.5 h-3.5" /> Role & Access Audit Log
        </button>
      </div>

      {activeTab === 'members' ? (
        <div className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-xs">
          {membersQuery.isLoading || loadingProjects ? (
            <div className="p-4">
              <SkeletonTable rows={4} />
            </div>
          ) : members.length === 0 ? (
            <div className="text-center py-12 text-xs text-slate-600">No members listed for this project.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs min-w-[640px]">
                <thead className="bg-slate-50 text-slate-600 font-medium border-b border-slate-100">
                  <tr>
                    <th className="px-5 py-3">Member Name</th>
                    <th className="px-4 py-3">Email Address</th>
                    <th className="px-4 py-3">Role Tier (Editable)</th>
                    <th className="px-4 py-3">Joined Date</th>
                    <th className="px-4 py-3 text-right">Remove</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {members.map((m) => (
                    <tr key={m.id} className="hover:bg-slate-50/50">
                      <td className="px-5 py-3.5 font-semibold text-slate-900 flex items-center gap-2">
                        <div className="w-6 h-6 rounded-full bg-slate-900 text-white flex items-center justify-center text-[10px] font-bold">
                          {m.name.charAt(0).toUpperCase()}
                        </div>
                        <span>{m.name}</span>
                      </td>
                      <td className="px-4 py-3.5 text-slate-600 font-mono text-[11px]">{m.email}</td>
                      <td className="px-4 py-3.5">
                        {m.id === 0 ? (
                          <Badge variant="completed">{m.role} (OWNER)</Badge>
                        ) : (
                          <select
                            aria-label={`Change role for ${m.name}`}
                            value={m.role}
                            disabled={updateRoleMutation.isPending}
                            onChange={(e) => updateRoleMutation.mutate({ userId: m.user_id, nextRole: e.target.value })}
                            className="px-2 py-1 text-xs bg-white border border-slate-300 rounded-md font-medium text-slate-800"
                          >
                            <option value="PROJECT_MANAGER">PROJECT_MANAGER</option>
                            <option value="TEAM_MEMBER">TEAM_MEMBER</option>
                            <option value="INCOMING_MEMBER">INCOMING_MEMBER</option>
                          </select>
                        )}
                      </td>
                      <td className="px-4 py-3.5 text-slate-600">{new Date(m.created_at).toLocaleDateString()}</td>
                      <td className="px-4 py-3.5 text-right">
                        {m.id !== 0 && (
                          <button
                            type="button"
                            aria-label={`Remove ${m.name}`}
                            onClick={() => setRemoveTarget(m)}
                            className="p-1 text-slate-500 hover:text-rose-700 rounded hover:bg-rose-50"
                            title="Remove member"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-xs p-5 space-y-2">
          {auditQuery.isLoading ? (
            <SkeletonTable rows={4} />
          ) : auditLogs.length === 0 ? (
            <p className="text-xs text-slate-600 text-center py-8">No team access audit events recorded yet.</p>
          ) : (
            auditLogs.map((log: any) => (
              <div key={log.id} className="p-3 bg-slate-50 border border-slate-200 rounded-lg text-xs flex items-center justify-between gap-2">
                <div>
                  <span className="font-bold text-slate-900">{log.action}</span>
                  <span className="text-slate-600 ml-2">{log.details}</span>
                </div>
                <span className="text-[11px] font-mono text-slate-500 shrink-0">
                  {log.created_at ? new Date(log.created_at).toLocaleString() : ''}
                </span>
              </div>
            ))
          )}
        </div>
      )}

      {/* Add / Invite Member Modal */}
      <Modal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        title="Add or Invite Workspace Member"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (selectedProjectId && email.trim()) submitMemberMutation.mutate();
          }}
          className="space-y-4"
        >
          <div className="flex p-1 bg-slate-100 rounded-lg border border-slate-200 text-xs">
            <button
              type="button"
              onClick={() => setModalMode('existing')}
              className={`flex-1 py-1.5 rounded font-semibold ${modalMode === 'existing' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'}`}
            >
              Existing User
            </button>
            <button
              type="button"
              onClick={() => setModalMode('invite')}
              className={`flex-1 py-1.5 rounded font-semibold ${modalMode === 'invite' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'}`}
            >
              Invite & Register Successor
            </button>
          </div>

          {modalError && (
            <div className="p-2.5 bg-rose-50 text-rose-800 text-xs rounded-lg border border-rose-200">{modalError}</div>
          )}

          {modalMode === 'invite' && (
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Full Name *</label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Incoming Engineer"
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
              />
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">User Email Address *</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="colleague@company.com"
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
            />
          </div>

          {modalMode === 'invite' && (
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Initial Password (Optional)</label>
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Min 8 chars (auto if blank)"
                  className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Engineering Role Title</label>
                <input
                  type="text"
                  value={roleTitle}
                  onChange={(e) => setRoleTitle(e.target.value)}
                  className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
                />
              </div>
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Project Access Role</label>
            <select
              value={role}
              onChange={(e) => setRole(e.target.value)}
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
            >
              <option value="PROJECT_MANAGER">Project Manager (Can Approve Handovers)</option>
              <option value="TEAM_MEMBER">Team Member (Engineer / Contributor)</option>
              <option value="INCOMING_MEMBER">Incoming Member (Continuity Handover Recipient)</option>
            </select>
          </div>

          {modalMode === 'invite' && (
            <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={createProfile}
                onChange={(e) => setCreateProfile(e.target.checked)}
                className="rounded border-slate-300 text-teal-600"
              />
              Also create Employee Profile so they can be assigned as handover successor
            </label>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setIsModalOpen(false)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitMemberMutation.isPending}
              className="px-4 py-1.5 bg-slate-900 hover:bg-slate-800 text-white font-semibold rounded-lg text-xs disabled:opacity-50"
            >
              {submitMemberMutation.isPending ? 'Saving...' : modalMode === 'invite' ? 'Send Invite & Provision' : 'Grant Access'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Remove Member Confirmation Modal */}
      <Modal
        isOpen={!!removeTarget}
        onClose={() => setRemoveTarget(null)}
        title="Remove Team Member"
      >
        <div className="space-y-4">
          <p className="text-xs text-slate-700">
            Remove <strong>{removeTarget?.name}</strong> ({removeTarget?.email}) from this project workspace?
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setRemoveTarget(null)}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={removeMemberMutation.isPending}
              onClick={() => removeTarget && removeMemberMutation.mutate(removeTarget.user_id)}
              className="px-4 py-1.5 bg-rose-700 hover:bg-rose-800 text-white text-xs font-semibold rounded-lg"
            >
              Remove Member
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
};
