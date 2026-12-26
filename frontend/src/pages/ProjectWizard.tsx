import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Layers3,
  ListChecks,
  RefreshCw,
  Route,
  ShieldCheck,
  Sparkles,
  Workflow,
} from 'lucide-react';
import { projectTemplatesApi, projectsApi, portfoliosApi } from '../api/client';
import { describeApiError } from '../lib/apiError';

type ProjectTemplate = {
  id: string;
  name: string;
  description?: string | null;
  template_type?: string;
  is_system?: boolean;
};

type PreviewStage = {
  name?: string;
  description?: string;
  stage_type?: string;
  gate_role?: string | null;
  sort_order?: number;
  exit_criteria?: string;
  wip_limit?: number | null;
};

type PreviewStatus = { key?: string; name?: string; category?: string };
type PreviewColumn = { name?: string; status_key?: string; wip_limit?: number | null };

type TemplatePreview = {
  template_id: string;
  template_type?: string;
  workflow_statuses?: PreviewStatus[];
  kanban_columns?: PreviewColumn[];
  process?: { methodology?: string; stages?: PreviewStage[] };
  gate_policy?: Record<string, unknown>;
  role_permissions?: Array<{ role?: string; resource?: string; action?: string; allowed?: boolean }>;
};

type TemplateApplied = {
  workflow_statuses?: unknown[];
  kanban_columns?: unknown[];
  process_id?: string | null;
  stages?: unknown[];
  gate_policy?: Record<string, unknown>;
  role_permissions?: unknown[];
};

type CreatedProject = {
  id: string | number;
  name?: string;
  key?: string;
  template_applied?: TemplateApplied;
};

type WizardForm = { name: string; key: string; description: string; status: string; portfolio_id: string };

type PortfolioOption = { id: string; name: string };

const methodologyLabels: Record<string, string> = {
  waterfall: '瀑布',
  scrum: 'Scrum',
  kanban: 'Kanban',
  hybrid: '混合',
};

const gateRoleLabels: Record<string, string> = {
  owner: '仅拥有者',
  admin: '管理员及以上',
  member: '成员及以上',
  '': '不限',
};

const statusOptions = [
  { value: 'planning', label: '规划中' },
  { value: 'active', label: '进行中' },
  { value: 'completed', label: '已完成' },
  { value: 'archived', label: '已归档' },
];

const gateKeyLabels: Record<string, string> = {
  enabled_clauses: '启用的 DoD 条款',
  enforce_on_done: '完成时强制门禁',
  require_spec_gate_on_start: '开始时要求规格门禁',
  max_pending_reviews_warn: '待评审告警阈值',
  max_pending_reviews_crit: '待评审严重阈值',
  rework_rate_warn_pct: '返工率告警阈值(%)',
  rework_rate_crit_pct: '返工率严重阈值(%)',
};

const STEPS = [
  { id: 1, label: '选择模板' },
  { id: 2, label: '预览模板' },
  { id: 3, label: '填写信息' },
  { id: 4, label: '创建完成' },
];

