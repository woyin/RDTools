import { useState, type ComponentType } from 'react';
import { CheckCircle2, XCircle, Clock, AlertTriangle, RefreshCw } from 'lucide-react';

type StatusIndicator = {
  icon: ComponentType<{ className?: string }>;
  color: string;
  bg: string;
  label: string;
};

const STATUS_INDICATORS: Record<string, StatusIndicator> = {
  success: { icon: CheckCircle2, color: 'text-green-500', bg: 'bg-green-50', label: '成功' },
  failed: { icon: XCircle, color: 'text-red-500', bg: 'bg-red-50', label: '失败' },
  pending: { icon: Clock, color: 'text-yellow-500', bg: 'bg-yellow-50', label: '等待中' },
  retrying: { icon: RefreshCw, color: 'text-blue-500', bg: 'bg-blue-50', label: '重试中' },
  timeout: { icon: AlertTriangle, color: 'text-orange-500', bg: 'bg-orange-50', label: '超时' },
};

type WebhookLog = {
  id: string | number;
  status?: string;
  event_type?: string;
  event?: string;
  url?: string;
  response_code?: number;
  duration_ms?: number;
  created_at?: string;
  error_message?: string;
  response_body?: string;
  request_body?: string | object;
};

export default function WebhookLogTable({ logs = [], loading = false, onRetry }: {
  logs?: WebhookLog[];
  loading?: boolean;
  onRetry?: (id: string | number) => void;
}) {
  const [expandedId, setExpandedId] = useState<string | number | null>(null);

  if (loading) {
    return <div className="py-8 text-center text-sm text-gray-400">加载中...</div>;
  }

  if (!logs.length) {
    return <div className="py-8 text-center text-sm text-gray-400">暂无投递日志</div>;
  }

  return (
    <div className="overflow-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-gray-100">
            <th className="py-2 px-3 text-left text-xs font-medium text-gray-500">状态</th>
            <th className="py-2 px-3 text-left text-xs font-medium text-gray-500">事件</th>
            <th className="py-2 px-3 text-left text-xs font-medium text-gray-500">URL</th>
            <th className="py-2 px-3 text-left text-xs font-medium text-gray-500">响应码</th>
            <th className="py-2 px-3 text-left text-xs font-medium text-gray-500">耗时</th>
            <th className="py-2 px-3 text-left text-xs font-medium text-gray-500">时间</th>
            <th className="py-2 px-3 text-left text-xs font-medium text-gray-500">操作</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-50">
          {logs.map((log) => (
            <LogRow
              key={log.id}
              log={log}
              isExpanded={expandedId === log.id}
              onToggle={() => setExpandedId(expandedId === log.id ? null : log.id)}
              onRetry={onRetry}
            />
          ))}
        </tbody>
      </table>

      {/* Expanded error detail */}
      {expandedId && <ExpandedLogDetail logs={logs} expandedId={expandedId} />}
    </div>
  );
}

function responseCodeClass(code?: number) {
  if (code === undefined) return 'text-gray-600';
  if (code >= 200 && code < 300) return 'text-green-600';
  if (code >= 400) return 'text-red-600';
  return 'text-gray-600';
}

function LogStatusBadge({ status }: { status?: string }) {
  const meta = STATUS_INDICATORS[status || ''] || STATUS_INDICATORS.pending;
  const Icon = meta.icon;
  return (
    <div className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 ${meta.bg}`}>
      <Icon className={`w-3 h-3 ${meta.color}`} />
      <span className={`text-xs font-medium ${meta.color}`}>{meta.label}</span>
    </div>
  );
}

function LogRowActions({ log, isExpanded, onToggle, onRetry }: {
  log: WebhookLog;
  isExpanded: boolean;
  onToggle: () => void;
  onRetry?: (id: string | number) => void;
}) {
  return (
    <div className="flex items-center gap-1">
      {log.error_message && (
        <button
          onClick={onToggle}
          className="rounded px-2 py-1 text-xs text-gray-500 hover:bg-gray-100"
        >
          {isExpanded ? '收起' : '详情'}
        </button>
      )}
      {log.status === 'failed' && onRetry && (
        <button
          onClick={() => onRetry(log.id)}
          className="rounded px-2 py-1 text-xs text-indigo-600 hover:bg-indigo-50"
        >
          重试
        </button>
      )}
    </div>
  );
}

function LogRow({ log, isExpanded, onToggle, onRetry }: {
  log: WebhookLog;
  isExpanded: boolean;
  onToggle: () => void;
  onRetry?: (id: string | number) => void;
}) {
  return (
    <tr className="hover:bg-gray-50">
      <td className="py-2 px-3"><LogStatusBadge status={log.status} /></td>
      <td className="py-2 px-3">
        <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600">
          {log.event_type || log.event || '-'}
        </span>
      </td>
      <td className="py-2 px-3 max-w-[200px]">
        <span className="block truncate text-xs text-gray-600" title={log.url}>
          {log.url || '-'}
        </span>
      </td>
      <td className="py-2 px-3">
        <span className={`text-xs font-mono ${responseCodeClass(log.response_code)}`}>
          {log.response_code || '-'}
        </span>
      </td>
      <td className="py-2 px-3 text-xs text-gray-500">
        {log.duration_ms ? `${log.duration_ms}ms` : '-'}
      </td>
      <td className="py-2 px-3 text-xs text-gray-400">
        {log.created_at ? new Date(log.created_at).toLocaleString('zh-CN') : '-'}
      </td>
      <td className="py-2 px-3">
        <LogRowActions log={log} isExpanded={isExpanded} onToggle={onToggle} onRetry={onRetry} />
      </td>
    </tr>
  );
}

function ExpandedLogDetail({ logs, expandedId }: { logs: WebhookLog[]; expandedId: string | number }) {
  const log = logs.find((l) => l.id === expandedId);
  if (!log) return null;
  return (
    <div className="border-t border-gray-100 bg-gray-50 px-4 py-3">
      <p className="text-xs font-medium text-gray-600 mb-1">错误信息</p>
      <pre className="whitespace-pre-wrap text-xs text-red-600 bg-red-50 rounded-lg p-3">
        {log.error_message || log.response_body || '无详细信息'}
      </pre>
      {log.request_body && (
        <>
          <p className="text-xs font-medium text-gray-600 mt-2 mb-1">请求体</p>
          <pre className="whitespace-pre-wrap text-xs text-gray-600 bg-white rounded-lg p-3 border border-gray-200 max-h-40 overflow-auto">
            {typeof log.request_body === 'string' ? log.request_body : JSON.stringify(log.request_body, null, 2)}
          </pre>
        </>
      )}
    </div>
  );
}
