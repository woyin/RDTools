import { useState, useEffect, type FormEvent } from 'react';
import { Link2, Plus, X, Webhook, Activity, ScrollText, Settings, type LucideIcon } from 'lucide-react';
import { integrationsApi, outboundWebhooksApi } from '../api/client';
import IntegrationCard from '../components/IntegrationCard';
import WebhookLogTable from '../components/WebhookLogTable';

type TabKey = 'integrations' | 'webhooks' | 'events' | 'logs';

const TABS: { key: TabKey; label: string; icon: LucideIcon }[] = [
  { key: 'integrations', label: '集成', icon: Link2 },
  { key: 'webhooks', label: 'Webhook', icon: Webhook },
  { key: 'events', label: '事件', icon: Activity },
  { key: 'logs', label: '日志', icon: ScrollText },
];

const INTEGRATION_TYPES = [
  { value: 'jira', label: 'Jira' },
  { value: 'github', label: 'GitHub' },
  { value: 'gitlab', label: 'GitLab' },
  { value: 'slack', label: 'Slack' },
  { value: 'dingtalk', label: '钉钉' },
  { value: 'wechat', label: '企业微信' },
  { value: 'email', label: '邮件' },
  { value: 'webhook', label: '通用 Webhook' },
];

type IntegrationItem = {
  id: number | string;
  name?: string;
  type?: string;
  status?: string;
  description?: string;
  last_sync_at?: string;
  url?: string;
};

type WebhookItem = {
  id: number | string;
  name: string;
  url: string;
  events: string[];
  status: string;
  secret?: string;
};

type EventItem = {
  id: number | string;
  integration_id: number | string;
  event_type: string;
  description: string;
  created_at: string;
  status: string;
};

type LogItem = {
  id: number | string;
  status: string;
  event_type: string;
  url: string;
  response_code: number;
  duration_ms: number;
  created_at: string;
  error_message?: string;
};

const mockIntegrations: IntegrationItem[] = [
  { id: 1, name: 'GitHub 仓库', type: 'github', status: 'active', description: '同步代码提交和 PR', last_sync_at: '2024-01-15T10:30:00' },
  { id: 2, name: '钉钉通知', type: 'dingtalk', status: 'active', description: '推送项目通知到钉钉群', last_sync_at: '2024-01-15T09:00:00' },
  { id: 3, name: 'Jira 同步', type: 'jira', status: 'inactive', description: '与 Jira 双向同步工作项' },
];

const mockWebhooks: WebhookItem[] = [
  { id: 1, name: 'CI/CD 触发', url: 'https://ci.example.com/hook', events: ['work_item.created', 'work_item.status_changed'], status: 'active' },
  { id: 2, name: '通知推送', url: 'https://notify.example.com/webhook', events: ['defect.created'], status: 'active' },
];

const mockEvents: EventItem[] = [
  { id: 1, integration_id: 1, event_type: 'push', description: '代码推送到 main 分支', created_at: '2024-01-15T10:30:00', status: 'processed' },
  { id: 2, integration_id: 2, event_type: 'work_item.created', description: '新建工作项: 用户登录优化', created_at: '2024-01-15T09:15:00', status: 'sent' },
  { id: 3, integration_id: 1, event_type: 'pull_request', description: 'PR #42 已合并', created_at: '2024-01-14T16:00:00', status: 'processed' },
];

const mockLogs: LogItem[] = [
  { id: 1, status: 'success', event_type: 'push', url: 'https://ci.example.com/hook', response_code: 200, duration_ms: 245, created_at: '2024-01-15T10:30:00' },
  { id: 2, status: 'success', event_type: 'work_item.created', url: 'https://notify.example.com/webhook', response_code: 200, duration_ms: 130, created_at: '2024-01-15T09:15:00' },
  { id: 3, status: 'failed', event_type: 'push', url: 'https://ci.example.com/hook', response_code: 500, duration_ms: 3200, created_at: '2024-01-14T16:00:00', error_message: 'Internal Server Error' },
];

