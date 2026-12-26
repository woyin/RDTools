import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, Circle, ListTodo, X } from 'lucide-react';
import { workspaceApi } from '../../api/client';
import { describeApiError } from '../../lib/apiError';

export type OnboardingStep = { key: string; done: boolean };
export type OnboardingState = { visible: boolean; steps: OnboardingStep[] };

type StepMeta = { title: string; description: string; href: string; action: string };

const STEP_META: Record<string, StepMeta> = {
  project: {
    title: '创建项目',
    description: '创建项目并选择适合团队的研发流程',
    href: '/projects',
    action: '去创建项目',
  },
  members: {
    title: '添加成员',
    description: '邀请成员加入项目协作',
    href: '/team',
    action: '添加成员',
  },
  work_items: {
    title: '创建首个事项',
    description: '把需求、缺陷或想法放入事项池',
    href: '/work-items',
    action: '创建事项',
  },
};

const focusRing = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-gray-900';

function normalizeState(data: unknown): OnboardingState | null {
  if (!data || typeof data !== 'object') return null;
  const record = data as { visible?: unknown; steps?: unknown };
  if (typeof record.visible !== 'boolean' || !Array.isArray(record.steps)) return null;
  const steps = record.steps.flatMap((entry) => {
    if (!entry || typeof entry !== 'object') return [];
    const step = entry as { key?: unknown; done?: unknown };
    if (typeof step.key !== 'string') return [];
    return [{ key: step.key, done: step.done === true }];
  });
  return { visible: record.visible, steps };
}

function stepMeta(key: string): StepMeta {
  return STEP_META[key] ?? { title: key, description: '', href: '/', action: '查看' };
}

/** UX01 工作台三步引导：真实数据勾选步骤，可跳过并持久化，也可随时重新打开。 */
export default function OnboardingCard() {
  const [state, setState] = useState<OnboardingState | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const mounted = useRef(true);
  const request = useRef(0);

  useEffect(() => {
    mounted.current = true;
    const current = ++request.current;
    workspaceApi.onboarding()
      .then((res) => {
        if (!mounted.current || current !== request.current) return;
        setState(normalizeState(res?.data));
      })
      .catch(() => {
        if (!mounted.current || current !== request.current) return;
        // The guide is auxiliary; load failures never block the workbench.
        setState(null);
      });
    return () => {
      mounted.current = false;
    };
  }, []);

  const setVisible = useCallback(async (visible: boolean) => {
    if (saving) return;
    setSaving(true);
    setError('');
    try {
      const res = await workspaceApi.updateOnboarding({ visible });
      if (!mounted.current) return;
      const next = normalizeState(res?.data);
      const steps = next?.steps ?? state?.steps ?? [];
      setState({ visible: next ? next.visible : visible, steps });
    } catch (err) {
      if (!mounted.current) return;
      setError('引导状态保存失败：' + describeApiError(err, '请稍后重试'));
    } finally {
      if (mounted.current) setSaving(false);
    }
  }, [saving, state]);

  if (!state) return null;

  if (!state.visible) {
    return (
      <div className="flex items-center justify-end gap-3">
        {error ? <span role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</span> : null}
        <button
          type="button"
          onClick={() => void setVisible(true)}
          disabled={saving}
          data-testid="onboarding-reopen"
          className={`inline-flex items-center gap-2 rounded-lg border border-gray-200 dark:border-gray-600 px-3 py-2 text-sm font-medium text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700/50 disabled:opacity-50 ${focusRing}`}
        >
          <ListTodo className="h-4 w-4" />
          {saving ? '正在打开…' : '使用引导'}
        </button>
      </div>
    );
  }

  const doneCount = state.steps.filter((step) => step.done).length;
  return (
    <section
      data-testid="workspace-onboarding"
      aria-labelledby="workspace-onboarding-title"
      className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm"
    >
      <div className="flex flex-col gap-3 border-b border-gray-100 dark:border-gray-700 px-5 py-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h2 id="workspace-onboarding-title" className="font-semibold text-gray-800 dark:text-gray-100">快速上手</h2>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
            完成以下 {state.steps.length} 步开始协作（已完成 {doneCount}/{state.steps.length}）
          </p>
        </div>
        <button
          type="button"
          onClick={() => void setVisible(false)}
          disabled={saving}
          data-testid="onboarding-skip"
          className={`inline-flex shrink-0 items-center justify-center gap-1.5 self-start rounded-lg border border-gray-200 dark:border-gray-600 px-3 py-1.5 text-sm font-medium text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700/50 disabled:opacity-50 sm:self-center ${focusRing}`}
        >
          <X className="h-4 w-4" />
          {saving ? '保存中…' : '跳过'}
        </button>
      </div>
      {error ? (
        <div role="alert" data-testid="onboarding-error" className="mx-5 mt-4 rounded-lg bg-red-50 dark:bg-red-900/30 px-3 py-2 text-sm text-red-700 dark:text-red-300">
          {error}
        </div>
      ) : null}
      <ol className="divide-y divide-gray-100 dark:divide-gray-700">
        {state.steps.map((step) => {
          const meta = stepMeta(step.key);
          const StatusIcon = step.done ? CheckCircle2 : Circle;
          return (
            <li
              key={step.key}
              data-testid={`onboarding-step-${step.key}`}
              className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="flex min-w-0 items-start gap-3">
                <StatusIcon
                  aria-hidden="true"
                  className={`mt-0.5 h-5 w-5 shrink-0 ${step.done ? 'text-emerald-600 dark:text-emerald-400' : 'text-gray-300 dark:text-gray-600'}`}
                />
                <div className="min-w-0">
                  <p className={`text-sm font-medium ${step.done ? 'text-gray-500 dark:text-gray-400' : 'text-gray-800 dark:text-gray-100'}`}>
                    {meta.title}
                    {step.done ? (
                      <span className="ml-2 text-xs font-normal text-emerald-700 dark:text-emerald-300" data-testid={`onboarding-step-done-${step.key}`}>
                        已完成
                      </span>
                    ) : null}
                  </p>
                  {meta.description ? <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400">{meta.description}</p> : null}
                </div>
              </div>
              <Link
                to={meta.href}
                data-testid={`onboarding-step-link-${step.key}`}
                className={`inline-flex shrink-0 items-center justify-center gap-1.5 self-start rounded-lg border px-3 py-1.5 text-sm font-medium sm:self-center ${step.done ? 'border-gray-200 dark:border-gray-600 text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700/50' : 'border-indigo-200 dark:border-indigo-700 bg-indigo-50 dark:bg-indigo-900/40 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100'} ${focusRing}`}
              >
                {step.done ? '查看' : meta.action}
              </Link>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
