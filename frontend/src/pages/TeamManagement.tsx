import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Users, UserPlus, Shield, Crown, Eye, Trash2, X, Search, type LucideIcon } from 'lucide-react';
import { teamsApi, projectsApi } from '../api/client';
import { describeApiError } from '../lib/apiError';

type Project = { id: string | number; name: string };

type Member = {
  id: number | string;
  user_id: number | string;
  name: string;
  email: string;
  role: string;
  joined_at?: string;
  avatar_color?: string;
};

// Raw member rows from the API may carry alternate name/date fields that the
// page normalizes into `Member` shape.
type MemberRow = Member & { full_name?: string; username?: string; created_at?: string };

type User = { id: number | string; name?: string; email?: string };

// The candidate endpoint pages results; the native select shows one page.
const CANDIDATE_LIMIT = 200;

type RoleConfig = { label: string; color: string; icon: LucideIcon };
const roleConfig: Record<string, RoleConfig> = {
  owner: { label: '拥有者', color: 'bg-purple-100 text-purple-700', icon: Crown },
  admin: { label: '管理员', color: 'bg-red-100 text-red-700', icon: Shield },
  member: { label: '成员', color: 'bg-blue-100 text-blue-700', icon: Users },
  viewer: { label: '观察者', color: 'bg-gray-100 text-gray-600', icon: Eye },
};

const roleOptions = ['owner', 'admin', 'member', 'viewer'];

type NewMemberForm = { user_id: string; role: string };

function requestError(error: unknown): string {
  const status = (error as { response?: { status?: number } })?.response?.status;
  // The server usually names the missing permission; keep a page-specific
  // hint for 403 bodies that do not carry a detail.
  if (status === 403) return describeApiError(error, '没有权限管理此项目的成员');
  return describeApiError(error, status ? `请求失败（HTTP ${status}）` : '网络请求失败');
}

