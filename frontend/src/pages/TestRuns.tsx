import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { AlertTriangle, Bot, CheckCircle2, Circle, Clock3, FlaskConical, Plus, X, type LucideIcon } from 'lucide-react';
import { projectsApi, testCasesApi, testRunsApi } from '../api/client';
import { Link, useSearchParams } from 'react-router-dom';
import { normalizeRun } from '../utils/normalize';

type Project = { id: string; name: string; key?: string };

type TestCaseItem = { id: string; title: string; priority: string; type: string };

type RunResult = {
  id: string;
  test_case_id: string;
  status: string;
  actual_result?: string;
  failure_analysis?: string;
  bug_work_item_id?: string | null;
};

type TestRun = {
  id: string;
  project_id: string | null;
  name: string;
  description?: string;
  status: string;
  ai_summary?: string;
  summary_draft_id?: string;
  summary_draft_revision?: number;
  summary?: string;
  results: RunResult[];
};

type RunForm = { name: string; description: string; selectedCaseIds: string[] };

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];

const mockTestCases: TestCaseItem[] = [
  { id: 'case-1', title: '发布说明生成', priority: 'high', type: 'functional' },
  { id: 'case-2', title: 'Issue AI 分诊', priority: 'medium', type: 'integration' },
  { id: 'case-3', title: '流程模板创建', priority: 'medium', type: 'functional' },
];

const mockRuns: TestRun[] = [
  {
    id: 'run-1',
    project_id: 'demo-project',
    name: 'v1.0 回归测试',
    description: '覆盖需求、Issue、测试和发布主流程。',
    status: 'in_progress',
    ai_summary: '',
    results: [
      { id: 'result-1', test_case_id: 'case-1', status: 'passed', actual_result: '生成成功' },
      { id: 'result-2', test_case_id: 'case-2', status: 'failed', actual_result: '接口返回超时', failure_analysis: '需要检查 AI provider 超时配置' },
      { id: 'result-3', test_case_id: 'case-3', status: 'not_run', actual_result: '' },
    ],
  },
];

type RunStatusMeta = { label: string; className: string };
const runStatusMeta: Record<string, RunStatusMeta> = {
  planned: { label: '计划中', className: 'bg-slate-100 text-slate-700 border-slate-200' },
  in_progress: { label: '执行中', className: 'bg-blue-100 text-blue-700 border-blue-200' },
  completed: { label: '已完成', className: 'bg-green-100 text-green-700 border-green-200' },
  blocked: { label: '阻塞', className: 'bg-red-100 text-red-700 border-red-200' },
  cancelled: { label: '已取消', className: 'bg-gray-100 text-gray-500 border-gray-200' },
};

type ResultMeta = { label: string; icon: LucideIcon; className: string };
const resultMeta: Record<string, ResultMeta> = {
  not_run: { label: '未执行', icon: Circle, className: 'bg-slate-100 text-slate-600' },
  passed: { label: '通过', icon: CheckCircle2, className: 'bg-green-100 text-green-700' },
  failed: { label: '失败', icon: AlertTriangle, className: 'bg-red-100 text-red-700' },
  blocked: { label: '阻塞', icon: AlertTriangle, className: 'bg-orange-100 text-orange-700' },
  skipped: { label: '跳过', icon: Clock3, className: 'bg-gray-100 text-gray-500' },
};

function computePassRate(selectedRun: TestRun | undefined, resultCounts: Record<string, number>) {
  const total = selectedRun?.results?.length || 0;
  if (!total) return 0;
  return Math.round((resultCounts.passed / total) * 100);
}

const emptyForm: RunForm = { name: '', description: '', selectedCaseIds: [] };

