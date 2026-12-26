/** E28: administrator system health snapshot and agent run tracing. */

import { useCallback, useEffect, useState } from 'react';
import { Activity, AlertCircle, CheckCircle2, Database, ListChecks, RefreshCw, Server, Timer } from 'lucide-react';
import { systemHealthApi } from '../api/client';
import { describeApiError } from '../lib/apiError';
import { AgentRunTracePanel } from '../features/observability/AgentRunTracePanel';

type HealthComponent = {
  ok?: boolean;
  latency_ms?: number;
  configured?: boolean;
  [key: string]: unknown;
};

type QueueHealth = {
  ok?: boolean;
  pending?: number;
  oldest_pending_seconds?: number;
  leased_timeout_count?: number;
  failure_rate_1h?: number;
  [key: string]: unknown;
};

type SchedulerHealth = {
  last_tick_at?: string | null;
  last_kind?: string | null;
};

type FailedJob = {
  id?: string;
  action?: string;
  error_code?: string;
  finished_at?: string | null;
};

type SystemHealthReport = {
  components?: Record<string, HealthComponent>;
  queue?: QueueHealth;
  scheduler?: SchedulerHealth;
  recent_failed_jobs?: FailedJob[];
};

const SCHEDULER_KIND_LABELS: Record<string, string> = {
  anomaly_scan: '异常扫描',
  automation: '自动化任务',
  maintenance: '例行维护',
};

function formatTime(value?: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN');
}

function formatSeconds(value?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  if (value < 60) return `${value.toFixed(1)} 秒`;
  return `${(value / 60).toFixed(1)} 分钟`;
}

function formatRate(value?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  return `${(value * 100).toFixed(1)}%`;
}

function shortId(value?: string | null): string {
  if (!value) return '—';
  return value.length > 12 ? `${value.slice(0, 8)}…` : value;
}

/** Renders one component card (database / redis / queue) with honest status. */
function ComponentCard({ name, icon: Icon, component, note }: {
  name: string;
  icon: typeof Database;
  component?: HealthComponent;
  note?: string;
}) {
  const ok = component?.ok;
  const configured = component?.configured !== false;
  const status = !configured ? '未配置' : ok === true ? '正常' : ok === false ? '异常' : '未知';
  const tone = !configured
    ? 'bg-gray-100 text-gray-600'
    : ok === true
      ? 'bg-emerald-50 text-emerald-700'
      : ok === false
        ? 'bg-red-50 text-red-700'
        : 'bg-gray-100 text-gray-600';
  return (
    <div data-testid={`health-component-${name}`} className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
      <div className="flex items-center gap-2 text-sm font-medium text-gray-700">
        <Icon className="h-4 w-4 text-indigo-500" />
        {name}
        <span className={`ml-auto rounded-full px-2 py-0.5 text-xs ${tone}`}>{status}</span>
      </div>
      <div className="mt-2 text-xs text-gray-500">
        延迟：{component?.latency_ms === undefined ? '—' : `${component.latency_ms} ms`}
      </div>
      {note && <p className="mt-1 text-[11px] text-gray-400">{note}</p>}
    </div>
  );
}

/** Renders queue waterline and scheduler tick details. */
function QueueAndScheduler({ queue, scheduler }: { queue?: QueueHealth; scheduler?: SchedulerHealth }) {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div data-testid="health-queue" className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm font-medium text-gray-700">
          <ListChecks className="h-4 w-4 text-indigo-500" />
          队列水位
          <span className={`ml-auto rounded-full px-2 py-0.5 text-xs ${queue?.ok === false ? 'bg-red-50 text-red-700' : 'bg-emerald-50 text-emerald-700'}`}>
            {queue?.ok === false ? '异常' : '正常'}
          </span>
        </div>
        <dl className="mt-3 grid grid-cols-2 gap-3 text-xs">
          <div><dt className="text-gray-500">待处理作业</dt><dd className="mt-0.5 text-base font-semibold text-gray-800">{queue?.pending ?? '—'}</dd></div>
          <div><dt className="text-gray-500">最久等待</dt><dd className="mt-0.5 text-base font-semibold text-gray-800">{formatSeconds(queue?.oldest_pending_seconds)}</dd></div>
          <div><dt className="text-gray-500">租约过期数</dt><dd className="mt-0.5 text-base font-semibold text-gray-800">{queue?.leased_timeout_count ?? '—'}</dd></div>
          <div><dt className="text-gray-500">近 1 小时失败率</dt><dd className="mt-0.5 text-base font-semibold text-gray-800">{formatRate(queue?.failure_rate_1h)}</dd></div>
        </dl>
      </div>

      <div data-testid="health-scheduler" className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm font-medium text-gray-700">
          <Timer className="h-4 w-4 text-indigo-500" />
          调度器
        </div>
        <dl className="mt-3 grid grid-cols-2 gap-3 text-xs">
          <div>
            <dt className="text-gray-500">最近调度 tick</dt>
            <dd className="mt-0.5 text-sm font-medium text-gray-800">{formatTime(scheduler?.last_tick_at)}</dd>
          </div>
          <div>
            <dt className="text-gray-500">最近任务类型</dt>
            <dd className="mt-0.5 text-sm font-medium text-gray-800">
              {scheduler?.last_kind ? (SCHEDULER_KIND_LABELS[scheduler.last_kind] || scheduler.last_kind) : '—'}
            </dd>
          </div>
        </dl>
        {!scheduler?.last_tick_at && (
          <p className="mt-2 text-[11px] text-gray-400">尚未观察到调度 tick，调度器可能还未启动或尚无定时任务。</p>
        )}
      </div>
    </div>
  );
}

