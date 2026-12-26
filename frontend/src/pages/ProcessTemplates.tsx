import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  FileStack,
  Pencil,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  X,
} from 'lucide-react';
import { processTemplatesApi, portfoliosApi } from '../api/client';
import { describeApiError } from '../lib/apiError';

type Stage = {
  name: string;
  stage_type: string;
  description?: string;
  entry_criteria?: string;
  exit_criteria?: string;
  wip_limit?: number | null;
  sort_order?: number | null;
  gate_role?: string | null;
};

type GateConfig = {
  enabled_clauses?: string[];
  enforce_on_done?: boolean;
  require_spec_gate_on_start?: boolean;
  max_pending_reviews_warn?: number | null;
  max_pending_reviews_crit?: number | null;
  rework_rate_warn_pct?: number | null;
  rework_rate_crit_pct?: number | null;
};

type ProcessTemplate = {
  id: string;
  portfolio_id?: string | null;
  name: string;
  description?: string | null;
  methodology: string;
  stages?: Stage[];
  gate_config?: GateConfig | null;
  version?: number;
  is_system?: boolean;
  is_active?: boolean;
  updated_at?: string | null;
};

type StageForm = {
  name: string;
  stage_type: string;
  gate_role: string;
  wip_limit: string;
  sort_order: string;
  exit_criteria: string;
};

type TemplateForm = {
  name: string;
  description: string;
  methodology: string;
  portfolio_id: string;
  stages: StageForm[];
  enabled_clauses: string[];
  enforce_on_done: boolean;
  require_spec_gate_on_start: boolean;
  max_pending_reviews_warn: string;
  max_pending_reviews_crit: string;
  rework_rate_warn_pct: string;
  rework_rate_crit_pct: string;
};

const methodologyLabels: Record<string, string> = {
  waterfall: '瀑布',
  scrum: 'Scrum',
  kanban: 'Kanban',
  hybrid: '混合',
};

const stageTypeOptions = ['backlog', 'analysis', 'design', 'development', 'testing', 'release', 'operation', 'custom'];

const gateRoleOptions = [
  { value: '', label: '不限' },
  { value: 'owner', label: 'owner' },
  { value: 'admin', label: 'admin' },
  { value: 'member', label: 'member' },
];

const clauseOptions = [
  { value: 'independent_code_review', label: '独立代码评审' },
  { value: 'independent_seen_red_test', label: '独立见证红灯测试' },
  { value: 'contract_verified', label: '契约已验证' },
];

function emptyStage(): StageForm {
  return { name: '', stage_type: 'custom', gate_role: '', wip_limit: '', sort_order: '', exit_criteria: '' };
}

function emptyForm(): TemplateForm {
  return {
    name: '',
    description: '',
    methodology: 'scrum',
    portfolio_id: '',
    stages: [emptyStage()],
    enabled_clauses: [],
    enforce_on_done: true,
    require_spec_gate_on_start: false,
    max_pending_reviews_warn: '',
    max_pending_reviews_crit: '',
    rework_rate_warn_pct: '',
    rework_rate_crit_pct: '',
  };
}

function formFromTemplate(template: ProcessTemplate): TemplateForm {
  const gate = template.gate_config || {};
  const stages = (template.stages || []).map((stage) => ({
    name: stage.name || '',
    stage_type: stage.stage_type || 'custom',
    gate_role: stage.gate_role || '',
    wip_limit: stage.wip_limit === null || stage.wip_limit === undefined ? '' : String(stage.wip_limit),
    sort_order: stage.sort_order === null || stage.sort_order === undefined ? '' : String(stage.sort_order),
    exit_criteria: stage.exit_criteria || '',
  }));
  const numberText = (value: number | null | undefined) => (value === null || value === undefined ? '' : String(value));
  return {
    name: template.name || '',
    description: template.description || '',
    methodology: template.methodology || 'scrum',
    portfolio_id: template.portfolio_id || '',
    stages: stages.length ? stages : [emptyStage()],
    enabled_clauses: Array.isArray(gate.enabled_clauses) ? gate.enabled_clauses : [],
    enforce_on_done: gate.enforce_on_done !== false,
    require_spec_gate_on_start: gate.require_spec_gate_on_start === true,
    max_pending_reviews_warn: numberText(gate.max_pending_reviews_warn),
    max_pending_reviews_crit: numberText(gate.max_pending_reviews_crit),
    rework_rate_warn_pct: numberText(gate.rework_rate_warn_pct),
    rework_rate_crit_pct: numberText(gate.rework_rate_crit_pct),
  };
}