export default function TestRuns() {
  const [searchParams] = useSearchParams();
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  // Honor the global project context (sidebar switcher) so real runs load.
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(
    () => localStorage.getItem('selectedProjectId') || mockProjects[0].id,
  );
  const [testCases, setTestCases] = useState<TestCaseItem[]>(mockTestCases);
  const [runs, setRuns] = useState<TestRun[]>(mockRuns);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(mockRuns[0].id);
  const [showModal, setShowModal] = useState(false);
  const [summarizing, setSummarizing] = useState(false);
  const [adopting, setAdopting] = useState(false);
  const [form, setForm] = useState<RunForm>(emptyForm);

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

    const loadData = async () => {
      try {
        const [caseRes, runRes] = await Promise.all([
          testCasesApi.list(selectedProjectId),
          testRunsApi.list({ project_id: selectedProjectId }),
        ]);
        if (caseRes.data?.length) setTestCases(caseRes.data);
        if (runRes.data?.length) {
          const details = await Promise.all(runRes.data.map(async (run: TestRun) => {
            try {
              const detail = await testRunsApi.get(run.id);
              return normalizeRun(detail.data);
            } catch {
              return normalizeRun(run);
            }
          }));
          setRuns(details);
          const focusRun = searchParams.get('run_id');
          setSelectedRunId(
            focusRun && details.some((run: TestRun) => run.id === focusRun)
              ? focusRun
              : details[0].id,
          );
        } else {
          setRuns([]);
          setSelectedRunId(null);
        }
      } catch {
        setTestCases(mockTestCases);
        setRuns(mockRuns);
        setSelectedRunId(mockRuns[0].id);
      }
    };
    loadData();
  }, [selectedProjectId, searchParams]);

  const selectedRun = useMemo(
    () => runs.find((run) => run.id === selectedRunId) || runs[0],
    [runs, selectedRunId]
  );

  const caseById = useMemo(
    () => Object.fromEntries(testCases.map((testCase) => [testCase.id, testCase])) as Record<string, TestCaseItem>,
    [testCases]
  );

  const resultCounts = useMemo(() => {
    const initial = Object.keys(resultMeta).reduce<Record<string, number>>((acc, key) => ({ ...acc, [key]: 0 }), {});
    (selectedRun?.results || []).forEach((result) => {
      initial[result.status] = (initial[result.status] || 0) + 1;
    });
    return initial;
  }, [selectedRun]);

  const passRate = computePassRate(selectedRun, resultCounts);

  const toggleCase = (caseId: string) => {
    setForm((current) => ({
      ...current,
      selectedCaseIds: current.selectedCaseIds.includes(caseId)
        ? current.selectedCaseIds.filter((id) => id !== caseId)
        : [...current.selectedCaseIds, caseId],
    }));
  };

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    const payload = {
      project_id: selectedProjectId,
      name: form.name,
      description: form.description,
      results: form.selectedCaseIds.map((test_case_id) => ({ test_case_id })),
    };

    try {
      const res = await testRunsApi.create(payload);
      const created = normalizeRun(res.data);
      setRuns([created, ...runs]);
      setSelectedRunId(created.id);
    } catch {
      const created: TestRun = {
        ...payload,
        id: `run-${Date.now()}`,
        status: 'planned',
        ai_summary: '',
        results: payload.results.map((result, index) => ({
          ...result,
          id: `result-${Date.now()}-${index}`,
          status: 'not_run',
        })),
      };
      setRuns([created, ...runs]);
      setSelectedRunId(created.id);
    }

    setShowModal(false);
    setForm(emptyForm);
  };

  const updateLocalResult = (resultId: string, status: string) => {
    setRuns((current) => current.map((run) => (
      run.id === selectedRun?.id
        ? {
            ...run,
            status: status === 'not_run' ? run.status : 'in_progress',
            results: run.results.map((result) => (
              result.id === resultId ? { ...result, status } : result
            )),
          }
        : run
    )));
  };

  const handleSummarize = async () => {
    if (!selectedRun) return;
    setSummarizing(true);
    try {
      const res = await testRunsApi.summarize(selectedRun.id, {
        include_risks: true,
        include_recommendations: true,
      });
      const summary = res.data?.summary || '';
      const draftId = res.data?.draft_id;
      const revision = res.data?.revision;
      setRuns((current) => current.map((run) => (
        run.id === selectedRun.id
          ? {
              ...run,
              ai_summary: summary,
              summary_draft_id: draftId,
              summary_draft_revision: revision,
            }
          : run
      )));
    } catch {
      const summary = `测试运行 ${selectedRun.name} 当前通过率 ${passRate}%。\n失败用例 ${resultCounts.failed} 个，阻塞用例 ${resultCounts.blocked} 个。\n建议优先处理失败和阻塞项，补充回归验证后再进入发布审批。`;
      setRuns((current) => current.map((run) => (
        run.id === selectedRun.id ? { ...run, ai_summary: summary } : run
      )));
    } finally {
      setSummarizing(false);
    }
  };

  const handleAdoptSummary = async () => {
    if (!selectedRun?.ai_summary) return;
    setAdopting(true);
    try {
      await testRunsApi.adoptSummary(selectedRun.id, {
        summary: selectedRun.ai_summary,
        draft_id: selectedRun.summary_draft_id,
        expected_revision: selectedRun.summary_draft_revision,
      });
      setRuns((current) => current.map((run) => (
        run.id === selectedRun.id ? { ...run, summary: run.ai_summary } : run
      )));
    } catch { /* keep the draft visible for retry */ }
    setAdopting(false);
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">测试执行</h1>
          <p className="text-sm text-gray-500 mt-1">组织测试运行、记录执行结果，并生成 AI 质量摘要</p>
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
            onClick={() => setShowModal(true)}
            className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium"
          >
            <Plus className="w-4 h-4" />
            新建测试运行
          </button>
        </div>
      </div>

      <div className="grid grid-cols-[340px_1fr] gap-6">
        <div className="space-y-3">
          {runs.map((run) => (
            <RunListItem
              key={run.id}
              run={run}
              isActive={selectedRun?.id === run.id}
              onSelect={() => setSelectedRunId(run.id)}
            />
          ))}
        </div>

        <div className="space-y-6">
          {selectedRun ? (
            <>
              <RunStats passRate={passRate} resultCounts={resultCounts} />
              <RunResultsCard run={selectedRun} caseById={caseById} onUpdateResult={updateLocalResult} />
              <AiSummaryCard
                run={selectedRun}
                summarizing={summarizing}
                adopting={adopting}
                onSummarize={handleSummarize}
                onAdopt={handleAdoptSummary}
              />
            </>
          ) : (
            <div className="bg-white rounded-lg border border-dashed border-gray-300 p-10 text-center text-sm text-gray-500">
              选择或创建一个测试运行后查看详情
            </div>
          )}
        </div>
      </div>

      {showModal && (
        <CreateRunModal
          form={form}
          setForm={setForm}
          testCases={testCases}
          onToggleCase={toggleCase}
          onClose={() => setShowModal(false)}
          onSubmit={handleCreate}
        />
      )}
    </div>
  );
}

