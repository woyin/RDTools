import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertCircle, FolderKanban, FileText, TestTube2, Zap, ArrowRight, Clock, Activity, Users, BookOpen, GitBranch, Plus, RefreshCw, type LucideIcon } from 'lucide-react';
import { projectsApi, workItemsApi, activitiesApi } from '../api/client';
import { formatTime } from '../utils/format';

type Project = { id: number | string; name: string; key: string; status?: string; updated_at?: string };
type Requirement = { id: number | string; title: string; type?: string; status?: string; priority?: string; project_name?: string };
type Activity = { id: number | string; action: string; entity_type: string; entity_title: string; user_name: string; created_at: string };

type PanelState = 'loading' | 'ready' | 'error';

const statusColors: Record<string, string> = {
  '进行中': 'bg-blue-100 text-blue-700',
  '规划中': 'bg-yellow-100 text-yellow-700',
  '已完成': 'bg-green-100 text-green-700',
  '草稿': 'bg-gray-100 text-gray-600',
  '评审中': 'bg-yellow-100 text-yellow-700',
  '已批准': 'bg-green-100 text-green-700',
};

const priorityLabels: Record<string, string> = { high: '高', medium: '中', low: '低' };
const priorityColors: Record<string, string> = { high: 'text-red-500', medium: 'text-yellow-500', low: 'text-green-500' };

const actionLabels: Record<string, string> = {
  created: '创建了',
  updated: '更新了',
  deleted: '删除了',
  commented: '评论了',
  status_changed: '变更了状态',
};

const entityLabels: Record<string, string> = {
  requirement: '需求',
  sprint: '迭代',
  test_case: '测试用例',
  project: '项目',
  sprint_item: '任务',
};

function PanelMessage({ state, label, onRetry }: { state: PanelState; label: string; onRetry?: () => void }) {
  if (state === 'loading') {
    return <div className="p-6 text-center text-sm text-gray-400">{label}加载中…</div>;
  }
  if (state === 'error') {
    return (
      <div className="p-6 text-center text-sm text-red-600 flex flex-col items-center gap-2" data-testid={`dashboard-error-${label}`}>
        <span className="flex items-center gap-1">
          <AlertCircle className="w-4 h-4" />
          {label}加载失败
        </span>
        {onRetry && (
          <button onClick={onRetry} className="underline font-medium">重试</button>
        )}
      </div>
    );
  }
  return (
    <div className="p-6 text-center text-sm text-gray-400">暂无{label}</div>
  );
}

