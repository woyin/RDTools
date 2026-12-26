import { useState, useEffect } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowLeft, FileText, TestTube2, Zap, BarChart3, Calendar, Users, Settings, type LucideIcon } from 'lucide-react';
import { projectsApi, workItemsApi, testCasesApi, sprintsApi } from '../api/client';
import ProjectWorkload from '../features/projects/ProjectWorkload';
import ProjectTimeline from '../features/projects/ProjectTimeline';
import ProjectAISettings from '../features/projects/ProjectAISettings';
import StarterTemplatesCard from '../features/projects/StarterTemplatesCard';

type Project = {
  id: number | string;
  name: string;
  key: string;
  status: string;
  description?: string;
  created_at?: string;
  updated_at?: string;
  owner_id?: string;
};

type Requirement = { id: number | string; title: string; requirement_kind: string; status: string; priority: string };
type TestCase = { id: number | string; title: string; type: string; status: string; work_item_id?: string | null };
type Sprint = { id: number | string; name: string; status: string; start_date?: string; end_date?: string; goal?: string };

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
  { key: 'timeline', label: '时间线', icon: Calendar },
  { key: 'workload', label: '人员负荷', icon: Users },
  { key: 'ai-settings', label: 'AI 设置', icon: Settings },
];

function requestError(error: unknown): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response;
  if (typeof response?.data?.detail === 'string') return response.data.detail;
  if (response?.status === 403) return '没有权限查看此项目';
  if (response?.status) return `请求失败（HTTP ${response.status}）`;
  return error instanceof Error ? error.message : '网络请求失败';
}

