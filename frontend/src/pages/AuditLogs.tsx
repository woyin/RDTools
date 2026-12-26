import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { FileText, RefreshCw, Search } from 'lucide-react';
import { auditLogsApi } from '../api/client';
import { describeApiError } from '../lib/apiError';

type AuditLogRow = {
  id: string;
  user_id: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  changes: string | null;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string;
  actor_type?: string | null;
};

const PAGE_SIZE = 100;
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// Backend audit actions are matched by exact equality (ListAuditLogs uses
// action=$n), so every label and preset must use the full persisted action.
const actionLabels: Record<string, string> = {
  'auth.login': '登录成功',
  'auth.login_failed': '登录失败',
  'auth.mfa_challenge': 'MFA 挑战',
  'oauth.bind': 'OAuth 账号绑定',
  'oauth.login': 'OAuth 登录',
  'oauth.login_failed': 'OAuth 登录失败',
  'permission.update': '权限变更',
  'organization.create': '创建组织',
  'organization.bind_portfolio': '绑定组合',
  'organization.isolation_update': '隔离模式变更',
  'scim.user.provision': 'SCIM 创建用户',
  'scim.user.disable': 'SCIM 停用用户',
  'scim.user.enable': 'SCIM 启用用户',
};

const actionPresets = [
  { value: 'permission.update', label: '权限变更' },
  { value: 'auth.login', label: '登录成功' },
  { value: 'auth.login_failed', label: '登录失败' },
  { value: 'oauth.bind', label: 'OAuth 绑定' },
  { value: 'organization.create', label: '创建组织' },
  { value: 'organization.bind_portfolio', label: '绑定组合' },
  { value: 'organization.isolation_update', label: '隔离模式变更' },
  { value: 'scim.user.provision', label: 'SCIM 建号' },
  { value: 'scim.user.disable', label: 'SCIM 停用' },
  { value: 'scim.user.enable', label: 'SCIM 启用' },
];

function actionLabel(action: string): string {
  if (actionLabels[action]) return actionLabels[action];
  if (action.startsWith('scim.user.')) return 'SCIM 用户同步';
  if (action.startsWith('organization.')) return '组织变更';
  return action;
}

function formatTime(value: string): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN');
}

function formatChanges(raw: string | null): string {
  if (!raw) return '—';
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return raw;
  }
}