function optionalNumber(text: string): number | undefined {
  const trimmed = text.trim();
  if (!trimmed) return undefined;
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : undefined;
}

function buildPayload(form: TemplateForm) {
  const stages = form.stages
    .filter((stage) => stage.name.trim() !== '')
    .map((stage) => {
      const entry: Record<string, unknown> = { name: stage.name.trim(), stage_type: stage.stage_type || 'custom' };
      if (stage.gate_role) entry.gate_role = stage.gate_role;
      const wip = optionalNumber(stage.wip_limit);
      if (wip !== undefined) entry.wip_limit = wip;
      const order = optionalNumber(stage.sort_order);
      if (order !== undefined) entry.sort_order = order;
      if (stage.exit_criteria.trim()) entry.exit_criteria = stage.exit_criteria.trim();
      return entry;
    });

  const gate: Record<string, unknown> = {
    enabled_clauses: form.enabled_clauses,
    enforce_on_done: form.enforce_on_done,
    require_spec_gate_on_start: form.require_spec_gate_on_start,
  };
  const warn = optionalNumber(form.max_pending_reviews_warn);
  if (warn !== undefined) gate.max_pending_reviews_warn = warn;
  const crit = optionalNumber(form.max_pending_reviews_crit);
  if (crit !== undefined) gate.max_pending_reviews_crit = crit;
  const reworkWarn = optionalNumber(form.rework_rate_warn_pct);
  if (reworkWarn !== undefined) gate.rework_rate_warn_pct = reworkWarn;
  const reworkCrit = optionalNumber(form.rework_rate_crit_pct);
  if (reworkCrit !== undefined) gate.rework_rate_crit_pct = reworkCrit;

  return {
    name: form.name.trim(),
    description: form.description.trim(),
    methodology: form.methodology,
    // 后端以字段是否存在判断是否更新组合：null 表示清空为全局模板。
    portfolio_id: form.portfolio_id ? form.portfolio_id : null,
    stages,
    gate_config: gate,
  };
}

function writeError(error: unknown, fallback: string): string {
  const status = (error as { response?: { status?: number } })?.response?.status;
  if (status === 403) return describeApiError(error, '没有权限修改企业流程模板（仅平台管理员可写）');
  return describeApiError(error, fallback);
}

