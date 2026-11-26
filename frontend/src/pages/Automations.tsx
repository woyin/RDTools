import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Play, Plus, ToggleLeft, ToggleRight, WandSparkles, X } from 'lucide-react';
import { automationsApi, projectsApi } from '../api/client';

type Project = { id: string; name: string; key?: string };

type AutomationRule = {
  id: string;
  project_id: string;
  name: string;
  description?: string;
  trigger: string;
  action: string;
  condition?: string;
  action_config?: string;
  is_active: boolean;
  created_by_id?: string | null;
};

type ProjectAISettings = {
  budget: {
    monthly_token_budget: number | null;
    monthly_budget_usd: string | null;
    warning_level: string;
  };
};

const triggerLabels: Record<string, string> = {
  status_changed: '状态变更',
  test_failed: '测试失败',
  approval_decided: '审批决策',
  release_ready: '发布就绪',
  manual: '手动触发',
  work_item_created: '事项创建',
  work_item_updated: '事项更新',
  weekly_schedule: '每周一 09:00（UTC）',
};

const actionLabels: Record<string, string> = {
  create_issue: '创建 Issue',
  create_approval: '创建审批',
  notify_owner: '通知负责人',
  generate_ai_summary: '生成 AI 摘要',
  update_status: '更新状态',
  generate_ai_draft: '生成 AI 审阅草稿',
};

type RuleForm = { name: string; description: string; trigger: string; action: string; condition: string; action_config: string };

type RunResult = {
  id?: string;
  status: string;
  result: string | null;
  draft_id?: string | null;
  error_code?: string | null;
  token_usage?: number | null;
  cost_usd?: string | null;
  usage_unknown?: boolean;
};

function messageFromError(error: unknown): string {
  const response = (error as { response?: { data?: { detail?: unknown } } })?.response;
  const detail = response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object' && 'message' in detail && typeof detail.message === 'string') return detail.message;
  return '自动化请求失败，请稍后重试。';
}

