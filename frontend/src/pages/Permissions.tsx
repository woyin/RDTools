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

function requestError(error: unknown): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response;
  if (typeof response?.data?.detail === 'string') return response.data.detail;
  if (response?.status) return `请求失败（HTTP ${response.status}）`;
  return error instanceof Error ? error.message : '网络请求失败';
}

const roleLabels: Record<string, string> = {
  owner: '负责人',
  admin: '管理员',
  member: '成员',
  viewer: '只读',
};

const resourceLabels: Record<string, string> = {
  projects: '项目',
  requirements: '需求',
  processes: '流程',
  issues: 'Issue',
  testing: '测试',
  releases: '发布',
  approvals: '审批',
  analytics: '洞察',
  settings: '设置',
  attachments: '附件',
  integrations: '集成',
  work_items: '工作项',
  sprints: '迭代',
  comments: '评论',
  interactions: '互动',
  dashboards: '仪表盘',
  repositories: '代码仓库',
  code_agent: '编码代理',
  process_templates: '企业流程模板',
  team_norms: '团队规范',
  ai_finops: 'AI 财务（显式授权）',
};

// 显式授权资源：默认矩阵不授予任何人（包括项目负责人），需逐项显式开启。
const explicitResources = new Set(['ai_finops']);

const actionLabels: Record<string, string> = {
  view: '查看',
  create: '创建',
  edit: '编辑',
  delete: '删除',
  approve: '审批',
  administer: '管理',
};

export default function Permissions() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectsLoading, setProjectsLoading] = useState(true);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [matrix, setMatrix] = useState<PermissionMatrix | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [savingKey, setSavingKey] = useState('');

  useEffect(() => {
    let active = true;
    const loadProjects = async () => {
      try {
        const res = await projectsApi.list();
        if (!active) return;
        setProjects(res.data || []);
        setSelectedProjectId((current) => current || res.data?.[0]?.id || null);
      } catch (reason) {
        if (active) setError(`项目列表加载失败：${requestError(reason)}`);
      } finally {
        if (active) setProjectsLoading(false);
      }
    };
    loadProjects();
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!selectedProjectId) return;

    let active = true;
    const loadMatrix = async () => {
      try {
        const res = await permissionsApi.matrix(selectedProjectId);
        if (!active) return;
        setMatrix(res.data || null);
      } catch (reason) {
        if (active) {
          setMatrix(null);
          setError(`权限矩阵加载失败：${requestError(reason)}`);
        }
      }
    };
    loadMatrix();
    return () => { active = false; };
  }, [selectedProjectId]);

  const permissionMap = useMemo(() => {
    const entries: Record<string, PermissionItem> = {};
    (matrix?.permissions || []).forEach((permission) => {
      entries[permissionKey(permission.role, permission.resource, permission.action)] = permission;
    });
    return entries;
  }, [matrix]);

  const totals = useMemo(() => {
    const permissions = matrix?.permissions || [];
    const allowed = permissions.filter((permission) => permission.allowed).length;
    return { allowed, total: permissions.length };
  }, [matrix]);

  const togglePermission = async (permission: PermissionItem) => {
    if (!matrix) return;
    const nextAllowed = !permission.allowed;
    const key = permissionKey(permission.role, permission.resource, permission.action);
    setSavingKey(key);

    setMatrix((current) => (current ? {
      ...current,
      permissions: (current.permissions || []).map((item) => (
        item.id === permission.id ? { ...item, allowed: nextAllowed } : item
      )),
    } : current));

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
      setError(null);
    } catch (reason) {
      setMatrix((current) => (current ? {
        ...current,
        permissions: (current.permissions || []).map((item) => (
          item.id === permission.id ? { ...item, allowed: permission.allowed } : item
        )),
      } : current));
      setError(`权限保存失败：${requestError(reason)}`);
    } finally {
      setSavingKey('');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">权限矩阵</h1>
          <p className="text-sm text-gray-500 mt-1">按项目配置角色对研发流程资源的查看、创建、编辑、删除、审批和管理权限；<a href="/audit-logs?action=permission.update" className="text-indigo-600 hover:text-indigo-700">查看权限变更审计</a></p>
        </div>
        <select
          value={selectedProjectId || ''}
          onChange={(e) => setSelectedProjectId(e.target.value)}
          disabled={!projects.length}
          className="px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none focus:ring-2 focus:ring-indigo-500"
        >
          {projects.map((project) => (
            <option key={project.id} value={project.id}>{project.name}</option>
          ))}
        </select>
      </div>

      {error ? (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>
      ) : null}

      {!error && projectsLoading ? (
        <p className="text-sm text-gray-500">加载中…</p>
      ) : null}

      {!error && !projectsLoading && projects.length === 0 ? (
        <div role="status" className="rounded-lg border border-gray-200 bg-white px-4 py-6 text-sm text-gray-600">
          <p className="font-medium text-gray-800">没有可管理的项目</p>
          <p className="mt-1 text-gray-500">权限矩阵按项目配置。请联系管理员为你分配项目管理员角色，或先创建项目。</p>
        </div>
      ) : null}

      {!error && !projectsLoading && projects.length > 0 && !matrix ? (
        <p className="text-sm text-gray-500">加载中…</p>
      ) : null}

      {matrix && (matrix.resources || []).some((resource) => explicitResources.has(resource)) ? (
        <div role="note" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          <p className="font-medium">ai_finops 为显式授权资源</p>
          <p className="mt-1">默认矩阵不授予任何人（包括项目负责人），必须在此逐项开启对应角色的查看/编辑等权限；平台管理员始终可访问。权限变更会写入审计日志（permission.update）。</p>
        </div>
      ) : null}

      {matrix ? (
      <>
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
                        {actionIndex === 0 ? (
                          <>
                            {resourceLabels[resource] || resource}
                            {explicitResources.has(resource) ? (
                              <span className="ml-1 rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] text-amber-700">显式授权</span>
                            ) : null}
                          </>
                        ) : ''}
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
      </>
      ) : null}
    </div>
  );
}
