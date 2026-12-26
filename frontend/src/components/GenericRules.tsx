import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import api from '../api/client';
import ActionDialog from './ActionDialog';

export type GenericActionType = 'notify_owner' | 'notify_reporter';

export type GenericAutomationAction = {
  type: string;
  params?: { message?: string } & Record<string, unknown>;
};

export type GenericAutomationRule = {
  id: string;
  project_id: string;
  name: string;
  trigger_event: string;
  rql_condition: string;
  actions: GenericAutomationAction[];
  is_active: boolean;
  created_by?: string | null;
  created_at?: string;
  updated_at?: string;
};

export type GenericAutomationExecution = {
  id: string;
  rule_id: string;
  project_id: string;
  trigger_event: string;
  matched_items: number;
  actions_executed: number;
  dry_run: boolean;
  status: string;
  summary: string;
  created_at?: string;
};

type ActionDraft = { type: GenericActionType; message: string };

type RuleDraft = {
  name: string;
  trigger_event: string;
  rql_condition: string;
  is_active: boolean;
  actions: ActionDraft[];
};

type RulesState = {
  projectId: string | null;
  items: GenericAutomationRule[];
  loading: boolean;
  error: string;
};

type ExecutionsState = {
  projectId: string | null;
  items: GenericAutomationExecution[];
  loading: boolean;
  error: string;
};

const triggerLabels: Record<string, string> = {
  'work_item.created': '事项创建',
  'work_item.updated': '事项更新',
  'work_item.status_changed': '状态变更',
};

const actionLabels: Record<string, string> = {
  notify_owner: '通知负责人',
  notify_reporter: '通知报告人',
};

function emptyDraft(): RuleDraft {
  return {
    name: '',
    trigger_event: 'work_item.created',
    rql_condition: '',
    is_active: true,
    actions: [{ type: 'notify_owner', message: '' }],
  };
}

// eslint-disable-next-line complexity
function errorMessage(error: unknown, fallback: string): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response;
  const detail = response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { message?: unknown; msg?: unknown };
    if (typeof first?.message === 'string') return first.message;
    if (typeof first?.msg === 'string') return first.msg;
  }
  if (detail && typeof detail === 'object' && 'message' in detail && typeof (detail as { message?: unknown }).message === 'string') {
    return (detail as { message: string }).message;
  }
  if (response?.status === 403) return '没有权限执行此操作，需要项目编辑权限。';
  if (response?.status === 404) return '自动化规则不存在或已被删除。';
  if (response?.status === 422) return '规则校验失败，请检查触发器、RQL 条件与动作。';
  return fallback;
}

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

function triggerLabel(value: string): string {
  return triggerLabels[value] || value || '未知触发器';
}

function actionLabel(value: string): string {
  return actionLabels[value] || value || '未知动作';
}

function actionSummary(action: GenericAutomationAction): string {
  const message = typeof action.params?.message === 'string' ? action.params.message.trim() : '';
  return message ? `${actionLabel(action.type)}：${message}` : actionLabel(action.type);
}