export default function TeamManagement() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectsError, setProjectsError] = useState('');
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [members, setMembers] = useState<Member[]>([]);
  const [membersError, setMembersError] = useState('');
  const [membersReloadKey, setMembersReloadKey] = useState(0);
  const [availableUsers, setAvailableUsers] = useState<User[]>([]);
  const [candidatesError, setCandidatesError] = useState('');
  const [candidatesLoading, setCandidatesLoading] = useState(false);
  const [candidateQuery, setCandidateQuery] = useState('');
  const [showAddModal, setShowAddModal] = useState(false);
  const [showRoleModal, setShowRoleModal] = useState<number | string | null>(null);
  const [newMember, setNewMember] = useState<NewMemberForm>({ user_id: '', role: 'member' });
  const [addError, setAddError] = useState('');
  const [actionError, setActionError] = useState('');

  useEffect(() => {
    let active = true;
    projectsApi.list()
      .then((res) => {
        if (!active) return;
        const rows = (res.data || []) as Project[];
        setProjects(rows);
        setProjectsError('');
        setSelectedProjectId((current) => (
          current && rows.some((p) => String(p.id) === current) ? current : String(rows[0]?.id || '')
        ));
      })
      .catch((error: unknown) => {
        if (!active) return;
        setProjects([]);
        setSelectedProjectId('');
        setProjectsError(`项目列表加载失败：${requestError(error)}`);
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!selectedProjectId) {
      setMembers([]);
      setMembersError('');
      return;
    }
    let active = true;
    setMembersError('');
    teamsApi.listMembers(selectedProjectId)
      .then((res) => {
        if (!active) return;
        const rows = (res.data || []) as MemberRow[];
        setMembers(rows.map((m) => ({
          ...m,
          name: m.full_name || m.username || m.name || '',
          email: m.email || '',
          joined_at: m.joined_at || m.created_at || '',
        })));
      })
      .catch((error: unknown) => {
        if (!active) return;
        setMembers([]);
        setMembersError(`成员列表加载失败：${requestError(error)}`);
      });
    return () => { active = false; };
  }, [selectedProjectId, membersReloadKey]);

  const loadCandidates = useCallback(async (projectId: string, query: string) => {
    if (!projectId) {
      setAvailableUsers([]);
      return;
    }
    setCandidatesLoading(true);
    try {
      const res = await teamsApi.listCandidateUsers(projectId, {
        q: query.trim() || undefined,
        limit: CANDIDATE_LIMIT,
      });
      const rows = (res.data || []) as Array<User & { full_name?: string; username?: string }>;
      setAvailableUsers(rows.map((u) => ({
        ...u,
        name: u.full_name || u.username || u.name || '',
      })));
      setCandidatesError('');
    } catch (error) {
      setAvailableUsers([]);
      setCandidatesError(`候选用户加载失败：${requestError(error)}`);
    } finally {
      setCandidatesLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!showAddModal || !selectedProjectId) return;
    const timer = window.setTimeout(() => {
      void loadCandidates(selectedProjectId, candidateQuery);
    }, candidateQuery ? 300 : 0);
    return () => window.clearTimeout(timer);
  }, [showAddModal, selectedProjectId, candidateQuery, loadCandidates]);

  const handleAddMember = async (e: FormEvent) => {
    e.preventDefault();
    const user = availableUsers.find((u) => String(u.id) === String(newMember.user_id));
    if (!user || !selectedProjectId) return;
    setAddError('');
    try {
      const res = await teamsApi.addMember(selectedProjectId, { user_id: user.id, role: newMember.role });
      setMembers((current) => [...current, res.data]);
    } catch (error) {
      setAddError(requestError(error));
      if ((error as { response?: { status?: number } })?.response?.status === 409) {
        // The user joined meanwhile: refresh the list and drop them from the candidates.
        setMembersReloadKey((key) => key + 1);
        void loadCandidates(selectedProjectId, candidateQuery);
      }
      return;
    }
    setShowAddModal(false);
    setNewMember({ user_id: '', role: 'member' });
    setCandidateQuery('');
  };

  const handleChangeRole = async (member: Member, newRole: string) => {
    setActionError('');
    try {
      await teamsApi.updateMember(selectedProjectId, String(member.user_id), { role: newRole });
    } catch (error) {
      setActionError(`更改角色失败：${requestError(error)}`);
      setShowRoleModal(null);
      return;
    }
    setMembers((current) => current.map((m) => (m.id === member.id ? { ...m, role: newRole } : m)));
    setShowRoleModal(null);
  };

  const handleRemove = async (member: Member) => {
    if (!confirm(`确定要移除成员 ${member.name} 吗？`)) return;
    setActionError('');
    try {
      await teamsApi.removeMember(selectedProjectId, String(member.user_id));
    } catch (error) {
      setActionError(`移除成员失败：${requestError(error)}`);
      return;
    }
    setMembers((current) => current.filter((m) => m.id !== member.id));
  };

  const roleCounts = members.reduce<Record<string, number>>((acc, m) => {
    acc[m.role] = (acc[m.role] || 0) + 1;
    return acc;
  }, {});

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-xl font-bold text-gray-800">团队管理</h1>
          <p className="text-sm text-gray-500 mt-1">管理项目团队成员和权限</p>
        </div>
        <button
          onClick={() => { setAddError(''); setCandidatesError(''); setShowAddModal(true); }}
          disabled={!selectedProjectId}
          className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <UserPlus className="w-4 h-4" />
          添加成员
        </button>
      </div>

      {projectsError && <p role="alert" className="mb-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{projectsError}</p>}
      {membersError && <p role="alert" className="mb-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{membersError}</p>}
      {actionError && <p role="alert" className="mb-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{actionError}</p>}

      {/* Project Selector */}
      <div className="mb-6">
        <label className="block text-sm font-medium text-gray-700 mb-1">选择项目</label>
        <select
          value={selectedProjectId}
          onChange={(e) => setSelectedProjectId(e.target.value)}
          className="w-full max-w-xs px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
        >
          {projects.length === 0 && <option value="">暂无可管理项目</option>}
          {projects.map((p) => (
            <option key={p.id} value={p.id}>{p.name}</option>
          ))}
        </select>
      </div>

      {/* Stats Bar */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3 mb-6">
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
          <div className="flex items-center gap-2 mb-1">
            <Users className="w-4 h-4 text-indigo-600" />
            <span className="text-xs text-gray-500">总成员</span>
          </div>
          <p className="text-2xl font-bold text-gray-800">{members.length}</p>
        </div>
        {roleOptions.map((role) => {
          const config = roleConfig[role];
          const Icon = config.icon;
          return (
            <div key={role} className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
              <div className="flex items-center gap-2 mb-1">
                <Icon className="w-4 h-4 text-gray-500" />
                <span className="text-xs text-gray-500">{config.label}</span>
              </div>
              <p className="text-2xl font-bold text-gray-800">{roleCounts[role] || 0}</p>
            </div>
          );
        })}
      </div>

      {/* Member Table */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 overflow-hidden">
        <table className="w-full">
          <thead>
            <tr className="bg-gray-50 border-b border-gray-100">
              <th className="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">成员</th>
              <th className="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">邮箱</th>
              <th className="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">角色</th>
              <th className="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">加入时间</th>
              <th className="text-right px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">操作</th>
            </tr>
          </thead>
          <tbody>
            {members.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-sm text-gray-400">
                  {selectedProjectId ? '该项目暂无成员' : '请先选择项目'}
                </td>
              </tr>
            )}
            {members.map((member) => {
              const config = roleConfig[member.role] || roleConfig.member;
              return (
                <tr key={member.id} className="border-b border-gray-50 last:border-0 hover:bg-gray-50 transition-colors">
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-3">
                      <div className={`w-8 h-8 rounded-full ${member.avatar_color || 'bg-indigo-500'} flex items-center justify-center text-white text-sm font-medium`}>
                        {member.name.charAt(0)}
                      </div>
                      <span className="text-sm font-medium text-gray-800">{member.name}</span>
                    </div>
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-500">{member.email}</td>
                  <td className="px-4 py-3">
                    <span className={`text-xs px-2 py-1 rounded-full font-medium ${config.color}`}>
                      {config.label}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-400">{member.joined_at}</td>
                  <td className="px-4 py-3">
                    <div className="flex items-center justify-end gap-2">
                      <div className="relative">
                        <button
                          onClick={() => setShowRoleModal(showRoleModal === member.id ? null : member.id)}
                          className="text-xs text-gray-500 hover:text-indigo-600 px-2 py-1 rounded hover:bg-indigo-50 transition-colors"
                        >
                          更改角色
                        </button>
                        {showRoleModal === member.id && (
                          <div className="absolute right-0 top-full mt-1 bg-white rounded-lg shadow-lg border border-gray-200 py-1 z-10 w-32">
                            {roleOptions.map((role) => (
                              <button
                                key={role}
                                onClick={() => handleChangeRole(member, role)}
                                className={`w-full text-left px-3 py-1.5 text-sm hover:bg-gray-50 ${member.role === role ? 'text-indigo-600 font-medium' : 'text-gray-700'}`}
                              >
                                {roleConfig[role].label}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                      <button
                        onClick={() => handleRemove(member)}
                        className="text-gray-400 hover:text-red-600 p-1 rounded hover:bg-red-50 transition-colors"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Add Member Modal */}
      {showAddModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-md mx-4 p-6">
            <div className="flex items-center justify-between mb-5">
              <h3 className="text-lg font-semibold text-gray-800">添加成员</h3>
              <button onClick={() => setShowAddModal(false)} className="text-gray-400 hover:text-gray-600">
                <X className="w-5 h-5" />
              </button>
            </div>
            {candidatesError && <p role="alert" className="mb-3 text-sm text-red-600">{candidatesError}</p>}
            <form onSubmit={handleAddMember} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">搜索用户</label>
                <div className="relative">
                  <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="search"
                    value={candidateQuery}
                    onChange={(e) => setCandidateQuery(e.target.value)}
                    placeholder="按用户名、姓名或邮箱搜索"
                    className="w-full pl-9 pr-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
                  />
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">选择用户</label>
                <select
                  value={newMember.user_id}
                  onChange={(e) => setNewMember({ ...newMember, user_id: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                  required
                >
                  <option value="">{candidatesLoading ? '加载中...' : '请选择用户'}</option>
                  {availableUsers.map((u) => (
                    <option key={u.id} value={u.id}>{u.email ? `${u.name} (${u.email})` : u.name}</option>
                  ))}
                </select>
                {!candidatesLoading && availableUsers.length === 0 && !candidatesError && (
                  <p className="mt-1 text-xs text-gray-400">没有可添加的用户</p>
                )}
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">角色</label>
                <select
                  value={newMember.role}
                  onChange={(e) => setNewMember({ ...newMember, role: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                >
                  {roleOptions.map((role) => (
                    <option key={role} value={role}>{roleConfig[role].label}</option>
                  ))}
                </select>
              </div>
              <div className="flex justify-end gap-3 pt-2">
                {addError && (
                  <p role="alert" className="text-sm text-red-600 self-center mr-auto">{addError}</p>
                )}
                <button type="button" onClick={() => setShowAddModal(false)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg transition-colors">
                  取消
                </button>
                <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors">
                  添加
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