/** 管理当前项目的自动化规则和执行记录。 */
export default function Automations() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [rules, setRules] = useState<AutomationRule[]>([]);
  const [selectedRuleId, setSelectedRuleId] = useState<string | null>(null);
  const [showModal, setShowModal] = useState(false);
  const [simulating, setSimulating] = useState(false);
  const [lastRun, setLastRun] = useState<RunResult | null>(null);
  const [runs, setRuns] = useState<RunResult[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [projectAISettings, setProjectAISettings] = useState<ProjectAISettings | null>(null);
  const [enablePreviewRuleId, setEnablePreviewRuleId] = useState<string | null>(null);
  const [form, setForm] = useState<RuleForm>({
    name: '',
    description: '',
    trigger: 'status_changed',
    action: 'notify_owner',
    condition: '',
    action_config: '{"kind":"requirement_refinement"}',
  });

  useEffect(() => {
    const loadProjects = async () => {
      setLoading(true);
      setError('');
      try {
        const res = await projectsApi.list();
        const loadedProjects = Array.isArray(res.data) ? res.data : [];
        setProjects(loadedProjects);
        setSelectedProjectId((current) => current || loadedProjects[0]?.id || null);
      } catch (reason) {
        setError(messageFromError(reason));
      } finally {
        setLoading(false);
      }
    };
    loadProjects();
  }, []);

  useEffect(() => {
    if (!selectedProjectId) return;

    const loadRules = async () => {
      try {
        const res = await automationsApi.list(selectedProjectId);
        if (res.data?.length) {
          setRules(res.data);
          setSelectedRuleId(res.data[0].id);
        } else {
          setRules([]);
          setSelectedRuleId(null);
        }
      } catch {
        setRules([]);
        setSelectedRuleId(null);
        setError('自动化规则加载失败，请检查项目权限或稍后重试。');
      }
    };
    loadRules();
  }, [selectedProjectId]);

  useEffect(() => {
    if (!selectedProjectId) {
      setProjectAISettings(null);
      return;
    }
    projectsApi.aiSettings(selectedProjectId)
      .then((response) => setProjectAISettings(response.data as ProjectAISettings))
      .catch(() => setProjectAISettings(null));
  }, [selectedProjectId]);

  useEffect(() => {
    if (!selectedRuleId) {
      setRuns([]);
      return;
    }
    automationsApi.listRuns(selectedRuleId)
      .then((res) => setRuns(Array.isArray(res.data) ? res.data : []))
      .catch(() => setRuns([]));
  }, [selectedRuleId]);

  const selectedRule = useMemo(
    () => rules.find((rule) => rule.id === selectedRuleId) || rules[0],
    [rules, selectedRuleId]
  );

  const counts = useMemo(() => ({
    total: rules.length,
    active: rules.filter((rule) => rule.is_active).length,
    manual: rules.filter((rule) => rule.trigger === 'manual').length,
  }), [rules]);

  // 提交规则后刷新列表，显示服务端保存的配置。
  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedProjectId) return;
    setError('');
    const payload = { ...form, project_id: selectedProjectId, is_active: form.action !== 'generate_ai_draft' };
    try {
      const res = await automationsApi.create(payload);
      setRules([res.data, ...rules]);
      setSelectedRuleId(res.data.id);
      setShowModal(false);
      setForm({ name: '', description: '', trigger: 'status_changed', action: 'notify_owner', condition: '', action_config: '' });
    } catch (reason) {
      setError(messageFromError(reason));
    }
  };

  const setActive = async (rule: AutomationRule, is_active: boolean) => {
    setError('');
    try {
      const response = await automationsApi.update(rule.id, { is_active });
      setRules((current) => current.map((item) => item.id === rule.id ? response.data : item));
    } catch (reason) {
      setError(messageFromError(reason));
    }
  };

  const toggleActive = async (rule: AutomationRule) => {
    if (!rule.is_active && rule.action === 'generate_ai_draft') {
      setEnablePreviewRuleId(rule.id);
      return;
    }
    await setActive(rule, !rule.is_active);
  };

  const simulate = async () => {
    if (!selectedRule) return;
    setSimulating(true);
    setLastRun(null);
    try {
      const res = await automationsApi.simulate(selectedRule.id, {
        event_payload: null,
      });
      setLastRun(res.data);
    } catch (reason) {
      setError(messageFromError(reason));
    } finally {
      setSimulating(false);
    }
  };

  const cancelRun = async (run: RunResult) => {
    if (!run.id || !selectedRule) return;
    setError('');
    try {
      const response = await automationsApi.cancelRun(selectedRule.id, run.id);
      setRuns((current) => current.map((item) => item.id === run.id ? response.data : item));
    } catch (reason) {
      setError(messageFromError(reason));
    }
  };

  const retryRun = async (run: RunResult) => {
    if (!run.id || !selectedRule) return;
    setError('');
    try {
      const response = await automationsApi.retryRun(selectedRule.id, run.id);
      setRuns((current) => current.map((item) => item.id === run.id ? response.data : item));
    } catch (reason) {
      setError(messageFromError(reason));
    }
  };

  return (
    <div className="space-y-6">
      {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">自动化规则</h1>
          <p className="text-sm text-gray-500 mt-1">配置研发流程中的触发器和动作，减少重复操作</p>
        </div>
        <div className="flex items-center gap-3">
          <select
            aria-label="自动化项目"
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
            disabled={!selectedProjectId}
            className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium"
          >
            <Plus className="w-4 h-4" />
            新建规则
          </button>
        </div>
      </div>

      {loading && <p role="status" className="text-sm text-gray-500">正在加载自动化项目…</p>}
      {!loading && projects.length === 0 && <div className="rounded-lg border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">当前没有可管理的项目。</div>}

      <div className="grid grid-cols-3 gap-4">
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><WandSparkles className="w-4 h-4 text-indigo-500" />规则数</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.total}</div>
        </div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><ToggleRight className="w-4 h-4 text-green-500" />启用中</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.active}</div>
        </div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><Play className="w-4 h-4 text-amber-500" />手动触发</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.manual}</div>
        </div>
      </div>

      <div className="grid grid-cols-[380px_1fr] gap-6">
        <div className="space-y-3">
          {rules.map((rule) => (
            <RuleListItem
              key={rule.id}
              rule={rule}
              isActive={selectedRule?.id === rule.id}
              onSelect={() => { setSelectedRuleId(rule.id); setLastRun(null); }}
            />
          ))}
        </div>

        {selectedRule ? (
          <RuleDetail
            rule={selectedRule}
            simulating={simulating}
            lastRun={lastRun}
            onToggle={() => toggleActive(selectedRule)}
            onSimulate={simulate}
            runs={runs}
            onCancelRun={cancelRun}
            onRetryRun={retryRun}
            enablePreviewOpen={enablePreviewRuleId === selectedRule.id}
            onConfirmEnable={() => {
              void setActive(selectedRule, true);
              setEnablePreviewRuleId(null);
            }}
            onCancelEnablePreview={() => setEnablePreviewRuleId(null)}
            budgetSummary={projectAISettings ? (
              projectAISettings.budget.monthly_token_budget !== null
                ? `${projectAISettings.budget.monthly_token_budget.toLocaleString()} tokens / 月`
                : projectAISettings.budget.monthly_budget_usd !== null
                  ? `$${projectAISettings.budget.monthly_budget_usd} / 月`
                  : '未设月度上限'
            ) : '当前账号无法查看项目预算'}
          />
        ) : (
          <div className="p-10 text-center text-sm text-gray-500">当前项目暂无自动化规则。创建的 AI 规则默认停用，审阅后再启用。</div>
        )}
      </div>

      {showModal && (
        <CreateRuleModal form={form} setForm={setForm} onClose={() => setShowModal(false)} onSubmit={handleCreate} />
      )}
    </div>
  );
}

