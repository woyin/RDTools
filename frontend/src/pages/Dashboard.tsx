import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { FolderKanban, FileText, TestTube2, Zap, ArrowRight, Clock, Activity, Users, BookOpen, GitBranch, Plus, type LucideIcon } from 'lucide-react';
import { projectsApi, requirementsApi, activitiesApi } from '../api/client';
import { formatTime } from '../utils/format';

type Project = { id: number | string; name: string; key: string; status?: string; updated_at?: string };
type Requirement = { id: number | string; title: string; type?: string; status?: string; priority?: string; project_name?: string };
type Activity = { id: number | string; action: string; entity_type: string; entity_title: string; user_name: string; created_at: string };

const mockProjects: Project[] = [
  { id: 1, name: '智能客服系统', key: 'ICS', status: '进行中', updated_at: '2024-01-15' },
  { id: 2, name: '数据分析平台', key: 'DAP', status: '规划中', updated_at: '2024-01-14' },
  { id: 3, name: '移动办公APP', key: 'MOA', status: '进行中', updated_at: '2024-01-13' },
];

const mockRequirements: Requirement[] = [
  { id: 1, title: '用户登录功能优化', type: '功能需求', status: '进行中', priority: 'high', project_name: '智能客服系统' },
  { id: 2, title: '数据导出支持Excel格式', type: '功能需求', status: '评审中', priority: 'medium', project_name: '数据分析平台' },
  { id: 3, title: '系统响应时间小于2秒', type: '非功能需求', status: '已批准', priority: 'high', project_name: '智能客服系统' },
  { id: 4, title: '支持多租户架构', type: '约束', status: '草稿', priority: 'low', project_name: '移动办公APP' },
];

const mockActivities: Activity[] = [
  { id: 1, action: 'created', entity_type: 'requirement', entity_title: '用户登录功能优化', user_name: '张三', created_at: '2024-01-15T10:30:00' },
  { id: 2, action: 'updated', entity_type: 'sprint', entity_title: 'Sprint 5', user_name: '李四', created_at: '2024-01-15T09:15:00' },
  { id: 3, action: 'commented', entity_type: 'requirement', entity_title: '数据导出支持Excel格式', user_name: '王五', created_at: '2024-01-14T16:45:00' },
  { id: 4, action: 'status_changed', entity_type: 'test_case', entity_title: '登录接口压力测试', user_name: '赵六', created_at: '2024-01-14T14:20:00' },
  { id: 5, action: 'created', entity_type: 'wiki_page', entity_title: 'API接口文档', user_name: '张三', created_at: '2024-01-14T11:00:00' },
  { id: 6, action: 'updated', entity_type: 'requirement', entity_title: '系统响应时间小于2秒', user_name: '李四', created_at: '2024-01-13T17:30:00' },
];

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
  wiki_page: '文档',
  project: '项目',
  sprint_item: '任务',
};

export default function Dashboard() {
  const navigate = useNavigate();
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [requirements, setRequirements] = useState<Requirement[]>(mockRequirements);
  const [activities, setActivities] = useState<Activity[]>(mockActivities);
  const [stats] = useState({ projects: 12, requirements: 48, testCases: 156, sprints: 3 });

  useEffect(() => {
    const loadData = async () => {
      try {
        const projRes = await projectsApi.list();
        if (projRes.data?.length) setProjects(projRes.data.slice(0, 5));
      } catch { /* keep mock projects */ }
      try {
        const reqRes = await requirementsApi.list((localStorage.getItem('selectedProjectId') || undefined) as string);
        if (reqRes.data?.length) setRequirements(reqRes.data.slice(0, 5));
      } catch { /* keep mock requirements */ }
      try {
        const actRes = await activitiesApi.list(null as unknown as string, 10);
        if (actRes.data?.length) setActivities(actRes.data.slice(0, 8));
      } catch { /* keep mock activities */ }
    };
    loadData();
  }, []);

  const statCards: { label: string; value: number; icon: LucideIcon; color: string; bgColor: string }[] = [
    { label: '总项目数', value: stats.projects, icon: FolderKanban, color: 'bg-blue-500', bgColor: 'bg-blue-50' },
    { label: '活跃需求', value: stats.requirements, icon: FileText, color: 'bg-purple-500', bgColor: 'bg-purple-50' },
    { label: '待测用例', value: stats.testCases, icon: TestTube2, color: 'bg-orange-500', bgColor: 'bg-orange-50' },
    { label: '进行中迭代', value: stats.sprints, icon: Zap, color: 'bg-green-500', bgColor: 'bg-green-50' },
  ];

  const quickActions: { label: string; icon: LucideIcon; onClick: () => void; color: string }[] = [
    { label: '新建需求', icon: FileText, onClick: () => navigate('/requirements'), color: 'text-purple-600 bg-purple-50 hover:bg-purple-100' },
    { label: '写文档', icon: BookOpen, onClick: () => navigate('/wiki'), color: 'text-blue-600 bg-blue-50 hover:bg-blue-100' },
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
        <h3 className="font-semibold text-gray-800 mb-3">快捷操作</h3>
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
            {projects.map((project) => (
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
            ))}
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
            {requirements.map((req) => (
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
            ))}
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
            {activities.map((act) => (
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
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