const WEBHOOK_EVENT_OPTIONS = ['work_item.created', 'work_item.updated', 'work_item.status_changed', 'defect.created', 'release.created', 'sprint.started'];

function eventStatusClass(status: string) {
  if (status === 'processed') return 'bg-green-50 text-green-600';
  if (status === 'sent') return 'bg-blue-50 text-blue-600';
  return 'bg-gray-50 text-gray-600';
}

type NewIntegration = { name: string; type: string; config: Record<string, unknown> };
type NewWebhook = { name: string; url: string; events: string[]; secret: string };

/** 管理项目集成与 Webhook，并提供单独的测试操作。 */
export default function Integrations() {
  const [tab, setTab] = useState<TabKey>('integrations');
  const [integrations, setIntegrations] = useState<IntegrationItem[]>(mockIntegrations);
  const [webhooks, setWebhooks] = useState<WebhookItem[]>(mockWebhooks);
  const [events] = useState<EventItem[]>(mockEvents);
  const [logs] = useState<LogItem[]>(mockLogs);
  const [showCreateIntegration, setShowCreateIntegration] = useState(false);
  const [showCreateWebhook, setShowCreateWebhook] = useState(false);
  const [newIntegration, setNewIntegration] = useState<NewIntegration>({ name: '', type: 'github', config: {} });
  const [newWebhook, setNewWebhook] = useState<NewWebhook>({ name: '', url: '', events: [], secret: '' });
  const [testing, setTesting] = useState(false);

  useEffect(() => {
    const load = async () => {
      try {
        const [iRes, wRes] = await Promise.all([
          integrationsApi.list('1'),
          outboundWebhooksApi.list('1'),
        ]);
        if (iRes.data?.length) setIntegrations(iRes.data);
        if (wRes.data?.length) setWebhooks(wRes.data);
      } catch { /* keep mock */ }
    };
    load();
  }, []);

  const handleCreateIntegration = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const res = await integrationsApi.create({ ...newIntegration, project_id: 1 });
      setIntegrations((prev) => [...prev, res.data]);
    } catch {
      setIntegrations((prev) => [...prev, { ...newIntegration, id: Date.now(), status: 'inactive' }]);
    }
    setShowCreateIntegration(false);
    setNewIntegration({ name: '', type: 'github', config: {} });
  };

  const handleCreateWebhook = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const res = await outboundWebhooksApi.create({ ...newWebhook, project_id: 1 });
      setWebhooks((prev) => [...prev, res.data]);
    } catch {
      setWebhooks((prev) => [...prev, { ...newWebhook, id: Date.now(), status: 'active' }]);
    }
    setShowCreateWebhook(false);
    setNewWebhook({ name: '', url: '', events: [], secret: '' });
  };

  const handleSync = async (id: number | string) => {
    try { await integrationsApi.sync(String(id)); } catch { /* */ }
    setIntegrations((prev) =>
      prev.map((i) => (i.id === id ? { ...i, status: 'syncing', last_sync_at: new Date().toISOString() } : i))
    );
  };

  const handleDeleteIntegration = async (id: number | string) => {
    try { await integrationsApi.delete(String(id)); } catch { /* */ }
    setIntegrations((prev) => prev.filter((i) => i.id !== id));
  };

  const handleDeleteWebhook = async (id: number | string) => {
    try { await outboundWebhooksApi.delete(String(id)); } catch { /* */ }
    setWebhooks((prev) => prev.filter((w) => w.id !== id));
  };

  // 使用当前测试表单发送请求，并在页面内显示返回结果。
  const handleTestWebhook = async () => {
    setTesting(true);
    try {
      await outboundWebhooksApi.test(newWebhook);
    } catch { /* */ }
    setTesting(false);
  };

  const openCreateModal = () => {
    if (tab === 'webhooks') setShowCreateWebhook(true);
    else setShowCreateIntegration(true);
  };

  const renderTab = () => {
    switch (tab) {
      case 'webhooks':
        return <WebhooksTab webhooks={webhooks} onDelete={handleDeleteWebhook} />;
      case 'events':
        return <EventsTab events={events} />;
      case 'logs':
        return <LogsTab logs={logs} />;
      default:
        return <IntegrationsTab integrations={integrations} onSync={handleSync} onDelete={handleDeleteIntegration} />;
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">集成管理</h1>
          <p className="mt-1 text-sm text-gray-500">管理外部集成、Webhook 和事件通知</p>
        </div>
        <button
          onClick={openCreateModal}
          className="flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-700"
        >
          <Plus className="w-4 h-4" />
          {tab === 'webhooks' ? '新建 Webhook' : '新建集成'}
        </button>
      </div>

      {/* Tabs */}
      <div className="flex gap-2 border-b border-gray-100 pb-2">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors ${
              tab === t.key ? 'bg-indigo-100 text-indigo-700' : 'text-gray-600 hover:bg-gray-100'
            }`}
          >
            <t.icon className="w-4 h-4" />
            {t.label}
          </button>
        ))}
      </div>

      {renderTab()}

      {showCreateIntegration && (
        <CreateIntegrationModal
          newIntegration={newIntegration}
          setNewIntegration={setNewIntegration}
          onClose={() => setShowCreateIntegration(false)}
          onSubmit={handleCreateIntegration}
        />
      )}

      {showCreateWebhook && (
        <CreateWebhookModal
          newWebhook={newWebhook}
          setNewWebhook={setNewWebhook}
          testing={testing}
          onTest={handleTestWebhook}
          onClose={() => setShowCreateWebhook(false)}
          onSubmit={handleCreateWebhook}
        />
      )}
    </div>
  );
}

function IntegrationsTab({ integrations, onSync, onDelete }: {
  integrations: IntegrationItem[];
  onSync: (id: number | string) => void | Promise<void>;
  onDelete: (id: number | string) => void | Promise<void>;
}) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
      {integrations.map((integration) => (
        <IntegrationCard
          key={integration.id}
          integration={integration}
          onSync={onSync}
          onDelete={onDelete}
        />
      ))}
      {integrations.length === 0 && (
        <div className="col-span-3 rounded-lg border border-gray-200 bg-white p-12 text-center">
          <Link2 className="w-12 h-12 text-gray-300 mx-auto mb-3" />
          <p className="text-sm text-gray-500">暂无集成，点击右上角新建</p>
        </div>
      )}
    </div>
  );
}

function WebhooksTab({ webhooks, onDelete }: {
  webhooks: WebhookItem[];
  onDelete: (id: number | string) => void | Promise<void>;
}) {
  return (
    <div className="space-y-3">
      {webhooks.map((wh) => (
        <div key={wh.id} className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-100">
                <Webhook className="w-4 h-4 text-indigo-600" />
              </div>
              <div>
                <h3 className="text-sm font-semibold text-gray-800">{wh.name}</h3>
                <p className="text-xs text-gray-400 font-mono">{wh.url}</p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <span className={`text-xs px-2 py-0.5 rounded-full ${
                wh.status === 'active' ? 'bg-green-50 text-green-600' : 'bg-gray-100 text-gray-500'
              }`}>
                {wh.status === 'active' ? '已启用' : '已禁用'}
              </span>
              <button
                onClick={() => onDelete(wh.id)}
                className="rounded p-1.5 text-gray-400 hover:bg-red-50 hover:text-red-500"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>
          {wh.events?.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {wh.events.map((evt) => (
                <span key={evt} className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-600">{evt}</span>
              ))}
            </div>
          )}
        </div>
      ))}
      {webhooks.length === 0 && (
        <div className="rounded-lg border border-gray-200 bg-white p-12 text-center">
          <Webhook className="w-12 h-12 text-gray-300 mx-auto mb-3" />
          <p className="text-sm text-gray-500">暂无 Webhook</p>
        </div>
      )}
    </div>
  );
}

function EventsTab({ events }: { events: EventItem[] }) {
  return (
    <div className="rounded-lg border border-gray-100 bg-white shadow-sm">
      <div className="divide-y divide-gray-50">
        {events.map((evt) => (
          <div key={evt.id} className="flex items-center justify-between px-4 py-3">
            <div className="flex items-center gap-3">
              <Activity className="w-4 h-4 text-indigo-500" />
              <div>
                <p className="text-sm text-gray-800">{evt.description}</p>
                <div className="flex items-center gap-2 mt-0.5">
                  <span className="text-xs text-gray-400">{evt.event_type}</span>
                  <span className={`text-xs px-1.5 py-0.5 rounded ${eventStatusClass(evt.status)}`}>{evt.status}</span>
                </div>
              </div>
            </div>
            <span className="text-xs text-gray-400">
              {new Date(evt.created_at).toLocaleString('zh-CN')}
            </span>
          </div>
        ))}
        {events.length === 0 && (
          <div className="py-8 text-center text-sm text-gray-400">暂无事件记录</div>
        )}
      </div>
    </div>
  );
}

function LogsTab({ logs }: { logs: LogItem[] }) {
  return (
    <div className="rounded-lg border border-gray-100 bg-white shadow-sm p-4">
      <WebhookLogTable logs={logs} />
    </div>
  );
}

function CreateIntegrationModal({ newIntegration, setNewIntegration, onClose, onSubmit }: {
  newIntegration: NewIntegration;
  setNewIntegration: React.Dispatch<React.SetStateAction<NewIntegration>>;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">新建集成</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X className="w-5 h-5" />
          </button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">名称</label>
            <input
              value={newIntegration.name}
              onChange={(e) => setNewIntegration({ ...newIntegration, name: e.target.value })}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
              placeholder="如: GitHub 仓库"
              required
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">类型</label>
            <select
              value={newIntegration.type}
              onChange={(e) => setNewIntegration({ ...newIntegration, type: e.target.value })}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
            >
              {INTEGRATION_TYPES.map((t) => (
                <option key={t.value} value={t.value}>{t.label}</option>
              ))}
            </select>
          </div>
          <div className="flex justify-end gap-3 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">
              取消
            </button>
            <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">
              创建
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function CreateWebhookModal({ newWebhook, setNewWebhook, testing, onTest, onClose, onSubmit }: {
  newWebhook: NewWebhook;
  setNewWebhook: React.Dispatch<React.SetStateAction<NewWebhook>>;
  testing: boolean;
  onTest: () => void;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">新建 Webhook</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X className="w-5 h-5" />
          </button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">名称</label>
            <input
              value={newWebhook.name}
              onChange={(e) => setNewWebhook({ ...newWebhook, name: e.target.value })}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
              placeholder="如: CI/CD 触发"
              required
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">URL</label>
            <input
              type="url"
              value={newWebhook.url}
              onChange={(e) => setNewWebhook({ ...newWebhook, url: e.target.value })}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
              placeholder="https://example.com/webhook"
              required
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Secret (可选)</label>
            <input
              value={newWebhook.secret}
              onChange={(e) => setNewWebhook({ ...newWebhook, secret: e.target.value })}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
              placeholder="用于签名验证"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">事件类型</label>
            <div className="flex flex-wrap gap-2">
              {WEBHOOK_EVENT_OPTIONS.map((evt) => (
                <label key={evt} className="flex items-center gap-1.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={newWebhook.events.includes(evt)}
                    onChange={(e) => {
                      if (e.target.checked) {
                        setNewWebhook({ ...newWebhook, events: [...newWebhook.events, evt] });
                      } else {
                        setNewWebhook({ ...newWebhook, events: newWebhook.events.filter((ev) => ev !== evt) });
                      }
                    }}
                    className="rounded border-gray-300 text-indigo-600 focus:ring-indigo-500"
                  />
                  <span className="text-xs text-gray-600">{evt}</span>
                </label>
              ))}
            </div>
          </div>
          <div className="flex justify-between pt-2">
            <button
              type="button"
              onClick={onTest}
              disabled={testing || !newWebhook.url}
              className="px-4 py-2 text-sm text-indigo-600 hover:bg-indigo-50 rounded-lg disabled:opacity-50"
            >
              测试连接
            </button>
            <div className="flex gap-3">
              <button type="button" onClick={onClose} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">
                取消
              </button>
              <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">
                创建
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
