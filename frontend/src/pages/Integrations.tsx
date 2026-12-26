import { useState, useEffect, useCallback, type FormEvent } from 'react';
import { Link2, Plus, X, Webhook, Activity, ScrollText, Send, RefreshCw, type LucideIcon } from 'lucide-react';
import api, { integrationsApi, outboundWebhooksApi, projectsApi } from '../api/client';
import IntegrationCard from '../components/IntegrationCard';
import WebhookLogTable from '../components/WebhookLogTable';

type TabKey = 'integrations' | 'webhooks' | 'events' | 'logs';

const TABS: { key: TabKey; label: string; icon: LucideIcon }[] = [
  { key: 'integrations', label: '集成', icon: Link2 },
  { key: 'webhooks', label: 'Webhook', icon: Webhook },
  { key: 'events', label: 'IM 双向回调', icon: Activity },
  { key: 'logs', label: '投递日志', icon: ScrollText },
];

const INTEGRATION_TYPES = [
  { value: 'jira', label: 'Jira' },
  { value: 'github', label: 'GitHub' },
  { value: 'gitlab', label: 'GitLab' },
  { value: 'slack', label: 'Slack' },
  { value: 'feishu', label: '飞书' },
  { value: 'dingtalk', label: '钉钉' },
  { value: 'wechat', label: '企业微信' },
  { value: 'email', label: '邮件' },
  { value: 'webhook', label: '通用 Webhook' },
];

const WEBHOOK_EVENT_OPTIONS = [
  'work_item.created',
  'work_item.updated',
  'work_item.status_changed',
  'defect.created',
  'release.created',
  'sprint.started',
];

type ProjectOption = { id: string; name: string; key?: string };

