import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, CheckCircle2, ClipboardList, Clock3, Plus, RefreshCw, Send, ShieldAlert, type LucideIcon } from 'lucide-react';
import { workItemsApi, workspaceApi } from '../api/client';

interface QueueItem {
  id: string;
  title?: string | null;
  status?: string | null;
  type?: string | null;
  test_type?: string | null;
  goal?: string | null;
  error_code?: string | null;
}

interface QueueCategory {
  total: number;
  items: QueueItem[];
}

interface WorkspaceSummary {
  as_of: string;
  categories: Record<string, QueueCategory>;
}

// Each queue's landing route — clicking a queue header dives into the object.
const QUEUE_TARGETS: Record<string, { label: string; href: (item: QueueItem) => string }> = {
  to_triage: { label: '待整理事项', href: (i) => `/work-items?focus=${i.id}` },
  to_validate: { label: '待验证事项', href: (i) => `/work-items?focus=${i.id}` },
  owned: { label: '我负责的事项', href: (i) => `/work-items?focus=${i.id}` },
  to_adopt: { label: '待采纳草稿', href: (i) => `/test-cases?draft_id=${i.id}` },
  to_approve: { label: '待审批', href: (i) => `/approvals?approval_id=${i.id}` },
  failed_runs: { label: '失败运行', href: (i) => `/ai?run_id=${i.id}` },
};
import EmptyState from '../components/EmptyState';

const statusLabels: Record<string, string> = {
  needs_triage: '待整理',
  needs_review: '待评审',
  ready_for_planning: '待排期',
  in_progress: '进行中',
  needs_validation: '待验证',
  done: '已完成',
  closed: '已关闭',
};

const priorityLabels: Record<string, string> = {
  critical: 'P0',
  high: 'P1',
  medium: 'P2',
  low: 'P3',
};

interface WorkItem {
  id: string;
  title: string;
  type: string;
  status: string;
  priority: string;
}

type LoadState = 'loading' | 'ready' | 'error';