function gateValue(value: unknown): string {
  if (Array.isArray(value)) return value.length ? value.join('、') : '（空）';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (value === null || value === undefined) return '（未设置）';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

function stepClass(step: number, id: number): string {
  if (step === id) return 'border-indigo-300 bg-indigo-50 text-indigo-700 font-medium';
  if (step > id) return 'border-green-200 bg-green-50 text-green-700';
  return 'border-gray-200 bg-white text-gray-400';
}

/** 项目初始化向导：选择项目模板 → 只读预览 → 带模板创建项目。 */
export default function ProjectWizard() {
  const navigate = useNavigate();
  const [step, setStep] = useState(1);
  const [templates, setTemplates] = useState<ProjectTemplate[]>([]);
  const [templatesLoading, setTemplatesLoading] = useState(true);
  const [templatesError, setTemplatesError] = useState('');
  const [templatesReload, setTemplatesReload] = useState(0);
  const [selectedTemplateId, setSelectedTemplateId] = useState('');
  const [preview, setPreview] = useState<TemplatePreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const [previewReload, setPreviewReload] = useState(0);
  const [form, setForm] = useState<WizardForm>({ name: '', key: '', description: '', status: 'active', portfolio_id: '' });
  const [portfolios, setPortfolios] = useState<PortfolioOption[]>([]);
  const [portfoliosError, setPortfoliosError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [created, setCreated] = useState<CreatedProject | null>(null);

  useEffect(() => {
    let active = true;
    setTemplatesLoading(true);
    setTemplatesError('');
    projectTemplatesApi.list(true)
      .then((res) => {
        if (active) setTemplates((res.data || []) as ProjectTemplate[]);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setTemplates([]);
        setTemplatesError('项目模板加载失败：' + describeApiError(error, '请检查网络后重试'));
      })
      .finally(() => {
        if (active) setTemplatesLoading(false);
      });
    return () => { active = false; };
  }, [templatesReload]);

  useEffect(() => {
    let active = true;
    portfoliosApi.list()
      .then((res) => {
        if (!active) return;
        setPortfolios((res.data || []) as PortfolioOption[]);
        setPortfoliosError('');
      })
      .catch((error: unknown) => {
        if (!active) return;
        setPortfolios([]);
        setPortfoliosError('组合列表加载失败：' + describeApiError(error, '仍可创建为不归属组合的项目'));
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!selectedTemplateId) {
      setPreview(null);
      return;
    }
    let active = true;
    setPreviewLoading(true);
    setPreviewError('');
    projectsApi.previewTemplate({ template_id: selectedTemplateId })
      .then((res) => {
        if (active) setPreview((res.data || null) as TemplatePreview | null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setPreview(null);
        setPreviewError('模板预览失败：' + describeApiError(error, '模板可能已停用，请重新选择'));
      })
      .finally(() => {
        if (active) setPreviewLoading(false);
      });
    return () => { active = false; };
  }, [selectedTemplateId, previewReload]);

  const selectedTemplate = templates.find((template) => template.id === selectedTemplateId) || null;

  const chooseTemplate = (templateId: string) => {
    setSelectedTemplateId(templateId);
    setPreview(null);
    setPreviewError('');
    setSubmitError('');
    setStep(2);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedTemplateId) {
      setSubmitError('请先选择项目模板');
      setStep(1);
      return;
    }
    setSubmitting(true);
    setSubmitError('');
    try {
      const payload: Record<string, unknown> = {
        name: form.name.trim(),
        key: form.key.trim(),
        description: form.description.trim(),
        status: form.status,
        template_id: selectedTemplateId,
      };
      if (form.portfolio_id) payload.portfolio_id = form.portfolio_id;
      const res = await projectsApi.create(payload);
      setCreated((res.data || null) as CreatedProject | null);
      setStep(4);
    } catch (error) {
      setSubmitError('创建项目失败：' + describeApiError(error, '请检查输入后重试'));
    } finally {
      setSubmitting(false);
    }
  };

  const restart = () => {
    setStep(1);
    setSelectedTemplateId('');
    setPreview(null);
    setPreviewError('');
    setForm({ name: '', key: '', description: '', status: 'active', portfolio_id: '' });
    setSubmitError('');
    setCreated(null);
  };

  return (
    <div className="space-y-6">
      <WizardHeader onBack={() => navigate('/projects')} />
      <StepIndicator step={step} />
      {step === 1 && (
        <TemplateStep
          templates={templates}
          loading={templatesLoading}
          error={templatesError}
          onRetry={() => setTemplatesReload((key) => key + 1)}
          onSelect={chooseTemplate}
        />
      )}
      {step === 2 && (
        <PreviewStep
          templateName={selectedTemplate?.name || '已选模板'}
          preview={preview}
          loading={previewLoading}
          error={previewError}
          onRetry={() => setPreviewReload((key) => key + 1)}
          onBack={() => setStep(1)}
          onNext={() => setStep(3)}
        />
      )}
      {step === 3 && (
        <FormStep
          form={form}
          setForm={setForm}
          templateName={selectedTemplate?.name || selectedTemplateId}
          portfolios={portfolios}
          portfoliosError={portfoliosError}
          submitting={submitting}
          error={submitError}
          onBack={() => setStep(2)}
          onSubmit={submit}
        />
      )}
      {step === 4 && (
        <DoneStep
          created={created}
          formName={form.name}
          onEnter={() => navigate(created?.id ? '/projects/' + created.id : '/projects')}
          onRestart={restart}
        />
      )}
    </div>
  );
}

function WizardHeader({ onBack }: { onBack: () => void }) {
  return (
    <div className="flex items-center justify-between">
      <div>
        <h1 className="text-xl font-bold text-gray-800">项目初始化向导</h1>
        <p className="text-sm text-gray-500 mt-1">选择项目模板并预览将创建的状态、看板列、流程阶段与门禁策略</p>
      </div>
      <button
        type="button"
        onClick={onBack}
        className="flex items-center gap-2 px-4 py-2.5 text-sm text-gray-700 border border-gray-300 rounded-lg hover:bg-gray-100 transition-colors"
      >
        <ArrowLeft className="w-4 h-4" />
        返回项目列表
      </button>
    </div>
  );
}

function StepIndicator({ step }: { step: number }) {
  return (
    <ol className="flex flex-wrap items-center gap-2 text-sm">
      {STEPS.map((item, index) => (
        <li key={item.id} className="flex items-center gap-2">
          <span className={'flex items-center gap-2 rounded-full px-3 py-1 border ' + stepClass(step, item.id)}>
            {step > item.id ? <CheckCircle2 className="w-3.5 h-3.5" /> : <span>{item.id}</span>}
            {item.label}
          </span>
          {index < STEPS.length - 1 && <span className="text-gray-300">→</span>}
        </li>
      ))}
    </ol>
  );
}

function TemplateStep({
  templates,
  loading,
  error,
  onRetry,
  onSelect,
}: {
  templates: ProjectTemplate[];
  loading: boolean;
  error: string;
  onRetry: () => void;
  onSelect: (id: string) => void;
}) {
  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5">
      <div className="flex items-center justify-between mb-4">
        <div>
          <h2 className="font-semibold text-gray-800">选择项目模板</h2>
          <p className="text-sm text-gray-500 mt-1">模板决定新项目的工作流状态、看板列、流程阶段与门禁策略</p>
        </div>
        <button type="button" onClick={onRetry} className="flex items-center gap-1.5 text-sm text-gray-600 hover:text-indigo-600">
          <RefreshCw className="w-4 h-4" />
          刷新
        </button>
      </div>

      {error && (
        <div role="alert" className="mb-4 flex items-center justify-between gap-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
          <span>{error}</span>
          <button type="button" onClick={onRetry} className="shrink-0 text-red-700 underline hover:text-red-900">重试</button>
        </div>
      )}

      {loading && <p className="text-sm text-gray-500">模板加载中...</p>}

      {!loading && !error && templates.length === 0 && (
        <div className="rounded-lg border border-dashed border-gray-300 p-8 text-center text-sm text-gray-500">
          暂无可用的项目模板，请先在「项目模板」中创建或启用模板
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {!loading && templates.map((template) => (
          <button
            key={template.id}
            type="button"
            onClick={() => onSelect(template.id)}
            className="text-left bg-white rounded-xl border border-gray-200 p-4 hover:border-indigo-300 hover:shadow-sm transition-all"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2 min-w-0">
                <Layers3 className="w-4 h-4 text-indigo-500 shrink-0" />
                <span className="font-semibold text-gray-800 truncate">{template.name}</span>
              </div>
              {template.is_system ? (
                <span className="text-xs px-2 py-0.5 rounded-full bg-gray-100 text-gray-500">系统模板</span>
              ) : null}
            </div>
            <p className="mt-2 text-sm text-gray-500 line-clamp-2">{template.description || '暂无模板说明'}</p>
            {template.template_type && (
              <span className="mt-3 inline-block text-xs px-2 py-0.5 rounded-full border border-indigo-200 bg-indigo-50 text-indigo-700">
                {template.template_type}
              </span>
            )}
          </button>
        ))}
      </div>
    </div>
  );
}

function PreviewStep({
  templateName,
  preview,
  loading,
  error,
  onRetry,
  onBack,
  onNext,
}: {
  templateName: string;
  preview: TemplatePreview | null;
  loading: boolean;
  error: string;
  onRetry: () => void;
  onBack: () => void;
  onNext: () => void;
}) {
  const blocked = !preview || loading || !!error;
  return (
    <div className="space-y-4">
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="font-semibold text-gray-800">模板预览：{templateName}</h2>
            <p className="text-sm text-gray-500 mt-1">只读预览，不会写入任何数据</p>
          </div>
          <button type="button" onClick={onRetry} className="flex items-center gap-1.5 text-sm text-gray-600 hover:text-indigo-600">
            <RefreshCw className="w-4 h-4" />
            重新预览
          </button>
        </div>
        {error && (
          <div role="alert" className="mt-4 flex items-center justify-between gap-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
            <span>{error}</span>
            <button type="button" onClick={onRetry} className="shrink-0 text-red-700 underline hover:text-red-900">重试</button>
          </div>
        )}
        {loading && <p className="mt-4 text-sm text-gray-500">模板预览加载中...</p>}
      </div>

      {!loading && preview && <PreviewSections preview={preview} />}

      <div className="flex justify-between">
        <button
          type="button"
          onClick={onBack}
          className="flex items-center gap-2 px-4 py-2 text-sm text-gray-700 border border-gray-300 rounded-lg hover:bg-gray-100"
        >
          <ArrowLeft className="w-4 h-4" />
          上一步
        </button>
        <button
          type="button"
          onClick={onNext}
          disabled={blocked}
          className="flex items-center gap-2 px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          下一步
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}

function PreviewSections({ preview }: { preview: TemplatePreview }) {
  const statuses = preview.workflow_statuses || [];
  const columns = preview.kanban_columns || [];
  const stages = preview.process?.stages || [];
  const gateEntries = Object.entries(preview.gate_policy || {});
  const roles = preview.role_permissions || [];
  const methodology = preview.process?.methodology || '';
  return (
    <>
      <PreviewCard icon={ListChecks} title="工作流状态" hint="创建项目后写入的状态流转">
        {statuses.length === 0 ? (
          <EmptyHint text="模板未配置工作流状态，将使用系统默认状态" />
        ) : (
          <div className="flex flex-wrap gap-2">
            {statuses.map((status, index) => (
              <span key={status.key || index} className="text-xs px-2 py-1 rounded-full bg-gray-100 text-gray-700">
                {status.name || status.key || '未命名状态'}
              </span>
            ))}
          </div>
        )}
      </PreviewCard>

      <PreviewCard icon={Layers3} title="看板列" hint="创建项目后生成的看板列">
        {columns.length === 0 ? (
          <EmptyHint text="模板未配置看板列，将使用系统默认看板" />
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {columns.map((column, index) => (
              <div key={column.name || index} className="rounded-lg border border-gray-200 bg-gray-50 p-3">
                <p className="text-sm font-medium text-gray-800">{column.name || '未命名列'}</p>
                <p className="mt-1 text-xs text-gray-500">
                  {column.wip_limit ? 'WIP 限制 ' + column.wip_limit : '不限制 WIP'}
                </p>
              </div>
            ))}
          </div>
        )}
      </PreviewCard>

      <PreviewCard
        icon={Workflow}
        title="研发流程"
        hint={'方法论：' + (methodologyLabels[methodology] || methodology || '未设置')}
      >
        {stages.length === 0 ? (
          <EmptyHint text="模板未配置流程阶段" />
        ) : (
          <div className="flex gap-3 overflow-x-auto pb-1">
            {stages.map((stage, index) => (
              <PreviewStageCard key={(stage.name || '') + index} stage={stage} index={index} />
            ))}
          </div>
        )}
      </PreviewCard>

      <PreviewCard icon={ShieldCheck} title="门禁策略" hint="创建项目后写入 DoD 门禁策略">
        {gateEntries.length === 0 ? (
          <EmptyHint text="模板未配置门禁策略，将沿用系统默认门禁" />
        ) : (
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-sm">
            {gateEntries.map(([key, value]) => (
              <div key={key} className="flex items-center justify-between gap-3 rounded-lg bg-gray-50 px-3 py-2">
                <dt className="text-gray-500">{gateKeyLabels[key] || key}</dt>
                <dd className="text-gray-800 font-medium text-right break-all">{gateValue(value)}</dd>
              </div>
            ))}
          </dl>
        )}
      </PreviewCard>

      <PreviewCard icon={Route} title="角色权限覆盖" hint="模板对新项目角色权限的覆盖项">
        {roles.length === 0 ? (
          <EmptyHint text="模板未覆盖角色权限，将沿用系统默认权限矩阵" />
        ) : (
          <RolePermissionsTable roles={roles} />
        )}
      </PreviewCard>
    </>
  );
}

function PreviewStageCard({ stage, index }: { stage: PreviewStage; index: number }) {
  return (
    <div className="w-52 shrink-0 rounded-lg border border-gray-200 bg-gray-50 p-3">
      <span className="text-xs text-gray-400">阶段 {index + 1}</span>
      <h3 className="mt-1 font-semibold text-gray-800">{stage.name || '未命名阶段'}</h3>
      {stage.description && <p className="mt-1 text-xs text-gray-500">{stage.description}</p>}
      <div className="mt-2 flex flex-wrap gap-1.5">
        {stage.gate_role && (
          <span className="text-xs px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
            门禁角色：{gateRoleLabels[stage.gate_role] || stage.gate_role}
          </span>
        )}
        {stage.wip_limit ? (
          <span className="text-xs px-2 py-0.5 rounded-full bg-white text-gray-500">WIP {stage.wip_limit}</span>
        ) : null}
      </div>
      {stage.exit_criteria && <p className="mt-2 text-xs text-gray-500">出口准则：{stage.exit_criteria}</p>}
    </div>
  );
}

function RolePermissionsTable({ roles }: { roles: NonNullable<TemplatePreview['role_permissions']> }) {
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="bg-gray-50 border-b border-gray-100">
          <th className="text-left px-3 py-2 text-xs font-medium text-gray-500">角色</th>
          <th className="text-left px-3 py-2 text-xs font-medium text-gray-500">资源</th>
          <th className="text-left px-3 py-2 text-xs font-medium text-gray-500">动作</th>
          <th className="text-left px-3 py-2 text-xs font-medium text-gray-500">允许</th>
        </tr>
      </thead>
      <tbody>
        {roles.map((entry, index) => (
          <tr key={(entry.role || '') + (entry.resource || '') + (entry.action || '') + index} className="border-b border-gray-50 last:border-0">
            <td className="px-3 py-2 text-gray-800">{entry.role || '-'}</td>
            <td className="px-3 py-2 text-gray-500">{entry.resource || '-'}</td>
            <td className="px-3 py-2 text-gray-500">{entry.action || '-'}</td>
            <td className="px-3 py-2">
              <span className={'text-xs px-2 py-0.5 rounded-full ' + (entry.allowed ? 'bg-green-100 text-green-700' : 'bg-gray-100 text-gray-500')}>
                {entry.allowed ? '允许' : '禁止'}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function FormStep({
  form,
  setForm,
  templateName,
  portfolios,
  portfoliosError,
  submitting,
  error,
  onBack,
  onSubmit,
}: {
  form: WizardForm;
  setForm: (next: WizardForm) => void;
  templateName: string;
  portfolios: PortfolioOption[];
  portfoliosError: string;
  submitting: boolean;
  error: string;
  onBack: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5 max-w-xl">
      <h2 className="font-semibold text-gray-800">填写项目信息</h2>
      <p className="text-sm text-gray-500 mt-1">
        将使用模板「{templateName}」创建项目及其状态、看板、流程与门禁
      </p>
      <form onSubmit={onSubmit} className="mt-4 space-y-4">
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="wizard-name">项目名称</label>
          <input
            id="wizard-name"
            type="text"
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            placeholder="请输入项目名称"
            className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
            required
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="wizard-key">
            项目标识 <span className="text-xs font-normal text-gray-400">（留空自动生成）</span>
          </label>
          <input
            id="wizard-key"
            type="text"
            value={form.key}
            onChange={(e) => setForm({ ...form, key: e.target.value.toUpperCase() })}
            placeholder="留空则按名称自动生成"
            className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="wizard-description">描述</label>
          <textarea
            id="wizard-description"
            value={form.description}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
            placeholder="请输入项目描述"
            rows={3}
            className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none resize-none"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="wizard-status">状态</label>
          <select
            id="wizard-status"
            value={form.status}
            onChange={(e) => setForm({ ...form, status: e.target.value })}
            className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none bg-white"
          >
            {statusOptions.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="wizard-portfolio">所属组合（可选）</label>
          <select
            id="wizard-portfolio"
            value={form.portfolio_id}
            onChange={(e) => setForm({ ...form, portfolio_id: e.target.value })}
            className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none bg-white"
          >
            <option value="">不属于任何组合</option>
            {portfolios.map((portfolio) => (
              <option key={portfolio.id} value={portfolio.id}>{portfolio.name}</option>
            ))}
          </select>
          {portfoliosError && <p className="mt-1 text-xs text-amber-700">{portfoliosError}</p>}
        </div>
        {error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
        <div className="flex justify-between pt-2">
          <button
            type="button"
            onClick={onBack}
            className="flex items-center gap-2 px-4 py-2 text-sm text-gray-700 border border-gray-300 rounded-lg hover:bg-gray-100"
          >
            <ArrowLeft className="w-4 h-4" />
            上一步
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="flex items-center gap-2 px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <Sparkles className="w-4 h-4" />
            {submitting ? '创建中...' : '创建项目'}
          </button>
        </div>
      </form>
    </div>
  );
}

function DoneStep({
  created,
  formName,
  onEnter,
  onRestart,
}: {
  created: CreatedProject | null;
  formName: string;
  onEnter: () => void;
  onRestart: () => void;
}) {
  const applied = created?.template_applied;
  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-6 max-w-2xl">
      <div className="flex items-center gap-2">
        <CheckCircle2 className="w-5 h-5 text-green-600" />
        <h2 className="text-lg font-semibold text-gray-800">项目已创建</h2>
      </div>
      <p className="mt-2 text-sm text-gray-500">{created?.name || formName} 已按模板创建。</p>
      <div className="mt-4 rounded-lg bg-gray-50 border border-gray-100 p-4 text-sm text-gray-700 space-y-1">
        {applied ? (
          <>
            <p>工作流状态：{applied.workflow_statuses?.length || 0} 个</p>
            <p>看板列：{applied.kanban_columns?.length || 0} 个</p>
            <p>流程阶段：{applied.stages?.length || 0} 个</p>
            <p>角色权限覆盖：{applied.role_permissions?.length || 0} 条</p>
          </>
        ) : (
          <p className="text-amber-700">服务端未返回 template_applied，请到项目详情确认模板是否已应用。</p>
        )}
      </div>
      <div className="mt-5 flex gap-3">
        <button type="button" onClick={onEnter} className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">
          进入项目
        </button>
        <button type="button" onClick={onRestart} className="px-4 py-2 text-sm text-gray-700 border border-gray-300 rounded-lg hover:bg-gray-100">
          再建一个
        </button>
      </div>
    </div>
  );
}

function EmptyHint({ text }: { text: string }) {
  return <p className="text-sm text-gray-400">{text}</p>;
}

function PreviewCard({
  icon: Icon,
  title,
  hint,
  children,
}: {
  icon: typeof Layers3;
  title: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <section className="bg-white rounded-xl border border-gray-100 shadow-sm p-5">
      <div className="flex items-center gap-2 mb-3">
        <Icon className="w-4 h-4 text-indigo-500" />
        <h2 className="font-semibold text-gray-800">{title}</h2>
        {hint && <span className="text-xs text-gray-400">{hint}</span>}
      </div>
      <div className="mt-3">{children}</div>
    </section>
  );
}