export default function AuditLogs() {
  const [searchParams] = useSearchParams();
  const [rows, setRows] = useState<AuditLogRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [offset, setOffset] = useState(0);
  const [draft, setDraft] = useState({
    action: searchParams.get('action') || '',
    entity_type: '',
    user_id: '',
    date_from: '',
    date_to: '',
  });
  const [applied, setApplied] = useState(draft);

  const hasActorType = useMemo(() => rows.some((row) => Boolean(row.actor_type)), [rows]);

  const load = useCallback(async (filters: typeof applied, nextOffset: number) => {
    const userId = filters.user_id.trim();
    if (userId && !UUID_PATTERN.test(userId)) {
      setRows([]);
      setError('用户 ID 必须为有效 UUID');
      setLoading(false);
      return;
    }
    const action = filters.action.trim();
    if (action.endsWith('.')) {
      setRows([]);
      setError('动作需填写完整 action 值（例如 organization.create），后端按完整值精确匹配，不支持前缀');
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const params: Record<string, string | number> = { limit: PAGE_SIZE, offset: nextOffset };
      if (action) params.action = action;
      if (filters.entity_type.trim()) params.entity_type = filters.entity_type.trim();
      if (userId) params.user_id = userId;
      if (filters.date_from) params.date_from = filters.date_from;
      if (filters.date_to) params.date_to = `${filters.date_to}T23:59:59`;
      const response = await auditLogsApi.list(params);
      setRows((response.data || []) as AuditLogRow[]);
      setError('');
    } catch (reason) {
      setRows([]);
      setError(`审计日志加载失败：${describeApiError(reason, '请求失败，请重试')}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(applied, offset);
  }, [applied, offset, load]);

  const applyFilters = (next: typeof draft) => {
    setOffset(0);
    setDraft(next);
    setApplied({ ...next });
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    applyFilters(draft);
  };

  const applyPreset = (action: string) => {
    applyFilters({ ...draft, action });
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-gray-800">审计日志</h1>
        <p className="text-sm text-gray-500 mt-1">查看登录、权限变更、组织与 SCIM 同步等安全审计记录（仅管理员）</p>
      </div>

      <form onSubmit={handleSubmit} className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm space-y-3">
        <div className="grid gap-3 md:grid-cols-5">
          <div>
            <label htmlFor="audit-action" className="block text-xs text-gray-500 mb-1">动作（action）</label>
            <input
              id="audit-action" list="audit-action-presets" value={draft.action}
              onChange={(event) => setDraft({ ...draft, action: event.target.value })}
              placeholder="例如 permission.update"
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
            />
            <datalist id="audit-action-presets">
              {actionPresets.map((preset) => <option key={preset.value} value={preset.value} />)}
            </datalist>
          </div>
          <div>
            <label htmlFor="audit-entity-type" className="block text-xs text-gray-500 mb-1">实体类型</label>
            <input
              id="audit-entity-type" value={draft.entity_type}
              onChange={(event) => setDraft({ ...draft, entity_type: event.target.value })}
              placeholder="例如 organization"
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label htmlFor="audit-user-id" className="block text-xs text-gray-500 mb-1">用户 ID（UUID）</label>
            <input
              id="audit-user-id" value={draft.user_id}
              onChange={(event) => setDraft({ ...draft, user_id: event.target.value })}
              placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label htmlFor="audit-date-from" className="block text-xs text-gray-500 mb-1">开始日期</label>
            <input
              id="audit-date-from" type="date" value={draft.date_from}
              onChange={(event) => setDraft({ ...draft, date_from: event.target.value })}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label htmlFor="audit-date-to" className="block text-xs text-gray-500 mb-1">结束日期</label>
            <input
              id="audit-date-to" type="date" value={draft.date_to}
              onChange={(event) => setDraft({ ...draft, date_to: event.target.value })}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="submit"
            className="inline-flex items-center gap-1 rounded-lg bg-gray-900 px-3 py-2 text-sm text-white hover:bg-gray-800"
          >
            <Search className="w-4 h-4" />查询
          </button>
          <span className="text-xs text-gray-400">快捷筛选（精确 action）：</span>
          {actionPresets.map((preset) => (
            <button
              key={preset.value}
              type="button"
              onClick={() => applyPreset(preset.value)}
              className="rounded-full border border-gray-200 px-2.5 py-1 text-xs text-gray-600 hover:bg-indigo-50 hover:text-indigo-700"
            >{preset.label}</button>
          ))}
        </div>
      </form>

      {error && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <span>{error}</span>
          <button
            type="button"
            onClick={() => void load(applied, offset)}
            className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs text-red-700 hover:bg-red-100"
          >
            <RefreshCw className="w-3.5 h-3.5" />重试
          </button>
        </div>
      )}

      <div className="overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm">
        <div className="flex items-center gap-2 border-b border-gray-100 p-4">
          <FileText className="w-4 h-4 text-indigo-600" />
          <h2 className="font-semibold text-gray-800">日志记录</h2>
          <span className="text-xs text-gray-400">第 {Math.floor(offset / PAGE_SIZE) + 1} 页</span>
        </div>
        <div className="overflow-auto">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500">
              <tr>
                <th className="text-left px-4 py-3 font-medium">时间</th>
                <th className="text-left px-4 py-3 font-medium">动作</th>
                <th className="text-left px-4 py-3 font-medium">对象</th>
                <th className="text-left px-4 py-3 font-medium">操作者</th>
                {hasActorType && <th className="text-left px-4 py-3 font-medium">操作者类型</th>}
                <th className="text-left px-4 py-3 font-medium">变更</th>
                <th className="text-left px-4 py-3 font-medium">IP</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {loading && (
                <tr><td colSpan={7} className="px-4 py-8 text-center text-gray-400">加载中…</td></tr>
              )}
              {!loading && !error && rows.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-gray-500">
                    <p className="font-medium text-gray-800">没有匹配的审计记录</p>
                    <p className="mt-1 text-sm">调整动作、实体类型或日期范围后重试。</p>
                  </td>
                </tr>
              )}
              {!loading && rows.map((row) => {
                const changesText = formatChanges(row.changes);
                const isExpanded = Boolean(expanded[row.id]);
                return (
                  <tr key={row.id} data-testid="audit-log-row" className="align-top">
                    <td className="whitespace-nowrap px-4 py-3 text-gray-500">{formatTime(row.created_at)}</td>
                    <td className="px-4 py-3">
                      <div className="font-medium text-gray-800">{actionLabel(row.action)}</div>
                      <div className="text-xs text-gray-400">{row.action}</div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="text-gray-700">{row.entity_type}</div>
                      <div className="text-xs text-gray-400">{row.entity_id || '—'}</div>
                    </td>
                    <td className="px-4 py-3 text-xs text-gray-500">{row.user_id || '系统'}</td>
                    {hasActorType && <td className="px-4 py-3 text-xs text-gray-500">{row.actor_type || '—'}</td>}
                    <td className="px-4 py-3 max-w-xs">
                      {row.changes ? (
                        <>
                          <button
                            type="button"
                            onClick={() => setExpanded((current) => ({ ...current, [row.id]: !current[row.id] }))}
                            className="text-xs text-indigo-600 hover:text-indigo-700"
                          >
                            {isExpanded ? '收起变更' : '展开变更'}
                          </button>
                          <pre className={`mt-1 whitespace-pre-wrap break-all rounded bg-gray-50 p-2 text-xs text-gray-600 ${isExpanded ? '' : 'max-h-12 overflow-hidden'}`}>{changesText}</pre>
                        </>
                      ) : <span className="text-gray-400">—</span>}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-xs text-gray-500">{row.ip_address || '—'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-between border-t border-gray-100 px-4 py-3 text-sm text-gray-500">
          <span>共显示 {rows.length} 条</span>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={offset === 0 || loading}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              className="rounded-lg border border-gray-200 px-3 py-1.5 disabled:opacity-50"
            >上一页</button>
            <button
              type="button"
              disabled={rows.length < PAGE_SIZE || loading}
              onClick={() => setOffset(offset + PAGE_SIZE)}
              className="rounded-lg border border-gray-200 px-3 py-1.5 disabled:opacity-50"
            >下一页</button>
          </div>
        </div>
      </div>
    </div>
  );
}
