import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Bot, CheckCircle2, FileText, Network, Search, ShieldAlert, type LucideIcon } from 'lucide-react';
import { projectsApi, traceabilityApi } from '../api/client';

type Project = { id: string; name: string; key?: string };

type TraceRow = {
  requirement_id: string;
  title: string;
  type: string;
  status: string;
  priority: string;
  test_case_count: number;
  issue_count: number;
  test_result_count: number;
  failed_or_blocked_results: number;
  coverage_status: string;
};

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];

const mockRows: TraceRow[] = [
  {
    requirement_id: 'req-1',
    title: 'AI 辅助需求拆分',
    type: 'functional',
    status: 'verified',
    priority: 'high',
    test_case_count: 4,
    issue_count: 0,
    test_result_count: 6,
    failed_or_blocked_results: 0,
    coverage_status: 'covered',
  },
  {
    requirement_id: 'req-2',
    title: '发布说明 AI 生成',
    type: 'functional',
    status: 'in_progress',
    priority: 'medium',
    test_case_count: 2,
    issue_count: 1,
    test_result_count: 3,
    failed_or_blocked_results: 1,
    coverage_status: 'at_risk',
  },
  {
    requirement_id: 'req-3',
    title: '权限矩阵配置',
    type: 'constraint',
    status: 'draft',
    priority: 'critical',
    test_case_count: 0,
    issue_count: 0,
    test_result_count: 0,
    failed_or_blocked_results: 0,
    coverage_status: 'uncovered',
  },
];

const coverageMeta: Record<string, { label: string; icon: LucideIcon; className: string }> = {
  covered: { label: '已覆盖', icon: CheckCircle2, className: 'bg-green-100 text-green-700 border-green-200' },
  at_risk: { label: '有风险', icon: ShieldAlert, className: 'bg-red-100 text-red-700 border-red-200' },
  uncovered: { label: '未覆盖', icon: AlertTriangle, className: 'bg-amber-100 text-amber-700 border-amber-200' },
};

const labels: Record<string, string> = {
  functional: '功能',
  non_functional: '非功能',
  business: '业务',
  stakeholder: '干系人',
  constraint: '约束',
  draft: '草稿',
  approved: '已批准',
  in_progress: '进行中',
  verified: '已验证',
  critical: 'P0',
  high: 'P1',
  medium: 'P2',
  low: 'P3',
};

export default function Traceability() {
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(mockProjects[0].id);
  const [rows, setRows] = useState<TraceRow[]>(mockRows);
  const [query, setQuery] = useState('');
  const [analysis, setAnalysis] = useState('');
  const [loadingAnalysis, setLoadingAnalysis] = useState(false);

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

    const loadTraceability = async () => {
      try {
        const res = await traceabilityApi.requirements(selectedProjectId);
        setRows(res.data?.requirements || []);
      } catch {
        setRows(mockRows);
      }
    };
    loadTraceability();
  }, [selectedProjectId]);

  const filteredRows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return rows;
    return rows.filter((row) => row.title.toLowerCase().includes(needle));
  }, [query, rows]);

  const counts = useMemo(() => ({
    covered: rows.filter((row) => row.coverage_status === 'covered').length,
    atRisk: rows.filter((row) => row.coverage_status === 'at_risk').length,
    uncovered: rows.filter((row) => row.coverage_status === 'uncovered').length,
  }), [rows]);

  const handleGapAnalysis = async () => {
    if (!selectedProjectId) return;
    setLoadingAnalysis(true);
    setAnalysis('');
    try {
      const res = await traceabilityApi.aiGapAnalysis(selectedProjectId);
      setAnalysis(res.data?.analysis || '');
      if (res.data?.requirements) setRows(res.data.requirements);
    } catch {
      setAnalysis(`当前共有 ${rows.length} 条需求，其中 ${counts.uncovered} 条未覆盖测试，${counts.atRisk} 条存在 Issue 或失败测试。\n建议优先为 P0/P1 未覆盖需求补充测试用例，并将有风险需求纳入发布门禁检查。`);
    } finally {
      setLoadingAnalysis(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">追踪矩阵</h1>
          <p className="text-sm text-gray-500 mt-1">追踪需求到测试用例、Issue 和测试执行结果的覆盖关系</p>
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
            onClick={handleGapAnalysis}
            disabled={loadingAnalysis}
            className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 disabled:opacity-60 transition-colors text-sm font-medium"
          >
            <Bot className="w-4 h-4" />
            {loadingAnalysis ? '分析中...' : 'AI 缺口分析'}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><CheckCircle2 className="w-4 h-4 text-green-500" />已覆盖需求</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.covered}</div>
        </div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><ShieldAlert className="w-4 h-4 text-red-500" />风险需求</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.atRisk}</div>
        </div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><AlertTriangle className="w-4 h-4 text-amber-500" />未覆盖需求</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.uncovered}</div>
        </div>
      </div>

      <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
        <div className="flex items-center justify-between p-4 border-b border-gray-100">
          <div className="flex items-center gap-2">
            <Network className="w-4 h-4 text-indigo-500" />
            <h2 className="font-semibold text-gray-800">需求追踪</h2>
          </div>
          <div className="relative">
            <Search className="w-4 h-4 text-gray-400 absolute left-3 top-2.5" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="pl-9 pr-3 py-2 border border-gray-300 rounded-lg outline-none text-sm"
              placeholder="搜索需求"
            />
          </div>
        </div>
        <div className="overflow-auto">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500">
              <tr>
                <th className="text-left px-4 py-3 font-medium">需求</th>
                <th className="text-left px-4 py-3 font-medium">类型</th>
                <th className="text-left px-4 py-3 font-medium">状态</th>
                <th className="text-left px-4 py-3 font-medium">测试用例</th>
                <th className="text-left px-4 py-3 font-medium">Issue</th>
                <th className="text-left px-4 py-3 font-medium">失败/阻塞</th>
                <th className="text-left px-4 py-3 font-medium">覆盖状态</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {filteredRows.map((row) => {
                const meta = coverageMeta[row.coverage_status] || coverageMeta.uncovered;
                const Icon = meta.icon;
                return (
                  <tr key={row.requirement_id} className="hover:bg-gray-50">
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <FileText className="w-4 h-4 text-gray-400" />
                        <div>
                          <div className="font-medium text-gray-800">{row.title}</div>
                          <div className="text-xs text-gray-400">{labels[row.priority] || row.priority}</div>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-gray-600">{labels[row.type] || row.type}</td>
                    <td className="px-4 py-3 text-gray-600">{labels[row.status] || row.status}</td>
                    <td className="px-4 py-3 text-gray-800">{row.test_case_count}</td>
                    <td className="px-4 py-3 text-gray-800">{row.issue_count}</td>
                    <td className="px-4 py-3 text-gray-800">{row.failed_or_blocked_results}</td>
                    <td className="px-4 py-3">
                      <span className={`inline-flex items-center gap-1 text-xs px-2 py-1 rounded-full border ${meta.className}`}>
                        <Icon className="w-3 h-3" />
                        {meta.label}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
        <div className="flex items-center gap-2 p-4 border-b border-gray-100">
          <Bot className="w-4 h-4 text-indigo-500" />
          <h2 className="font-semibold text-gray-800">AI 缺口分析</h2>
        </div>
        <div className="p-4">
          <pre className="whitespace-pre-wrap text-sm text-gray-700 leading-6 bg-gray-50 rounded-lg border border-gray-100 p-4">
            {analysis || '点击 AI 缺口分析生成未覆盖需求、风险需求和发布前建议。'}
          </pre>
        </div>
      </div>
    </div>
  );
}
