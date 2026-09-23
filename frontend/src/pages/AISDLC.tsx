import { createElement, useEffect, useState, type ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  ArrowRight,
  Bot,
  CheckCircle2,
  Edit2,
  FileText,
  FlaskConical,
  GitBranch,
  Layers,
  Loader2,
  Map,
  Play,
  Rocket,
  Save,
  Sparkles,
  Target,
  XCircle,
  type LucideIcon,
} from 'lucide-react';
import { aiSdlcApi, projectsApi } from '../api/client';

interface Project {
  id: string;
  name: string;
  key?: string;
}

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

export interface SdlcRequirementItem {
  item_id: string;
  title: string;
  description: string;
  type: string;
  priority: string;
  parent_item_id?: string | null;
  business_value: string;
  value_outcome: string;
  value_metric: string;
  stakeholder: string;
  acceptance_criteria: string;
}

export interface SdlcTestCaseItem {
  item_id: string;
  title: string;
  description: string;
  steps: string;
  expected_result: string;
  priority: string;
  type: string;
  requirement_item_id: string;
}

export interface SdlcDraftState {
  draft_id: string;
  project_id: string;
  status: string;
  revision: number;
  generation_mode: string;
  raw_text: string;
  value_outcome: string;
  value_metric: string;
  stakeholder: string;
  business_value: string;
  requirements: SdlcRequirementItem[];
  test_cases: SdlcTestCaseItem[];
}

export interface SdlcAdoptResult {
  receipt_id?: string;
  created_work_item_ids: string[];
  created_requirement_ids: string[];
  created_test_case_ids: string[];
}

function ArtifactLink({ children, to, icon }: { children: ReactNode; to: string; icon: LucideIcon }) {
  return (
    <Link to={to} className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:text-indigo-800">
      {createElement(icon, { className: 'w-3.5 h-3.5' })}
      {children}
    </Link>
  );
}

function RequirementCard({
  req,
  index,
  isEditing,
  onUpdateTitle,
  onUpdateDescription,
}: {
  req: SdlcRequirementItem;
  index: number;
  isEditing: boolean;
  onUpdateTitle: (title: string) => void;
  onUpdateDescription: (desc: string) => void;
}) {
  return (
    <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm" data-testid={`requirement-card-${req.item_id}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1">
          <div className="flex items-center gap-2 text-xs text-gray-400">
            <span>Step {index + 1} ({req.item_id})</span>
            {req.parent_item_id ? (
              <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[10px] text-gray-600">
                父需求: {req.parent_item_id}
              </span>
            ) : (
              <span className="rounded bg-blue-50 px-1.5 py-0.5 text-[10px] text-blue-600">
                根业务目标
              </span>
            )}
          </div>
          {isEditing ? (
            <input
              type="text"
              value={req.title}
              onChange={(e) => onUpdateTitle(e.target.value)}
              className="mt-1 w-full rounded border border-gray-300 px-2 py-1 text-sm font-semibold text-gray-900"
              aria-label={`需求标题-${req.item_id}`}
            />
          ) : (
            <h3 className="mt-1 font-semibold text-gray-900">{req.title}</h3>
          )}
        </div>
        <span className={`shrink-0 rounded-full border px-2 py-1 text-[11px] font-medium ${typeColors[req.type] || 'bg-gray-100 text-gray-600 border-gray-200'}`}>
          {typeLabels[req.type] || req.type}
        </span>
      </div>

      {isEditing ? (
        <textarea
          value={req.description}
          onChange={(e) => onUpdateDescription(e.target.value)}
          rows={2}
          className="mt-2 w-full rounded border border-gray-300 px-2 py-1 text-sm text-gray-600"
          aria-label={`需求描述-${req.item_id}`}
        />
      ) : (
        <p className="mt-2 text-sm text-gray-600">{req.description}</p>
      )}

      <div className="mt-3 grid gap-2 text-xs text-gray-500">
        <div><span className="text-gray-400">业务价值：</span>{req.business_value}</div>
        <div><span className="text-gray-400">验收标准：</span>{req.acceptance_criteria}</div>
      </div>
    </div>
  );
}

