/** E28: agent run listing, trace and event replay panel.
 *
 * Artifact download URLs are currently always empty in the API, so the panel
 * never renders an anchor for an unavailable artifact; only a valid http(s)
 * pr_url becomes a link. All free-form text is masked again on display.
 */

import { useCallback, useEffect, useState } from 'react';
import { AlertCircle, Cpu, ExternalLink, RefreshCw, Search } from 'lucide-react';
import { agentRunsApi } from '../../api/client';
import { describeApiError } from '../../lib/apiError';
import { redactedJson, redactedText, safeHttpUrl } from './redact';

type AgentRunRow = {
  id: string;
  status?: string;
  goal?: unknown;
  project_id?: string | null;
  error_code?: string | null;
  created_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  [key: string]: unknown;
};

type TraceStep = {
  index?: number;
  thought?: unknown;
  tool?: unknown;
  arguments?: unknown;
  observation?: unknown;
  error?: unknown;
  created_at?: string | null;
  job_id?: string | null;
  attempt_id?: string | null;
  effect_attempt_id?: string | null;
  [key: string]: unknown;
};

type TraceAttempt = {
  id?: string;
  job_id?: string;
  status?: string;
  started_at?: string | null;
  finished_at?: string | null;
  error_code?: string;
  retry_count?: number;
  [key: string]: unknown;
};

type TraceApproval = {
  id?: string;
  title?: unknown;
  status?: string;
  created_at?: string | null;
  decided_at?: string | null;
  [key: string]: unknown;
};

type TraceArtifact = {
  id?: string;
  kind?: string;
  url?: string;
  pr_url?: string;
  sha256?: string;
  size_bytes?: number;
  attempt_id?: string | null;
  [key: string]: unknown;
};

type TraceSummary = {
  duration_ms?: number | null;
  step_count?: number | null;
  failed_step_count?: number | null;
  retry_count?: number | null;
  total_tokens?: number | null;
  cost_usd?: number | null;
  [key: string]: unknown;
};

type TracePayload = {
  run?: AgentRunRow;
  steps?: TraceStep[];
  attempts?: TraceAttempt[];
  approvals?: TraceApproval[];
  artifacts?: TraceArtifact[];
  summary?: TraceSummary;
};

type RunEvent = {
  id?: string;
  seq?: number;
  kind?: string;
  payload?: unknown;
  created_at?: string | null;
  [key: string]: unknown;
};

type RunFilters = { status: string; error_code: string; from: string; to: string };

const EMPTY_FILTERS: RunFilters = { status: '', error_code: '', from: '', to: '' };

const STATUS_LABELS: Record<string, string> = {
  pending: '排队中',
  queued: '排队中',
  running: '运行中',
  awaiting_approval: '等待审批',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
  timed_out: '已超时',
};

function statusLabel(status?: string): string {
  if (!status) return '未知';
  return STATUS_LABELS[status] || status;
}

function statusTone(status?: string): string {
  if (status === 'completed') return 'bg-emerald-50 text-emerald-700';
  if (status === 'running') return 'bg-blue-50 text-blue-700';
  if (status === 'failed' || status === 'timed_out') return 'bg-red-50 text-red-700';
  if (status === 'cancelled') return 'bg-gray-100 text-gray-600';
  return 'bg-amber-50 text-amber-700';
}

function formatTime(value?: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN');
}

