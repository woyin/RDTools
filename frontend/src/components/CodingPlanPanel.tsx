/** 编码计划面板：审阅阻塞、目标、任务、约束与验收，编辑草稿并在二次确认后提交编码运行。 */
import { useCallback, useEffect, useRef, useState } from 'react';
import api from '../api/client';
import { describeApiError } from '../lib/apiError';

type CodingPlanBlocker = {
  code?: string;
  field?: string;
  clause_key?: string;
  message?: string;
};

type CodingPlanTask = {
  id?: string;
  title?: string;
  description?: string;
  constraints?: string[];
  tests?: string[];
  acceptance?: string[];
  done_when?: string[];
  requires_approval?: boolean;
};

type CodingPlanDraftPayload = {
  project_id?: string | null;
  repository_id?: string | null;
  work_item_id?: string;
  prompt?: string;
  timeout_seconds?: number;
};

type CodingPlanDraft = {
  endpoint?: string;
  method?: string;
  valid?: boolean;
  requires_approval?: boolean;
  executed?: boolean;
  payload?: CodingPlanDraftPayload;
};

type CodingPlan = {
  work_item_id?: string;
  project_id?: string | null;
  revision?: number;
  generated_at?: string;
  status?: string;
  ready?: boolean;
  requires_approval?: boolean;
  auto_execute?: boolean;
  blockers?: CodingPlanBlocker[];
  objective?: string;
  constraints?: string[];
  tests?: string[];
  acceptance?: string[];
  tasks?: CodingPlanTask[];
  draft?: CodingPlanDraft;
  truncated?: boolean;
  redacted?: boolean;
};

type RepositoryOption = {
  id: string;
  name?: string;
  url?: string;
  default_branch?: string;
};

type Props = {
  workItemId: string;
};

type RepoState = {
  status: 'idle' | 'loading' | 'loaded' | 'error';
  items: RepositoryOption[];
  error: string;
};

type LoadState = 'idle' | 'loading' | 'loaded' | 'error';

const EMPTY_REPOS: RepoState = { status: 'idle', items: [], error: '' };
const MAX_PROMPT_RUNES = 20000;

const panel = 'rounded-lg border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-800';
const sectionClass = 'border-t border-gray-100 pt-3 first:border-t-0 first:pt-0 dark:border-gray-700';
const headingClass = 'mb-1 text-xs font-semibold text-gray-600 dark:text-gray-300';
const inputClass = 'w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100';
const labelClass = 'mb-1 block text-xs font-medium text-gray-600 dark:text-gray-300';
const buttonPrimary = 'inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white transition-colors hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50';
const buttonSecondary = 'inline-flex items-center gap-2 rounded-lg border border-gray-300 px-3 py-2 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700';

function runeLength(value: string): number {
  return Array.from(value).length;
}

function parseTimeout(value: string): number | null {
  const trimmed = value.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const parsed = Number(trimmed);
  if (!Number.isInteger(parsed) || parsed < 60 || parsed > 14400) return null;
  return parsed;
}

function repositoriesFrom(data: unknown): RepositoryOption[] {
  const list = Array.isArray(data)
    ? data
    : (data && typeof data === 'object' && Array.isArray((data as { items?: unknown }).items)
      ? (data as { items: unknown[] }).items
      : []);
  const out: RepositoryOption[] = [];
  for (const raw of list) {
    if (!raw || typeof raw !== 'object') continue;
    const item = raw as Record<string, unknown>;
    if (typeof item.id !== 'string' || !item.id.trim()) continue;
    out.push({
      id: item.id,
      name: typeof item.name === 'string' ? item.name : undefined,
      url: typeof item.url === 'string' ? item.url : undefined,
      default_branch: typeof item.default_branch === 'string' ? item.default_branch : undefined,
    });
  }
  return out;
}

function repoLabel(repo: RepositoryOption): string {
  const name = repo.name?.trim() || repo.id;
  return repo.url ? `${name}（${repo.url}）` : name;
}

function statusLabel(status?: string): string {
  if (status === 'ready_for_review') return '待审阅';
  if (status === 'blocked') return '存在阻塞';
  return status || '未知状态';
}

