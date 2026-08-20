import { useEffect, useMemo, useState } from 'react';
import { Check, KeyRound, Shield, X } from 'lucide-react';
import { permissionsApi, projectsApi } from '../api/client';
import { permissionKey } from '../utils/permission';

type Project = { id: string; name: string; key?: string };

type PermissionItem = {
  id: string;
  project_id: string;
  role: string;
  resource: string;
  action: string;
  allowed: boolean;
};

type PermissionMatrix = {
  project_id: string;
  roles?: string[];
  resources?: string[];
  actions?: string[];
  permissions?: PermissionItem[];
};

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];

const roleLabels: Record<string, string> = {
  owner: '负责人',
  admin: '管理员',
  member: '成员',
  viewer: '只读',
};

const resourceLabels: Record<string, string> = {
  requirements: '需求',
  processes: '流程',
  issues: 'Issue',
  testing: '测试',
  releases: '发布',
  approvals: '审批',
  analytics: '洞察',
  settings: '设置',
};

const actionLabels: Record<string, string> = {
  view: '查看',
  create: '创建',
  edit: '编辑',
  delete: '删除',
  approve: '审批',
  administer: '管理',
};

const mockMatrix: PermissionMatrix = {
  project_id: 'demo-project',
  roles: Object.keys(roleLabels),
  resources: Object.keys(resourceLabels),
  actions: Object.keys(actionLabels),
  permissions: Object.keys(roleLabels).flatMap((role) => (
    Object.keys(resourceLabels).flatMap((resource) => (
      Object.keys(actionLabels).map((action) => ({
        id: `${role}-${resource}-${action}`,
        project_id: 'demo-project',
        role,
        resource,
        action,
        allowed: role === 'owner' || (role === 'admin' && action !== 'administer') || (role === 'member' && ['view', 'create', 'edit'].includes(action)) || (role === 'viewer' && action === 'view'),
      }))
    ))
  )),
};

export default function Permissions() {
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(mockProjects[0].id);
  const [matrix, setMatrix] = useState<PermissionMatrix>(mockMatrix);
  const [savingKey, setSavingKey] = useState('');

  useEffect(() => {
    const loadProjects = async () => {
      try {
        const res = await projectsApi.list();
        if (res.data?.length) {
          setProjects(res.data);
          setSelectedProjectId((current) => current || res.data[0].id);
        }
      } catch {
        setProjects(mockProjects);
      }
    };
    loadProjects();
  }, []);

  useEffect(() => {
    if (!selectedProjectId) return;

    const loadMatrix = async () => {
      try {
        const res = await permissionsApi.matrix(selectedProjectId);
        setMatrix(res.data || mockMatrix);
      } catch {
        setMatrix({ ...mockMatrix, project_id: selectedProjectId });
      }
    };
    loadMatrix();
  }, [selectedProjectId]);

  const permissionMap = useMemo(() => {
    const entries: Record<string, PermissionItem> = {};
    (matrix.permissions || []).forEach((permission) => {
      entries[permissionKey(permission.role, permission.resource, permission.action)] = permission;
    });
    return entries;
  }, [matrix.permissions]);

  const totals = useMemo(() => {
    const permissions = matrix.permissions || [];
    const allowed = permissions.filter((permission) => permission.allowed).length;
    return { allowed, total: permissions.length };
  }, [matrix.permissions]);

  const togglePermission = async (permission: PermissionItem) => {
    const nextAllowed = !permission.allowed;
    const key = permissionKey(permission.role, permission.resource, permission.action);
    setSavingKey(key);

    setMatrix((current) => ({
      ...current,
      permissions: (current.permissions || []).map((item) => (
        item.id === permission.id ? { ...item, allowed: nextAllowed } : item
      )),
    }));

    try {
      if (String(permission.id).includes(':') || String(permission.id).includes('-')) {
        await permissionsApi.upsert({
          project_id: selectedProjectId,
          role: permission.role,
          resource: permission.resource,
          action: permission.action,
          allowed: nextAllowed,
        });
      } else {
        await permissionsApi.update(permission.id, { allowed: nextAllowed });
      }
    } catch {
      setMatrix((current) => ({
        ...current,
        permissions: (current.permissions || []).map((item) => (
          item.id === permission.id ? { ...item, allowed: permission.allowed } : item
        )),
      }));
    } finally {
      setSavingKey('');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">权限矩阵</h1>
          <p className="text-sm text-gray-500 mt-1">按项目配置角色对研发流程资源的查看、创建、编辑、删除、审批和管理权限</p>
        </div>
        <select
          value={selectedProjectId || ''}
          onChange={(e) => setSelectedProjectId(e.target.value)}
          className="px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none focus:ring-2 focus:ring-indigo-500"
        >
          {projects.map((project) => (
            <option key={project.id} value={project.id}>{project.name}</option>
          ))}
        </select>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><KeyRound className="w-4 h-4 text-indigo-500" />权限项</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{totals.total}</div>
        </div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><Check className="w-4 h-4 text-green-500" />已允许</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{totals.allowed}</div>
        </div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><Shield className="w-4 h-4 text-amber-500" />角色数</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{matrix.roles?.length || 0}</div>
        </div>
      </div>

      <div className="bg-white rounded-lg border border-gray-100 shadow-sm overflow-hidden">
        <div className="overflow-auto">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500">
              <tr>
                <th className="sticky left-0 bg-gray-50 text-left px-4 py-3 font-medium min-w-40">资源 / 动作</th>
                {(matrix.roles || []).map((role) => (
                  <th key={role} className="px-4 py-3 font-medium text-center min-w-32">{roleLabels[role] || role}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {(matrix.resources || []).flatMap((resource) => (
                (matrix.actions || []).map((action, actionIndex) => (
                  <tr key={`${resource}-${action}`} className="hover:bg-gray-50">
                    <td className="sticky left-0 bg-white px-4 py-3">
                      <div className="font-medium text-gray-800">
                        {actionIndex === 0 ? resourceLabels[resource] || resource : ''}
                      </div>
                      <div className="text-xs text-gray-400">{actionLabels[action] || action}</div>
                    </td>
                    {(matrix.roles || []).map((role) => {
                      const permission = permissionMap[permissionKey(role, resource, action)];
                      if (!permission) return <td key={role} className="px-4 py-3 text-center text-gray-300">-</td>;
                      const key = permissionKey(role, resource, action);
                      return (
                        <td key={role} className="px-4 py-3 text-center">
                          <button
                            onClick={() => togglePermission(permission)}
                            disabled={savingKey === key}
                            className={`inline-flex items-center justify-center w-8 h-8 rounded-lg border transition-colors ${
                              permission.allowed
                                ? 'bg-green-50 text-green-700 border-green-200 hover:bg-green-100'
                                : 'bg-gray-50 text-gray-400 border-gray-200 hover:bg-gray-100'
                            } disabled:opacity-60`}
                            title={`${roleLabels[role] || role} ${resourceLabels[resource] || resource} ${actionLabels[action] || action}`}
                          >
                            {permission.allowed ? <Check className="w-4 h-4" /> : <X className="w-4 h-4" />}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