function RuleListItem({ rule, isActive, onSelect }: { rule: AutomationRule; isActive: boolean; onSelect: () => void }) {
  return (
    <button
      onClick={onSelect}
      className={`w-full text-left bg-white rounded-lg border p-4 shadow-sm hover:shadow-md transition-all ${
        isActive ? 'border-indigo-300 ring-2 ring-indigo-100' : 'border-gray-100'
      }`}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <WandSparkles className="w-4 h-4 text-indigo-500 shrink-0" />
          <span className="font-semibold text-gray-800 truncate">{rule.name}</span>
        </div>
        <span className={`text-xs px-2 py-0.5 rounded-full ${rule.is_active ? 'bg-green-100 text-green-700' : 'bg-gray-100 text-gray-500'}`}>
          {rule.is_active ? '启用' : '停用'}
        </span>
      </div>
      <p className="mt-3 text-sm text-gray-500 line-clamp-2">{rule.description || '暂无说明'}</p>
      <div className="mt-3 text-xs text-gray-400">{triggerLabels[rule.trigger]} → {actionLabels[rule.action]}</div>
    </button>
  );
}

function RuleDetail({ rule, simulating, lastRun, onToggle, onSimulate, runs, onCancelRun, onRetryRun, enablePreviewOpen, onConfirmEnable, onCancelEnablePreview, budgetSummary }: {
  rule: AutomationRule;
  simulating: boolean;
  lastRun: RunResult | null;
  onToggle: () => void;
  onSimulate: () => void;
  runs: RunResult[];
  onCancelRun: (run: RunResult) => void;
  onRetryRun: (run: RunResult) => void;
  enablePreviewOpen: boolean;
  onConfirmEnable: () => void;
  onCancelEnablePreview: () => void;
  budgetSummary: string;
}) {
  const active = rule.is_active;
  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
      <div className="p-5 border-b border-gray-100">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold text-gray-800">{rule.name}</h2>
            <p className="mt-2 text-sm text-gray-500">{rule.description || '暂无说明'}</p>
          </div>
          <button
            onClick={onToggle}
            className={`inline-flex items-center gap-2 px-3 py-2 rounded-lg text-sm ${
              active ? 'bg-green-50 text-green-700' : 'bg-gray-100 text-gray-500'
            }`}
          >
            {active ? <ToggleRight className="w-4 h-4" /> : <ToggleLeft className="w-4 h-4" />}
            {active ? '停用' : rule.action === 'generate_ai_draft' ? '预览并启用' : '启用'}
          </button>
        </div>
      </div>
      <div className="p-5 space-y-4">
        <div className="grid grid-cols-2 gap-4 text-sm">
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">触发器</div>
            <div className="mt-1 font-medium text-gray-700">{triggerLabels[rule.trigger]}</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">动作</div>
            <div className="mt-1 font-medium text-gray-700">{actionLabels[rule.action]}</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">条件</div>
            <div className="mt-1 font-medium text-gray-700">{rule.condition || '无'}</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">动作配置</div>
            <div className="mt-1 font-medium text-gray-700">{rule.action_config || '无'}</div>
          </div>
        </div>
        {rule.action === 'generate_ai_draft' ? (
          <p className="rounded-lg bg-indigo-50 p-3 text-sm text-indigo-800">
            AI 规则只生成待审阅草稿。事项事件按事项版本幂等；周报每周一 09:00 UTC 生成上一周草稿。审阅人为创建规则的用户；月度预算：{budgetSummary}，预算和功能开关会在模型调用前重新校验。
          </p>
        ) : (
          <button
            onClick={onSimulate}
            disabled={simulating}
            className="flex items-center gap-2 px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-60"
          >
            <Play className="w-4 h-4" />
            {simulating ? '生成预览…' : '预览动作（不执行）'}
          </button>
        )}
        {enablePreviewOpen && <div role="region" aria-label="启用前预览" className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
          <h3 className="font-semibold">启用前预览</h3>
          <p className="mt-2">触发器：{triggerLabels[rule.trigger]}。输入只包含当前项目内事项或上一周管理数据。输出进入持久待审阅草稿。</p>
          <p className="mt-1">审阅人：创建本规则的管理员。预算：{budgetSummary}；额度耗尽时后台运行失败且不会自动采纳。</p>
          <p className="mt-1">事项变更按规则版本、事项 ID 与事项版本去重；周报按规则版本和周窗口去重。停用或权限撤销后，后台会跳过尚未开始的调用。</p>
          <div className="mt-3 flex gap-2">
            <button type="button" onClick={onConfirmEnable} className="rounded bg-indigo-600 px-3 py-2 text-xs font-medium text-white">确认启用</button>
            <button type="button" onClick={onCancelEnablePreview} className="rounded border border-gray-300 px-3 py-2 text-xs">返回规则</button>
          </div>
        </div>}
        {lastRun && (
          <div className="rounded-lg border border-gray-100 bg-gray-50 p-4 text-sm text-gray-700">
            <div className="font-medium">预览状态：{lastRun.status}</div>
            <div className="mt-2">{lastRun.result || '—'}</div>
          </div>
        )}
        <div>
          <h3 className="font-medium text-gray-800">最近运行</h3>
          {runs.length ? <ul className="mt-2 divide-y divide-gray-100 rounded-lg border border-gray-100">
            {runs.map((run) => <li key={run.id} className="flex items-center justify-between gap-3 p-3 text-sm">
              <div>
                <div className="font-medium text-gray-700">{run.status} {run.error_code ? `· ${run.error_code}` : ''}</div>
                <div className="text-gray-500">{run.result || '—'}</div>
                {run.draft_id && <div className="text-xs text-indigo-600">待审阅草稿：{run.draft_id}</div>}
                {(run.token_usage !== undefined || run.cost_usd !== undefined || run.usage_unknown) && <div className="text-xs text-gray-400">用量：{run.token_usage?.toLocaleString() ?? (run.usage_unknown ? '未知' : '—')} tokens · 费用：{run.cost_usd === null || run.usage_unknown ? '未知' : run.cost_usd ? `$${run.cost_usd}` : '—'}</div>}
              </div>
              {(run.status === 'pending' || run.status === 'running') && <button type="button" onClick={() => onCancelRun(run)} className="shrink-0 rounded border border-gray-300 px-2 py-1 text-xs text-gray-700 hover:bg-gray-50">取消运行</button>}
              {run.status === 'failed' && <button type="button" onClick={() => onRetryRun(run)} className="shrink-0 rounded border border-gray-300 px-2 py-1 text-xs text-gray-700 hover:bg-gray-50">重试</button>}
            </li>)}
          </ul> : <p className="mt-2 text-sm text-gray-500">暂无运行记录。</p>}
        </div>
      </div>
    </div>
  );
}