function TestCaseCard({
  test,
  isEditing,
  onUpdateTitle,
}: {
  test: SdlcTestCaseItem;
  isEditing: boolean;
  onUpdateTitle: (title: string) => void;
}) {
  return (
    <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm" data-testid={`test-case-card-${test.item_id}`}>
      <div className="flex items-center justify-between gap-2">
        <div className="flex flex-1 items-center gap-2 font-semibold text-gray-900">
          <FlaskConical className="h-4 w-4 shrink-0 text-indigo-500" />
          {isEditing ? (
            <input
              type="text"
              value={test.title}
              onChange={(e) => onUpdateTitle(e.target.value)}
              className="w-full rounded border border-gray-300 px-2 py-1 text-sm font-semibold"
              aria-label={`测试用例标题-${test.item_id}`}
            />
          ) : (
            <span>{test.title}</span>
          )}
        </div>
        <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-600">
          关联: {test.requirement_item_id}
        </span>
      </div>
      <p className="mt-2 text-sm text-gray-600">{test.description}</p>
      <pre className="mt-3 whitespace-pre-wrap rounded-lg bg-gray-50 p-3 text-xs text-gray-600">{test.steps}</pre>
      <div className="mt-2 text-xs text-gray-500"><span className="text-gray-400">预期：</span>{test.expected_result}</div>
    </div>
  );
}

function CreatedArtifacts({
  draft,
  adoptResult,
}: {
  draft: SdlcDraftState | null;
  adoptResult: SdlcAdoptResult | null;
}) {
  if (!adoptResult && draft?.status !== 'accepted') return null;

  const firstReqId = adoptResult?.created_requirement_ids?.[0];
  const firstWorkItemId = adoptResult?.created_work_item_ids?.[0];
  const firstTestCaseId = adoptResult?.created_test_case_ids?.[0];

  return (
    <div className="rounded-xl border border-emerald-100 bg-emerald-50 p-4" data-testid="created-artifacts-banner">
      <div className="flex items-center gap-2 font-medium text-emerald-800">
        <CheckCircle2 className="h-4 w-4" /> 已正式采纳并写入项目
      </div>
      <div className="mt-3 flex flex-wrap gap-3">
        {firstReqId && (
          <ArtifactLink to={`/requirements?id=${firstReqId}`} icon={FileText}>
            查看正式需求 ({adoptResult?.created_requirement_ids.length ?? 0})
          </ArtifactLink>
        )}
        {firstWorkItemId && (
          <ArtifactLink to={`/work-items?id=${firstWorkItemId}`} icon={Layers}>
            查看事项 ({adoptResult?.created_work_item_ids.length ?? 0})
          </ArtifactLink>
        )}
        {firstTestCaseId && (
          <ArtifactLink to={`/test-cases?id=${firstTestCaseId}`} icon={FlaskConical}>
            查看用例 ({adoptResult?.created_test_case_ids.length ?? 0})
          </ArtifactLink>
        )}
        {draft?.value_outcome && (
          <ArtifactLink to={`/value-map?outcome=${encodeURIComponent(draft.value_outcome)}`} icon={Map}>
            查看价值地图
          </ArtifactLink>
        )}
      </div>
    </div>
  );
}