function draftIssueFor(input: {
  plan: CodingPlan | null;
  planWorkItemId: string;
  workItemId: string;
  projectId: string;
  repositoryId: string;
  prompt: string;
  timeoutSeconds: number | null;
  otherBlockers: CodingPlanBlocker[];
}): string {
  const { plan, planWorkItemId, workItemId, projectId, repositoryId, prompt, timeoutSeconds, otherBlockers } = input;
  if (!plan) return '请先加载编码计划';
  if (!planWorkItemId) return '缺少事项 ID，无法提交编码任务';
  if (planWorkItemId !== workItemId) return '计划与当前事项不匹配，请重新加载';
  if (!projectId) return '事项未关联项目，无法提交编码任务';
  if (!repositoryId.trim()) return '请先选择项目仓库';
  if (!prompt.trim()) return '请填写执行提示词';
  if (runeLength(prompt) > MAX_PROMPT_RUNES) return `执行提示词不能超过 ${MAX_PROMPT_RUNES} 个字符`;
  if (timeoutSeconds === null) return '超时时间必须是 60 到 14400 之间的整数';
  if (otherBlockers.length > 0) return '仍有未解决的阻塞项，无法提交';
  return '';
}

function derivePlanState(plan: CodingPlan | null, workItemId: string, repositoryId: string, prompt: string, timeoutInput: string) {
  const projectId = plan?.project_id || plan?.draft?.payload?.project_id || '';
  const planWorkItemId = plan?.work_item_id || workItemId;
  const timeoutSeconds = parseTimeout(timeoutInput);
  const blockers = plan && Array.isArray(plan.blockers) ? plan.blockers : [];
  const otherBlockers = blockers.filter((blocker) => !(blocker.code === 'repository_missing' && repositoryId.trim() !== ''));
  const draftIssue = draftIssueFor({ plan, planWorkItemId, workItemId, projectId, repositoryId, prompt, timeoutSeconds, otherBlockers });
  const canSubmit = plan !== null && draftIssue === '';
  const missingRepo = plan !== null && !plan.draft?.payload?.repository_id;
  return { projectId, planWorkItemId, timeoutSeconds, draftIssue, canSubmit, missingRepo };
}

function StringList({ title, values, testId, emptyText }: { title: string; values?: string[]; testId: string; emptyText: string }) {
  const list = Array.isArray(values) ? values.filter((value) => typeof value === 'string' && value.trim() !== '') : [];
  return (
    <section className={sectionClass} data-testid={testId}>
      <h4 className={headingClass}>{title}</h4>
      {list.length === 0 ? (
        <p className="text-sm text-gray-500 dark:text-gray-400">{emptyText}</p>
      ) : (
        <ul className="list-disc space-y-1 pl-5 text-sm text-gray-700 dark:text-gray-200">
          {list.map((value, index) => <li key={`${testId}-${index}`}>{value}</li>)}
        </ul>
      )}
    </section>
  );
}

