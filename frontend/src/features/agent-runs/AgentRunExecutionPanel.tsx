/** R20: Agent Run execution and recovery modal/panel from WorkItems page. */

import {
  Bot,
  CheckCircle2,
  Cpu,
  Loader2,
  RefreshCw,
  StopCircle,
  X,
  AlertCircle,
  Clock,
} from 'lucide-react';
import { useAgentRunStream } from './useAgentRunStream';

export function AgentRunExecutionPanel({
  runId,
  onClose,
}: {
  runId: string;
  onClose: () => void;
}) {
  const { run, events, loading, cancelling, error, requestCancel, refresh } =
    useAgentRunStream(runId);

  const isTerminal = ['completed', 'failed', 'cancelled', 'timed_out'].includes(
    run?.status || ''
  );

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
                {run?.status || (loading ? '加载中...' : '未知')}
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
                  disabled={cancelling}
                  className="flex items-center gap-1 rounded-lg border border-red-200 bg-red-50 px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-100 disabled:opacity-50"
                >
                  <StopCircle className="h-3.5 w-3.5" />
                  {cancelling ? '正在取消...' : '请求取消'}
                </button>
              )}
            </div>
          </div>

          {error && (
            <div className="rounded-lg bg-red-50 p-3 text-xs text-red-700">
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