export default function AISDLC() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectsLoading, setProjectsLoading] = useState(true);
  const [selectedProjectId, setSelectedProjectId] = useState<string>('');
  const [rawText, setRawText] = useState(sampleGoal);
  const [draft, setDraft] = useState<SdlcDraftState | null>(null);
  const [adoptResult, setAdoptResult] = useState<SdlcAdoptResult | null>(null);
  const [isEditing, setIsEditing] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [adopting, setAdopting] = useState(false);
  const [error, setError] = useState('');
  const [successMessage, setSuccessMessage] = useState('');

  // Load real projects (no fake demo projects)
  useEffect(() => {
    let cancelled = false;
    const loadProjects = async () => {
      setProjectsLoading(true);
      try {
        const res = await projectsApi.list();
        if (!cancelled && res.data?.length) {
          setProjects(res.data);
          setSelectedProjectId((cur) => cur || res.data[0].id);
        }
      } catch {
        if (!cancelled) {
          setError('加载项目列表失败');
        }
      } finally {
        if (!cancelled) setProjectsLoading(false);
      }
    };
    loadProjects();
    return () => {
      cancelled = true;
    };
  }, []);

  // Restore draft from URL draft_id query parameter
  useEffect(() => {
    const draftIdFromUrl = searchParams.get('draft_id');
    if (!draftIdFromUrl) return;

    let cancelled = false;
    const restoreDraft = async () => {
      setLoading(true);
      setError('');
      try {
        const res = await aiSdlcApi.getDraft(draftIdFromUrl);
        if (!cancelled && res.data) {
          const d = res.data;
          setDraft(d);
          setSelectedProjectId(d.project_id);
          if (d.raw_text) setRawText(d.raw_text);
        }
      } catch (err) {
        if (!cancelled) {
          const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
          setError(typeof detail === 'string' ? detail : '恢复草稿失败');
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    restoreDraft();
    return () => {
      cancelled = true;
    };
  }, [searchParams]);

  const handleGenerate = async () => {
    if (!selectedProjectId || !rawText.trim()) return;
    setLoading(true);
    setError('');
    setSuccessMessage('');
    setAdoptResult(null);
    try {
      const res = await aiSdlcApi.createDraft({
        project_id: selectedProjectId,
        raw_text: rawText.trim(),
      });
      const createdDraft = res.data;
      setDraft(createdDraft);
      setSearchParams({ draft_id: createdDraft.draft_id });
      setSuccessMessage('SDLC 架构草稿已生成并持久化保存');
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      setError(typeof detail === 'string' ? detail : '生成 SDLC 计划草稿失败');
    } finally {
      setLoading(false);
    }
  };

  const handleSaveEdits = async () => {
    if (!draft) return;
    setSaving(true);
    setError('');
    setSuccessMessage('');
    try {
      const res = await aiSdlcApi.updateDraft(draft.draft_id, {
        expected_revision: draft.revision,
        requirements: draft.requirements,
        test_cases: draft.test_cases,
        value_outcome: draft.value_outcome,
        value_metric: draft.value_metric,
        stakeholder: draft.stakeholder,
        business_value: draft.business_value,
      });
      setDraft(res.data);
      setIsEditing(false);
      setSuccessMessage(`草稿修改已保存，当前版本: v${res.data.revision}`);
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      setError(typeof detail === 'string' ? detail : '保存草稿修改失败');
    } finally {
      setSaving(false);
    }
  };

  const handleAdopt = async () => {
    if (!draft) return;
    setAdopting(true);
    setError('');
    setSuccessMessage('');
    try {
      const res = await aiSdlcApi.adoptDraft(draft.draft_id, {
        decision: 'accept',
        expected_revision: draft.revision,
        note: '经前端审阅确认采纳',
      });
      setAdoptResult({
        receipt_id: res.data.receipt_id,
        created_work_item_ids: res.data.created_work_item_ids || [],
        created_requirement_ids: res.data.created_requirement_ids || [],
        created_test_case_ids: res.data.created_test_case_ids || [],
      });
      setDraft((prev) => (prev ? { ...prev, status: 'accepted' } : null));
      setSuccessMessage('计划已正式采纳，已成功创建对应需求、事项与测试用例');
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      setError(typeof detail === 'string' ? detail : '采纳 SDLC 计划失败');
    } finally {
      setAdopting(false);
    }
  };

  const updateRequirementTitle = (index: number, title: string) => {
    if (!draft) return;
    const reqs = [...draft.requirements];
    reqs[index] = { ...reqs[index], title };
    setDraft({ ...draft, requirements: reqs });
  };

  const updateRequirementDesc = (index: number, description: string) => {
    if (!draft) return;
    const reqs = [...draft.requirements];
    reqs[index] = { ...reqs[index], description };
    setDraft({ ...draft, requirements: reqs });
  };

  const updateTestCaseTitle = (index: number, title: string) => {
    if (!draft) return;
    const tcs = [...draft.test_cases];
    tcs[index] = { ...tcs[index], title };
    setDraft({ ...draft, test_cases: tcs });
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
              输入业务目标，生成 BA 需求树、价值目标、解决方案需求、过渡方案和测试用例；人工审阅并支持版本化编辑后采纳入库。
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
            {projectsLoading ? (
              <div className="flex items-center gap-2 py-2 text-sm text-gray-400">
                <Loader2 className="h-4 w-4 animate-spin" /> 加载项目中...
              </div>
            ) : projects.length === 0 ? (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-800">
                暂无可用的项目，请先创建项目
              </div>
            ) : (
              <select
                value={selectedProjectId || ''}
                onChange={(e) => setSelectedProjectId(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
                aria-label="选择项目"
              >
                {projects.map((project) => (
                  <option key={project.id} value={project.id}>{project.name}</option>
                ))}
              </select>
            )}
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">业务目标 / 原始需求</label>
            <textarea
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              rows={7}
              className="w-full resize-none rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
              placeholder="例如：提升企业客户续费率，减少客户成功团队的人工跟进成本"
              aria-label="业务目标或原始需求"
            />
          </div>

          {draft && (
            <div className="rounded-lg border border-indigo-100 bg-indigo-50/50 p-3 text-xs text-gray-600">
              <div className="flex items-center justify-between">
                <span className="font-medium text-indigo-900">草稿状态:</span>
                <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                  draft.status === 'accepted'
                    ? 'bg-emerald-100 text-emerald-800'
                    : draft.status === 'rejected'
                    ? 'bg-red-100 text-red-800'
                    : 'bg-amber-100 text-amber-800'
                }`}>
                  {draft.status === 'accepted' ? '已采纳' : draft.status === 'rejected' ? '已拒绝' : `待审阅 (v${draft.revision})`}
                </span>
              </div>
              <div className="mt-1 text-gray-500">
                生成模式：<span className="font-medium text-gray-700">确定性业务架构模板 (无需配置大模型)</span>
              </div>
            </div>
          )}

          {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">{error}</div>}
          {successMessage && <div className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{successMessage}</div>}

          <div className="flex flex-col gap-2">
            <button
              onClick={handleGenerate}
              disabled={loading || projectsLoading || projects.length === 0 || !rawText.trim()}
              className="flex w-full items-center justify-center gap-2 rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2.5 text-sm font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
            >
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Bot className="h-4 w-4" />}
              生成计划草稿
            </button>

            {draft && draft.status === 'pending' && (
              <div className="flex gap-2">
                {isEditing ? (
                  <button
                    onClick={handleSaveEdits}
                    disabled={saving}
                    className="flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                    保存修改
                  </button>
                ) : (
                  <button
                    onClick={() => setIsEditing(true)}
                    className="flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50"
                  >
                    <Edit2 className="h-4 w-4" />
                    编辑草稿
                  </button>
                )}

                <button
                  onClick={handleAdopt}
                  disabled={adopting || isEditing}
                  className="flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                >
                  {adopting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                  采纳并写入
                </button>
              </div>
            )}
          </div>

          <CreatedArtifacts draft={draft} adoptResult={adoptResult} />
        </section>

        <section className="space-y-5">
          {!draft ? (
            <div className="flex min-h-[420px] items-center justify-center rounded-xl border border-dashed border-gray-300 bg-white p-8 text-center">
              <div>
                <Rocket className="mx-auto h-10 w-10 text-gray-300" />
                <h2 className="mt-3 font-semibold text-gray-800">等待生成 SDLC 计划</h2>
                <p className="mt-1 text-sm text-gray-500">
                  计划会生成可版本化编辑的 BA 需求树、价值指标、测试建议及正式采纳入口。
                </p>
              </div>
            </div>
          ) : (
            <>
              <div className="grid gap-3 md:grid-cols-3">
                <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
                  <div className="text-xs text-gray-400">价值目标</div>
                  <div className="mt-1 font-semibold text-gray-900">{draft.value_outcome}</div>
                </div>
                <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
                  <div className="text-xs text-gray-400">衡量指标</div>
                  <div className="mt-1 font-semibold text-gray-900">{draft.value_metric}</div>
                </div>
                <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
                  <div className="text-xs text-gray-400">干系人</div>
                  <div className="mt-1 font-semibold text-gray-900">{draft.stakeholder}</div>
                </div>
              </div>

              <div>
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="flex items-center gap-2 font-semibold text-gray-900">
                    <GitBranch className="h-4 w-4 text-indigo-500" /> BA 需求树 ({draft.requirements.length})
                  </h2>
                  {isEditing && (
                    <span className="text-xs font-medium text-amber-600">
                      编辑模式：修改标题或描述后点击“保存修改”
                    </span>
                  )}
                </div>
                <div className="space-y-3">
                  {draft.requirements.map((req, index) => (
                    <RequirementCard
                      key={req.item_id || `${req.type}-${index}`}
                      req={req}
                      index={index}
                      isEditing={isEditing}
                      onUpdateTitle={(title) => updateRequirementTitle(index, title)}
                      onUpdateDescription={(desc) => updateRequirementDesc(index, desc)}
                    />
                  ))}
                </div>
              </div>

              <div>
                <h2 className="mb-3 flex items-center gap-2 font-semibold text-gray-900">
                  <FlaskConical className="h-4 w-4 text-purple-500" /> 推荐测试用例 ({draft.test_cases.length})
                </h2>
                <div className="grid gap-3 xl:grid-cols-2">
                  {draft.test_cases.map((test, index) => (
                    <TestCaseCard
                      key={test.item_id || `${test.title}-${index}`}
                      test={test}
                      isEditing={isEditing}
                      onUpdateTitle={(title) => updateTestCaseTitle(index, title)}
                    />
                  ))}
                </div>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
