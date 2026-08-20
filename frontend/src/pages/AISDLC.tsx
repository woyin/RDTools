import { createElement, useEffect, useMemo, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  Bot,
  CheckCircle2,
  FileText,
  FlaskConical,
  GitBranch,
  Loader2,
  Map,
  Play,
  Rocket,
  Sparkles,
  Target,
  type LucideIcon,
} from 'lucide-react';
import { aiSdlcApi, projectsApi } from '../api/client';

interface Project {
  id: string;
  name: string;
  key?: string;
}

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];

const typeLabels: Record<string, string> = {
  business: '业务需求',
  stakeholder: '干系人需求',
  solution_functional: '解决方案需求-功能',
  solution_non_functional: '解决方案需求-非功能',
  transition: '过渡需求',
  constraint: '约束',
};

const typeColors: Record<string, string> = {
  business: 'bg-blue-100 text-blue-700 border-blue-200',
  stakeholder: 'bg-purple-100 text-purple-700 border-purple-200',
  solution_functional: 'bg-green-100 text-green-700 border-green-200',
  solution_non_functional: 'bg-emerald-100 text-emerald-700 border-emerald-200',
  transition: 'bg-cyan-100 text-cyan-700 border-cyan-200',
};

const sampleGoal = '提升企业客户续费率，减少客户成功团队的人工跟进成本';

interface Requirement {
  type: string;
  title: string;
  description: string;
  business_value: string;
  acceptance_criteria: string;
}

interface TestCase {
  title: string;
  description: string;
  steps: string;
  expected_result: string;
}

interface SdlcPlan {
  value_outcome: string;
  value_metric: string;
  stakeholder: string;
  requirements: Requirement[];
  test_cases: TestCase[];
  created?: boolean;
  created_requirement_ids?: string[];
  created_test_case_ids?: string[];
}

function ArtifactLink({ children, to, icon }: { children: ReactNode; to: string; icon: LucideIcon }) {
  return (
    <Link to={to} className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:text-indigo-800">
      {createElement(icon, { className: "w-3.5 h-3.5" })}
      {children}
    </Link>
  );
}

function RequirementCard({ req, index }: { req: Requirement; index: number }) {
  return (
    <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-xs text-gray-400">Step {index + 1}</div>
          <h3 className="mt-1 font-semibold text-gray-900">{req.title}</h3>
        </div>
        <span className={`shrink-0 rounded-full border px-2 py-1 text-[11px] font-medium ${typeColors[req.type] || 'bg-gray-100 text-gray-600 border-gray-200'}`}>
          {typeLabels[req.type] || req.type}
        </span>
      </div>
      <p className="mt-2 text-sm text-gray-600">{req.description}</p>
      <div className="mt-3 grid gap-2 text-xs text-gray-500">
        <div><span className="text-gray-400">业务价值：</span>{req.business_value}</div>
        <div><span className="text-gray-400">验收标准：</span>{req.acceptance_criteria}</div>
      </div>
    </div>
  );
}

function TestCaseCard({ test }: { test: TestCase }) {
  return (
    <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
      <div className="flex items-center gap-2 font-semibold text-gray-900">
        <FlaskConical className="w-4 h-4 text-indigo-500" />
        {test.title}
      </div>
      <p className="mt-2 text-sm text-gray-600">{test.description}</p>
      <pre className="mt-3 whitespace-pre-wrap rounded-lg bg-gray-50 p-3 text-xs text-gray-600">{test.steps}</pre>
      <div className="mt-2 text-xs text-gray-500"><span className="text-gray-400">预期：</span>{test.expected_result}</div>
    </div>
  );
}

function CreatedArtifacts({ plan }: { plan: SdlcPlan | null }) {
  if (!plan?.created) return null;
  const createdRequirementId = plan.created_requirement_ids?.[0];
  const createdTestCaseId = plan.created_test_case_ids?.[0];
  return (
    <div className="rounded-xl border border-emerald-100 bg-emerald-50 p-4">
      <div className="flex items-center gap-2 font-medium text-emerald-800"><CheckCircle2 className="h-4 w-4" /> 已写入项目</div>
      <div className="mt-3 flex flex-wrap gap-3">
        {createdRequirementId && <ArtifactLink to={`/requirements?id=${createdRequirementId}`} icon={FileText}>查看需求</ArtifactLink>}
        {createdTestCaseId && <ArtifactLink to={`/test-cases?id=${createdTestCaseId}`} icon={FlaskConical}>查看测试</ArtifactLink>}
        {plan.value_outcome && <ArtifactLink to={`/value-map?outcome=${encodeURIComponent(plan.value_outcome)}`} icon={Map}>查看价值地图</ArtifactLink>}
      </div>
    </div>
  );
}

