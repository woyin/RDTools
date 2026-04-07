import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { FolderKanban, FileText, TestTube2, Zap, ArrowRight, Clock } from 'lucide-react';
import { projectsApi, requirementsApi } from '../api/client';

const mockProjects = [
  { id: 1, name: '智能客服系统', key: 'ICS', status: '进行中', updated_at: '2024-01-15' },
  { id: 2, name: '数据分析平台', key: 'DAP', status: '规划中', updated_at: '2024-01-14' },
  { id: 3, name: '移动办公APP', key: 'MOA', status: '进行中', updated_at: '2024-01-13' },
];

const mockRequirements = [
  { id: 1, title: '用户登录功能优化', type: '功能需求', status: '进行中', priority: 'high', project_name: '智能客服系统' },
  { id: 2, title: '数据导出支持Excel格式', type: '功能需求', status: '评审中', priority: 'medium', project_name: '数据分析平台' },
  { id: 3, title: '系统响应时间小于2秒', type: '非功能需求', status: '已批准', priority: 'high', project_name: '智能客服系统' },
  { id: 4, title: '支持多租户架构', type: '约束', status: '草稿', priority: 'low', project_name: '移动办公APP' },
];

const statusColors = {
  '进行中': 'bg-blue-100 text-blue-700',
  '规划中': 'bg-yellow-100 text-yellow-700',
  '已完成': 'bg-green-100 text-green-700',
  '草稿': 'bg-gray-100 text-gray-600',
  '评审中': 'bg-yellow-100 text-yellow-700',
  '已批准': 'bg-green-100 text-green-700',
};

const priorityLabels = { high: '高', medium: '中', low: '低' };
const priorityColors = { high: 'text-red-500', medium: 'text-yellow-500', low: 'text-green-500' };

export default function Dashboard() {
  const navigate = useNavigate();
  const [projects, setProjects] = useState(mockProjects);
  const [requirements, setRequirements] = useState(mockRequirements);
  const [stats, setStats] = useState({ projects: 12, requirements: 48, testCases: 156, sprints: 3 });

  useEffect(() => {
    const loadData = async () => {
      try {
        const projRes = await projectsApi.list();
        if (projRes.data?.length) setProjects(projRes.data.slice(0, 5));
      } catch {}
      try {
        const reqRes = await requirementsApi.list();
        if (reqRes.data?.length) setRequirements(reqRes.data.slice(0, 5));
      } catch {}
    };
    loadData();
  }, []);

  const statCards = [
    { label: '总项目数', value: stats.projects, icon: FolderKanban, color: 'bg-blue-500', bgColor: 'bg-blue-50' },
    { label: '活跃需求', value: stats.requirements, icon: FileText, color: 'bg-purple-500', bgColor: 'bg-purple-50' },
    { label: '待测用例', value: stats.testCases, icon: TestTube2, color: 'bg-orange-500', bgColor: 'bg-orange-50' },
    { label: '进行中迭代', value: stats.sprints, icon: Zap, color: 'bg-green-500', bgColor: 'bg-green-50' },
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

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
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
                <span className={`text-xs px-2 py-1 rounded-full ${statusColors[project.status] || 'bg-gray-100 text-gray-600'}`}>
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
                    <span className={`text-xs font-medium ${priorityColors[req.priority]}`}>
                      {priorityLabels[req.priority]}
                    </span>
                  </div>
                </div>
                <span className={`text-xs px-2 py-1 rounded-full ${statusColors[req.status] || 'bg-gray-100 text-gray-600'}`}>
                  {req.status}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