/** 按路由与标签页展示项目数据，独立显示各分区加载错误。 */
export default function ProjectDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [activeTab, setActiveTab] = useState(() => searchParams.get('tab') || 'overview');
  const [project, setProject] = useState<Project | null>(null);
  const [requirements, setRequirements] = useState<Requirement[]>([]);
  const [testCases, setTestCases] = useState<TestCase[]>([]);
  const [sprints, setSprints] = useState<Sprint[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [sectionErrors, setSectionErrors] = useState<Record<string, string>>({});
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    const requestedTab = searchParams.get('tab');
    if (requestedTab && tabs.some((tab) => tab.key === requestedTab)) setActiveTab(requestedTab);
    else if (!requestedTab) setActiveTab('overview');
  }, [searchParams]);

  const selectTab = (tab: string) => {
    setActiveTab(tab);
    setSearchParams((current) => {
      const next = new URLSearchParams(current);
      if (tab === 'overview') next.delete('tab');
      else next.set('tab', tab);
      return next;
    }, { replace: true });
  };

  useEffect(() => {
    if (!id) {
      setLoadError('缺少项目编号');
      setLoading(false);
      return;
    }
    let active = true;
    setLoading(true);
    setLoadError('');
    setSectionErrors({});
    Promise.allSettled([
      projectsApi.get(id),
      workItemsApi.list({ project_id: id, limit: 200 }),
      testCasesApi.list(id),
      sprintsApi.list(id),
    ]).then(([projectResult, requirementsResult, testCasesResult, sprintsResult]) => {
      if (!active) return;
      if (projectResult.status === 'fulfilled') {
        setProject(projectResult.value.data as Project);
      } else {
        setProject(null);
        setLoadError(requestError(projectResult.reason));
      }
      if (requirementsResult.status === 'fulfilled') {
        setRequirements(((requirementsResult.value.data || []) as Requirement[]).filter((item) => item.requirement_kind));
      } else {
        setRequirements([]);
        setSectionErrors((current) => ({ ...current, requirements: requestError(requirementsResult.reason) }));
      }
      if (testCasesResult.status === 'fulfilled') setTestCases((testCasesResult.value.data || []) as TestCase[]);
      else {
        setTestCases([]);
        setSectionErrors((current) => ({ ...current, tests: requestError(testCasesResult.reason) }));
      }
      if (sprintsResult.status === 'fulfilled') setSprints((sprintsResult.value.data || []) as Sprint[]);
      else {
        setSprints([]);
        setSectionErrors((current) => ({ ...current, sprints: requestError(sprintsResult.reason) }));
      }
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [id, reloadKey]);

  if (loading) return <div role="status" className="p-8 text-center text-sm text-gray-500">正在加载项目…</div>;
  if (loadError || !project) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 p-6 text-sm text-red-700" role="alert">
        <p>无法加载项目：{loadError || '项目不存在或无权访问'}</p>
        <button type="button" onClick={() => setReloadKey((value) => value + 1)} className="mt-3 font-medium underline">重试</button>
      </div>
    );
  }

  const renderRequirements = () => (
    activeTab === 'requirements' && (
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
            {sectionErrors.requirements && <tr><td colSpan={4} className="p-4 text-sm text-red-600" role="alert">需求加载失败：{sectionErrors.requirements}</td></tr>}
            {!sectionErrors.requirements && requirements.length === 0 && <tr><td colSpan={4} className="p-8 text-center text-sm text-gray-500">该项目暂无需求事项</td></tr>}
            {requirements.map((req) => (
              <tr key={req.id} className="hover:bg-gray-50 cursor-pointer transition-colors">
                <td className="p-4 text-sm font-medium text-gray-800">{req.title}</td>
                <td className="p-4"><span className={`text-xs px-2 py-1 rounded-full ${typeColors[req.requirement_kind] || 'bg-gray-100 text-gray-600'}`}>{req.requirement_kind}</span></td>
                <td className="p-4"><span className={`text-xs px-2 py-1 rounded-full ${statusColors[req.status] || 'bg-gray-100 text-gray-600'}`}>{req.status}</span></td>
                <td className="p-4"><span className={`text-xs font-medium ${req.priority === 'high' ? 'text-red-500' : req.priority === 'medium' ? 'text-yellow-500' : 'text-green-500'}`}>{req.priority === 'high' ? '高' : req.priority === 'medium' ? '中' : '低'}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  );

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
              onClick={() => selectTab(tab.key)}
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
          <StarterTemplatesCard projectId={String(project.id)} />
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
              <div className="flex items-center gap-2"><Users className="w-4 h-4 text-gray-400" /><span className="text-gray-500">负责人编号:</span><span className="text-gray-800">{project.owner_id || '—'}</span></div>
              <div className="flex items-center gap-2"><Calendar className="w-4 h-4 text-gray-400" /><span className="text-gray-500">创建时间:</span><span className="text-gray-800">{project.created_at}</span></div>
              <div className="flex items-center gap-2"><Calendar className="w-4 h-4 text-gray-400" /><span className="text-gray-500">最后更新:</span><span className="text-gray-800">{project.updated_at}</span></div>
            </div>
          </div>
        </div>
      )}

      {renderRequirements()}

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
              {sectionErrors.tests && <tr><td colSpan={4} className="p-4 text-sm text-red-600" role="alert">测试用例加载失败：{sectionErrors.tests}</td></tr>}
              {!sectionErrors.tests && testCases.length === 0 && <tr><td colSpan={4} className="p-8 text-center text-sm text-gray-500">该项目暂无测试用例</td></tr>}
              {testCases.map((tc) => (
                <tr key={tc.id} className="hover:bg-gray-50 cursor-pointer transition-colors">
                  <td className="p-4 text-sm font-medium text-gray-800">{tc.title}</td>
                  <td className="p-4"><span className={`text-xs px-2 py-1 rounded-full ${typeColors[tc.type] || 'bg-gray-100 text-gray-600'}`}>{tc.type}</span></td>
                  <td className="p-4"><span className={`text-xs px-2 py-1 rounded-full ${statusColors[tc.status] || 'bg-gray-100 text-gray-600'}`}>{tc.status}</span></td>
                  <td className="p-4 text-sm text-gray-500">{tc.work_item_id || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {activeTab === 'sprints' && (
        <div className="space-y-4">
          {sectionErrors.sprints && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">迭代加载失败：{sectionErrors.sprints}</p>}
          {!sectionErrors.sprints && sprints.length === 0 && <p className="rounded-lg border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">该项目暂无迭代</p>}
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

      {activeTab === 'workload' && <ProjectWorkload projectId={String(project.id)} />}
      {activeTab === 'timeline' && <ProjectTimeline projectId={String(project.id)} />}
      {activeTab === 'ai-settings' && <ProjectAISettings projectId={String(project.id)} />}
    </div>
  );
}
