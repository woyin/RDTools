import { useCallback, useEffect, useState } from 'react';
import { projectsApi } from '../../api/client';

type Feature = { id: string; name: string; description: string; enabled: boolean };
type Usage = {
  feature_id: string;
  calls: number;
  cost_usd: string | null;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  adoption_rate: number | null;
};
type Settings = {
  features: Feature[];
  budget: {
    monthly_token_budget: number | null;
    monthly_budget_usd: string | null;
    used_tokens: number;
    used_cost_usd: string | null;
    cost_unknown: boolean;
    warning_level: string;
    usage_percent: number;
    period_start: string;
  };
  usage: Usage[];
};

function errorMessage(error: unknown): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response;
  if (typeof response?.data?.detail === 'string') return response.data.detail;
  if (response?.status === 403) return '没有查看或管理此项目 AI 设置的权限。';
  return 'AI 设置加载失败，请稍后重试。';
}

/** Show usage for the billing period alongside the editable budget. */
function MonthlyBudgetSettings({ data, budgetKind, budgetValue, setBudgetKind, setBudgetValue }: {
  data: Settings | null;
  budgetKind: 'tokens' | 'usd';
  budgetValue: string;
  setBudgetKind: (kind: 'tokens' | 'usd') => void;
  setBudgetValue: (value: string) => void;
}) {
  return (
    <div className="rounded-xl border border-gray-100 bg-white p-6 shadow-sm">
      <h2 className="font-semibold text-gray-800">月度 AI 预算</h2>
      <p className="mt-1 text-sm text-gray-500">达到 80% 时显示提醒；额度用尽后新调用会被拒绝。</p>
      <div className="mt-4 flex flex-wrap items-end gap-3">
        <label className="text-sm text-gray-700">额度类型<select aria-label="预算类型" className="mt-1 block rounded border border-gray-300 p-2" value={budgetKind} onChange={(event) => setBudgetKind(event.target.value as 'tokens' | 'usd')}><option value="tokens">Token</option><option value="usd">美元</option></select></label>
        <label className="text-sm text-gray-700">每月上限<input aria-label="每月预算上限" type="number" min="0" step={budgetKind === 'tokens' ? '1000' : '0.01'} className="mt-1 block rounded border border-gray-300 p-2" value={budgetValue} onChange={(event) => setBudgetValue(event.target.value)} placeholder="不设上限" /></label>
      </div>
      <p className="mt-3 text-sm text-gray-600">本月已用 {data?.budget.used_tokens.toLocaleString()} tokens；费用 {data?.budget.used_cost_usd === null ? '未知' : `$${data?.budget.used_cost_usd}`}。{data?.budget.warning_level === 'warning' ? '预算已达到 80%，请留意剩余额度。' : ''}{data?.budget.warning_level === 'exceeded' ? '预算已用尽。' : ''}</p>
      <p className="mt-1 text-xs text-gray-400">账期自 {data?.budget.period_start} 起；模型未报告用量或费用不可估算时会明确显示未知。</p>
    </div>
  );
}

