import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Building2, CheckCircle2, Link2, RefreshCw, ShieldCheck } from 'lucide-react';
import { organizationsApi, portfoliosApi } from '../api/client';
import { describeApiError } from '../lib/apiError';
import OrgBackfillPanel from '../components/OrgBackfillPanel';
import SCIMGroupMappingsPanel from '../components/SCIMGroupMappingsPanel';

type Organization = {
  id: string;
  slug: string;
  name: string;
  isolation_mode: string;
  scim_enabled: boolean;
  created_at: string;
};

type Portfolio = { id: string; name: string };

const isolationLabels: Record<string, string> = {
  strict: '行级组织隔离（strict）',
  portfolio_logical: '组合逻辑隔离（portfolio_logical）',
};

const isolationOptions = [
  { value: 'portfolio_logical', label: '组合逻辑隔离（portfolio_logical，默认）' },
  { value: 'strict', label: '行级组织隔离（strict）' },
];

const emptyForm = {
  slug: '',
  name: '',
  isolation_mode: 'portfolio_logical',
  scim_enabled: false,
};

function formatTime(value: string): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN');
}

export default function Enterprise() {
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [portfolios, setPortfolios] = useState<Portfolio[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState('');
  const [form, setForm] = useState(emptyForm);
  const [createError, setCreateError] = useState('');
  const [actionError, setActionError] = useState('');
  const [notice, setNotice] = useState('');
  const [busyOrgId, setBusyOrgId] = useState('');
  const [bindSelection, setBindSelection] = useState<Record<string, string>>({});

  const loadOrganizations = useCallback(async () => {
    setLoading(true);
    try {
      const response = await organizationsApi.list();
      setOrganizations((response.data || []) as Organization[]);
      setListError('');
    } catch (error) {
      setOrganizations([]);
      setListError(`组织列表加载失败：${describeApiError(error, '请求失败，请重试')}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOrganizations();
  }, [loadOrganizations]);

  useEffect(() => {
    let active = true;
    const loadPortfolios = async () => {
      try {
        const response = await portfoliosApi.list();
        if (!active) return;
        setPortfolios((response.data || []) as Portfolio[]);
      } catch {
        // 组合列表只用于绑定下拉；失败时仍可手动输入组合 ID。
        if (active) setPortfolios([]);
      }
    };
    void loadPortfolios();
    return () => { active = false; };
  }, []);

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    setCreateError('');
    setNotice('');
    try {
      await organizationsApi.create({
        slug: form.slug.trim(),
        name: form.name.trim(),
        isolation_mode: form.isolation_mode,
        scim_enabled: form.scim_enabled,
      });
    } catch (error) {
      setCreateError(`创建组织失败：${describeApiError(error, '请稍后重试')}`);
      return;
    }
    setForm(emptyForm);
    setNotice(`组织 ${form.name.trim()} 已创建`);
    await loadOrganizations();
  };

  const handleToggleIsolation = async (org: Organization) => {
    const next = org.isolation_mode === 'strict' ? 'portfolio_logical' : 'strict';
    setActionError('');
    setNotice('');
    setBusyOrgId(org.id);
    try {
      await organizationsApi.setIsolation(org.id, { isolation_mode: next });
    } catch (error) {
      setActionError(`切换 ${org.name} 的隔离模式失败：${describeApiError(error, '请稍后重试')}`);
      setBusyOrgId('');
      return;
    }
    setBusyOrgId('');
    setNotice(`${org.name} 已切换为${isolationLabels[next]}`);
    await loadOrganizations();
  };

  const handleBindPortfolio = async (org: Organization) => {
    const portfolioId = (bindSelection[org.id] || '').trim();
    if (!portfolioId) {
      setActionError('请先选择要绑定的组合');
      return;
    }
    setActionError('');
    setNotice('');
    setBusyOrgId(org.id);
    try {
      await organizationsApi.bindPortfolio(org.id, portfolioId);
    } catch (error) {
      setActionError(`绑定组合失败：${describeApiError(error, '请稍后重试')}`);
      setBusyOrgId('');
      return;
    }
    setBusyOrgId('');
    setBindSelection((current) => ({ ...current, [org.id]: '' }));
    setNotice(`已将组合绑定到组织 ${org.name}`);
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-gray-800">组织与隔离</h1>
        <p className="text-sm text-gray-500 mt-1">管理逻辑租户组织、组合绑定与行级组织隔离；SCIM 同步状态只读展示</p>
      </div>

      {listError && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <span>{listError}</span>
          <button
            type="button"
            onClick={() => void loadOrganizations()}
            className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs text-red-700 hover:bg-red-100"
          >
            <RefreshCw className="w-3.5 h-3.5" />重试
          </button>
        </div>
      )}
      {actionError && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{actionError}</p>}
      {notice && (
        <p role="status" className="flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4" />{notice}
        </p>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
        <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
          <div className="flex items-center gap-2 border-b border-gray-100 p-4">
            <Building2 className="w-4 h-4 text-indigo-600" />
            <h2 className="font-semibold text-gray-800">组织列表</h2>
          </div>
          <div className="overflow-auto">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-gray-500">
                <tr>
                  <th className="text-left px-4 py-3 font-medium">组织</th>
                  <th className="text-left px-4 py-3 font-medium">隔离模式</th>
                  <th className="text-left px-4 py-3 font-medium">SCIM 同步状态</th>
                  <th className="text-left px-4 py-3 font-medium">绑定组合</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {loading && (
                  <tr><td colSpan={4} className="px-4 py-8 text-center text-gray-400">加载中…</td></tr>
                )}
                {!loading && !listError && organizations.length === 0 && (
                  <tr>
                    <td colSpan={4} className="px-4 py-8 text-center text-gray-500">
                      <p className="font-medium text-gray-800">还没有组织</p>
                      <p className="mt-1 text-sm">在右侧创建第一个逻辑租户组织后，可绑定组合并切换隔离模式。</p>
                    </td>
                  </tr>
                )}
                {!loading && organizations.map((org) => {
                  const busy = busyOrgId === org.id;
                  return (
                    <tr key={org.id} data-testid="enterprise-org-row">
                      <td className="px-4 py-3">
                        <div className="font-medium text-gray-800">{org.name}</div>
                        <div className="text-xs text-gray-400">{org.slug} · 创建于 {formatTime(org.created_at)}</div>
                      </td>
                      <td className="px-4 py-3">
                        <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-xs ${
                          org.isolation_mode === 'strict'
                            ? 'bg-indigo-50 text-indigo-700'
                            : 'bg-gray-100 text-gray-600'
                        }`}>
                          <ShieldCheck className="w-3.5 h-3.5" />
                          {isolationLabels[org.isolation_mode] || org.isolation_mode}
                        </span>
                        <div className="mt-2">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handleToggleIsolation(org)}
                            className="rounded-lg border border-gray-200 px-2.5 py-1 text-xs text-gray-700 hover:bg-gray-50 disabled:opacity-50"
                          >
                            {org.isolation_mode === 'strict' ? '切换为组合逻辑隔离' : '启用行级组织隔离'}
                          </button>
                        </div>
                        {org.isolation_mode !== 'strict' && (
                          <p className="mt-1 text-xs text-gray-400">strict 启用后，组织间数据按行级过滤，未归属组织的项目将不可见。</p>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          data-testid="scim-status"
                          className={`rounded-full px-2 py-1 text-xs ${
                            org.scim_enabled ? 'bg-emerald-50 text-emerald-700' : 'bg-gray-100 text-gray-500'
                          }`}
                        >
                          {org.scim_enabled ? 'SCIM 同步已启用' : 'SCIM 同步未启用'}
                        </span>
                        <p className="mt-1 text-xs text-gray-400">
                          SCIM 2.0 为服务端到服务端同步，令牌仅在服务端配置；同步记录见
                          <a href="/audit-logs" className="ml-1 text-indigo-600 hover:text-indigo-700">审计日志</a>
                          （SCIM 建号/停用/启用预设）。
                        </p>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <select
                            aria-label={`为 ${org.name} 选择组合`}
                            value={bindSelection[org.id] || ''}
                            onChange={(event) => setBindSelection((current) => ({ ...current, [org.id]: event.target.value }))}
                            disabled={busy || portfolios.length === 0}
                            className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs outline-none focus:ring-2 focus:ring-indigo-500 disabled:opacity-50"
                          >
                            <option value="">{portfolios.length ? '选择组合' : '暂无可用组合'}</option>
                            {portfolios.map((portfolio) => (
                              <option key={portfolio.id} value={portfolio.id}>{portfolio.name}</option>
                            ))}
                          </select>
                          <button
                            type="button"
                            disabled={busy || !bindSelection[org.id]}
                            onClick={() => void handleBindPortfolio(org)}
                            className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs text-white hover:bg-indigo-700 disabled:opacity-50"
                          >
                            <Link2 className="w-3.5 h-3.5" />绑定
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        <form onSubmit={handleCreate} className="bg-white rounded-xl border border-gray-100 shadow-sm p-5 space-y-3">
          <div className="flex items-center gap-2">
            <Building2 className="w-4 h-4 text-indigo-600" />
            <h2 className="font-semibold text-gray-800">创建组织</h2>
          </div>
          <div>
            <label htmlFor="org-slug" className="block text-sm text-gray-700 mb-1">标识（slug）</label>
            <input
              id="org-slug" value={form.slug} required
              onChange={(event) => setForm({ ...form, slug: event.target.value })}
              placeholder="例如 acme-rd"
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label htmlFor="org-name" className="block text-sm text-gray-700 mb-1">名称</label>
            <input
              id="org-name" value={form.name} required
              onChange={(event) => setForm({ ...form, name: event.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label htmlFor="org-isolation" className="block text-sm text-gray-700 mb-1">隔离模式</label>
            <select
              id="org-isolation" value={form.isolation_mode}
              onChange={(event) => setForm({ ...form, isolation_mode: event.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm bg-white outline-none focus:ring-2 focus:ring-indigo-500"
            >
              {isolationOptions.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
          </div>
          <label className="flex items-start gap-2 text-sm text-gray-700">
            <input
              type="checkbox"
              checked={form.scim_enabled}
              onChange={(event) => setForm({ ...form, scim_enabled: event.target.checked })}
              className="mt-0.5"
            />
            <span>允许该组织通过 SCIM 2.0 同步用户（服务令牌由服务端环境变量配置，前端不保存令牌）</span>
          </label>
          {createError && (
            <p role="alert" className="text-sm text-red-600">{createError}</p>
          )}
          <button
            type="submit"
            className="w-full px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700"
          >创建组织</button>
        </form>
      </div>

      <OrgBackfillPanel organizations={organizations} />

      <SCIMGroupMappingsPanel organizations={organizations} />
    </div>
  );
}
