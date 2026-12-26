import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Link2, RefreshCw, Trash2 } from 'lucide-react';
import { scimGroupMappingsApi } from '../api/client';
import { describeApiError } from '../lib/apiError';
import useAuth from '../hooks/useAuth';

export type MappingOrganization = { id: string; name: string };

type SCIMGroupMapping = {
  id: string;
  organization_id: string;
  team_id: string;
  external_id: string;
  display_name: string;
  provisioned_by: string;
  created_at: string;
  updated_at: string;
};

const uuidPattern = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;

function orgName(organizations: MappingOrganization[], id: string): string {
  return organizations.find((org) => org.id === id)?.name ?? id;
}

// Admin-only explicit SCIM Group -> team mapping. The SCIM 2.0 service-token
// endpoints are called by the IdP; this panel only binds an existing team to
// an organization so the group has provable ownership.
export default function SCIMGroupMappingsPanel({ organizations }: { organizations: MappingOrganization[] }) {
  const { user } = useAuth();
  const isAdmin = user?.role === 'admin';
  const [mappings, setMappings] = useState<SCIMGroupMapping[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [organizationId, setOrganizationId] = useState('');
  const [teamId, setTeamId] = useState('');
  const [externalId, setExternalId] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [busy, setBusy] = useState(false);

  const loadMappings = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const response = await scimGroupMappingsApi.list();
      setMappings(Array.isArray(response.data?.items) ? response.data.items : []);
    } catch (err) {
      setError(`加载组映射失败：${describeApiError(err, '请稍后重试')}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (isAdmin) void loadMappings();
  }, [isAdmin, loadMappings]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!uuidPattern.test(teamId.trim())) {
      setError('团队 ID 必须为 UUID');
      return;
    }
    if (!organizationId) {
      setError('请选择目标组织');
      return;
    }
    if (!externalId.trim()) {
      setError('external_id 不能为空');
      return;
    }
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await scimGroupMappingsApi.create({
        organization_id: organizationId,
        team_id: teamId.trim(),
        external_id: externalId.trim(),
        display_name: displayName.trim(),
      });
      setTeamId('');
      setExternalId('');
      setDisplayName('');
      setNotice('已创建 SCIM 组映射');
      await loadMappings();
    } catch (err) {
      setError(`创建组映射失败：${describeApiError(err, '请稍后重试')}`);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (mapping: SCIMGroupMapping) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await scimGroupMappingsApi.remove(mapping.id);
      setNotice(`已删除映射 ${mapping.external_id}（团队与成员保留，SCIM 成员转回 manual）`);
      await loadMappings();
    } catch (err) {
      setError(`删除组映射失败：${describeApiError(err, '请稍后重试')}`);
    } finally {
      setBusy(false);
    }
  };

  if (!isAdmin) {
    return (
      <section className="bg-white rounded-xl border border-gray-100 shadow-sm p-5" data-testid="scim-mapping-guard">
        <h2 className="text-base font-semibold text-gray-800">SCIM 组映射</h2>
        <p className="text-sm text-gray-500 mt-2">仅平台管理员可管理 SCIM 组与团队的显式组织映射。</p>
      </section>
    );
  }

  return (
    <section className="bg-white rounded-xl border border-gray-100 shadow-sm p-5 space-y-4" data-testid="scim-mapping-panel">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-base font-semibold text-gray-800 flex items-center gap-2">
            <Link2 className="w-4 h-4" />SCIM 组映射
          </h2>
          <p className="text-xs text-gray-500 mt-1">
            显式映射优先于组合推导；SCIM 2.0 组接口由 IdP 使用服务令牌直接调用（POST/DELETE /api/v1/scim/v2/Groups）。
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadMappings()}
          disabled={loading}
          className="inline-flex items-center gap-1 rounded-lg border border-gray-200 px-2.5 py-1 text-xs text-gray-600 hover:bg-gray-50 disabled:opacity-50"
        >
          <RefreshCw className="w-3.5 h-3.5" />刷新
        </button>
      </div>

      <form onSubmit={(event) => void submit(event)} className="grid gap-3 md:grid-cols-2">
        <label className="text-sm text-gray-700">
          目标组织
          <select
            aria-label="目标组织"
            value={organizationId}
            onChange={(event) => setOrganizationId(event.target.value)}
            className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm"
          >
            <option value="">请选择组织</option>
            {organizations.map((org) => (
              <option key={org.id} value={org.id}>{org.name}</option>
            ))}
          </select>
        </label>
        <label className="text-sm text-gray-700">
          团队 ID（UUID）
          <input
            aria-label="团队 ID"
            value={teamId}
            onChange={(event) => setTeamId(event.target.value)}
            placeholder="现有团队的 UUID"
            className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-sm text-gray-700">
          external_id
          <input
            aria-label="external_id"
            value={externalId}
            onChange={(event) => setExternalId(event.target.value)}
            placeholder="IdP 外部组标识（同组织唯一）"
            className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-sm text-gray-700">
          显示名（可选，默认取团队名）
          <input
            aria-label="显示名"
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
            className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm"
          />
        </label>
        <div className="md:col-span-2">
          <button
            type="submit"
            disabled={busy}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm text-white hover:bg-indigo-700 disabled:opacity-50"
          >创建映射</button>
        </div>
      </form>

      {error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      {notice && <p role="status" className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{notice}</p>}

      <div className="overflow-x-auto">
        <table className="min-w-full text-sm">
          <thead>
            <tr className="text-left text-gray-500">
              <th className="px-3 py-2 font-medium">组织</th>
              <th className="px-3 py-2 font-medium">external_id</th>
              <th className="px-3 py-2 font-medium">显示名</th>
              <th className="px-3 py-2 font-medium">团队 ID</th>
              <th className="px-3 py-2 font-medium">来源</th>
              <th className="px-3 py-2 font-medium">操作</th>
            </tr>
          </thead>
          <tbody>
            {mappings.length === 0 && (
              <tr>
                <td colSpan={6} className="px-3 py-4 text-center text-gray-400">暂无显式组映射</td>
              </tr>
            )}
            {mappings.map((mapping) => (
              <tr key={mapping.id} className="border-t border-gray-100">
                <td className="px-3 py-2">{orgName(organizations, mapping.organization_id)}</td>
                <td className="px-3 py-2 font-mono text-xs">{mapping.external_id}</td>
                <td className="px-3 py-2">{mapping.display_name}</td>
                <td className="px-3 py-2 font-mono text-xs">{mapping.team_id}</td>
                <td className="px-3 py-2">{mapping.provisioned_by}</td>
                <td className="px-3 py-2">
                  <button
                    type="button"
                    onClick={() => void remove(mapping)}
                    disabled={busy}
                    aria-label={`删除映射 ${mapping.external_id}`}
                    className="inline-flex items-center gap-1 rounded-lg border border-red-200 px-2 py-1 text-xs text-red-700 hover:bg-red-50 disabled:opacity-50"
                  >
                    <Trash2 className="w-3.5 h-3.5" />删除映射
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