function TaskList({ tasks }: { tasks?: CodingPlanTask[] }) {
  const list = Array.isArray(tasks) ? tasks : [];
  return (
    <section className={sectionClass} data-testid="coding-plan-tasks">
      <h4 className={headingClass}>任务</h4>
      {list.length === 0 ? (
        <p className="text-sm text-gray-500 dark:text-gray-400">暂无任务</p>
      ) : (
        <ol className="space-y-3">
          {list.map((task, index) => (
            <li key={task.id || index} className="rounded-md border border-gray-100 p-3 dark:border-gray-700">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold text-gray-800 dark:text-gray-100">
                  {task.id ? `${task.id} · ` : ''}{task.title || '未命名任务'}
                </span>
                {task.requires_approval && (
                  <span className="rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-800 dark:bg-amber-900/40 dark:text-amber-200">需人工审批</span>
                )}
              </div>
              {task.description && <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">{task.description}</p>}
              {Array.isArray(task.done_when) && task.done_when.length > 0 && (
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">完成条件：{task.done_when.join('；')}</p>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function Blockers({ blockers }: { blockers?: CodingPlanBlocker[] }) {
  const list = Array.isArray(blockers) ? blockers : [];
  return (
    <section className={sectionClass} data-testid="coding-plan-blockers">
      <h4 className={headingClass}>阻塞</h4>
      {list.length === 0 ? (
        <p className="text-sm text-green-700 dark:text-green-300">无阻塞项</p>
      ) : (
        <ul className="space-y-1 text-sm text-red-700 dark:text-red-300">
          {list.map((blocker, index) => (
            <li key={`${blocker.code || 'blocker'}-${blocker.field || blocker.clause_key || index}`}>
              {blocker.message || blocker.code || '未知阻塞项'}
              {blocker.code && <span className="ml-2 text-xs text-gray-500 dark:text-gray-400">（{blocker.code}）</span>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function RepoPicker({
  repos,
  repositoryId,
  onChange,
  onReload,
}: {
  repos: RepoState;
  repositoryId: string;
  onChange: (value: string) => void;
  onReload: () => void;
}) {
  const selected = repos.items.find((repo) => repo.id === repositoryId);
  return (
    <div className="space-y-1">
      <label className={labelClass} htmlFor="coding-plan-repository">项目仓库</label>
      {repos.status === 'loading' && (
        <p className="text-sm text-gray-500 dark:text-gray-400" role="status" data-testid="coding-plan-repos-loading">正在加载项目仓库…</p>
      )}
      {repos.status === 'error' && (
        <div className="space-y-1" role="alert" data-testid="coding-plan-repos-error">
          <p className="text-sm text-red-700 dark:text-red-300">{repos.error}</p>
          <button type="button" className={buttonSecondary} onClick={onReload}>重试加载仓库</button>
        </div>
      )}
      {repos.status === 'loaded' && repos.items.length === 0 && (
        <p className="text-sm text-amber-700 dark:text-amber-300" data-testid="coding-plan-repos-empty">
          该项目尚未关联仓库，无法提交编码任务。
        </p>
      )}
      {repos.status === 'loaded' && repos.items.length > 0 && (
        <>
          <select
            id="coding-plan-repository"
            className={inputClass}
            data-testid="coding-plan-repository"
            value={repositoryId}
            onChange={(event) => onChange(event.target.value)}
          >
            <option value="">请选择项目仓库</option>
            {repos.items.map((repo) => (
              <option key={repo.id} value={repo.id}>{repoLabel(repo)}</option>
            ))}
          </select>
          {selected && (
            <p className="text-xs text-gray-500 dark:text-gray-400">已选择仓库：{selected.name || selected.id}</p>
          )}
        </>
      )}
      {repos.status === 'idle' && (
        <button type="button" className={buttonSecondary} onClick={onReload}>加载项目仓库</button>
      )}
    </div>
  );
}

function PlanReview({ plan, projectId, planWorkItemId }: { plan: CodingPlan; projectId: string; planWorkItemId: string }) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 text-xs text-gray-600 dark:text-gray-300">
        <span className="rounded bg-gray-100 px-2 py-0.5 dark:bg-gray-700">状态：{statusLabel(plan.status)}</span>
        {typeof plan.revision === 'number' && <span>修订：{plan.revision}</span>}
        <span>事项：{planWorkItemId}</span>
        {projectId && <span>项目：{projectId}</span>}
        <span className="rounded bg-amber-100 px-2 py-0.5 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200">需人工审批</span>
        <span className="rounded bg-gray-100 px-2 py-0.5 dark:bg-gray-700">不自动执行</span>
        {plan.redacted && <span className="text-amber-700 dark:text-amber-300">敏感信息已脱敏</span>}
        {plan.truncated && <span className="text-amber-700 dark:text-amber-300">内容已按上限截断</span>}
      </div>
      <Blockers blockers={plan.blockers} />
      <section className={sectionClass} data-testid="coding-plan-objective">
        <h4 className={headingClass}>目标</h4>
        {plan.objective && plan.objective.trim() ? (
          <p className="text-sm text-gray-700 dark:text-gray-200">{plan.objective}</p>
        ) : (
          <p className="text-sm text-gray-500 dark:text-gray-400">暂无目标</p>
        )}
      </section>
      <TaskList tasks={plan.tasks} />
      <StringList title="约束" values={plan.constraints} testId="coding-plan-constraints" emptyText="暂无约束" />
      <StringList title="验收" values={plan.acceptance} testId="coding-plan-acceptance" emptyText="暂无验收标准" />
      {Array.isArray(plan.tests) && plan.tests.length > 0 && (
        <StringList title="测试" values={plan.tests} testId="coding-plan-tests" emptyText="暂无测试" />
      )}
    </>
  );
}

function DraftSection({
  plan,
  projectId,
  prompt,
  setPrompt,
  timeoutInput,
  setTimeoutInput,
  repositoryId,
  setRepositoryId,
  repos,
  reloadRepos,
  missingRepo,
  draftIssue,
  submitError,
  runId,
  submitting,
  canSubmit,
  openConfirm,
}: {
  plan: CodingPlan;
  projectId: string;
  prompt: string;
  setPrompt: (value: string) => void;
  timeoutInput: string;
  setTimeoutInput: (value: string) => void;
  repositoryId: string;
  setRepositoryId: (value: string) => void;
  repos: RepoState;
  reloadRepos: () => void;
  missingRepo: boolean;
  draftIssue: string;
  submitError: string;
  runId: string;
  submitting: boolean;
  canSubmit: boolean;
  openConfirm: () => void;
}) {
  const locked = Boolean(runId) || submitting;
  return (
    <section className={sectionClass} data-testid="coding-plan-draft">
      <h4 className={headingClass}>草稿与提交</h4>
      <p className="mb-2 text-xs text-gray-500 dark:text-gray-400">
        提交接口：POST {plan.draft?.endpoint || `/api/v1/projects/${projectId}/coding-agent-runs`}
      </p>
      <div className="space-y-3">
        {missingRepo && (
          <RepoPicker repos={repos} repositoryId={repositoryId} onChange={setRepositoryId} onReload={reloadRepos} />
        )}
        <div>
          <label className={labelClass} htmlFor="coding-plan-prompt">执行提示词（草稿）</label>
          <textarea
            id="coding-plan-prompt"
            className={inputClass}
            data-testid="coding-plan-prompt"
            rows={8}
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
            disabled={locked}
          />
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{runeLength(prompt)} / {MAX_PROMPT_RUNES} 字符</p>
        </div>
        <div>
          <label className={labelClass} htmlFor="coding-plan-timeout">超时时间（秒）</label>
          <input
            id="coding-plan-timeout"
            type="number"
            min={60}
            max={14400}
            step={1}
            className={inputClass}
            data-testid="coding-plan-timeout"
            value={timeoutInput}
            onChange={(event) => setTimeoutInput(event.target.value)}
            disabled={locked}
          />
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">范围 60–14400 秒；留空无效。</p>
        </div>
        {draftIssue && !runId && (
          <p className="text-sm text-amber-700 dark:text-amber-300" data-testid="coding-plan-draft-hint">{draftIssue}</p>
        )}
        {submitError && (
          <p className="text-sm text-red-700 dark:text-red-300" role="alert" data-testid="coding-plan-submit-error">{submitError}</p>
        )}
        {runId && (
          <div className="rounded-md border border-green-200 bg-green-50 p-3 text-sm text-green-800 dark:border-green-800 dark:bg-green-900/30 dark:text-green-200" role="status" data-testid="coding-plan-success">
            已提交编码任务，运行 ID：<span className="font-mono font-semibold" data-testid="coding-plan-run-id">{runId}</span>
            <p className="mt-1 text-xs">任务已进入待处理状态，仍需人工审批，不会自动执行。</p>
          </div>
        )}
        <button
          type="button"
          className={buttonPrimary}
          data-testid="coding-plan-submit"
          onClick={openConfirm}
          disabled={!canSubmit}
        >
          {submitting ? '提交中…' : runId ? '已提交' : '提交编码任务…'}
        </button>
      </div>
    </section>
  );
}

function ConfirmDialog({
  planWorkItemId,
  projectId,
  repositoryId,
  selectedRepo,
  timeoutSeconds,
  prompt,
  submitError,
  submitting,
  canSubmit,
  onCancel,
  onConfirm,
  onBackdrop,
}: {
  planWorkItemId: string;
  projectId: string;
  repositoryId: string;
  selectedRepo?: RepositoryOption;
  timeoutSeconds: number | null;
  prompt: string;
  submitError: string;
  submitting: boolean;
  canSubmit: boolean;
  onCancel: () => void;
  onConfirm: () => void;
  onBackdrop: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onBackdrop}>
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="coding-plan-confirm-title"
        className="w-full max-w-lg space-y-3 rounded-lg bg-white p-5 shadow-xl dark:bg-gray-800"
        data-testid="coding-plan-confirm-dialog"
        onClick={(event) => event.stopPropagation()}
      >
        <h3 id="coding-plan-confirm-title" className="text-base font-semibold text-gray-900 dark:text-gray-100">确认提交编码任务</h3>
        <p className="text-sm text-gray-600 dark:text-gray-300">
          将创建一条编码运行任务，提交后仍需人工审批，且不会自动执行。请核对以下绑定信息：
        </p>
        <dl className="space-y-1 text-xs text-gray-600 dark:text-gray-300">
          <div><dt className="inline font-medium">事项：</dt><dd className="inline">{planWorkItemId}</dd></div>
          <div><dt className="inline font-medium">项目：</dt><dd className="inline">{projectId}</dd></div>
          <div><dt className="inline font-medium">仓库：</dt><dd className="inline">{selectedRepo ? repoLabel(selectedRepo) : repositoryId}</dd></div>
          <div><dt className="inline font-medium">超时：</dt><dd className="inline">{timeoutSeconds} 秒</dd></div>
          <div><dt className="inline font-medium">提示词长度：</dt><dd className="inline">{runeLength(prompt)} 字符</dd></div>
        </dl>
        {submitError && <p className="text-sm text-red-700 dark:text-red-300" role="alert">{submitError}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" className={buttonSecondary} data-testid="coding-plan-cancel" onClick={onCancel} disabled={submitting}>
            取消
          </button>
          <button type="button" className={buttonPrimary} data-testid="coding-plan-confirm" onClick={onConfirm} disabled={submitting || !canSubmit}>
            {submitting ? '提交中…' : '确认提交'}
          </button>
        </div>
      </div>
    </div>
  );
}

export default function CodingPlanPanel({ workItemId }: Props) {
  const [loadState, setLoadState] = useState<LoadState>('idle');
  const [plan, setPlan] = useState<CodingPlan | null>(null);
  const [loadError, setLoadError] = useState('');
  const [prompt, setPrompt] = useState('');
  const [timeoutInput, setTimeoutInput] = useState('1800');
  const [repositoryId, setRepositoryId] = useState('');
  const [repos, setRepos] = useState<RepoState>(EMPTY_REPOS);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [runId, setRunId] = useState('');

  const requestSeq = useRef(0);
  const submittingRef = useRef(false);
  const currentItemRef = useRef(workItemId);

  const resetAll = useCallback(() => {
    setLoadState('idle');
    setPlan(null);
    setLoadError('');
    setPrompt('');
    setTimeoutInput('1800');
    setRepositoryId('');
    setRepos(EMPTY_REPOS);
    setConfirmOpen(false);
    setSubmitting(false);
    setSubmitError('');
    setRunId('');
    submittingRef.current = false;
  }, []);

  useEffect(() => {
    currentItemRef.current = workItemId;
    requestSeq.current += 1;
    resetAll();
    return () => {
      requestSeq.current += 1;
    };
  }, [workItemId, resetAll]);

  const loadRepositories = useCallback(async (projectId: string, seq: number, itemId: string) => {
    if (!projectId) return;
    setRepos({ status: 'loading', items: [], error: '' });
    try {
      const response = await api.get('/repos', { params: { project_id: projectId } });
      if (requestSeq.current !== seq || currentItemRef.current !== itemId) return;
      setRepos({ status: 'loaded', items: repositoriesFrom(response?.data), error: '' });
    } catch (error) {
      if (requestSeq.current !== seq || currentItemRef.current !== itemId) return;
      setRepos({ status: 'error', items: [], error: describeApiError(error, '加载项目仓库失败') });
    }
  }, []);

  const loadPlan = useCallback(async () => {
    const itemId = workItemId;
    const seq = requestSeq.current + 1;
    requestSeq.current = seq;
    setLoadState('loading');
    setLoadError('');
    setPlan(null);
    setRepos(EMPTY_REPOS);
    setConfirmOpen(false);
    setSubmitError('');
    setRunId('');
    submittingRef.current = false;
    setSubmitting(false);
    try {
      const response = await api.get(`/ai-governance/work-items/${encodeURIComponent(itemId)}/coding-plan`);
      if (requestSeq.current !== seq || currentItemRef.current !== itemId) return;
      const data = (response?.data || {}) as CodingPlan;
      const payload = data.draft?.payload || {};
      setPlan(data);
      setPrompt(typeof payload.prompt === 'string' ? payload.prompt : '');
      setTimeoutInput(String(payload.timeout_seconds ?? 1800));
      setRepositoryId(typeof payload.repository_id === 'string' ? payload.repository_id : '');
      setLoadState('loaded');
      const projectId = data.project_id || payload.project_id || '';
      const missingRepo = !payload.repository_id || (Array.isArray(data.blockers) && data.blockers.some((item) => item.code === 'repository_missing'));
      if (projectId && missingRepo) {
        void loadRepositories(projectId, seq, itemId);
      }
    } catch (error) {
      if (requestSeq.current !== seq || currentItemRef.current !== itemId) return;
      setLoadError(describeApiError(error, '加载编码计划失败'));
      setLoadState('error');
    }
  }, [loadRepositories, workItemId]);

  useEffect(() => {
    if (!confirmOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !submittingRef.current) setConfirmOpen(false);
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [confirmOpen]);

  const { projectId, planWorkItemId, timeoutSeconds, draftIssue, canSubmit: draftValid, missingRepo: repoMissing } =
    derivePlanState(plan, workItemId, repositoryId, prompt, timeoutInput);
  const canSubmit = loadState === 'loaded' && draftValid && !submitting && !runId;
  const missingRepo = loadState === 'loaded' && repoMissing;
  const selectedRepo = repos.items.find((repo) => repo.id === repositoryId);

  const openConfirm = () => {
    if (!canSubmit || submittingRef.current) return;
    setSubmitError('');
    setConfirmOpen(true);
  };

  const confirmSubmit = async () => {
    if (!canSubmit || submittingRef.current || timeoutSeconds === null) return;
    const itemId = workItemId;
    const seq = requestSeq.current;
    const payload = {
      project_id: projectId,
      repository_id: repositoryId.trim(),
      work_item_id: planWorkItemId,
      prompt,
      timeout_seconds: timeoutSeconds,
    };
    submittingRef.current = true;
    setSubmitting(true);
    setSubmitError('');
    try {
      const response = await api.post(`/projects/${encodeURIComponent(projectId)}/coding-agent-runs`, payload);
      if (requestSeq.current !== seq || currentItemRef.current !== itemId) return;
      const data = (response?.data || {}) as Record<string, unknown>;
      const created = data.id ?? data.run_id ?? data.coding_run_id;
      setRunId(typeof created === 'string' && created ? created : '已创建（未返回运行 ID）');
      setConfirmOpen(false);
      submittingRef.current = false;
      setSubmitting(false);
    } catch (error) {
      if (requestSeq.current !== seq || currentItemRef.current !== itemId) return;
      setSubmitError(describeApiError(error, '提交编码任务失败'));
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  return (
    <div className={panel} data-testid="coding-plan-panel">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">编码计划</h3>
          <p className="text-xs text-gray-500 dark:text-gray-400">仅用于审阅与人工确认，不会自动执行编码任务。</p>
        </div>
        {loadState === 'loaded' && (
          <button type="button" className={buttonSecondary} onClick={() => void loadPlan()} disabled={submitting}>刷新计划</button>
        )}
      </div>

      {loadState === 'idle' && (
        <div className="mt-3 space-y-3">
          <p className="text-sm text-gray-600 dark:text-gray-300">点击加载该事项的编码计划草稿。</p>
          <button type="button" className={buttonPrimary} data-testid="coding-plan-load" onClick={() => void loadPlan()}>加载编码计划</button>
        </div>
      )}

      {loadState === 'loading' && (
        <p className="mt-3 text-sm text-gray-600 dark:text-gray-300" role="status" aria-busy="true" data-testid="coding-plan-loading">正在加载编码计划…</p>
      )}

      {loadState === 'error' && (
        <div className="mt-3 space-y-2" role="alert" data-testid="coding-plan-error">
          <p className="text-sm text-red-700 dark:text-red-300">{loadError}</p>
          <button type="button" className={buttonSecondary} data-testid="coding-plan-retry" onClick={() => void loadPlan()}>重试</button>
        </div>
      )}

      {loadState === 'loaded' && plan && (
        <div className="mt-4 space-y-4">
          <PlanReview plan={plan} projectId={projectId} planWorkItemId={planWorkItemId} />
          <DraftSection
            plan={plan}
            projectId={projectId}
            prompt={prompt}
            setPrompt={setPrompt}
            timeoutInput={timeoutInput}
            setTimeoutInput={setTimeoutInput}
            repositoryId={repositoryId}
            setRepositoryId={setRepositoryId}
            repos={repos}
            reloadRepos={() => void loadRepositories(projectId, requestSeq.current, workItemId)}
            missingRepo={missingRepo}
            draftIssue={draftIssue}
            submitError={submitError}
            runId={runId}
            submitting={submitting}
            canSubmit={canSubmit}
            openConfirm={openConfirm}
          />
        </div>
      )}

      {confirmOpen && plan && (
        <ConfirmDialog
          planWorkItemId={planWorkItemId}
          projectId={projectId}
          repositoryId={repositoryId}
          selectedRepo={selectedRepo}
          timeoutSeconds={timeoutSeconds}
          prompt={prompt}
          submitError={submitError}
          submitting={submitting}
          canSubmit={canSubmit}
          onCancel={() => { if (!submittingRef.current) setConfirmOpen(false); }}
          onConfirm={() => void confirmSubmit()}
          onBackdrop={() => { if (!submittingRef.current) setConfirmOpen(false); }}
        />
      )}
    </div>
  );
}
