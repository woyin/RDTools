import { useState, useEffect } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { ArrowLeft, FileText, TestTube2, Zap, BarChart3, Calendar, Users, type LucideIcon } from 'lucide-react';
import { projectsApi, workItemsApi, testCasesApi, sprintsApi } from '../api/client';

type Project = {
  id: number | string;
  name: string;
  key: string;
  status: string;
  description?: string;
  created_at?: string;
  updated_at?: string;
  owner?: string;
};

type Requirement = { id: number | string; title: string; type: string; status: string; priority: string };
type TestCase = { id: number | string; title: string; type: string; status: string; requirement_title?: string };
type Sprint = { id: number | string; name: string; status: string; start_date?: string; end_date?: string; goal?: string };

const mockProject: Project = {
  id: 1, name: '智能客服系统', key: 'ICS', status: '进行中',
  description: '基于AI的智能客户服务系统，支持多渠道接入和自动回复。项目目标是提升客户满意度至95%以上，降低人工客服成本30%。',
  created_at: '2024-01-01', updated_at: '2024-01-15', owner: '张三',
};

const mockRequirements: Requirement[] = [
  { id: 1, title: '用户登录功能优化', type: '功能需求', status: '进行中', priority: 'high' },
  { id: 2, title: '智能路由分配', type: '功能需求', status: '已批准', priority: 'high' },
  { id: 3, title: '系统响应时间小于2秒', type: '非功能需求', status: '已批准', priority: 'medium' },
  { id: 4, title: '历史会话查询', type: '功能需求', status: '草稿', priority: 'low' },
];

const mockTestCases: TestCase[] = [
  { id: 1, title: '用户登录-正常流程', type: '功能测试', status: '通过', requirement_title: '用户登录功能优化' },
  { id: 2, title: '用户登录-密码错误', type: '功能测试', status: '通过', requirement_title: '用户登录功能优化' },
  { id: 3, title: '并发登录测试', type: '性能测试', status: '未执行', requirement_title: '系统响应时间小于2秒' },
];

const mockSprints: Sprint[] = [
  { id: 1, name: 'Sprint 1', status: '已完成', start_date: '2024-01-01', end_date: '2024-01-14', goal: '完成核心登录和路由功能' },
  { id: 2, name: 'Sprint 2', status: '进行中', start_date: '2024-01-15', end_date: '2024-01-28', goal: '实现智能分配和历史查询' },
];

const statusColors: Record<string, string> = {
  '进行中': 'bg-blue-100 text-blue-700',
  '已批准': 'bg-green-100 text-green-700',
  '草稿': 'bg-gray-100 text-gray-600',
  '评审中': 'bg-yellow-100 text-yellow-700',
  '已完成': 'bg-green-100 text-green-700',
  '通过': 'bg-green-100 text-green-700',
  '未执行': 'bg-gray-100 text-gray-600',
  '失败': 'bg-red-100 text-red-700',
};

const typeColors: Record<string, string> = {
  '功能需求': 'bg-green-100 text-green-700',
  '非功能需求': 'bg-orange-100 text-orange-700',
  '功能测试': 'bg-blue-100 text-blue-700',
  '性能测试': 'bg-purple-100 text-purple-700',
};

const tabs: { key: string; label: string; icon: LucideIcon }[] = [
  { key: 'overview', label: '概览', icon: BarChart3 },
  { key: 'requirements', label: '需求', icon: FileText },
  { key: 'tests', label: '测试', icon: TestTube2 },
  { key: 'sprints', label: '迭代', icon: Zap },
];

async function safeFetch(promise: Promise<{ data?: unknown }>): Promise<unknown> {
  try {
    const res = await promise;
    return res?.data ?? null;
  } catch {
    return null;
  }
}