function PlanPreview({ plan }: { plan: SdlcPlan | null }) {
  if (!plan) {
    return (
      <div className="flex min-h-[420px] items-center justify-center rounded-xl border border-dashed border-gray-300 bg-white p-8 text-center">
        <div>
          <Rocket className="mx-auto h-10 w-10 text-gray-300" />
          <h2 className="mt-3 font-semibold text-gray-800">等待生成 SDLC 计划</h2>
          <p className="mt-1 text-sm text-gray-500">计划会包含 BA 需求树、价值指标、测试建议和落库后的追踪入口。</p>
        </div>
      </div>
    );
  }

  return (
    <>
      <div className="grid gap-3 md:grid-cols-3">
        <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm"><div className="text-xs text-gray-400">价值目标</div><div className="mt-1 font-semibold text-gray-900">{plan.value_outcome}</div></div>
        <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm"><div className="text-xs text-gray-400">衡量指标</div><div className="mt-1 font-semibold text-gray-900">{plan.value_metric}</div></div>
        <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm"><div className="text-xs text-gray-400">干系人</div><div className="mt-1 font-semibold text-gray-900">{plan.stakeholder}</div></div>
      </div>

      <div>
        <h2 className="mb-3 flex items-center gap-2 font-semibold text-gray-900"><GitBranch className="h-4 w-4 text-indigo-500" /> BA 需求树</h2>
        <div className="space-y-3">
          {plan.requirements.map((req, index) => <RequirementCard key={`${req.type}-${index}`} req={req} index={index} />)}
        </div>
      </div>

      <div>
        <h2 className="mb-3 flex items-center gap-2 font-semibold text-gray-900"><FlaskConical className="h-4 w-4 text-purple-500" /> 推荐测试用例</h2>
        <div className="grid gap-3 xl:grid-cols-2">
          {plan.test_cases.map((test, index) => <TestCaseCard key={`${test.title}-${index}`} test={test} />)}
        </div>
      </div>
    </>
  );
}

export default function AISDLC() {
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState(mockProjects[0].id);
  const [rawText, setRawText] = useState(sampleGoal);
  const [plan, setPlan] = useState<SdlcPlan | null>(null);
  const [loading, setLoading] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const loadProjects = async () => {
      try {
        const res = await projectsApi.list();
        if (res.data?.length) {
          setProjects(res.data);
          setSelectedProjectId((current) => current === 'demo-project' ? res.data[0].id : current || res.data[0].id);
        }
      } catch {
        setProjects(mockProjects);
      }
    };
    loadProjects();
  }, []);

  const payload = useMemo(() => ({ project_id: selectedProjectId, raw_text: rawText }), [selectedProjectId, rawText]);

  const handlePreview = async () => {
    if (!selectedProjectId || !rawText.trim()) return;
    setLoading(true);
    setError('');
    try {
      const res = await aiSdlcApi.preview(payload);
      setPlan(res.data);
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      setError(typeof detail === 'string' ? detail : '生成 SDLC 计划失败');
    } finally {
      setLoading(false);
    }
  };

  const handleApply = async () => {
    if (!selectedProjectId || !rawText.trim()) return;
    setApplying(true);
    setError('');
    try {
      const res = await aiSdlcApi.apply(payload);
      setPlan(res.data);
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      setError(typeof detail === 'string' ? detail : '应用 SDLC 计划失败');
    } finally {
      setApplying(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-indigo-100 bg-gradient-to-br from-indigo-50 via-white to-cyan-50 p-6 shadow-sm">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <div className="mb-2 inline-flex items-center gap-2 rounded-full bg-white/80 px-3 py-1 text-xs font-medium text-indigo-700 ring-1 ring-indigo-100">
              <Sparkles className="h-3.5 w-3.5" /> AI SDLC Orchestrator
            </div>
            <h1 className="text-2xl font-bold text-gray-900">从业务目标到研发闭环</h1>
            <p className="mt-2 max-w-3xl text-sm text-gray-600">
              输入业务目标，生成 BA 需求树、价值目标、解决方案需求、过渡方案和测试用例；确认后写入需求、事项、测试和价值地图。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500">
            <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-1 ring-1 ring-gray-100"><Target className="h-3.5 w-3.5 text-indigo-500" /> BA</span>
            <ArrowRight className="h-3.5 w-3.5" />
            <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-1 ring-1 ring-gray-100"><FileText className="h-3.5 w-3.5 text-green-500" /> Spec</span>
            <ArrowRight className="h-3.5 w-3.5" />
            <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-1 ring-1 ring-gray-100"><FlaskConical className="h-3.5 w-3.5 text-purple-500" /> Test</span>
            <ArrowRight className="h-3.5 w-3.5" />
            <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-1 ring-1 ring-gray-100"><Map className="h-3.5 w-3.5 text-cyan-500" /> Value</span>
          </div>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[420px_1fr]">
        <section className="space-y-4 rounded-xl border border-gray-100 bg-white p-5 shadow-sm">
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">项目</label>
            <select value={selectedProjectId || ''} onChange={(e) => setSelectedProjectId(e.target.value)} className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500">
              {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">业务目标 / 原始需求</label>
            <textarea
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              rows={8}
              className="w-full resize-none rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
              placeholder="例如：提升企业客户续费率，减少客户成功团队的人工跟进成本"
            />
          </div>
          {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</div>}
          <div className="flex gap-2">
            <button onClick={handlePreview} disabled={loading || !rawText.trim()} className="flex flex-1 items-center justify-center gap-2 rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2.5 text-sm font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50">
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Bot className="h-4 w-4" />}
              生成计划
            </button>
            <button onClick={handleApply} disabled={applying || !rawText.trim()} className="flex flex-1 items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50">
              {applying ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
              应用到项目
            </button>
          </div>

          <CreatedArtifacts plan={plan} />
        </section>

        <section className="space-y-5">
          <PlanPreview plan={plan} />
        </section>
      </div>
    </div>
  );
}