/** Renders the recent failed execution jobs table. */
function FailedJobsTable({ jobs }: { jobs: FailedJob[] }) {
  return (
    <section data-testid="health-failed-jobs" className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
      <div className="flex items-center gap-2 text-sm font-medium text-gray-700">
        <AlertCircle className="h-4 w-4 text-amber-500" />
        近期失败作业 ({jobs.length})
      </div>
      {jobs.length === 0 ? (
        <p className="mt-3 text-xs text-gray-400">近期没有失败作业。</p>
      ) : (
        <div className="mt-3 overflow-auto rounded-lg border border-gray-100">
          <table className="w-full text-xs">
            <thead className="bg-gray-50 text-gray-500">
              <tr>
                <th className="px-3 py-2 text-left font-medium">作业 ID</th>
                <th className="px-3 py-2 text-left font-medium">动作</th>
                <th className="px-3 py-2 text-left font-medium">错误码</th>
                <th className="px-3 py-2 text-left font-medium">结束时间</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {jobs.map((job, index) => (
                <tr key={job.id || index} data-testid="health-failed-job-row">
                  <td className="px-3 py-2 font-mono text-gray-500">{shortId(job.id)}</td>
                  <td className="px-3 py-2 text-gray-700">{job.action || '—'}</td>
                  <td className="px-3 py-2 font-mono text-red-600">{job.error_code || '—'}</td>
                  <td className="px-3 py-2 text-gray-500">{formatTime(job.finished_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/** E28 system health page (administrator only; backend enforces requireAdmin). */
export default function SystemHealth() {
  const [report, setReport] = useState<SystemHealthReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [reloadTick, setReloadTick] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const response = await systemHealthApi.get();
      setReport((response.data || null) as SystemHealthReport | null);
    } catch (reason) {
      setReport(null);
      setError(`系统健康数据加载失败：${describeApiError(reason, '请求失败，请重试')}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, reloadTick]);

  const components = report?.components || {};
  const failedJobs = report?.recent_failed_jobs || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <div>
          <h1 className="text-xl font-bold text-gray-800">系统健康</h1>
          <p className="mt-1 text-sm text-gray-500">数据库、Redis、队列水位、调度器与近期失败作业（仅管理员可见）。</p>
        </div>
        <button
          type="button"
          onClick={() => setReloadTick((tick) => tick + 1)}
          className="ml-auto inline-flex items-center gap-1 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-xs text-gray-600 hover:bg-gray-50"
        >
          <RefreshCw className="h-3.5 w-3.5" />刷新
        </button>
      </div>

      {error && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <span>{error}</span>
          <button
            type="button"
            onClick={() => setReloadTick((tick) => tick + 1)}
            className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs text-red-700 hover:bg-red-100"
          >
            <RefreshCw className="h-3.5 w-3.5" />重试
          </button>
        </div>
      )}

      {loading && !report ? (
        <p className="text-sm text-gray-400">加载系统健康数据中…</p>
      ) : report ? (
        <>
          <div className="grid gap-4 md:grid-cols-3">
            <ComponentCard name="数据库" icon={Database} component={components.database} />
            <ComponentCard
              name="Redis"
              icon={Server}
              component={components.redis}
              note={components.redis?.configured === false ? '未配置事件 Redis，视为健康。' : undefined}
            />
            <ComponentCard name="队列" icon={Activity} component={components.queue} />
          </div>
          <QueueAndScheduler queue={report.queue} scheduler={report.scheduler} />
          <FailedJobsTable jobs={failedJobs} />
        </>
      ) : null}

      <AgentRunTracePanel />
    </div>
  );
}