function RunListItem({ run, isActive, onSelect }: { run: TestRun; isActive: boolean; onSelect: () => void }) {
  const meta = runStatusMeta[run.status] || runStatusMeta.planned;
  const passed = run.results?.filter((result) => result.status === 'passed').length || 0;
  const total = run.results?.length || 0;
  const rate = total ? Math.round((passed / total) * 100) : 0;

  return (
    <button
      onClick={onSelect}
      className={`w-full text-left bg-white rounded-lg border p-4 shadow-sm hover:shadow-md transition-all ${
        isActive ? 'border-indigo-300 ring-2 ring-indigo-100' : 'border-gray-100'
      }`}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <FlaskConical className="w-4 h-4 text-indigo-500 shrink-0" />
          <span className="font-semibold text-gray-800 truncate">{run.name}</span>
        </div>
        <span className={`text-xs px-2 py-0.5 rounded-full border ${meta.className}`}>{meta.label}</span>
      </div>
      <p className="mt-3 text-sm text-gray-500 line-clamp-2">{run.description || '暂无说明'}</p>
      <div className="mt-4 flex items-center gap-3">
        <div className="flex-1 h-2 bg-gray-100 rounded-full overflow-hidden">
          <div className="h-full bg-green-500 rounded-full" style={{ width: `${rate}%` }} />
        </div>
        <span className="text-xs text-gray-400">{passed}/{total}</span>
      </div>
    </button>
  );
}

function RunStats({ passRate, resultCounts }: { passRate: number; resultCounts: Record<string, number> }) {
  return (
    <div className="grid grid-cols-4 gap-4">
      <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
        <div className="text-sm text-gray-500">通过率</div>
        <div className="mt-3 text-2xl font-bold text-gray-800">{passRate}%</div>
      </div>
      {Object.entries(resultMeta).slice(1, 4).map(([status, meta]) => {
        const Icon = meta.icon;
        return (
          <div key={status} className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
            <div className="flex items-center gap-2 text-sm text-gray-500">
              <Icon className="w-4 h-4" />
              {meta.label}
            </div>
            <div className="mt-3 text-2xl font-bold text-gray-800">{resultCounts[status] || 0}</div>
          </div>
        );
      })}
    </div>
  );
}