function CreateRuleModal({ form, setForm, onClose, onSubmit }: {
  form: RuleForm;
  setForm: React.Dispatch<React.SetStateAction<RuleForm>>;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-lg shadow-xl w-full max-w-xl mx-4 p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">新建自动化规则</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label htmlFor="automation-rule-name" className="block text-sm font-medium text-gray-700 mb-1">名称</label>
            <input id="automation-rule-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" required />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label htmlFor="automation-rule-trigger" className="block text-sm font-medium text-gray-700 mb-1">触发器</label>
              <select id="automation-rule-trigger" value={form.trigger} onChange={(e) => {
                const trigger = e.target.value;
                const aiTrigger = ['work_item_created', 'work_item_updated', 'weekly_schedule'].includes(trigger);
                const kind = trigger === 'weekly_schedule' ? 'weekly_report' : 'requirement_refinement';
                setForm((current) => ({
                  ...current,
                  trigger,
                  ...(aiTrigger
                    ? { action: 'generate_ai_draft', action_config: JSON.stringify({ kind }) }
                    : current.action === 'generate_ai_draft'
                      ? { action: 'notify_owner', action_config: '' }
                      : {}),
                }));
              }} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white">
                {Object.entries(triggerLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="automation-rule-action" className="block text-sm font-medium text-gray-700 mb-1">动作</label>
              <select id="automation-rule-action" value={form.action} onChange={(e) => {
                const action = e.target.value;
                setForm((current) => ({
                  ...current,
                  action,
                  ...(action === 'generate_ai_draft' ? {
                    trigger: current.trigger === 'weekly_schedule' ? current.trigger : 'work_item_updated',
                    action_config: JSON.stringify({ kind: current.trigger === 'weekly_schedule' ? 'weekly_report' : 'requirement_refinement' }),
                  } : {}),
                }));
              }} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white">
                {Object.entries(actionLabels)
                  .filter(([value]) => form.action === 'generate_ai_draft'
                    ? value === 'generate_ai_draft'
                    : value !== 'generate_ai_draft')
                  .map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </div>
          </div>
          <div>
            <label htmlFor="automation-rule-description" className="block text-sm font-medium text-gray-700 mb-1">说明</label>
            <textarea id="automation-rule-description" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} rows={2} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" />
          </div>
          <div>
            <label htmlFor="automation-rule-condition" className="block text-sm font-medium text-gray-700 mb-1">条件</label>
            <input id="automation-rule-condition" value={form.condition} onChange={(e) => setForm({ ...form, condition: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" placeholder="如: priority == high" />
          </div>
          {form.action === 'generate_ai_draft' ? <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">草稿类型</label>
            <select aria-label="AI 草稿类型" value={form.trigger === 'weekly_schedule' ? 'weekly_report' : 'requirement_refinement'} onChange={(e) => setForm((current) => ({ ...current, action_config: JSON.stringify({ kind: e.target.value }) }))} className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm">
              {form.trigger === 'weekly_schedule' ? <option value="weekly_report">项目周报</option> : <option value="requirement_refinement">事项需求完善</option>}
            </select>
            <p className="mt-2 rounded bg-indigo-50 p-3 text-xs text-indigo-800">预览：{triggerLabels[form.trigger]} → {form.trigger === 'weekly_schedule' ? '生成上一周的项目周报草稿' : '按事项版本生成需求完善草稿'}；由规则创建者审阅；不自动修改正式事项或发布报告。保存后规则保持停用，可检查后再启用。</p>
          </div> : <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">动作配置</label>
            <input value={form.action_config} onChange={(e) => setForm({ ...form, action_config: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" placeholder="如: assignee=owner" />
          </div>}
          <div className="flex justify-end gap-3 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
            <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">创建</button>
          </div>
        </form>
      </div>
    </div>
  );
}