type IntegrationItem = {
  id: number | string;
  name?: string;
  type?: string;
  integration_type?: string;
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

type IMCallbackItem = {
  id: string;
  platform: string;
  idempotency_key: string;
  action_type: string;
  entity_type: string;
  entity_id: string;
  actor_external_id: string;
  status: string;
  result_message: string;
  created_at: string;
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

export default function Integrations() {
  const [tab, setTab] = useState<TabKey>('integrations');
  const [projects, setProjects] = useState<ProjectOption[]>([]);
  const [projectId, setProjectId] = useState<string>('');
  const [integrations, setIntegrations] = useState<IntegrationItem[]>([]);
  const [webhooks, setWebhooks] = useState<WebhookItem[]>([]);
  const [callbacks, setCallbacks] = useState<IMCallbackItem[]>([]);
  const [logs, setLogs] = useState<LogItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [showCreateIntegration, setShowCreateIntegration] = useState(false);
  const [showCreateWebhook, setShowCreateWebhook] = useState(false);
  const [newIntegration, setNewIntegration] = useState({ name: '', type: 'github', webhook_url: '' });
  const [newWebhook, setNewWebhook] = useState({ name: '', url: '', events: [] as string[], secret: '' });
  const [testPlatform, setTestPlatform] = useState('feishu');
  const [testAction, setTestAction] = useState('approve_draft');

  useEffect(() => {
    projectsApi.list().then((res) => {
      const list = Array.isArray(res.data) ? res.data : (res.data?.items ?? []);
      setProjects(list);
      if (list.length > 0) setProjectId(list[0].id);
    }).catch(() => {});
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const calls: Promise<unknown>[] = [
        api.get('/im-callbacks?limit=50').then((r) => setCallbacks(Array.isArray(r.data) ? r.data : [])),
      ];
      if (projectId) {
        calls.push(
          integrationsApi.list(projectId).then((r) => {
            const items = Array.isArray(r.data) ? r.data : (r.data?.items ?? []);
            setIntegrations(items);
          }),
          outboundWebhooksApi.list(projectId).then((r) => {
            const items = Array.isArray(r.data) ? r.data : (r.data?.items ?? []);
            setWebhooks(items);
            const firstId = items[0]?.id;
            if (firstId) {
              return api.get(`/outbound-webhooks/${firstId}/deliveries`).then((dr) => {
                setLogs(Array.isArray(dr.data) ? dr.data : []);
              }).catch(() => setLogs([]));
            }
            setLogs([]);
            return undefined;
          })
        );
      }
      await Promise.allSettled(calls);
    } catch {
      setError('加载集成数据失败');
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleCreateIntegration = async (e: FormEvent) => {
    e.preventDefault();
    if (!projectId) return;
    try {
      await integrationsApi.create({
        name: newIntegration.name,
        integration_type: newIntegration.type,
        project_id: projectId,
        config: newIntegration.webhook_url ? { webhook_url: newIntegration.webhook_url } : {},
      });
      setShowCreateIntegration(false);
      setNewIntegration({ name: '', type: 'github', webhook_url: '' });
      setNotice('集成已创建');
      loadAll();
    } catch {
      setError('创建集成失败，请检查权限与参数');
    }
  };

  const handleCreateWebhook = async (e: FormEvent) => {
    e.preventDefault();
    if (!projectId) return;
    try {
      await outboundWebhooksApi.create({ ...newWebhook, project_id: projectId });
      setShowCreateWebhook(false);
      setNewWebhook({ name: '', url: '', events: [], secret: '' });
      setNotice('Webhook 已创建');
      loadAll();
    } catch {
      setError('创建 Webhook 失败');
    }
  };

  const handleDeleteIntegration = async (id: number | string) => {
    try {
      await integrationsApi.delete(String(id));
      loadAll();
    } catch {
      setError('删除集成失败');
    }
  };

  const handleDeleteWebhook = async (id: number | string) => {
    try {
      await outboundWebhooksApi.delete(String(id));
      loadAll();
    } catch {
      setError('删除 Webhook 失败');
    }
  };

  const handleSimulateIMCallback = async () => {
    try {
      const key = `ui-${Date.now()}`;
      await api.post(`/im-callbacks/${testPlatform}`, {
        idempotency_key: key,
        action_type: testAction,
        entity_type: 'ai_draft',
        entity_id: projectId || 'global',
        actor_external_id: 'chatops-tester',
      });
      setNotice(`已触发 ${testPlatform} 双向卡片回调 (${testAction})`);
      loadAll();
    } catch {
      setError('发送 IM 卡片回调失败');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">集成与 ChatOps 中心</h1>
          <p className="text-sm text-gray-500 mt-1">实时管理第三方集成、出站 Webhook 与 IM 双向交互卡片回调（无 Mock 数据）</p>
        </div>
        <div className="flex items-center gap-3">
          <select
            value={projectId}
            onChange={(e) => setProjectId(e.target.value)}
            className="rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 px-3 py-2 text-sm"
          >
            <option value="">选择项目</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
          <button
            onClick={loadAll}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-gray-300 text-sm hover:bg-gray-50"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            刷新
          </button>
        </div>
      </div>

      {error && <div className="p-3 rounded-lg bg-red-50 text-red-700 text-sm">{error}</div>}
      {notice && <div className="p-3 rounded-lg bg-green-50 text-green-700 text-sm">{notice}</div>}

      <div className="flex border-b border-gray-200 dark:border-gray-700 gap-2">
        {TABS.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={`inline-flex items-center gap-2 px-4 py-2.5 text-sm font-medium border-b-2 transition-colors ${
              tab === key
                ? 'border-blue-600 text-blue-600'
                : 'border-transparent text-gray-500 hover:text-gray-700'
            }`}
          >
            <Icon className="w-4 h-4" />
            {label}
          </button>
        ))}
      </div>

      {tab === 'integrations' && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button
              onClick={() => setShowCreateIntegration(true)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 text-white text-sm hover:bg-blue-700"
            >
              <Plus className="w-4 h-4" /> 新建集成
            </button>
          </div>
          {integrations.length === 0 ? (
            <div className="p-10 text-center bg-white dark:bg-gray-800 rounded-xl border border-dashed text-gray-500 text-sm">
              当前项目尚未配置任何外部集成。点击右上角「新建集成」开始接入。
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {integrations.map((item) => (
                <IntegrationCard
                  key={item.id}
                  integration={{ ...item, type: item.type || item.integration_type }}
                  onSync={() => integrationsApi.sync(String(item.id)).then(loadAll)}
                  onDelete={() => handleDeleteIntegration(item.id)}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {tab === 'webhooks' && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button
              onClick={() => setShowCreateWebhook(true)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 text-white text-sm hover:bg-blue-700"
            >
              <Plus className="w-4 h-4" /> 新建 Webhook
            </button>
          </div>
          {webhooks.length === 0 ? (
            <div className="p-10 text-center bg-white dark:bg-gray-800 rounded-xl border border-dashed text-gray-500 text-sm">
              暂无出站 Webhook 配置。
            </div>
          ) : (
            <div className="space-y-3">
              {webhooks.map((w) => (
                <div key={w.id} className="p-4 bg-white dark:bg-gray-800 rounded-xl border flex items-center justify-between">
                  <div>
                    <div className="font-medium text-gray-900 dark:text-white">{w.name}</div>
                    <div className="text-xs text-gray-500 mt-0.5">{w.url}</div>
                  </div>
                  <button
                    onClick={() => handleDeleteWebhook(w.id)}
                    className="text-xs text-red-600 hover:underline"
                  >
                    删除
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === 'events' && (
        <div className="space-y-4">
          <div className="p-4 bg-white dark:bg-gray-800 rounded-xl border flex flex-wrap items-center gap-3">
            <span className="text-sm font-medium">模拟 IM 交互卡片回调：</span>
            <select
              value={testPlatform}
              onChange={(e) => setTestPlatform(e.target.value)}
              className="rounded-lg border px-3 py-1.5 text-sm"
            >
              <option value="feishu">飞书</option>
              <option value="dingtalk">钉钉</option>
              <option value="wechat">企业微信</option>
              <option value="slack">Slack</option>
            </select>
            <select
              value={testAction}
              onChange={(e) => setTestAction(e.target.value)}
              className="rounded-lg border px-3 py-1.5 text-sm"
            >
              <option value="approve_draft">群内审批 AI 草稿</option>
              <option value="claim_defect">认领缺陷</option>
              <option value="create_work_item">快捷建单</option>
            </select>
            <button
              onClick={handleSimulateIMCallback}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-sm hover:bg-indigo-700"
            >
              <Send className="w-4 h-4" /> 发送测试回调
            </button>
          </div>
          {callbacks.length === 0 ? (
            <div className="p-10 text-center bg-white dark:bg-gray-800 rounded-xl border border-dashed text-gray-500 text-sm">
              暂无 IM 双向交互回调记录。
            </div>
          ) : (
            <div className="bg-white dark:bg-gray-800 rounded-xl border overflow-hidden">
              <table className="w-full text-sm">
                <thead className="bg-gray-50 dark:bg-gray-900/40 text-left text-xs text-gray-500">
                  <tr>
                    <th className="px-4 py-3">平台</th>
                    <th className="px-4 py-3">动作</th>
                    <th className="px-4 py-3">幂等键</th>
                    <th className="px-4 py-3">状态</th>
                    <th className="px-4 py-3">结果</th>
                    <th className="px-4 py-3">时间</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {callbacks.map((ev) => (
                    <tr key={ev.id}>
                      <td className="px-4 py-3 font-medium uppercase">{ev.platform}</td>
                      <td className="px-4 py-3">{ev.action_type}</td>
                      <td className="px-4 py-3 font-mono text-xs text-gray-500">{ev.idempotency_key}</td>
                      <td className="px-4 py-3">
                        <span className="px-2 py-0.5 rounded-full text-xs bg-green-50 text-green-700">{ev.status}</span>
                      </td>
                      <td className="px-4 py-3 text-gray-600">{ev.result_message}</td>
                      <td className="px-4 py-3 text-xs text-gray-500">{new Date(ev.created_at).toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {tab === 'logs' && (
        logs.length === 0 ? (
          <div className="p-10 text-center bg-white dark:bg-gray-800 rounded-xl border border-dashed text-gray-500 text-sm">
            暂无 Webhook 投递日志。
          </div>
        ) : (
          <WebhookLogTable logs={logs} />
        )
      )}

      {showCreateIntegration && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50">
          <form onSubmit={handleCreateIntegration} className="bg-white dark:bg-gray-800 rounded-xl p-6 w-full max-w-md space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold">新建集成</h3>
              <button type="button" onClick={() => setShowCreateIntegration(false)}><X className="w-4 h-4" /></button>
            </div>
            <input
              required
              placeholder="集成名称"
              value={newIntegration.name}
              onChange={(e) => setNewIntegration({ ...newIntegration, name: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 text-sm"
            />
            <select
              value={newIntegration.type}
              onChange={(e) => setNewIntegration({ ...newIntegration, type: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 text-sm"
            >
              {INTEGRATION_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
            <input
              placeholder="Webhook / API URL（可选）"
              value={newIntegration.webhook_url}
              onChange={(e) => setNewIntegration({ ...newIntegration, webhook_url: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 text-sm"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setShowCreateIntegration(false)} className="px-4 py-2 text-sm border rounded-lg">取消</button>
              <button type="submit" className="px-4 py-2 text-sm bg-blue-600 text-white rounded-lg">保存</button>
            </div>
          </form>
        </div>
      )}

      {showCreateWebhook && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50">
          <form onSubmit={handleCreateWebhook} className="bg-white dark:bg-gray-800 rounded-xl p-6 w-full max-w-md space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold">新建 Webhook</h3>
              <button type="button" onClick={() => setShowCreateWebhook(false)}><X className="w-4 h-4" /></button>
            </div>
            <input
              required
              placeholder="Webhook 名称"
              value={newWebhook.name}
              onChange={(e) => setNewWebhook({ ...newWebhook, name: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 text-sm"
            />
            <input
              required
              placeholder="回调 URL"
              value={newWebhook.url}
              onChange={(e) => setNewWebhook({ ...newWebhook, url: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 text-sm"
            />
            <div className="flex flex-wrap gap-2">
              {WEBHOOK_EVENT_OPTIONS.map((ev) => (
                <label key={ev} className="inline-flex items-center gap-1 text-xs border rounded px-2 py-1">
                  <input
                    type="checkbox"
                    checked={newWebhook.events.includes(ev)}
                    onChange={(e) =>
                      setNewWebhook((prev) => ({
                        ...prev,
                        events: e.target.checked ? [...prev.events, ev] : prev.events.filter((x) => x !== ev),
                      }))
                    }
                  />
                  {ev}
                </label>
              ))}
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setShowCreateWebhook(false)} className="px-4 py-2 text-sm border rounded-lg">取消</button>
              <button type="submit" className="px-4 py-2 text-sm bg-blue-600 text-white rounded-lg">保存</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