function RunResultsCard({ run, caseById, onUpdateResult }: {
  run: TestRun;
  caseById: Record<string, TestCaseItem>;
  onUpdateResult: (resultId: string, status: string) => void;
}) {
  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
      <div className="p-4 border-b border-gray-100">
        <h2 className="font-semibold text-gray-800">{run.name}</h2>
        <p className="text-sm text-gray-500 mt-1">{run.description || '暂无说明'}</p>
      </div>
      <div className="divide-y divide-gray-100">
        {(run.results || []).map((result) => {
          const testCase = caseById[result.test_case_id];
          const meta = resultMeta[result.status] || resultMeta.not_run;
          return (
            <div key={result.id} className="p-4 flex items-center justify-between gap-4">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className={`text-xs px-2 py-0.5 rounded ${meta.className}`}>{meta.label}</span>
                  <h3 className="text-sm font-medium text-gray-800 truncate">{testCase?.title || result.test_case_id}</h3>
                </div>
                {result.actual_result && <p className="mt-2 text-sm text-gray-500">{result.actual_result}</p>}
                {result.failure_analysis && <p className="mt-1 text-sm text-red-600">{result.failure_analysis}</p>}
                {result.status === 'failed' && result.bug_work_item_id && (
                  <Link
                    to={`/work-items?focus=${result.bug_work_item_id}`}
                    data-testid={`defect-link-${result.id}`}
                    className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:underline"
                  >
                    查看关联缺陷
                  </Link>
                )}
              </div>
              <select
                value={result.status}
                onChange={(e) => onUpdateResult(result.id, e.target.value)}
                className="shrink-0 px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none"
              >
                {Object.entries(resultMeta).map(([value, item]) => <option key={value} value={value}>{item.label}</option>)}
              </select>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function AiSummaryCard({ run, summarizing, adopting, onSummarize, onAdopt }: {
  run: TestRun;
  summarizing: boolean;
  adopting: boolean;
  onSummarize: () => void;
  onAdopt: () => void;
}) {
  const showDraftActions = run.ai_summary && run.ai_summary !== run.summary;
  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
      <div className="flex items-center justify-between p-4 border-b border-gray-100">
        <div className="flex items-center gap-2">
          <Bot className="w-4 h-4 text-indigo-500" />
          <h2 className="font-semibold text-gray-800">AI 质量摘要</h2>
        </div>
        <button
          onClick={onSummarize}
          disabled={summarizing}
          className="px-3 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-60"
        >
          {summarizing ? '生成中...' : '生成摘要'}
        </button>
      </div>
      <div className="p-4 space-y-3">
        <pre className="whitespace-pre-wrap text-sm text-gray-700 leading-6 bg-gray-50 rounded-lg border border-gray-100 p-4">
          {run.ai_summary || run.summary || '尚未生成质量摘要'}
        </pre>
        {showDraftActions && (
          <div className="flex items-center justify-between gap-3">
            <span className="text-xs text-amber-600 bg-amber-50 border border-amber-100 rounded-full px-2 py-0.5">AI 草稿，采纳后写入正式摘要</span>
            <button
              onClick={onAdopt}
              disabled={adopting}
              className="px-3 py-1.5 text-sm bg-green-600 text-white rounded-lg hover:bg-green-700 disabled:opacity-60"
            >
              {adopting ? '采纳中...' : '审阅通过，采纳摘要'}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

function CreateRunModal({ form, setForm, testCases, onToggleCase, onClose, onSubmit }: {
  form: RunForm;
  setForm: React.Dispatch<React.SetStateAction<RunForm>>;
  testCases: TestCaseItem[];
  onToggleCase: (caseId: string) => void;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-lg shadow-xl w-full max-w-2xl mx-4 p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">新建测试运行</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">运行名称</label>
            <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" required />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">说明</label>
            <textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} rows={3} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">选择测试用例</label>
            <div className="grid grid-cols-2 gap-2 max-h-56 overflow-auto">
              {testCases.map((testCase) => (
                <button
                  key={testCase.id}
                  type="button"
                  onClick={() => onToggleCase(testCase.id)}
                  className={`text-left rounded-lg border p-3 text-sm ${
                    form.selectedCaseIds.includes(testCase.id)
                      ? 'border-indigo-400 bg-indigo-50 text-indigo-700'
                      : 'border-gray-200 text-gray-700'
                  }`}
                >
                  <div className="font-medium">{testCase.title}</div>
                  <div className="mt-1 text-xs opacity-70">{testCase.type} · {testCase.priority}</div>
                </button>
              ))}
            </div>
          </div>
          <div className="flex justify-end gap-3 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
            <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">创建</button>
          </div>
        </form>
      </div>
    </div>
  );
}