/** 编辑项目 AI 策略，并在保存时提交设置。 */
export default function ProjectAISettings({ projectId }: { projectId: string }) {
  const [data, setData] = useState<Settings | null>(null);
  const [features, setFeatures] = useState<Record<string, boolean>>({});
  const [budgetKind, setBudgetKind] = useState<'tokens' | 'usd'>('tokens');
  const [budgetValue, setBudgetValue] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [commit, setCommit] = useState('unknown');
  useEffect(() => {
    fetch('/version.json', { cache: 'no-store' }).then((response) => response.json())
      .then((version: { commit: string }) => setCommit(version.commit)).catch(() => setCommit('unknown'));
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const response = await projectsApi.aiSettings(projectId);
      const settings = response.data as Settings;
      setData(settings);
      setFeatures(Object.fromEntries(settings.features.map((feature) => [feature.id, feature.enabled])));
      if (settings.budget.monthly_budget_usd !== null) {
        setBudgetKind('usd');
        setBudgetValue(settings.budget.monthly_budget_usd);
      } else if (settings.budget.monthly_token_budget !== null) {
        setBudgetKind('tokens');
        setBudgetValue(String(settings.budget.monthly_token_budget));
      } else setBudgetValue('');
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => { void load(); }, [load]);

  const save = async () => {
    setSaving(true);
    setMessage('');
    setError('');
    const numericBudget = budgetValue.trim() ? Number(budgetValue) : null;
    if (numericBudget !== null && (!Number.isFinite(numericBudget) || numericBudget <= 0)) {
      setError('预算必须是大于 0 的数字。');
      setSaving(false);
      return;
    }
    try {
      await projectsApi.updateAISettings(projectId, {
        enabled_features: features,
        monthly_token_budget: budgetKind === 'tokens' ? numericBudget : null,
        monthly_budget_usd: budgetKind === 'usd' ? numericBudget : null,
      });
      await load();
      setMessage('项目 AI 设置已保存。');
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <p role="status" className="p-6 text-sm text-gray-500">正在加载 AI 设置…</p>;
  if (error && !data) return <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</div>;

  return (
    <section className="space-y-6" aria-label="项目 AI 设置">
      {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {message && <p role="status" className="rounded-lg border border-green-200 bg-green-50 p-3 text-sm text-green-700">{message}</p>}
      <div className="rounded-xl border border-gray-100 bg-white p-6 shadow-sm">
        <h2 className="font-semibold text-gray-800">AI 功能</h2>
        <p className="mt-1 text-sm text-gray-500">关闭后服务端会拒绝对应 AI 请求；项目原有数据不会受影响。</p>
        <div className="mt-4 divide-y divide-gray-100">
          {data?.features.map((feature) => (
            <label key={feature.id} className="flex cursor-pointer items-center justify-between gap-4 py-3">
              <span><span className="block text-sm font-medium text-gray-800">{feature.name}</span><span className="text-xs text-gray-500">{feature.description}</span></span>
              <input type="checkbox" aria-label={`${feature.name}已启用`} checked={features[feature.id] ?? true} onChange={(event) => setFeatures((current) => ({ ...current, [feature.id]: event.target.checked }))} />
            </label>
          ))}
        </div>
      </div>

      <MonthlyBudgetSettings data={data} budgetKind={budgetKind} budgetValue={budgetValue} setBudgetKind={setBudgetKind} setBudgetValue={setBudgetValue} />

      <div className="rounded-xl border border-gray-100 bg-white p-6 shadow-sm">
        <h2 className="font-semibold text-gray-800">按功能用量</h2>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-sm"><thead className="text-xs text-gray-500"><tr><th className="py-2">功能</th><th>调用</th><th>费用</th><th>P50 / P95</th><th>采纳率</th></tr></thead><tbody className="divide-y divide-gray-100">
            {data?.usage.map((row) => <tr key={row.feature_id}><td className="py-2">{data.features.find((feature) => feature.id === row.feature_id)?.name || row.feature_id}</td><td>{row.calls}</td><td>{row.cost_usd === null ? '未知' : `$${row.cost_usd}`}</td><td>{row.latency_p50_ms ?? '—'} / {row.latency_p95_ms ?? '—'} ms</td><td>{row.adoption_rate === null ? '—' : `${Math.round(row.adoption_rate * 100)}%`}</td></tr>)}
            {!data?.usage.length && <tr><td colSpan={5} className="py-4 text-center text-gray-500">本月暂无 AI 用量记录</td></tr>}
          </tbody></table>
        </div>
      </div>
      <button type="button" disabled={saving} onClick={() => void save()} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">{saving ? '保存中…' : '保存 AI 设置'}</button>
      <p className="text-xs text-gray-400">构建版本：{commit.slice(0, 8)}</p>
    </section>
  );
}