/** 企业流程模板管理：列表、创建、编辑、停用/启用与删除。 */
export default function ProcessTemplates() {
  const [templates, setTemplates] = useState<ProcessTemplate[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  const [activeOnly, setActiveOnly] = useState(false);
  const [actionError, setActionError] = useState('');
  const [actionNotice, setActionNotice] = useState('');
  const [editing, setEditing] = useState<ProcessTemplate | null>(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<TemplateForm>(emptyForm);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState('');
  const [portfolios, setPortfolios] = useState<Array<{ id: string; name: string }>>([]);
  const [portfoliosError, setPortfoliosError] = useState('');

  useEffect(() => {
    let active = true;
    portfoliosApi.list()
      .then((res) => {
        if (!active) return;
        setPortfolios((res.data || []) as Array<{ id: string; name: string }>);
        setPortfoliosError('');
      })
      .catch((err: unknown) => {
        if (!active) return;
        setPortfolios([]);
        setPortfoliosError('组合列表加载失败：' + writeError(err, '模板只能先创建为全局范围'));
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    processTemplatesApi.list({ active_only: activeOnly })
      .then((res) => {
        if (!active) return;
        setTemplates((res.data || []) as ProcessTemplate[]);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setTemplates([]);
        setError('企业流程模板加载失败：' + writeError(err, '请检查网络后重试'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [reloadKey, activeOnly]);

  const openCreate = () => {
    setCreating(true);
    setEditing(null);
    setForm(emptyForm());
    setFormError('');
  };

  const openEdit = (template: ProcessTemplate) => {
    setEditing(template);
    setCreating(false);
    setForm(formFromTemplate(template));
    setFormError('');
  };

  const closeForm = () => {
    setCreating(false);
    setEditing(null);
    setFormError('');
  };

  const submitForm = async (e: FormEvent) => {
    e.preventDefault();
    if (!form.name.trim()) {
      setFormError('模板名称不能为空');
      return;
    }
    if (form.stages.every((stage) => stage.name.trim() === '')) {
      setFormError('至少需要一个阶段');
      return;
    }
    setSaving(true);
    setFormError('');
    setActionError('');
    setActionNotice('');
    const payload = buildPayload(form);
    try {
      if (editing) {
        await processTemplatesApi.update(editing.id, payload);
        setActionNotice('模板已更新');
      } else {
        await processTemplatesApi.create(payload);
        setActionNotice('模板已创建');
      }
      closeForm();
      setReloadKey((key) => key + 1);
    } catch (err) {
      setFormError('保存失败：' + writeError(err, '请检查输入后重试'));
    } finally {
      setSaving(false);
    }
  };

  const toggleActive = useCallback(async (template: ProcessTemplate) => {
    setActionError('');
    setActionNotice('');
    try {
      await processTemplatesApi.update(template.id, { is_active: !template.is_active });
      setActionNotice(template.is_active ? '模板已停用' : '模板已启用');
      setReloadKey((key) => key + 1);
    } catch (err) {
      setActionError('停用/启用失败：' + writeError(err, '请稍后重试'));
    }
  }, []);

  const removeTemplate = useCallback(async (template: ProcessTemplate) => {
    if (!confirm('确定要删除模板「' + template.name + '」吗？已被项目流程引用的模板只能停用。')) return;
    setActionError('');
    setActionNotice('');
    try {
      await processTemplatesApi.delete(template.id);
      setActionNotice('模板已删除');
      setReloadKey((key) => key + 1);
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 409) {
        setActionError('删除失败：' + describeApiError(err, '系统模板不可删除；已被项目流程引用的模板请改用停用（is_active=false）'));
      } else {
        setActionError('删除失败：' + writeError(err, '请稍后重试'));
      }
    }
  }, []);

  const activeCount = useMemo(() => templates.filter((template) => template.is_active).length, [templates]);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">企业流程模板</h1>
          <p className="text-sm text-gray-500 mt-1">管理可复用的研发流程阶段、门禁角色与门禁策略配置</p>
        </div>
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => setReloadKey((key) => key + 1)}
            className="flex items-center gap-1.5 px-3 py-2 text-sm text-gray-700 border border-gray-300 rounded-lg hover:bg-gray-100"
          >
            <RefreshCw className="w-4 h-4" />
            刷新
          </button>
          <button
            type="button"
            onClick={openCreate}
            className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium"
          >
            <Plus className="w-4 h-4" />
            新建模板
          </button>
        </div>
      </div>

      <div className="flex items-center gap-4 text-sm text-gray-600">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={activeOnly}
            onChange={(e) => setActiveOnly(e.target.checked)}
          />
          仅显示启用中的模板
        </label>
        <span className="text-gray-400">共 {templates.length} 个模板，启用 {activeCount} 个</span>
      </div>

      {error && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
          <span>{error}</span>
          <button
            type="button"
            onClick={() => setReloadKey((key) => key + 1)}
            className="shrink-0 text-red-700 underline hover:text-red-900"
          >
            重试
          </button>
        </div>
      )}
      {actionError && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{actionError}</p>}
      {actionNotice && <p role="status" className="rounded-lg bg-green-50 px-3 py-2 text-sm text-green-700">{actionNotice}</p>}

      {loading ? (
        <p className="text-sm text-gray-500">模板加载中...</p>
      ) : !error && templates.length === 0 ? (
        <div className="bg-white rounded-lg border border-dashed border-gray-300 p-10 text-center text-sm text-gray-500">
          暂无企业流程模板，点击「新建模板」创建第一个模板
        </div>
      ) : (
        <div className="space-y-3">
          {templates.map((template) => (
            <article key={template.id} className="bg-white rounded-lg border border-gray-100 shadow-sm p-4">
              <div className="flex items-start justify-between gap-4">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <FileStack className="w-4 h-4 text-indigo-500" />
                    <h2 className="font-semibold text-gray-800">{template.name}</h2>
                    {template.is_system && (
                      <span className="text-xs px-2 py-0.5 rounded-full bg-gray-100 text-gray-500">系统模板（只读）</span>
                    )}
                    <span className={'text-xs px-2 py-0.5 rounded-full border ' + (
                      template.is_active
                        ? 'border-green-200 bg-green-50 text-green-700'
                        : 'border-gray-200 bg-gray-50 text-gray-500'
                    )}>
                      {template.is_active ? '启用中' : '已停用'}
                    </span>
                    <span className="text-xs px-2 py-0.5 rounded-full border border-indigo-200 bg-indigo-50 text-indigo-700">
                      {methodologyLabels[template.methodology] || template.methodology}
                    </span>
                    {template.portfolio_id && (
                      <span className="text-xs px-2 py-0.5 rounded-full border border-amber-200 bg-amber-50 text-amber-700">
                        组合：{portfolios.find((p) => p.id === template.portfolio_id)?.name || template.portfolio_id}
                      </span>
                    )}
                    <span className="text-xs text-gray-400">v{template.version ?? 1}</span>
                  </div>
                  <p className="mt-2 text-sm text-gray-500">{template.description || '暂无模板说明'}</p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {(template.stages || []).map((stage, index) => (
                      <span key={(stage.name || '') + index} className="text-xs px-2 py-1 rounded-full bg-gray-50 border border-gray-200 text-gray-600">
                        {index + 1}. {stage.name || '未命名'}
                        {stage.gate_role ? ' · 门禁 ' + stage.gate_role : ''}
                      </span>
                    ))}
                    {(template.stages || []).length === 0 && (
                      <span className="text-xs text-gray-400">未配置阶段</span>
                    )}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  {template.is_system ? (
                    <span className="text-xs text-gray-400">系统模板不可编辑或删除</span>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => openEdit(template)}
                        className="flex items-center gap-1 text-xs text-gray-600 hover:text-indigo-600 px-2 py-1 rounded hover:bg-indigo-50"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                        编辑
                      </button>
                      <button
                        type="button"
                        onClick={() => toggleActive(template)}
                        className="text-xs text-gray-600 hover:text-amber-600 px-2 py-1 rounded hover:bg-amber-50"
                      >
                        {template.is_active ? '停用' : '启用'}
                      </button>
                      <button
                        type="button"
                        onClick={() => removeTemplate(template)}
                        className="text-gray-400 hover:text-red-600 p-1 rounded hover:bg-red-50"
                        aria-label={'删除模板 ' + template.name}
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </>
                  )}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      {(creating || editing) && (
        <TemplateFormModal
          title={editing ? '编辑流程模板' : '新建流程模板'}
          form={form}
          setForm={setForm}
          saving={saving}
          error={formError}
          portfolios={portfolios}
          portfoliosError={portfoliosError}
          onClose={closeForm}
          onSubmit={submitForm}
        />
      )}
    </div>
  );
}

function TemplateFormModal({
  title,
  form,
  setForm,
  saving,
  error,
  portfolios,
  portfoliosError,
  onClose,
  onSubmit,
}: {
  title: string;
  form: TemplateForm;
  setForm: (next: TemplateForm) => void;
  saving: boolean;
  error: string;
  portfolios: Array<{ id: string; name: string }>;
  portfoliosError: string;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  const updateStage = (index: number, patch: Partial<StageForm>) => {
    const stages = form.stages.map((stage, i) => (i === index ? { ...stage, ...patch } : stage));
    setForm({ ...form, stages });
  };
  const toggleClause = (clause: string) => {
    const next = form.enabled_clauses.includes(clause)
      ? form.enabled_clauses.filter((item) => item !== clause)
      : [...form.enabled_clauses, clause];
    setForm({ ...form, enabled_clauses: next });
  };

  return (
    <div className="fixed inset-0 bg-black/50 flex items-start justify-center z-50 overflow-y-auto py-8">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-3xl mx-4 p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">{title}</h3>
          <button type="button" onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X className="w-5 h-5" />
          </button>
        </div>
        <form onSubmit={onSubmit} className="space-y-5">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="pt-name">模板名称</label>
              <input
                id="pt-name"
                type="text"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm"
                required
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="pt-methodology">方法论</label>
              <select
                id="pt-methodology"
                value={form.methodology}
                onChange={(e) => setForm({ ...form, methodology: e.target.value })}
                className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white"
              >
                {Object.entries(methodologyLabels).map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="pt-portfolio">所属组合（可选）</label>
            <select
              id="pt-portfolio"
              value={form.portfolio_id}
              onChange={(e) => setForm({ ...form, portfolio_id: e.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white"
            >
              <option value="">全局（不属于任何组合）</option>
              {portfolios.map((portfolio) => (
                <option key={portfolio.id} value={portfolio.id}>{portfolio.name}</option>
              ))}
            </select>
            {portfoliosError && <p className="mt-1 text-xs text-amber-700">{portfoliosError}</p>}
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="pt-description">模板说明</label>
            <textarea
              id="pt-description"
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              rows={2}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none"
            />
          </div>

          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-sm font-medium text-gray-700">流程阶段</span>
              <button
                type="button"
                onClick={() => setForm({ ...form, stages: [...form.stages, emptyStage()] })}
                className="flex items-center gap-1 text-xs text-indigo-600 hover:text-indigo-800"
              >
                <Plus className="w-3.5 h-3.5" />
                添加阶段
              </button>
            </div>
            <div className="space-y-3">
              {form.stages.map((stage, index) => (
                <div key={index} className="rounded-lg border border-gray-200 bg-gray-50 p-3">
                  <div className="grid grid-cols-1 md:grid-cols-5 gap-2">
                    <input
                      aria-label={'阶段 ' + (index + 1) + ' 名称'}
                      value={stage.name}
                      onChange={(e) => updateStage(index, { name: e.target.value })}
                      placeholder="阶段名称"
                      className="px-2 py-1.5 border border-gray-300 rounded-md text-sm md:col-span-2"
                    />
                    <select
                      aria-label={'阶段 ' + (index + 1) + ' 类型'}
                      value={stage.stage_type}
                      onChange={(e) => updateStage(index, { stage_type: e.target.value })}
                      className="px-2 py-1.5 border border-gray-300 rounded-md text-sm bg-white"
                    >
                      {stageTypeOptions.map((type) => (
                        <option key={type} value={type}>{type}</option>
                      ))}
                    </select>
                    <select
                      aria-label={'阶段 ' + (index + 1) + ' 门禁角色'}
                      value={stage.gate_role}
                      onChange={(e) => updateStage(index, { gate_role: e.target.value })}
                      className="px-2 py-1.5 border border-gray-300 rounded-md text-sm bg-white"
                    >
                      {gateRoleOptions.map((option) => (
                        <option key={option.value} value={option.value}>{option.label}</option>
                      ))}
                    </select>
                    <div className="flex gap-2">
                      <input
                        aria-label={'阶段 ' + (index + 1) + ' WIP 限制'}
                        type="number"
                        min={0}
                        value={stage.wip_limit}
                        onChange={(e) => updateStage(index, { wip_limit: e.target.value })}
                        placeholder="WIP"
                        className="w-full px-2 py-1.5 border border-gray-300 rounded-md text-sm"
                      />
                      <button
                        type="button"
                        onClick={() => setForm({ ...form, stages: form.stages.filter((_, i) => i !== index) })}
                        disabled={form.stages.length <= 1}
                        className="text-gray-400 hover:text-red-600 p-1 disabled:opacity-40"
                        aria-label={'删除阶段 ' + (index + 1)}
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  </div>
                  <input
                    aria-label={'阶段 ' + (index + 1) + ' 出口准则'}
                    value={stage.exit_criteria}
                    onChange={(e) => updateStage(index, { exit_criteria: e.target.value })}
                    placeholder="出口准则（可选）"
                    className="mt-2 w-full px-2 py-1.5 border border-gray-300 rounded-md text-sm"
                  />
                </div>
              ))}
            </div>
          </div>

          <div>
            <span className="block text-sm font-medium text-gray-700 mb-2">门禁策略</span>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 rounded-lg border border-gray-200 p-3">
              <div className="md:col-span-2">
                <span className="text-xs text-gray-500">启用的 DoD 条款</span>
                <div className="mt-1 flex flex-wrap gap-3">
                  {clauseOptions.map((clause) => (
                    <label key={clause.value} className="flex items-center gap-1.5 text-sm text-gray-700">
                      <input
                        type="checkbox"
                        checked={form.enabled_clauses.includes(clause.value)}
                        onChange={() => toggleClause(clause.value)}
                      />
                      {clause.label}
                    </label>
                  ))}
                </div>
              </div>
              <label className="flex items-center gap-2 text-sm text-gray-700">
                <input
                  type="checkbox"
                  checked={form.enforce_on_done}
                  onChange={(e) => setForm({ ...form, enforce_on_done: e.target.checked })}
                />
                完成时强制门禁
              </label>
              <label className="flex items-center gap-2 text-sm text-gray-700">
                <input
                  type="checkbox"
                  checked={form.require_spec_gate_on_start}
                  onChange={(e) => setForm({ ...form, require_spec_gate_on_start: e.target.checked })}
                />
                开始时要求规格门禁
              </label>
              {([
                ['max_pending_reviews_warn', '待评审告警阈值'],
                ['max_pending_reviews_crit', '待评审严重阈值'],
                ['rework_rate_warn_pct', '返工率告警阈值(%)'],
                ['rework_rate_crit_pct', '返工率严重阈值(%)'],
              ] as const).map(([key, label]) => (
                <div key={key}>
                  <label className="block text-xs text-gray-500 mb-1" htmlFor={'pt-' + key}>{label}</label>
                  <input
                    id={'pt-' + key}
                    type="number"
                    value={form[key]}
                    onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                    className="w-full px-2 py-1.5 border border-gray-300 rounded-md text-sm"
                  />
                </div>
              ))}
            </div>
          </div>

          {error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

          <div className="flex justify-end gap-3 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">
              取消
            </button>
            <button
              type="submit"
              disabled={saving}
              className="flex items-center gap-2 px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-50"
            >
              <Save className="w-4 h-4" />
              {saving ? '保存中...' : '保存'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
