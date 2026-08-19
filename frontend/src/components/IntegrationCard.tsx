import { useState, type ComponentType } from 'react';
import { Link2, RefreshCw, Settings, Trash2, CheckCircle2, XCircle, AlertTriangle, ExternalLink } from 'lucide-react';

type TypeInfo = { label: string; color: string };
type StatusInfo = { icon: ComponentType<{ className?: string }>; label: string; color: string; bg: string };

const TYPE_ICONS: Record<string, TypeInfo> = {
  jira: { label: 'Jira', color: 'bg-blue-500' },
  github: { label: 'GitHub', color: 'bg-gray-800' },
  gitlab: { label: 'GitLab', color: 'bg-orange-500' },
  slack: { label: 'Slack', color: 'bg-purple-500' },
  dingtalk: { label: '钉钉', color: 'bg-sky-500' },
  wechat: { label: '企业微信', color: 'bg-green-500' },
  email: { label: '邮件', color: 'bg-amber-500' },
  webhook: { label: 'Webhook', color: 'bg-indigo-500' },
  generic: { label: '通用', color: 'bg-gray-500' },
};

const STATUS_CONFIG: Record<string, StatusInfo> = {
  active: { icon: CheckCircle2, label: '已连接', color: 'text-green-600', bg: 'bg-green-50' },
  inactive: { icon: XCircle, label: '未激活', color: 'text-gray-400', bg: 'bg-gray-50' },
  error: { icon: AlertTriangle, label: '连接异常', color: 'text-red-600', bg: 'bg-red-50' },
  syncing: { icon: RefreshCw, label: '同步中', color: 'text-blue-600', bg: 'bg-blue-50' },
};

type Integration = {
  id: string | number;
  type?: string;
  status?: string;
  name?: string;
  description?: string;
  last_sync_at?: string;
  url?: string;
};

export default function IntegrationCard({ integration, onSync, onDelete, onEdit }: {
  integration: Integration;
  onSync?: (id: string | number) => void | Promise<void>;
  onDelete?: (id: string | number) => void;
  onEdit?: (integration: Integration) => void;
}) {
  const [syncing, setSyncing] = useState(false);

  const typeInfo = TYPE_ICONS[integration.type || 'generic'] || TYPE_ICONS.generic;
  const statusInfo = STATUS_CONFIG[integration.status || 'inactive'] || STATUS_CONFIG.inactive;
  const StatusIcon = statusInfo.icon;

  const handleSync = async () => {
    setSyncing(true);
    await onSync?.(integration.id);
    setSyncing(false);
  };

  return (
    <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm hover:shadow-md transition-shadow">
      <div className="flex items-start justify-between">
        <div className="flex items-center gap-3">
          <div className={`flex h-10 w-10 items-center justify-center rounded-lg ${typeInfo.color}`}>
            <Link2 className="h-5 w-5 text-white" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-gray-800">{integration.name || typeInfo.label}</h3>
            <p className="text-xs text-gray-500">{typeInfo.label}</p>
          </div>
        </div>
        <div className={`flex items-center gap-1 rounded-full px-2 py-1 ${statusInfo.bg}`}>
          <StatusIcon className={`w-3.5 h-3.5 ${statusInfo.color} ${syncing ? 'animate-spin' : ''}`} />
          <span className={`text-xs font-medium ${statusInfo.color}`}>{syncing ? '同步中' : statusInfo.label}</span>
        </div>
      </div>

      {integration.description && (
        <p className="mt-3 text-xs text-gray-500 line-clamp-2">{integration.description}</p>
      )}

      <div className="mt-3 flex items-center justify-between text-xs text-gray-400">
        <span>
          {integration.last_sync_at
            ? `上次同步: ${new Date(integration.last_sync_at).toLocaleString('zh-CN')}`
            : '尚未同步'}
        </span>
      </div>

      <div className="mt-3 flex items-center gap-2 border-t border-gray-50 pt-3">
        <button
          onClick={handleSync}
          disabled={syncing}
          className="flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium text-indigo-600 hover:bg-indigo-50 disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
          同步
        </button>
        <button
          onClick={() => onEdit?.(integration)}
          className="flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50"
        >
          <Settings className="w-3.5 h-3.5" />
          设置
        </button>
        {integration.url && (
          <a
            href={integration.url}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50"
          >
            <ExternalLink className="w-3.5 h-3.5" />
            打开
          </a>
        )}
        <button
          onClick={() => onDelete?.(integration.id)}
          className="ml-auto flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium text-red-500 hover:bg-red-50"
        >
          <Trash2 className="w-3.5 h-3.5" />
          删除
        </button>
      </div>
    </div>
  );
}