function formatDuration(ms?: number | null): string {
  if (ms === null || ms === undefined) return '—';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const seconds = ms / 1000;
  if (seconds < 60) return `${seconds.toFixed(1)} 秒`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes} 分 ${Math.round(seconds - minutes * 60)} 秒`;
}

function formatBytes(value?: number): string {
  if (value === null || value === undefined) return '—';
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

function shortId(value?: string | null): string {
  if (!value) return '—';
  return value.length > 12 ? `${value.slice(0, 8)}…` : value;
}

/** Renders the trace summary, hiding token/cost fields the caller cannot see. */
function TraceSummaryCards({ summary }: { summary?: TraceSummary }) {
  const hidden = summary?.total_tokens === null || summary?.cost_usd === null;
  const cards = [
    { label: '耗时', value: formatDuration(summary?.duration_ms) },
    { label: '步骤数', value: summary?.step_count ?? '—' },
    { label: '失败步骤', value: summary?.failed_step_count ?? '—' },
    { label: '重试次数', value: summary?.retry_count ?? '—' },
    {
      label: '总 Token',
      value: summary?.total_tokens === null || summary?.total_tokens === undefined
        ? '—'
        : String(summary.total_tokens),
    },
    {
      label: '成本（USD）',
      value: summary?.cost_usd === null || summary?.cost_usd === undefined
        ? '—'
        : `$${Number(summary.cost_usd).toFixed(4)}`,
    },
  ];
  return (
    <div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
        {cards.map((card) => (
          <div key={card.label} data-testid="trace-summary-card" className="rounded-lg border border-gray-100 bg-white p-3">
            <div className="text-xs text-gray-500">{card.label}</div>
            <div className="mt-1 text-sm font-semibold text-gray-800">{card.value}</div>
          </div>
        ))}
      </div>
      {hidden && (
        <p data-testid="trace-cost-hidden" className="mt-2 text-xs text-gray-400">
          成本与 Token 用量仅在具备 ai_finops 授权时可见。
        </p>
      )}
    </div>
  );
}

/** Renders one trace step with its arguments/observation masked. */
function TraceStepCard({ step }: { step: TraceStep }) {
  return (
    <div data-testid="trace-step" className="rounded-lg border border-gray-100 bg-white p-3 text-xs shadow-sm">
      <div className="flex items-center gap-2">
        <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] text-indigo-600">
          #{step.index ?? '—'}
        </span>
        <span className="font-semibold text-gray-700">{redactedText(step.tool)}</span>
        <span className="ml-auto text-[10px] text-gray-400">{formatTime(step.created_at)}</span>
      </div>
      {step.thought ? (
        <div className="mt-2 text-gray-600">
          <span className="text-gray-400">思考：</span>
          {redactedText(step.thought)}
        </div>
      ) : null}
      {step.arguments !== undefined && step.arguments !== null ? (
        <pre className="mt-2 overflow-x-auto rounded bg-gray-50 p-2 font-mono text-[11px] text-gray-600">
          {redactedJson(step.arguments)}
        </pre>
      ) : null}
      {step.observation ? (
        <div className="mt-2 whitespace-pre-wrap break-words text-gray-600">
          <span className="text-gray-400">观察：</span>
          {redactedText(step.observation)}
        </div>
      ) : null}
      {step.error ? (
        <div className="mt-2 rounded bg-red-50 p-2 text-red-700">
          <span className="text-red-400">错误：</span>
          {redactedText(step.error)}
        </div>
      ) : null}
    </div>
  );
}

/** Renders the delivery artifacts table, never linking an unavailable URL. */
function ArtifactsTable({ artifacts }: { artifacts: TraceArtifact[] }) {
  if (artifacts.length === 0) {
    return <p className="text-xs text-gray-400">暂无交付制品。</p>;
  }
  return (
    <div className="overflow-auto rounded-lg border border-gray-100">
      <table className="w-full text-xs">
        <thead className="bg-gray-50 text-gray-500">
          <tr>
            <th className="px-3 py-2 text-left font-medium">类型</th>
            <th className="px-3 py-2 text-left font-medium">大小</th>
            <th className="px-3 py-2 text-left font-medium">SHA256</th>
            <th className="px-3 py-2 text-left font-medium">链接</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {artifacts.map((artifact, index) => {
            const artifactUrl = safeHttpUrl(artifact.url);
            const prUrl = safeHttpUrl(artifact.pr_url);
            return (
              <tr key={artifact.id || index} data-testid="trace-artifact-row">
                <td className="px-3 py-2 font-medium text-gray-700">{artifact.kind || '未知'}</td>
                <td className="px-3 py-2 text-gray-600">{formatBytes(artifact.size_bytes)}</td>
                <td className="px-3 py-2 font-mono text-gray-500">{shortId(artifact.sha256)}</td>
                <td className="px-3 py-2">
                  <div className="flex flex-wrap items-center gap-2">
                    {artifactUrl ? (
                      <a
                        href={artifactUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-indigo-600 hover:underline"
                      >
                        下载制品 <ExternalLink className="h-3 w-3" />
                      </a>
                    ) : (
                      <span data-testid="artifact-link-unavailable" className="text-gray-400">制品链接不可用</span>
                    )}
                    {prUrl ? (
                      <a
                        href={prUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-indigo-600 hover:underline"
                      >
                        查看 PR <ExternalLink className="h-3 w-3" />
                      </a>
                    ) : null}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Renders attempts, approvals and replayed events for a selected run. */
function TraceLists({ attempts, approvals, events }: {
  attempts: TraceAttempt[];
  approvals: TraceApproval[];
  events: RunEvent[];
}) {
  return (
    <div className="space-y-4">
      <div>
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-500">
          执行尝试 ({attempts.length})
        </h4>
        {attempts.length === 0 ? (
          <p className="text-xs text-gray-400">暂无执行尝试记录。</p>
        ) : (
          <div className="overflow-auto rounded-lg border border-gray-100">
            <table className="w-full text-xs">
              <thead className="bg-gray-50 text-gray-500">
                <tr>
                  <th className="px-3 py-2 text-left font-medium">状态</th>
                  <th className="px-3 py-2 text-left font-medium">错误码</th>
                  <th className="px-3 py-2 text-left font-medium">重试</th>
                  <th className="px-3 py-2 text-left font-medium">开始</th>
                  <th className="px-3 py-2 text-left font-medium">结束</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {attempts.map((attempt, index) => (
                  <tr key={attempt.id || index}>
                    <td className="px-3 py-2">
                      <span className={`rounded-full px-2 py-0.5 ${statusTone(attempt.status)}`}>
                        {statusLabel(attempt.status)}
                      </span>
                    </td>
                    <td className="px-3 py-2 font-mono text-gray-600">{attempt.error_code || '—'}</td>
                    <td className="px-3 py-2 text-gray-600">{attempt.retry_count ?? 0}</td>
                    <td className="px-3 py-2 text-gray-600">{formatTime(attempt.started_at)}</td>
                    <td className="px-3 py-2 text-gray-600">{formatTime(attempt.finished_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div>
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-500">
          关联审批 ({approvals.length})
        </h4>
        {approvals.length === 0 ? (
          <p className="text-xs text-gray-400">暂无关联审批。</p>
        ) : (
          <ul className="space-y-2">
            {approvals.map((approval, index) => (
              <li key={approval.id || index} className="flex items-center gap-2 rounded-lg border border-gray-100 bg-white p-2 text-xs">
                <span className="font-medium text-gray-700">{redactedText(approval.title)}</span>
                <span className="rounded-full bg-gray-100 px-2 py-0.5 text-gray-600">{approval.status || '未知'}</span>
                <span className="ml-auto text-gray-400">{formatTime(approval.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-500">
          持久化事件重放 ({events.length})
        </h4>
        {events.length === 0 ? (
          <p className="text-xs text-gray-400">暂无持久化事件。</p>
        ) : (
          <div className="space-y-2">
            {events.map((event, index) => (
              <div key={event.id || index} data-testid="trace-event" className="flex items-start gap-2 rounded-lg border border-gray-100 bg-white p-2 text-xs">
                <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] text-indigo-600">
                  #{event.seq ?? index}
                </span>
                <span className="font-semibold text-gray-700">[{event.kind || 'event'}]</span>
                <pre className="flex-1 overflow-x-auto whitespace-pre-wrap break-words font-mono text-[11px] text-gray-600">
                  {redactedJson(event.payload)}
                </pre>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

/** Renders the selected run trace body (summary, steps, artifacts, lists). */
function TraceDetail({ trace, events }: { trace: TracePayload; events: RunEvent[] }) {
  const steps = trace.steps || [];
  const attempts = trace.attempts || [];
  const approvals = trace.approvals || [];
  const artifacts = trace.artifacts || [];
  return (
    <div className="space-y-4 rounded-xl border border-gray-100 bg-gray-50/50 p-4" data-testid="trace-detail">
      <TraceSummaryCards summary={trace.summary} />
      <div>
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-500">
          执行步骤 ({steps.length})
        </h4>
        {steps.length === 0 ? (
          <p className="text-xs text-gray-400">暂无步骤记录。</p>
        ) : (
          <div className="space-y-2">
            {steps.map((step, index) => (
              <TraceStepCard key={step.index ?? index} step={step} />
            ))}
          </div>
        )}
      </div>
      <div>
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-500">
          交付制品 ({artifacts.length})
        </h4>
        <ArtifactsTable artifacts={artifacts} />
      </div>
      <TraceLists attempts={attempts} approvals={approvals} events={events} />
    </div>
  );
}

/** Renders the run filters form. */
function RunFilterBar({ draft, onChange, onApply, onReset }: {
  draft: RunFilters;
  onChange: (next: RunFilters) => void;
  onApply: () => void;
  onReset: () => void;
}) {
  return (
    <form
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        onApply();
      }}
    >
      <label className="flex flex-col gap-1 text-xs text-gray-500">
        状态
        <select
          aria-label="运行状态"
          value={draft.status}
          onChange={(event) => onChange({ ...draft, status: event.target.value })}
          className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs text-gray-700 outline-none focus:ring-2 focus:ring-indigo-500"
        >
          <option value="">全部</option>
          {Object.entries(STATUS_LABELS).map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-xs text-gray-500">
        错误码
        <input
          aria-label="错误码"
          value={draft.error_code}
          onChange={(event) => onChange({ ...draft, error_code: event.target.value })}
          placeholder="如 reconciliation_required"
          className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs text-gray-700 outline-none focus:ring-2 focus:ring-indigo-500"
        />
      </label>
      <label className="flex flex-col gap-1 text-xs text-gray-500">
        开始日期
        <input
          type="date"
          aria-label="开始日期"
          value={draft.from}
          onChange={(event) => onChange({ ...draft, from: event.target.value })}
          className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs text-gray-700 outline-none focus:ring-2 focus:ring-indigo-500"
        />
      </label>
      <label className="flex flex-col gap-1 text-xs text-gray-500">
        结束日期
        <input
          type="date"
          aria-label="结束日期"
          value={draft.to}
          onChange={(event) => onChange({ ...draft, to: event.target.value })}
          className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs text-gray-700 outline-none focus:ring-2 focus:ring-indigo-500"
        />
      </label>
      <button
        type="submit"
        className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
      >
        <Search className="h-3.5 w-3.5" />查询
      </button>
      <button
        type="button"
        onClick={onReset}
        className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-xs text-gray-600 hover:bg-gray-50"
      >
        重置
      </button>
    </form>
  );
}

/** Lists the agent runs visible to the caller and lets them open one trace. */
export function AgentRunTracePanel({ projectId = null }: { projectId?: string | null }) {
  const [runs, setRuns] = useState<AgentRunRow[]>([]);
  const [runsTotal, setRunsTotal] = useState(0);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState('');
  const [draft, setDraft] = useState<RunFilters>(EMPTY_FILTERS);
  const [applied, setApplied] = useState<RunFilters>(EMPTY_FILTERS);
  const [reloadTick, setReloadTick] = useState(0);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [trace, setTrace] = useState<TracePayload | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [traceLoading, setTraceLoading] = useState(false);
  const [traceError, setTraceError] = useState('');

  const loadRuns = useCallback(async () => {
    setListLoading(true);
    setListError('');
    const params: Record<string, string | number> = { limit: 50 };
    if (projectId) params.project_id = projectId;
    if (applied.status) params.status = applied.status;
    if (applied.error_code.trim()) params.error_code = applied.error_code.trim();
    if (applied.from) params.from = `${applied.from}T00:00:00Z`;
    if (applied.to) params.to = `${applied.to}T23:59:59Z`;
    try {
      const response = await agentRunsApi.list(params);
      const data = response.data as { items?: AgentRunRow[]; total?: number } | AgentRunRow[] | null;
      const items = Array.isArray(data) ? data : Array.isArray(data?.items) ? data.items : [];
      setRuns(items);
      setRunsTotal(Array.isArray(data) ? items.length : Number(data?.total ?? items.length));
    } catch (error) {
      setRuns([]);
      setRunsTotal(0);
      setListError(`运行列表加载失败：${describeApiError(error, '请求失败，请重试')}`);
    } finally {
      setListLoading(false);
    }
  }, [projectId, applied]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns, reloadTick]);

  useEffect(() => {
    if (!selectedRunId) {
      setTrace(null);
      setEvents([]);
      setTraceError('');
      return;
    }
    let active = true;
    setTraceLoading(true);
    setTraceError('');
    const load = async () => {
      try {
        const [traceRes, eventsRes] = await Promise.all([
          agentRunsApi.trace(selectedRunId),
          agentRunsApi.events(selectedRunId, 0),
        ]);
        if (!active) return;
        setTrace((traceRes.data || null) as TracePayload | null);
        setEvents(Array.isArray(eventsRes.data) ? (eventsRes.data as RunEvent[]) : []);
      } catch (error) {
        if (!active) return;
        setTrace(null);
        setEvents([]);
        setTraceError(`运行追踪加载失败：${describeApiError(error, '请求失败，请重试')}`);
      } finally {
        if (active) setTraceLoading(false);
      }
    };
    void load();
    return () => { active = false; };
  }, [selectedRunId, reloadTick]);

  return (
    <section className="space-y-4 rounded-xl border border-gray-100 bg-white p-4 shadow-sm" data-testid="agent-run-trace-panel">
      <div className="flex flex-wrap items-center gap-2">
        <Cpu className="h-4 w-4 text-indigo-600" />
        <h2 className="font-semibold text-gray-800">Agent 运行追踪</h2>
        <span className="text-xs text-gray-400">共 {runsTotal} 条</span>
        <button
          type="button"
          onClick={() => setReloadTick((tick) => tick + 1)}
          className="ml-auto inline-flex items-center gap-1 rounded-lg border border-gray-200 bg-white px-2.5 py-1 text-xs text-gray-600 hover:bg-gray-50"
        >
          <RefreshCw className="h-3.5 w-3.5" />刷新
        </button>
      </div>

      <RunFilterBar
        draft={draft}
        onChange={setDraft}
        onApply={() => setApplied({ ...draft })}
        onReset={() => { setDraft(EMPTY_FILTERS); setApplied(EMPTY_FILTERS); }}
      />

      {listError && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
          <span>{listError}</span>
          <button type="button" onClick={() => setReloadTick((tick) => tick + 1)} className="rounded border border-red-200 bg-white px-2 py-1 text-red-700 hover:bg-red-100">
            重试
          </button>
        </div>
      )}

      <div className="overflow-auto rounded-lg border border-gray-100">
        <table className="w-full text-xs">
          <thead className="bg-gray-50 text-gray-500">
            <tr>
              <th className="px-3 py-2 text-left font-medium">运行</th>
              <th className="px-3 py-2 text-left font-medium">状态</th>
              <th className="px-3 py-2 text-left font-medium">目标</th>
              <th className="px-3 py-2 text-left font-medium">错误码</th>
              <th className="px-3 py-2 text-left font-medium">创建时间</th>
              <th className="px-3 py-2 text-left font-medium">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {listLoading && (
              <tr><td colSpan={6} className="px-3 py-6 text-center text-gray-400">加载中…</td></tr>
            )}
            {!listLoading && !listError && runs.length === 0 && (
              <tr><td colSpan={6} className="px-3 py-6 text-center text-gray-400">当前筛选条件下没有可查看的运行记录。</td></tr>
            )}
            {!listLoading && runs.map((run) => (
              <tr key={run.id} data-testid="agent-run-row" className="hover:bg-gray-50">
                <td className="px-3 py-2 font-mono text-gray-500">{shortId(run.id)}</td>
                <td className="px-3 py-2">
                  <span className={`rounded-full px-2 py-0.5 ${statusTone(run.status)}`}>{statusLabel(run.status)}</span>
                </td>
                <td className="max-w-[220px] truncate px-3 py-2 text-gray-600">{redactedText(run.goal)}</td>
                <td className="px-3 py-2 font-mono text-gray-500">{run.error_code || '—'}</td>
                <td className="px-3 py-2 text-gray-500">{formatTime(run.created_at)}</td>
                <td className="px-3 py-2">
                  <button
                    type="button"
                    aria-label={`查看运行 ${run.id} 追踪`}
                    onClick={() => setSelectedRunId(run.id)}
                    className="rounded-lg border border-gray-200 bg-white px-2 py-1 text-gray-700 hover:bg-gray-100"
                  >
                    查看追踪
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {selectedRunId && (
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-semibold text-gray-800">运行 {shortId(selectedRunId)} 追踪</h3>
            <button
              type="button"
              onClick={() => setSelectedRunId(null)}
              className="ml-auto text-xs text-gray-500 underline underline-offset-2"
            >
              关闭追踪
            </button>
          </div>
          {traceLoading && <p className="text-xs text-gray-400">加载追踪中…</p>}
          {traceError && (
            <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
              <span className="inline-flex items-center gap-1"><AlertCircle className="h-3.5 w-3.5" />{traceError}</span>
              <button type="button" onClick={() => setReloadTick((tick) => tick + 1)} className="rounded border border-red-200 bg-white px-2 py-1 text-red-700 hover:bg-red-100">
                重试
              </button>
            </div>
          )}
          {!traceLoading && !traceError && trace && <TraceDetail trace={trace} events={events} />}
        </div>
      )}
    </section>
  );
}

export default AgentRunTracePanel;
