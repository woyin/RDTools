import { useEffect, useMemo, useState } from 'react';
import { GitPullRequestArrow, Plus, ShieldCheck, ToggleLeft, ToggleRight } from 'lucide-react';
import { projectsApi, workflowsApi } from '../api/client';
import WorkflowGraph from '../components/WorkflowGraph';

type Project = { id: string; name: string; key?: string };

type WorkflowTransition = {
  id: string;
  project_id: string;
  entity_type: string;
  name: string;
  from_status: string;
  to_status: string;
  role_required?: string;
  guard_description?: string;
  is_active: boolean;
};

// The graph endpoint returns WorkflowGraphData; keep the local state assignable
// to the component's prop without re-exporting its internal types.
type GraphDataShape = { nodes?: never[]; edges?: never[] };

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];

const entityLabels: Record<string, string> = {
  requirement: '需求',
  issue: 'Issue',
  work_item: '工作项',
  test_run: '测试运行',
  release: '发布',
  approval: '审批',
};

const mockTransitions: WorkflowTransition[] = [
  {
    id: 'wf-1',
    project_id: 'demo-project',
    entity_type: 'issue',
    name: '完成分诊',
    from_status: 'open',
    to_status: 'triaged',
    role_required: 'member',
    guard_description: '优先级、负责人和影响范围已确认',
    is_active: true,
  },
  {
    id: 'wf-2',
    project_id: 'demo-project',
    entity_type: 'release',
    name: '进入发布准备',
    from_status: 'in_progress',
    to_status: 'ready',
    role_required: 'admin',
    guard_description: '测试运行和审批门禁通过',
    is_active: true,
  },
];

export default function Workflows() {
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(mockProjects[0].id);
  const [entityType, setEntityType] = useState('issue');
  const [transitions, setTransitions] = useState<WorkflowTransition[]>(mockTransitions);
  const [graph, setGraph] = useState<GraphDataShape | null>(null);
  const [loadingTemplate, setLoadingTemplate] = useState(false);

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

    const loadTransitions = async () => {
      try {
        const res = await workflowsApi.list({ project_id: selectedProjectId });
        setTransitions(res.data?.length ? res.data : []);
      } catch {
        setTransitions(mockTransitions);
      }
    };
    loadTransitions();
  }, [selectedProjectId]);

  useEffect(() => {
    if (!selectedProjectId) return;
    const loadGraph = async () => {
      try {
        const res = await workflowsApi.graph({
          project_id: selectedProjectId,
          entity_type: entityType,
        });
        setGraph(res.data);
      } catch {
        setGraph(null);
      }
    };
    loadGraph();
  }, [selectedProjectId, entityType, transitions]);

  const filtered = useMemo(
    () => transitions.filter((transition) => transition.entity_type === entityType),
    [entityType, transitions]
  );

  const counts = useMemo(() => ({
    total: transitions.length,
    active: transitions.filter((transition) => transition.is_active).length,
    guarded: transitions.filter((transition) => transition.guard_description).length,
  }), [transitions]);

  const handleTemplate = async () => {
    setLoadingTemplate(true);
    try {
      const res = await workflowsApi.createFromTemplate({
        project_id: selectedProjectId,
        entity_type: entityType,
      });
      setTransitions([...res.data, ...transitions]);
    } catch {
      const created = mockTransitions
        .filter((transition) => transition.entity_type === entityType)
        .map((transition, index) => ({ ...transition, id: `wf-${Date.now()}-${index}` }));
      setTransitions([...created, ...transitions]);
    } finally {
      setLoadingTemplate(false);
    }
  };

  const toggleActive = async (transition: WorkflowTransition) => {
    const is_active = !transition.is_active;
    setTransitions((current) => current.map((item) => (
      item.id === transition.id ? { ...item, is_active } : item
    )));
    try {
      await workflowsApi.update(transition.id, { is_active });
    } catch {
      setTransitions((current) => current.map((item) => (
        item.id === transition.id ? { ...item, is_active: transition.is_active } : item
      )));
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">工作流规则</h1>
          <p className="text-sm text-gray-500 mt-1">配置需求、Issue、测试运行、发布和审批的状态流转门禁</p>
        </div>
        <div className="flex items-center gap-3">
          <select
            value={selectedProjectId || ''}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {projects.map((project) => (
              <option key={project.id} value={project.id}>{project.name}</option>
            ))}
          </select>
          <button
            onClick={handleTemplate}
            disabled={loadingTemplate}
            className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 disabled:opacity-60 transition-colors text-sm font-medium"
          >
            <Plus className="w-4 h-4" />
            {loadingTemplate ? '生成中...' : '使用模板'}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><GitPullRequestArrow className="w-4 h-4 text-indigo-500" />流转规则</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.total}</div>
        </div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><ToggleRight className="w-4 h-4 text-green-500" />启用中</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.active}</div>
        </div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><ShieldCheck className="w-4 h-4 text-amber-500" />带门禁</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.guarded}</div>
        </div>
      </div>

      <div className="flex gap-2 bg-gray-100 rounded-lg p-1 w-fit">
        {Object.entries(entityLabels).map(([value, label]) => (
          <button
            key={value}
            onClick={() => setEntityType(value)}
            className={`px-3 py-1.5 text-sm rounded-md transition-colors ${
              entityType === value ? 'bg-white shadow-sm text-gray-800' : 'text-gray-500'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      <WorkflowGraph graph={graph ?? undefined} />

      <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
        <div className="p-4 border-b border-gray-100">
          <h2 className="font-semibold text-gray-800">{entityLabels[entityType]} 工作流</h2>
          <p className="text-sm text-gray-500 mt-1">状态流转可以配置角色要求和进入下一状态前的门禁说明</p>
        </div>
        <div className="divide-y divide-gray-100">
          {filtered.map((transition) => (
            <div key={transition.id} className="p-4 flex items-center justify-between gap-4">
              <div className="min-w-0">
                <div className="flex items-center gap-3">
                  <h3 className="font-semibold text-gray-800">{transition.name}</h3>
                  <span className="text-xs px-2 py-0.5 rounded-full bg-gray-100 text-gray-600">{transition.role_required || '任意角色'}</span>
                </div>
                <div className="mt-2 flex items-center gap-2 text-sm text-gray-600">
                  <span className="px-2 py-1 rounded bg-gray-100">{transition.from_status}</span>
                  <span>→</span>
                  <span className="px-2 py-1 rounded bg-indigo-50 text-indigo-700">{transition.to_status}</span>
                </div>
                {transition.guard_description && (
                  <p className="mt-2 text-sm text-gray-500">{transition.guard_description}</p>
                )}
              </div>
              <button
                onClick={() => toggleActive(transition)}
                className={`shrink-0 inline-flex items-center gap-2 px-3 py-2 rounded-lg text-sm ${
                  transition.is_active ? 'bg-green-50 text-green-700' : 'bg-gray-100 text-gray-500'
                }`}
              >
                {transition.is_active ? <ToggleRight className="w-4 h-4" /> : <ToggleLeft className="w-4 h-4" />}
                {transition.is_active ? '启用' : '停用'}
              </button>
            </div>
          ))}
          {!filtered.length && (
            <div className="p-10 text-center text-sm text-gray-500">当前对象类型暂无工作流规则</div>
          )}
        </div>
      </div>
    </div>
  );
}