export default function Workspace() {
  const [items, setItems] = useState<WorkItem[]>([]);
  const [summary, setSummary] = useState<WorkspaceSummary | null>(null);
  const [state, setState] = useState<LoadState>('loading');
  // Null until a fetch succeeds: the refresh time only ever reflects real data.
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  // True when a refresh failed but older data is still on screen.
  const [stale, setStale] = useState(false);

  const load = useCallback(async () => {
    setState((s) => (s === 'ready' ? s : 'loading'));
    try {
      const res = await workItemsApi.list({ limit: 50 });
      setItems(res.data?.length ? res.data : []);
      setState('ready');
      setStale(false);
      setLastUpdated(
        new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }),
      );
    } catch {
      // With data already on screen, keep it but mark it stale; without
      // data, surface an explicit error with retry.
      setState((s) => (s === 'ready' ? 'ready' : 'error'));
      setStale(true);
    }
    // Exact counts come from the backend aggregation, never from this page.
    try {
      const res = await workspaceApi.summary({ limit_per_category: 5 });
      setSummary(res.data ?? null);
    } catch {
      setSummary(null);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const stats = useMemo(() => ({
    needsTriage: items.filter((item) => item.status === 'needs_triage').length,
    inProgress: items.filter((item) => item.status === 'in_progress').length,
    needsValidation: items.filter((item) => item.status === 'needs_validation').length,
    highRisk: items.filter((item) => ['critical', 'high'].includes(item.priority)).length,
  }), [items]);

  const cards: { label: string; value: number; icon: LucideIcon; color: string }[] = [
    { label: '待整理事项', value: stats.needsTriage, icon: ClipboardList, color: stats.needsTriage > 0 ? 'text-indigo-600 bg-indigo-50' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
    { label: '进行中', value: stats.inProgress, icon: Clock3, color: stats.inProgress > 0 ? 'text-blue-600 bg-blue-50' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
    { label: '待验证', value: stats.needsValidation, icon: CheckCircle2, color: stats.needsValidation > 0 ? 'text-emerald-600 bg-emerald-50' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
    { label: '高优先级', value: stats.highRisk, icon: ShieldAlert, color: stats.highRisk > 0 ? 'text-red-600 bg-red-50' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800 dark:text-gray-100">工作台</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">今天需要整理、推进、验证和发布的研发事项</p>
          {lastUpdated !== null ? (
            stale ? (
              <p className="mt-1 flex items-center gap-1 text-xs text-amber-600" data-testid="workspace-stale">
                <AlertCircle className="h-3.5 w-3.5" />
                数据已过期（上次成功更新于 {lastUpdated}），刷新失败
              </p>
            ) : (
              <p className="text-xs text-gray-400 mt-1" data-testid="workspace-updated">更新于 {lastUpdated}</p>
            )
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => void load()}
            data-testid="workspace-retry"
            className="inline-flex items-center gap-2 rounded-lg border border-gray-200 px-3 py-2 text-sm font-medium text-gray-600 hover:bg-gray-50"
          >
            <RefreshCw className="h-4 w-4" />
            刷新
          </button>
          <a href="/work-items" className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700">
            <Plus className="h-4 w-4" />
            新增事项
          </a>
        </div>
      </div>

      {state === 'error' && (
        <div className="flex items-center justify-between rounded-lg border border-red-100 bg-red-50 px-4 py-3 text-sm text-red-700" data-testid="workspace-error">
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4" />
            工作台数据加载失败，请检查网络后重试
          </span>
          <button onClick={() => void load()} className="underline font-medium">重试</button>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
        {cards.map((card) => (
          <div key={card.label} className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 shadow-sm">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm text-gray-500 dark:text-gray-400">{card.label}</p>
                <p className={`mt-2 text-2xl font-semibold ${card.value > 0 ? 'text-gray-800 dark:text-gray-100' : 'text-gray-400'}`}>{card.value}</p>
              </div>
              <div className={`flex h-10 w-10 items-center justify-center rounded-lg ${card.color}`}>
                <card.icon className="h-5 w-5" />
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Actionable queues (A25): totals from /workspace/summary; every
          entry deep-links to its object. Missing/failed summary renders an
          explicit placeholder instead of faking numbers. */}
      {summary && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3" data-testid="workspace-queues">
          {Object.entries(QUEUE_TARGETS).map(([key, meta]) => {
            const queue = summary.categories[key];
            if (!queue) return null;
            return (
              <div key={key} className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm">
                <div className="flex items-center justify-between px-4 py-3 border-b border-gray-100 dark:border-gray-700">
                  <span className="text-sm font-medium text-gray-700 dark:text-gray-200">{meta.label}</span>
                  <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-semibold text-indigo-600" data-testid={`queue-total-${key}`}>
                    {queue.total}
                  </span>
                </div>
                <div className="divide-y divide-gray-50 dark:divide-gray-700">
                  {queue.items.length > 0 ? queue.items.map((item) => (
                    <Link
                      key={item.id}
                      to={meta.href(item)}
                      data-testid={`queue-item-${key}-${item.id}`}
                      className="block truncate px-4 py-2.5 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700/50"
                    >
                      {item.title || item.goal || `${item.test_type ?? item.type ?? ''} ${item.id}`}
                    </Link>
                  )) : (
                    <div className="px-4 py-3 text-xs text-gray-400">暂无待办</div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_360px]">
        <div className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm">
          <div className="border-b border-gray-100 dark:border-gray-700 px-5 py-4">
            <h2 className="font-semibold text-gray-800 dark:text-gray-100">最新事项</h2>
          </div>
          <div className="divide-y divide-gray-100 dark:divide-gray-700">
            {state === 'loading' ? (
              <div className="px-5 py-10 text-center text-sm text-gray-400" data-testid="workspace-loading">加载中…</div>
            ) : items.slice(0, 8).length > 0 ? items.slice(0, 8).map((item) => (
              <Link
                key={item.id}
                to={`/work-items?focus=${item.id}`}
                data-testid={`workspace-item-${item.id}`}
                className="flex items-center justify-between gap-4 px-5 py-4 hover:bg-gray-50 dark:hover:bg-gray-700/50"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-gray-800 dark:text-gray-100">{item.title}</p>
                  <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{item.type} · {statusLabels[item.status] || item.status}</p>
                </div>
                <span className="rounded bg-gray-100 px-2 py-1 text-xs font-medium text-gray-600">
                  {priorityLabels[item.priority] || item.priority}
                </span>
              </Link>
            )) : state === 'ready' ? (
              <EmptyState
                title="暂无待办事项"
                description="创建第一个事项，开始推进研发工作"
                action={{ label: '新增事项', href: '/work-items' }}
              />
            ) : null}
          </div>
        </div>

        <div className="rounded-lg border border-amber-100 dark:border-amber-800 bg-amber-50 dark:bg-amber-900/30 p-5">
          <div className="flex items-center gap-2 text-sm font-semibold text-amber-800 dark:text-amber-200">
            <AlertCircle className="h-4 w-4" />
            工作纪律
          </div>
          <p className="mt-3 text-sm leading-6 text-amber-800 dark:text-amber-200">
            所有需求、Bug、变更、想法、会议结论先进入事项池。没有进入事项池的工作默认不可排期、不可发布。
          </p>
          <a href="/work-items" className="mt-4 inline-flex items-center gap-2 text-sm font-medium text-amber-900 dark:text-amber-100">
            进入事项池
            <Send className="h-4 w-4" />
          </a>
        </div>
      </div>
    </div>
  );
}