export default function ProjectDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState('overview');
  const [project, setProject] = useState<Project>(mockProject);
  const [requirements, setRequirements] = useState<Requirement[]>(mockRequirements);
  const [testCases, setTestCases] = useState<TestCase[]>(mockTestCases);
  const [sprints, setSprints] = useState<Sprint[]>(mockSprints);

  useEffect(() => {
    const load = async () => {
      const [projectData, reqData, testData, sprintData] = await Promise.all([
        safeFetch(projectsApi.get(id as string)),
        safeFetch(workItemsApi.list({ project_id: id as string })),
        safeFetch(testCasesApi.list(id as string)),
        safeFetch(sprintsApi.list(id as string)),
      ]);
      if (projectData) setProject(projectData as Project);
      if ((reqData as { requirement_kind?: string | null }[] | null)?.length) {
        setRequirements(
          (reqData as unknown as (Requirement & { requirement_kind?: string | null })[]).filter(
            (item) => item.requirement_kind,
          ),
        );
      }
      if ((testData as TestCase[] | null)?.length) setTestCases(testData as TestCase[]);
      if ((sprintData as Sprint[] | null)?.length) setSprints(sprintData as Sprint[]);
    };
    load();
  }, [id]);

  return (
    <div>
      {/* Header */}
      <div className="flex items-center gap-4 mb-6">
        <button onClick={() => navigate('/projects')} className="p-2 hover:bg-gray-100 rounded-lg transition-colors">
          <ArrowLeft className="w-5 h-5 text-gray-600" />
        </button>
        <div className="flex-1">
          <div className="flex items-center gap-3">
            <h1 className="text-xl font-bold text-gray-800">{project.name}</h1>
            <span className="text-xs font-mono bg-gray-100 text-gray-500 px-2 py-0.5 rounded">{project.key}</span>
            <span className={`text-xs px-2 py-1 rounded-full ${statusColors[project.status] || 'bg-gray-100 text-gray-600'}`}>
              {project.status}
            </span>
          </div>
          <p className="text-sm text-gray-500 mt-1">{project.description}</p>
        </div>
      </div>

      {/* Tabs */}
      <div className="border-b border-gray-200 mb-6">
        <div className="flex gap-0">
          {tabs.map((tab) => (
            <button
              key={tab.key}
              onClick={() => setActiveTab(tab.key)}
              className={`flex items-center gap-2 px-4 py-3 text-sm font-medium border-b-2 transition-colors ${
                activeTab === tab.key
                  ? 'border-indigo-600 text-indigo-600'
                  : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
              }`}
            >
              <tab.icon className="w-4 h-4" />
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Tab Content */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          <div className="grid grid-cols-3 gap-4">
            <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 text-center">
              <FileText className="w-8 h-8 text-blue-500 mx-auto mb-2" />
              <p className="text-2xl font-bold text-gray-800">{requirements.length}</p>
              <p className="text-sm text-gray-500">需求数量</p>
            </div>
            <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 text-center">
              <TestTube2 className="w-8 h-8 text-orange-500 mx-auto mb-2" />
              <p className="text-2xl font-bold text-gray-800">{testCases.length}</p>
              <p className="text-sm text-gray-500">测试用例</p>
            </div>
            <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 text-center">
              <Zap className="w-8 h-8 text-green-500 mx-auto mb-2" />
              <p className="text-2xl font-bold text-gray-800">{sprints.length}</p>
              <p className="text-sm text-gray-500">迭代数量</p>
            </div>
          </div>
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
            <h3 className="font-semibold text-gray-800 mb-4">项目信息</h3>
            <div className="grid grid-cols-2 gap-4 text-sm">
              <div className="flex items-center gap-2"><Users className="w-4 h-4 text-gray-400" /><span className="text-gray-500">负责人:</span><span className="text-gray-800">{project.owner}</span></div>
              <div className="flex items-center gap-2"><Calendar className="w-4 h-4 text-gray-400" /><span className="text-gray-500">创建时间:</span><span className="text-gray-800">{project.created_at}</span></div>
              <div className="flex items-center gap-2"><Calendar className="w-4 h-4 text-gray-400" /><span className="text-gray-500">最后更新:</span><span className="text-gray-800">{project.updated_at}</span></div>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'requirements' && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-100">
          <table className="w-full">
            <thead>
              <tr className="border-b border-gray-100">
                <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">标题</th>
                <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">类型</th>
                <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">状态</th>
                <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">优先级</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-50">
              {requirements.map((req) => (
                <tr key={req.id} className="hover:bg-gray-50 cursor-pointer transition-colors">
                  <td className="p-4 text-sm font-medium text-gray-800">{req.title}</td>
                  <td className="p-4"><span className={`text-xs px-2 py-1 rounded-full ${typeColors[req.type] || 'bg-gray-100 text-gray-600'}`}>{req.type}</span></td>
                  <td className="p-4"><span className={`text-xs px-2 py-1 rounded-full ${statusColors[req.status] || 'bg-gray-100 text-gray-600'}`}>{req.status}</span></td>
                  <td className="p-4"><span className={`text-xs font-medium ${req.priority === 'high' ? 'text-red-500' : req.priority === 'medium' ? 'text-yellow-500' : 'text-green-500'}`}>{req.priority === 'high' ? '高' : req.priority === 'medium' ? '中' : '低'}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {activeTab === 'tests' && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-100">
          <table className="w-full">
            <thead>
              <tr className="border-b border-gray-100">
                <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">用例名称</th>
                <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">类型</th>
                <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">状态</th>
                <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">关联需求</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-50">
              {testCases.map((tc) => (
                <tr key={tc.id} className="hover:bg-gray-50 cursor-pointer transition-colors">
                  <td className="p-4 text-sm font-medium text-gray-800">{tc.title}</td>
                  <td className="p-4"><span className={`text-xs px-2 py-1 rounded-full ${typeColors[tc.type] || 'bg-gray-100 text-gray-600'}`}>{tc.type}</span></td>
                  <td className="p-4"><span className={`text-xs px-2 py-1 rounded-full ${statusColors[tc.status] || 'bg-gray-100 text-gray-600'}`}>{tc.status}</span></td>
                  <td className="p-4 text-sm text-gray-500">{tc.requirement_title}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {activeTab === 'sprints' && (
        <div className="space-y-4">
          {sprints.map((sprint) => (
            <div key={sprint.id} className="bg-white rounded-xl shadow-sm border border-gray-100 p-5">
              <div className="flex items-center justify-between mb-2">
                <h3 className="font-semibold text-gray-800">{sprint.name}</h3>
                <span className={`text-xs px-2 py-1 rounded-full ${statusColors[sprint.status] || 'bg-gray-100 text-gray-600'}`}>{sprint.status}</span>
              </div>
              <p className="text-sm text-gray-500 mb-3">{sprint.goal}</p>
              <div className="flex items-center gap-4 text-xs text-gray-400">
                <span className="flex items-center gap-1"><Calendar className="w-3 h-3" />{sprint.start_date} ~ {sprint.end_date}</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
