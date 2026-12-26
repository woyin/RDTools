import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, CheckCircle2, ClipboardList, Clock3, Plus, RefreshCw, Send, ShieldAlert, type LucideIcon } from 'lucide-react';
import { workItemsApi, workspaceApi } from '../api/client';
import OnboardingCard from '../features/onboarding/OnboardingCard';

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

interface DeliveryItem {
  id: string;
  project_id: string;
  title: string;
  status: string;
  work_item_id?: string;
  work_item_key?: string;
  evidence_count?: number;
  severity?: string;
  risk_type?: string;
}

interface DeliveryGroup {
  total: number;
  items: DeliveryItem[];
}

interface WorkspaceDelivery {
  risks?: DeliveryGroup;
  runs?: DeliveryGroup;
  evidence?: DeliveryGroup;
}

interface WorkspaceSummary {
  as_of: string;
  categories: Record<string, QueueCategory>;
  delivery?: WorkspaceDelivery | null;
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

// Group the six existing queues by how the user acts on them.
const QUEUE_GROUPS: { title: string; description: string; keys: string[] }[] = [
  { title: '个人任务', description: '我负责、待整理与待验证', keys: ['owned', 'to_triage', 'to_validate'] },
  { title: '待审批与草稿', description: '需要我决策或采纳', keys: ['to_approve', 'to_adopt'] },
  { title: '编码运行', description: '需要重试的失败运行', keys: ['failed_runs'] },
];

const DELIVERY_META: Record<'risks' | 'runs' | 'evidence', { label: string; empty: string }> = {
  risks: { label: '风险', empty: '暂无未关闭风险' },
  runs: { label: '编码运行', empty: '暂无活跃或失败运行' },
  evidence: { label: '交付证据', empty: '暂无待验证证据' },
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
  open: '未关闭',
  active: '活跃',
  pending: '待处理',
  queued: '排队中',
  running: '运行中',
  failed: '失败',
  completed: '已完成',
  resolved: '已解决',
  dismissed: '已忽略',
};

const priorityLabels: Record<string, string> = {
  critical: 'P0',
  high: 'P1',
  medium: 'P2',
  low: 'P3',
};

const severityLabels: Record<string, string> = {
  critical: '严重',
  high: '高',
  medium: '中',
  low: '低',
};

interface WorkItem {
  id: string;
  title: string;
  type: string;
  status: string;
  priority: string;
}

type LoadState = 'loading' | 'ready' | 'error';

function isFlowInterventionRisk(item: DeliveryItem): boolean {
  // Only flow-intervention risks belong on the workbench. Anything without an
  // explicit flow_intervention type is left out rather than guessed at.
  return typeof item.risk_type === 'string'
    && (item.risk_type === 'flow_intervention' || item.risk_type.startsWith('flow_intervention_'));
}

function riskHref(item: DeliveryItem): string | null {
  // A risk without a project cannot open the governance tab; render it unlinked.
  if (!item.project_id) return null;
  return `/ai-governance?project_id=${encodeURIComponent(item.project_id)}&tab=interventions`;
}

function codingHref(item: DeliveryItem): string | null {
  if (item.work_item_key) {
    return `/browse/${encodeURIComponent(item.work_item_key)}?section=coding`;
  }
  if (item.work_item_id) {
    return `/work-items?focus=${encodeURIComponent(item.work_item_id)}`;
  }
  return null;
}

const focusRing = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-gray-900';

function DeliverySection({ delivery }: { delivery: WorkspaceDelivery }) {
  const rawRisks = delivery.risks?.items ?? [];
  const filteredRisks = rawRisks.filter(isFlowInterventionRisk);
  const removedRisks = rawRisks.length - filteredRisks.length;
  const risksGroup: DeliveryGroup = {
    total: Math.max(filteredRisks.length, (delivery.risks?.total ?? 0) - removedRisks),
    items: filteredRisks,
  };
  const deliveryGroups: { key: 'risks' | 'runs' | 'evidence'; group: DeliveryGroup }[] = [
    { key: 'risks', group: risksGroup },
    { key: 'runs', group: delivery.runs ?? { total: 0, items: [] } },
    { key: 'evidence', group: delivery.evidence ?? { total: 0, items: [] } },
  ];

  return (
    <section className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm" data-testid="workspace-delivery" aria-labelledby="workspace-delivery-title">
      <div className="border-b border-gray-100 dark:border-gray-700 px-5 py-4">
        <h2 id="workspace-delivery-title" className="font-semibold text-gray-800 dark:text-gray-100">风险、编码运行与交付证据</h2>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">只展示我有权查看且需要处理的交付信号</p>
      </div>
      <div className="grid grid-cols-1 divide-y divide-gray-100 dark:divide-gray-700 md:grid-cols-3 md:divide-x md:divide-y-0">
        {deliveryGroups.map(({ key, group }) => {
          const meta = DELIVERY_META[key];
          return (
            <div key={key} className="min-w-0 p-4" data-testid={`delivery-group-${key}`}>
              <div className="mb-3 flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">{meta.label}</h3>
                <span className="rounded-full bg-gray-100 dark:bg-gray-700 px-2 py-0.5 text-xs font-semibold text-gray-600 dark:text-gray-300" data-testid={`delivery-total-${key}`}>
                  {group.total}
                </span>
              </div>
              {group.items.length > 0 ? (
                <ul className="space-y-1">
                  {group.items.map((item) => {
                    const href = key === 'risks' ? riskHref(item) : codingHref(item);
                    const title = item.title || item.id;
                    return (
                      <li key={item.id}>
                        {href ? (
                          <Link
                            to={href}
                            data-testid={`delivery-item-${key}-${item.id}`}
                            className={`block rounded-md px-2 py-2 text-sm hover:bg-gray-50 dark:hover:bg-gray-700/50 ${focusRing}`}
                          >
                            <DeliveryItemBody item={item} kind={key} title={title} />
                          </Link>
                        ) : (
                          <div className="block rounded-md px-2 py-2 text-sm" data-testid={`delivery-row-${key}-${item.id}`}>
                            <DeliveryItemBody item={item} kind={key} title={title} />
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="text-xs text-gray-400" data-testid={`delivery-empty-${key}`}>{meta.empty}</p>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

function DeliveryItemBody({ item, kind, title }: { item: DeliveryItem; kind: 'risks' | 'runs' | 'evidence'; title: string }) {
  return (
    <>
      <span className="block truncate font-medium text-gray-800 dark:text-gray-100">{title}</span>
      <span className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-gray-500 dark:text-gray-400">
        <span>{statusLabels[item.status] || item.status}</span>
        {kind === 'risks' && item.severity ? (
          <span className="rounded bg-amber-50 dark:bg-amber-900/40 px-1.5 py-0.5 font-medium text-amber-700 dark:text-amber-300">
            {severityLabels[item.severity] || item.severity}
          </span>
        ) : null}
        {kind === 'evidence' ? (
          <span className="rounded bg-emerald-50 dark:bg-emerald-900/40 px-1.5 py-0.5 font-medium text-emerald-700 dark:text-emerald-300" data-testid={`delivery-evidence-count-${item.id}`}>
            已有证据 {item.evidence_count ?? 0} 条
          </span>
        ) : null}
      </span>
    </>
  );
}

export default function Workspace() {
  const [items, setItems] = useState<WorkItem[]>([]);
  const [summary, setSummary] = useState<WorkspaceSummary | null>(null);
  const [state, setState] = useState<LoadState>('loading');
  // Null until a fetch succeeds: the refresh time only ever reflects real data.
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  // True when a refresh failed but older data is still on screen.
  const [stale, setStale] = useState(false);

  const [queueState, setQueueState] = useState<LoadState>('loading');
  const listRequest = useRef(0);
  const queueRequest = useRef(0);

  const loadItems = useCallback(async () => {
    const request = ++listRequest.current;
    setState(s => s === 'ready' ? s : 'loading');
    try {
      const res = await workItemsApi.list({ limit: 50 });
      if (request !== listRequest.current) return;
      setItems(res.data?.length ? res.data : []);
      setState('ready');
      setStale(false);
      setLastUpdated(new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }));
    } catch {
      if (request !== listRequest.current) return;
      setState(s => s === 'ready' ? 'ready' : 'error');
      setStale(true);
    }
  }, []);

  const loadQueues = useCallback(async () => {
    const request = ++queueRequest.current;
    setQueueState('loading');
    try {
      const { data } = await workspaceApi.summary({ limit_per_category: 5 });
      if (request !== queueRequest.current) return;
      if (!data?.categories) throw new Error('缺少工作队列');
      setSummary(data);
      setQueueState('ready');
    } catch {
      if (request !== queueRequest.current) return;
      setSummary(null);
      setQueueState('error');
    }
  }, []);

  const load = useCallback(() => Promise.all([loadItems(), loadQueues()]), [loadItems, loadQueues]);
  const invalidateRequests = useCallback(() => {
    listRequest.current++;
    queueRequest.current++;
  }, []);
  useEffect(() => {
    void load();
    return invalidateRequests;
  }, [load, invalidateRequests]);

  const stats = useMemo(() => ({
    needsTriage: items.filter((item) => item.status === 'needs_triage').length,
    inProgress: items.filter((item) => item.status === 'in_progress').length,
    needsValidation: items.filter((item) => item.status === 'needs_validation').length,
    highRisk: items.filter((item) => ['critical', 'high'].includes(item.priority)).length,
  }), [items]);

  const cards: { label: string; value: number; icon: LucideIcon; color: string }[] = [
    { label: '待整理事项', value: stats.needsTriage, icon: ClipboardList, color: stats.needsTriage > 0 ? 'text-indigo-600 bg-indigo-50 dark:bg-indigo-900/40 dark:text-indigo-300' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
    { label: '进行中', value: stats.inProgress, icon: Clock3, color: stats.inProgress > 0 ? 'text-blue-600 bg-blue-50 dark:bg-blue-900/40 dark:text-blue-300' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
    { label: '待验证', value: stats.needsValidation, icon: CheckCircle2, color: stats.needsValidation > 0 ? 'text-emerald-600 bg-emerald-50 dark:bg-emerald-900/40 dark:text-emerald-300' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
    { label: '高优先级', value: stats.highRisk, icon: ShieldAlert, color: stats.highRisk > 0 ? 'text-red-600 bg-red-50 dark:bg-red-900/40 dark:text-red-300' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
  ];

  const delivery = summary?.delivery && typeof summary.delivery === 'object' ? summary.delivery : null;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800 dark:text-gray-100">工作台</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">统一查看个人任务、待审批、风险、编码运行和交付证据</p>
          {lastUpdated !== null ? (
            stale ? (
              <p className="mt-1 flex items-center gap-1 text-xs text-amber-600 dark:text-amber-400" data-testid="workspace-stale">
                <AlertCircle className="h-3.5 w-3.5" />
                数据已过期（上次成功更新于 {lastUpdated}），刷新失败
              </p>
            ) : (
              <p className="text-xs text-gray-400 mt-1" data-testid="workspace-updated">更新于 {lastUpdated}</p>
            )
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => void load()}
            data-testid="workspace-retry"
            className={`inline-flex items-center gap-2 rounded-lg border border-gray-200 dark:border-gray-600 px-3 py-2 text-sm font-medium text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700/50 ${focusRing}`}
          >
            <RefreshCw className="h-4 w-4" />
            刷新
          </button>
          <a href="/work-items" className={`inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 ${focusRing}`}>
            <Plus className="h-4 w-4" />
            新增事项
          </a>
        </div>
      </div>

      <OnboardingCard />

      {state === 'error' && (
        <div className="flex flex-col gap-2 rounded-lg border border-red-100 dark:border-red-800 bg-red-50 dark:bg-red-900/30 px-4 py-3 text-sm text-red-700 dark:text-red-300 sm:flex-row sm:items-center sm:justify-between" data-testid="workspace-error">
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4" />
            工作台数据加载失败，请检查网络后重试
          </span>
          <button onClick={() => void load()} className={`self-start underline font-medium sm:self-auto ${focusRing}`}>重试</button>
        </div>
      )}

      <p className="text-xs text-gray-500 dark:text-gray-400">以下统计基于最近 50 条可见事项，各工作队列单独统计总数。</p>
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-gray-100 dark:border-gray-700 bg-gray-100 dark:bg-gray-700 shadow-sm md:grid-cols-4">
        {cards.map((card) => (
          <div key={card.label} className="bg-white dark:bg-gray-800 p-4">
            <div className="flex items-center justify-between gap-2">
              <div>
                <p className="text-sm text-gray-500 dark:text-gray-400">{card.label}</p>
                <p className={`mt-2 text-2xl font-semibold ${card.value > 0 ? 'text-gray-800 dark:text-gray-100' : 'text-gray-400'}`}>{state === 'ready' ? card.value : '—'}</p>
              </div>
              <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg ${card.color}`}>
                <card.icon className="h-5 w-5" />
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Actionable queues (A25): totals from /workspace/summary; every
          entry deep-links to its object. Missing/failed summary renders an
          explicit placeholder instead of faking numbers. */}
      {queueState === 'loading' && !summary && <p role="status">正在加载工作队列…</p>}
      {queueState === 'error' && (
        <div role="alert" className="flex flex-wrap gap-3 rounded-lg bg-amber-50 p-4 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
          工作队列与交付数据加载失败
          <button onClick={() => void loadQueues()} className={`underline ${focusRing}`}>重新加载队列</button>
        </div>
      )}
      {summary && (
        <section className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm" data-testid="workspace-queues" aria-labelledby="workspace-queues-title">
          <div className="border-b border-gray-100 dark:border-gray-700 px-5 py-4">
            <h2 id="workspace-queues-title" className="font-semibold text-gray-800 dark:text-gray-100">个人任务与待审批</h2>
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">按处理方式分组，条目直达对应对象</p>
          </div>
          <div className="grid grid-cols-1 divide-y divide-gray-100 dark:divide-gray-700 lg:grid-cols-3 lg:divide-x lg:divide-y-0">
            {QUEUE_GROUPS.map((group) => (
              <div key={group.title} className="min-w-0 p-4">
                <div className="mb-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-400">{group.title}</h3>
                  <p className="mt-0.5 text-xs text-gray-400">{group.description}</p>
                </div>
                <div className="space-y-3">
                  {group.keys.map((key) => {
                    const meta = QUEUE_TARGETS[key];
                    const queue = summary.categories[key];
                    if (!queue) return null;
                    return (
                      <div key={key} className="rounded-md border border-gray-100 dark:border-gray-700">
                        <div className="flex items-center justify-between gap-2 border-b border-gray-100 dark:border-gray-700 px-3 py-2">
                          <span className="text-sm font-medium text-gray-700 dark:text-gray-200">{meta.label}</span>
                          <span className="rounded-full bg-indigo-50 dark:bg-indigo-900/40 px-2 py-0.5 text-xs font-semibold text-indigo-600 dark:text-indigo-300" data-testid={`queue-total-${key}`}>
                            {queue.total}
                          </span>
                        </div>
                        <div className="divide-y divide-gray-50 dark:divide-gray-700">
                          {queue.items.length > 0 ? queue.items.map((item) => (
                            <Link
                              key={item.id}
                              to={meta.href(item)}
                              data-testid={`queue-item-${key}-${item.id}`}
                              className={`block truncate px-3 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700/50 ${focusRing}`}
                            >
                              {item.title || item.goal || `${item.test_type ?? item.type ?? ''} ${item.id}`}
                            </Link>
                          )) : (
                            <div className="px-3 py-2 text-xs text-gray-400">暂无待办</div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {delivery && <DeliverySection delivery={delivery} />}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_320px]">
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
                className={`flex items-center justify-between gap-4 px-5 py-4 hover:bg-gray-50 dark:hover:bg-gray-700/50 ${focusRing}`}
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-gray-800 dark:text-gray-100">{item.title}</p>
                  <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{item.type} · {statusLabels[item.status] || item.status}</p>
                </div>
                <span className="shrink-0 rounded bg-gray-100 dark:bg-gray-700 px-2 py-1 text-xs font-medium text-gray-600 dark:text-gray-300">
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
          <a href="/work-items" className={`mt-4 inline-flex items-center gap-2 text-sm font-medium text-amber-900 dark:text-amber-100 rounded ${focusRing}`}>
            进入事项池
            <Send className="h-4 w-4" />
          </a>
        </div>
      </div>
    </div>
  );
}
