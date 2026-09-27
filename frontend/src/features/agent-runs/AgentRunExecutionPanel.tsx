/** R20: Agent Run execution and recovery modal/panel from WorkItems page. */

import {
  Cpu,
  RefreshCw,
  StopCircle,
  X,
  Clock,
  AlertCircle,
} from 'lucide-react';
import { useAgentRunStream } from './useAgentRunStream';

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

function getBlocker(run: { status: string; error_code?: string | null } | null) {
  if (!run) return null;
  if (run.status === 'awaiting_approval') {
    return '此运行正在等待审批。完成审批后，worker 才会继续执行。';
  }
  if (run.error_code === 'reconciliation_required') {
    return '执行结果需要人工核对。请检查下方事件和外部系统状态，确认前不要重试。';
  }
  if (run.error_code && /(budget|attempt|token_limit|circuit_breaker)/i.test(run.error_code)) {
    return '此运行已达到预算上限。请检查预算与尝试次数配置后再启动新运行。';
  }
  return null;
}

export function AgentRunExecutionPanel({
  runId,
  onClose,
}: {
  runId: string;
  onClose: () => void;
}) {
  const {
    run,
    events,
    loading,
    cancelling,
    error,
    connectionState,
    requestCancel,
    refresh,
  } = useAgentRunStream(runId);

  const isTerminal = ['completed', 'failed', 'cancelled', 'timed_out'].includes(
    run?.status || ''
  );
  const blocker = getBlocker(run);
  const statusLabel = run?.status
    ? STATUS_LABELS[run.status] || run.status
    : loading ? '加载中…' : '未知';
  const connectionLabel = {
    idle: '未连接',
    connecting: '正在连接运行事件…',
    live: '事件已同步',
    stale: '连接中断，保留已知信息并自动重试',
    terminal: '运行已结束，可刷新查看最新记录',
  }[connectionState];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-testid="agent-run-execution-panel"
    >
      <div className="flex h-full max-h-[640px] w-full max-w-2xl flex-col rounded-2xl bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-gray-100 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-purple-50 text-purple-600">
              <Cpu className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-base font-semibold text-gray-900">
                Agent 编码执行详情
              </h3>
              <p className="text-xs text-gray-500 font-mono">Run: {runId}</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {/* Header Status Banner */}
          <div className="flex items-center justify-between rounded-xl border border-gray-100 bg-gray-50 p-4">
            <div className="flex items-center gap-3">
              <span className="text-xs text-gray-500">当前运行状态:</span>
              <span
                data-testid="run-status"
                data-status={run?.status || 'unknown'}
                className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                  run?.status === 'completed'
                    ? 'bg-emerald-100 text-emerald-800'
                    : run?.status === 'running'
                    ? 'bg-blue-100 text-blue-800 animate-pulse'
                    : run?.status === 'cancelled'
                    ? 'bg-gray-200 text-gray-700'
                    : 'bg-amber-100 text-amber-800'
                }`}
              >
                {statusLabel}
              </span>
            </div>

            <div className="flex items-center gap-2">
              <button
                onClick={refresh}
                className="flex items-center gap-1 rounded-lg border border-gray-200 bg-white px-2.5 py-1 text-xs text-gray-600 hover:bg-gray-50"
              >
                <RefreshCw className="h-3.5 w-3.5" /> 刷新
              </button>
              {!isTerminal && (
                <button
                  onClick={requestCancel}
                  disabled={cancelling || Boolean(run?.cancel_requested)}
                  className="flex items-center gap-1 rounded-lg border border-red-200 bg-red-50 px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-100 disabled:opacity-50"
                >
                  <StopCircle className="h-3.5 w-3.5" />
                  {cancelling
                    ? '正在提交取消…'
                    : run?.cancel_requested ? '等待停止确认' : '请求取消'}
                </button>
              )}
            </div>
          </div>

          <div
            role="status"
            data-testid="stream-connection"
            className={`flex items-center gap-2 rounded-lg px-3 py-2 text-xs ${
              connectionState === 'stale'
                ? 'bg-amber-50 text-amber-800'
                : 'bg-gray-50 text-gray-500'
            }`}
          >
            {connectionState === 'stale' && <AlertCircle className="h-3.5 w-3.5" />}
            {connectionLabel}
            {connectionState === 'stale' && (
              <button onClick={refresh} className="ml-auto underline underline-offset-2">
                立即重连
              </button>
            )}
          </div>

          {run?.cancel_requested && !isTerminal && (
            <div data-testid="cancel-pending" className="rounded-lg bg-amber-50 p-3 text-xs text-amber-800">
              取消请求已提交，等待 worker 确认停止。
            </div>
          )}

          {blocker && (
            <div data-testid="run-blocker" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
              <p>{blocker}</p>
              {run?.status === 'awaiting_approval' && run.approval_request_id && (
                <a
                  className="mt-2 inline-block font-medium underline underline-offset-2"
                  href={`/approvals?approval_id=${encodeURIComponent(run.approval_request_id)}`}
                >
                  打开审批
                </a>
              )}
            </div>
          )}

          {error && (
            <div role="alert" className="rounded-lg bg-red-50 p-3 text-xs text-red-700">
              {error}
            </div>
          )}

          {/* Goal */}
          {run?.goal && (
            <div>
              <h4 className="text-xs font-semibold text-gray-500 uppercase tracking-wider">
                目标说明
              </h4>
              <p className="mt-1 rounded-lg border border-gray-100 bg-white p-3 text-sm text-gray-800 shadow-sm">
                {run.goal}
              </p>
            </div>
          )}

          {/* Event Stream Timeline */}
          <div>
            <h4 className="text-xs font-semibold text-gray-500 uppercase tracking-wider mb-2">
              检查点与事件流 ({events.length})
            </h4>

            {events.length === 0 ? (
              <div className="flex min-h-[140px] items-center justify-center rounded-xl border border-dashed border-gray-200 p-6 text-xs text-gray-400">
                <Clock className="mr-1.5 h-4 w-4" /> 暂无事件，等待 worker 派发...
              </div>
            ) : (
              <div className="space-y-2">
                {events.map((evt) => (
                  <div
                    key={evt.seq}
                    className="flex items-start gap-3 rounded-lg border border-gray-100 bg-white p-3 text-xs shadow-sm"
                    data-testid={`event-item-${evt.seq}`}
                  >
                    <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] text-indigo-600">
                      #{evt.seq}
                    </span>
                    <span className="font-semibold text-gray-700">
                      [{evt.type}]
                    </span>
                    {evt.attempt !== undefined && (
                      <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[10px] text-gray-500">
                        attempt {evt.attempt}
                      </span>
                    )}
                    <span className="flex-1 font-mono text-gray-600">
                      {JSON.stringify(evt.payload)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="border-t border-gray-100 bg-gray-50 px-6 py-3 flex justify-end">
          <button
            onClick={onClose}
            className="rounded-lg border border-gray-300 bg-white px-4 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50"
          >
            关闭
          </button>
        </div>
      </div>
    </div>
  );
}