export default function Dashboard() {
  const navigate = useNavigate();
  const [projects, setProjects] = useState<Project[]>([]);
  const [requirements, setRequirements] = useState<Requirement[]>([]);
  const [activities, setActivities] = useState<Activity[]>([]);
  // Each panel reports its own remote state: partial failures never erase
  // or fake successful panels.
  const [projectState, setProjectState] = useState<PanelState>('loading');
  const [requirementState, setRequirementState] = useState<PanelState>('loading');
  const [activityState, setActivityState] = useState<PanelState>('loading');

  const load = async () => {
    setProjectState('loading');
    setRequirementState('loading');
    setActivityState('loading');

    // Projects panel
    let activityProjectId = localStorage.getItem('selectedProjectId') || undefined;
    try {
      const projRes = await projectsApi.list();
      const projectData = projRes.data ?? [];
      setProjects(projectData.slice(0, 5));
      if (!activityProjectId && projectData[0]?.id != null) {
        activityProjectId = String(projectData[0].id);
      }
      setProjectState('ready');
    } catch {
      setProjectState('error');
    }

    // Requirements panel — 需求已并入事项（JR-M08），读取 requirement_kind 非空的事项
    try {
      const reqRes = await workItemsApi.list({ project_id: (localStorage.getItem('selectedProjectId') || undefined) as string });
      setRequirements((reqRes.data || []).filter((item: { requirement_kind?: string | null }) => item.requirement_kind).slice(0, 5));
      setRequirementState('ready');
    } catch {
      setRequirementState('error');
    }

    // Activity panel — the API requires a real project scope (project_id);
    // without any project there is nothing to show, not a failed request.
    if (!activityProjectId) {
      setActivities([]);
      setActivityState('ready');
    } else {
      try {
        const actRes = await activitiesApi.list(activityProjectId, 10);
        setActivities(actRes.data?.slice(0, 8) ?? []);
        setActivityState('ready');
      } catch {
        setActivityState('error');
      }
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const statCards: { label: string; value: number; icon: LucideIcon; color: string; bgColor: string }[] = [
    { label: '总项目数', value: projects.length, icon: FolderKanban, color: 'bg-blue-500', bgColor: 'bg-blue-50' },
    { label: '活跃需求', value: requirements.length, icon: FileText, color: 'bg-purple-500', bgColor: 'bg-purple-50' },
    { label: '待测用例', value: 0, icon: TestTube2, color: 'bg-orange-500', bgColor: 'bg-orange-50' },
    { label: '进行中迭代', value: 0, icon: Zap, color: 'bg-green-500', bgColor: 'bg-green-50' },
  ];

  const quickActions: { label: string; icon: LucideIcon; onClick: () => void; color: string }[] = [
    { label: '新建需求', icon: FileText, onClick: () => navigate('/requirements'), color: 'text-purple-600 bg-purple-50 hover:bg-purple-100' },
    { label: '管理迭代', icon: Zap, onClick: () => navigate('/sprints'), color: 'text-green-600 bg-green-50 hover:bg-green-100' },
    { label: '代码仓库', icon: GitBranch, onClick: () => navigate('/repos'), color: 'text-orange-600 bg-orange-50 hover:bg-orange-100' },
  ];

  return (
    <div className="space-y-6">
      {/* Stats Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        {statCards.map((card) => (
          <div key={card.label} className="bg-white rounded-xl shadow-sm border border-gray-100 p-5">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm text-gray-500">{card.label}</p>
                <p className="text-2xl font-bold text-gray-800 mt-1">{card.value}</p>
              </div>
              <div className={`w-12 h-12 rounded-lg ${card.bgColor} flex items-center justify-center`}>
                <card.icon className={`w-6 h-6 ${card.color.replace('bg-', 'text-')}`} />
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Quick Actions */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5">
        <div className="flex items-center justify-between mb-3">
          <h3 className="font-semibold text-gray-800">快捷操作</h3>
          <button
            onClick={() => void load()}
            data-testid="dashboard-retry"
            className="flex items-center gap-1 text-sm text-gray-500 hover:text-gray-700"
          >
            <RefreshCw className="w-4 h-4" />
            刷新
          </button>
        </div>
        <div className="flex gap-3 flex-wrap">
          {quickActions.map((action) => (
            <button
              key={action.label}
              onClick={action.onClick}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-medium transition-colors ${action.color}`}
            >
              <action.icon className="w-4 h-4" />
              {action.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Recent Projects */}
        <div className="bg-white rounded-xl shadow-sm border border-gray-100">
          <div className="flex items-center justify-between p-5 border-b border-gray-100">
            <h3 className="font-semibold text-gray-800">最近项目</h3>
            <button
              onClick={() => navigate('/projects')}
              className="text-sm text-indigo-600 hover:text-indigo-700 flex items-center gap-1"
            >
              查看全部 <ArrowRight className="w-4 h-4" />
            </button>
          </div>
          <div className="divide-y divide-gray-50">
            {projectState === 'ready' && projects.length > 0 ? projects.map((project) => (
              <div
                key={project.id}
                onClick={() => navigate(`/projects/${project.id}`)}
                className="flex items-center justify-between p-4 hover:bg-gray-50 cursor-pointer transition-colors"
              >
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-lg bg-indigo-100 flex items-center justify-center">
                    <span className="text-xs font-bold text-indigo-600">{project.key}</span>
                  </div>
                  <div>
                    <p className="text-sm font-medium text-gray-800">{project.name}</p>
                    <div className="flex items-center gap-1 text-xs text-gray-400 mt-0.5">
                      <Clock className="w-3 h-3" />
                      {project.updated_at}
                    </div>
                  </div>
                </div>
                <span className={`text-xs px-2 py-1 rounded-full ${statusColors[project.status || ''] || 'bg-gray-100 text-gray-600'}`}>
                  {project.status}
                </span>
              </div>
            )) : (
              <PanelMessage state={projectState} label="项目" />
            )}
          </div>
        </div>

        {/* Recent Requirements */}
        <div className="bg-white rounded-xl shadow-sm border border-gray-100">
          <div className="flex items-center justify-between p-5 border-b border-gray-100">
            <h3 className="font-semibold text-gray-800">最近需求</h3>
            <button
              onClick={() => navigate('/requirements')}
              className="text-sm text-indigo-600 hover:text-indigo-700 flex items-center gap-1"
            >
              查看全部 <ArrowRight className="w-4 h-4" />
            </button>
          </div>
          <div className="divide-y divide-gray-50">
            {requirementState === 'ready' && requirements.length > 0 ? requirements.map((req) => (
              <div key={req.id} className="flex items-center justify-between p-4 hover:bg-gray-50 cursor-pointer transition-colors">
                <div>
                  <p className="text-sm font-medium text-gray-800">{req.title}</p>
                  <div className="flex items-center gap-2 mt-1">
                    <span className="text-xs text-gray-400">{req.project_name}</span>
                    <span className={`text-xs font-medium ${priorityColors[req.priority || '']}`}>
                      {priorityLabels[req.priority || '']}
                    </span>
                  </div>
                </div>
                <span className={`text-xs px-2 py-1 rounded-full ${statusColors[req.status || ''] || 'bg-gray-100 text-gray-600'}`}>
                  {req.status}
                </span>
              </div>
            )) : (
              <PanelMessage state={requirementState} label="需求" />
            )}
          </div>
        </div>

        {/* Activity Timeline */}
        <div className="bg-white rounded-xl shadow-sm border border-gray-100">
          <div className="flex items-center justify-between p-5 border-b border-gray-100">
            <h3 className="font-semibold text-gray-800 flex items-center gap-2">
              <Activity className="w-4 h-4 text-indigo-500" />
              动态
            </h3>
          </div>
          <div className="divide-y divide-gray-50 max-h-80 overflow-auto">
            {activityState === 'ready' && activities.length > 0 ? activities.map((act) => (
              <div key={act.id} className="p-4">
                <div className="flex items-start gap-3">
                  <div className="w-7 h-7 rounded-full bg-indigo-100 flex items-center justify-center flex-shrink-0 mt-0.5">
                    <span className="text-xs font-bold text-indigo-600">
                      {(act.user_name || '?')[0]}
                    </span>
                  </div>
                  <div className="min-w-0">
                    <p className="text-sm text-gray-700">
                      <span className="font-medium">{act.user_name}</span>
                      {' '}{actionLabels[act.action] || act.action}{' '}
                      <span className="text-gray-400">{entityLabels[act.entity_type] || act.entity_type}</span>
                      {' '}
                      <span className="font-medium text-indigo-600 truncate">{act.entity_title}</span>
                    </p>
                    <p className="text-xs text-gray-400 mt-0.5">{formatTime(act.created_at)}</p>
                  </div>
                </div>
              </div>
            )) : (
              <PanelMessage state={activityState} label="动态" />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