/** 通用站内通知规则：触发器 + RQL 条件 + 多动作，绑定当前项目。 */
// eslint-disable-next-line complexity
export default function GenericRules({ projectId }: { projectId: string | null }) {
  const [rulesState, setRulesState] = useState<RulesState>({ projectId: null, items: [], loading: false, error: '' });
  const [executionsState, setExecutionsState] = useState<ExecutionsState>({ projectId: null, items: [], loading: false, error: '' });
  const [draft, setDraft] = useState<RuleDraft>(emptyDraft);
  const [actionError, setActionError] = useState('');
  const [creating, setCreating] = useState(false);
  const [dryRunningId, setDryRunningId] = useState<string | null>(null);
  const [dryRunResults, setDryRunResults] = useState<Record<string, GenericAutomationExecution>>({});
  const [pendingDelete, setPendingDelete] = useState<GenericAutomationRule | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [rulesRetryTick, setRulesRetryTick] = useState(0);
  const projectIdRef = useRef<string | null>(projectId);

  useEffect(() => {
    projectIdRef.current = projectId;
    setActionError('');
    setCreating(false);
    setDryRunningId(null);
    setDryRunResults({});
    setPendingDelete(null);
    setDeleting(false);
    setDraft(emptyDraft());

    if (!projectId) {
      setRulesState({ projectId: null, items: [], loading: false, error: '' });
      setExecutionsState({ projectId: null, items: [], loading: false, error: '' });
      return;
    }

    let cancelled = false;
    setRulesState({ projectId, items: [], loading: true, error: '' });
    setExecutionsState({ projectId, items: [], loading: true, error: '' });

    api.get(`/automations-v2/projects/${projectId}/rules`)
      .then((response) => {
        if (cancelled) return;
        setRulesState({ projectId, items: asArray<GenericAutomationRule>(response.data), loading: false, error: '' });
      })
      .catch((reason) => {
        if (cancelled) return;
        setRulesState({
          projectId,
          items: [],
          loading: false,
          error: errorMessage(reason, '通用规则加载失败，请检查项目权限或稍后重试。'),
        });
      });

    api.get(`/automations-v2/projects/${projectId}/executions`, { params: { limit: 50 } })
      .then((response) => {
        if (cancelled) return;
        setExecutionsState({ projectId, items: asArray<GenericAutomationExecution>(response.data), loading: false, error: '' });
      })
      .catch((reason) => {
        if (cancelled) return;
        setExecutionsState({
          projectId,
          items: [],
          loading: false,
          error: errorMessage(reason, '执行记录加载失败，请稍后重试。'),
        });
      });

    return () => {
      cancelled = true;
    };
  }, [projectId, rulesRetryTick]);

  const rules = useMemo(
    () => (rulesState.projectId === projectId ? rulesState.items : []),
    [rulesState.projectId, rulesState.items, projectId],
  );
  const rulesLoading = rulesState.projectId === projectId && rulesState.loading;
  const rulesError = rulesState.projectId === projectId ? rulesState.error : '';
  const executions = executionsState.projectId === projectId ? executionsState.items : [];
  const executionsLoading = executionsState.projectId === projectId && executionsState.loading;
  const executionsError = executionsState.projectId === projectId ? executionsState.error : '';
  const visibleDryRunResults = useMemo(
    () => (rulesState.projectId === projectId ? dryRunResults : {}),
    [dryRunResults, projectId, rulesState.projectId],
  );
  const ruleNames = useMemo(() => {
    const map = new Map<string, string>();
    rules.forEach((rule) => map.set(rule.id, rule.name));
    return map;
  }, [rules]);

  const refreshExecutions = async (targetProjectId: string) => {
    if (!targetProjectId) return;
    setExecutionsState((current) => (
      current.projectId === targetProjectId ? { ...current, loading: true, error: '' } : current
    ));
    try {
      const response = await api.get(`/automations-v2/projects/${targetProjectId}/executions`, { params: { limit: 50 } });
      if (projectIdRef.current !== targetProjectId) return;
      setExecutionsState({
        projectId: targetProjectId,
        items: asArray<GenericAutomationExecution>(response.data),
        loading: false,
        error: '',
      });
    } catch (reason) {
      if (projectIdRef.current !== targetProjectId) return;
      setExecutionsState((current) => (
        current.projectId === targetProjectId
          ? { ...current, loading: false, error: errorMessage(reason, '执行记录加载失败，请稍后重试。') }
          : current
      ));
    }
  };

  const updateAction = (index: number, patch: Partial<ActionDraft>) => {
    setDraft((current) => ({
      ...current,
      actions: current.actions.map((action, actionIndex) => (actionIndex === index ? { ...action, ...patch } : action)),
    }));
  };

  const addAction = () => {
    setDraft((current) => ({ ...current, actions: [...current.actions, { type: 'notify_owner', message: '' }] }));
  };

  const removeAction = (index: number) => {
    setDraft((current) => ({ ...current, actions: current.actions.filter((_, actionIndex) => actionIndex !== index) }));
  };

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    if (!projectId) return;
    const name = draft.name.trim();
    if (!name) {
      setActionError('请填写规则名称。');
      return;
    }
    if (draft.actions.length === 0) {
      setActionError('请至少添加一个通知动作。');
      return;
    }
    setCreating(true);
    setActionError('');
    const payload = {
      name,
      trigger_event: draft.trigger_event,
      rql_condition: draft.rql_condition.trim(),
      is_active: draft.is_active,
      actions: draft.actions.map((action) => ({
        type: action.type,
        params: action.message.trim() ? { message: action.message.trim() } : {},
      })),
    };
    try {
      const response = await api.post(`/automations-v2/projects/${projectId}/rules`, payload);
      if (projectIdRef.current !== projectId) return;
      const created = response.data as GenericAutomationRule;
      setRulesState((current) => (
        current.projectId === projectId
          ? { ...current, items: [created, ...current.items], loading: false, error: '' }
          : current
      ));
      setDraft(emptyDraft());
    } catch (reason) {
      if (projectIdRef.current !== projectId) return;
      setActionError(errorMessage(reason, '规则创建失败，请检查配置或项目权限。'));
    } finally {
      if (projectIdRef.current === projectId) setCreating(false);
    }
  };

  const handleDryRun = async (rule: GenericAutomationRule) => {
    if (!projectId) return;
    setDryRunningId(rule.id);
    setActionError('');
    try {
      const response = await api.post(`/automations-v2/rules/${rule.id}/dry-run`);
      if (projectIdRef.current !== projectId) return;
      setDryRunResults((current) => ({ ...current, [rule.id]: response.data as GenericAutomationExecution }));
      await refreshExecutions(projectId);
    } catch (reason) {
      if (projectIdRef.current !== projectId) return;
      setActionError(errorMessage(reason, '试运行失败，请检查规则 RQL 条件或项目权限。'));
    } finally {
      if (projectIdRef.current === projectId) setDryRunningId(null);
    }
  };

  const confirmDelete = async () => {
    if (!projectId || !pendingDelete) return;
    const target = pendingDelete;
    setDeleting(true);
    setActionError('');
    try {
      await api.delete(`/automations-v2/rules/${target.id}`);
      if (projectIdRef.current !== projectId) return;
      setRulesState((current) => (
        current.projectId === projectId
          ? { ...current, items: current.items.filter((rule) => rule.id !== target.id) }
          : current
      ));
      setDryRunResults((current) => {
        const next = { ...current };
        delete next[target.id];
        return next;
      });
      setPendingDelete(null);
      await refreshExecutions(projectId);
    } catch (reason) {
      if (projectIdRef.current !== projectId) return;
      setActionError(errorMessage(reason, '删除失败，请检查项目权限后重试。'));
    } finally {
      if (projectIdRef.current === projectId) setDeleting(false);
    }
  };

  if (!projectId) {
    return (
      <section aria-label="通用站内通知规则" className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm dark:border-gray-700 dark:bg-gray-800">
        <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">通用站内通知规则</h2>
        <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">请先选择项目以管理通用站内通知规则。</p>
      </section>
    );
  }

  return (
    <section aria-label="通用站内通知规则" className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">通用站内通知规则</h2>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">通过触发器、RQL 条件和站内通知动作配置通用规则；规则只作用于当前项目。</p>
        </div>
        <button
          type="button"
          onClick={() => void refreshExecutions(projectId)}
          disabled={executionsLoading}
          className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-700 hover:bg-gray-50 disabled:opacity-60 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-100 dark:hover:bg-gray-600"
        >
          {executionsLoading ? '刷新中…' : '刷新执行记录'}
        </button>
      </div>

      {actionError && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300">{actionError}</p>}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="space-y-4">
          <form aria-label="新建通用规则" onSubmit={handleCreate} className="space-y-4 rounded-lg border border-gray-100 bg-white p-5 shadow-sm dark:border-gray-700 dark:bg-gray-800">
            <h3 className="font-semibold text-gray-800 dark:text-gray-100">新建通用规则</h3>
            <div>
              <label htmlFor="generic-rule-name" className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-300">规则名称</label>
              <input
                id="generic-rule-name"
                value={draft.name}
                onChange={(event) => setDraft((current) => ({ ...current, name: event.target.value }))}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:border-gray-600"
                placeholder="如：高优事项状态提醒"
                required
              />
            </div>
            <div>
              <label htmlFor="generic-rule-trigger" className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-300">触发器</label>
              <select
                id="generic-rule-trigger"
                value={draft.trigger_event}
                onChange={(event) => setDraft((current) => ({ ...current, trigger_event: event.target.value }))}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:border-gray-600 dark:bg-gray-700"
              >
                {Object.entries(triggerLabels).map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="generic-rule-rql" className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-300">RQL 条件</label>
              <input
                id="generic-rule-rql"
                value={draft.rql_condition}
                onChange={(event) => setDraft((current) => ({ ...current, rql_condition: event.target.value }))}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 font-mono text-sm outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:border-gray-600"
                placeholder="如：priority = high AND type = bug"
              />
              <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">留空表示匹配本项目内所有事项。支持字段：priority、status、type、text、assignee、labels 等。</p>
            </div>
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-sm font-medium text-gray-700 dark:text-gray-300">动作</span>
                <button type="button" onClick={addAction} className="rounded border border-gray-300 px-2 py-1 text-xs text-gray-700 hover:bg-gray-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700">添加动作</button>
              </div>
              {draft.actions.map((action, index) => (
                <div key={index} className="space-y-2 rounded-lg border border-gray-200 p-3 dark:border-gray-700">
                  <div className="flex items-center justify-between gap-2">
                    <label className="text-xs text-gray-500 dark:text-gray-400">
                      动作类型
                      <select
                        aria-label={`动作 ${index + 1} 类型`}
                        value={action.type}
                        onChange={(event) => updateAction(index, { type: event.target.value as GenericActionType })}
                        className="mt-1 block w-full rounded border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-700 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-100"
                      >
                        <option value="notify_owner">通知负责人</option>
                        <option value="notify_reporter">通知报告人</option>
                      </select>
                    </label>
                    <button
                      type="button"
                      aria-label={`移除动作 ${index + 1}`}
                      onClick={() => removeAction(index)}
                      className="mt-4 rounded border border-gray-300 px-2 py-1 text-xs text-gray-600 hover:bg-gray-50 dark:border-gray-600 dark:text-gray-300 dark:hover:bg-gray-700"
                    >
                      移除
                    </button>
                  </div>
                  <label className="block text-xs text-gray-500 dark:text-gray-400">
                    通知内容
                    <input
                      aria-label={`动作 ${index + 1} 通知内容`}
                      value={action.message}
                      onChange={(event) => updateAction(index, { message: event.target.value })}
                      className="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm dark:border-gray-600"
                      placeholder="可选，留空使用规则名称"
                    />
                  </label>
                </div>
              ))}
              {draft.actions.length === 0 && <p className="text-xs text-amber-700 dark:text-amber-400">尚未添加动作，至少需要一个站内通知动作。</p>}
            </div>
            <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300">
              <input
                type="checkbox"
                checked={draft.is_active}
                onChange={(event) => setDraft((current) => ({ ...current, is_active: event.target.checked }))}
              />
              创建后启用
            </label>
            <button
              type="submit"
              disabled={creating}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
            >
              {creating ? '创建中…' : '创建规则'}
            </button>
          </form>

          <div className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm dark:border-gray-700 dark:bg-gray-800">
            <h3 className="font-semibold text-gray-800 dark:text-gray-100">当前项目通用规则</h3>
            {rulesLoading && <p role="status" className="mt-3 text-sm text-gray-500 dark:text-gray-400">正在加载通用规则…</p>}
            {rulesError && (
              <div role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300">
                <p>{rulesError}</p>
                <button
                  type="button"
                  onClick={() => setRulesRetryTick((tick) => tick + 1)}
                  className="mt-2 rounded border border-red-300 bg-white px-2 py-1 text-xs text-red-700 dark:border-red-700 dark:bg-gray-800 dark:text-red-300"
                >
                  重试加载规则
                </button>
              </div>
            )}
            {!rulesLoading && !rulesError && rules.length === 0 && <p className="mt-3 text-sm text-gray-500 dark:text-gray-400">当前项目暂无通用站内通知规则。</p>}
            {!rulesLoading && !rulesError && rules.length > 0 && (
              <ul className="mt-3 space-y-3">
                {rules.map((rule) => (
                  <li key={rule.id} className="rounded-lg border border-gray-200 p-3 dark:border-gray-700">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="break-words font-medium text-gray-800 dark:text-gray-100">{rule.name}</span>
                          <span className={`rounded-full px-2 py-0.5 text-xs ${rule.is_active ? 'bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300' : 'bg-gray-100 text-gray-500 dark:bg-gray-700 dark:text-gray-300'}`}>
                            {rule.is_active ? '启用' : '停用'}
                          </span>
                        </div>
                        <div className="mt-2 break-words text-sm text-gray-600 dark:text-gray-300">触发器：{triggerLabel(rule.trigger_event)}</div>
                        <div className="mt-1 break-words text-sm text-gray-600 dark:text-gray-300">RQL：<span className="font-mono">{rule.rql_condition || '空条件（匹配所有事项）'}</span></div>
                        <div className="mt-1 break-words text-sm text-gray-600 dark:text-gray-300">
                          动作：
                          {rule.actions?.length
                            ? rule.actions.map(actionSummary).join('；')
                            : '无'}
                        </div>
                      </div>
                    </div>
                    <div className="mt-3 flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => void handleDryRun(rule)}
                        disabled={dryRunningId === rule.id}
                        className="rounded border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs text-indigo-700 hover:bg-indigo-100 disabled:opacity-60 dark:border-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-300 dark:hover:bg-indigo-900/40"
                      >
                        {dryRunningId === rule.id ? '试运行中…' : '试运行'}
                      </button>
                      <button
                        type="button"
                        onClick={() => setPendingDelete(rule)}
                        className="rounded border border-red-200 bg-red-50 px-3 py-1.5 text-xs text-red-700 hover:bg-red-100 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300 dark:hover:bg-red-900/40"
                      >
                        删除
                      </button>
                    </div>
                    {visibleDryRunResults[rule.id] && (
                      <div
                        role="region"
                        aria-label={`试运行结果 ${rule.name}`}
                        className="mt-3 rounded-lg border border-indigo-100 bg-indigo-50 p-3 text-sm text-indigo-900 dark:border-indigo-800 dark:bg-indigo-950/40 dark:text-indigo-200"
                      >
                        <div className="font-medium">试运行结果：{visibleDryRunResults[rule.id].status}</div>
                        <div className="mt-1">匹配事项：{visibleDryRunResults[rule.id].matched_items}</div>
                        <div className="mt-1">已执行动作：{visibleDryRunResults[rule.id].actions_executed}（试运行不投递通知）</div>
                        <div className="mt-1">{visibleDryRunResults[rule.id].summary || '—'}</div>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        <div className="min-w-0 rounded-lg border border-gray-100 bg-white p-5 shadow-sm dark:border-gray-700 dark:bg-gray-800">
          <h3 className="font-semibold text-gray-800 dark:text-gray-100">执行记录</h3>
          {executionsLoading && <p role="status" className="mt-3 text-sm text-gray-500 dark:text-gray-400">正在加载执行记录…</p>}
          {executionsError && (
            <div role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300">
              <p>{executionsError}</p>
              <button
                type="button"
                onClick={() => void refreshExecutions(projectId)}
                className="mt-2 rounded border border-red-300 bg-white px-2 py-1 text-xs text-red-700 dark:border-red-700 dark:bg-gray-800 dark:text-red-300"
              >
                重试加载执行记录
              </button>
            </div>
          )}
          {!executionsLoading && !executionsError && executions.length === 0 && (
            <p className="mt-3 text-sm text-gray-500 dark:text-gray-400">当前项目暂无通用规则执行记录。</p>
          )}
          {!executionsLoading && !executionsError && executions.length > 0 && (
            <ul className="mt-3 divide-y divide-gray-100 overflow-x-auto rounded-lg border border-gray-100 dark:divide-gray-700 dark:border-gray-700">
              {executions.map((execution) => (
                <li key={execution.id} className="p-3 text-sm">
                  <div className="flex items-center justify-between gap-2">
                    <span className="min-w-0 break-words font-medium text-gray-800 dark:text-gray-100">
                      {ruleNames.get(execution.rule_id) || `规则 ${execution.rule_id}`}
                    </span>
                    <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs ${execution.dry_run ? 'bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300' : execution.status === 'failed' ? 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300' : 'bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300'}`}>
                      {execution.dry_run ? '试运行' : '实际执行'} · {execution.status}
                    </span>
                  </div>
                  <div className="mt-1 break-words text-gray-600 dark:text-gray-300">
                    {triggerLabel(execution.trigger_event)} · 匹配 {execution.matched_items} 项 · 执行 {execution.actions_executed} 个动作
                  </div>
                  <div className="mt-1 break-words text-gray-500 dark:text-gray-400">{execution.summary || '—'}</div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <ActionDialog
        open={pendingDelete !== null}
        role="alertdialog"
        title="确认删除规则"
        description={pendingDelete ? `确定删除「${pendingDelete.name}」吗？删除后无法恢复。` : undefined}
        confirmLabel="确认删除"
        busyLabel="删除中…"
        cancelLabel="取消"
        tone="danger"
        busy={deleting}
        onConfirm={() => void confirmDelete()}
        onCancel={() => setPendingDelete(null)}
      />
    </section>
  );
}
