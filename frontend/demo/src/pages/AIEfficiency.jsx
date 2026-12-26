import { useMemo, useState } from 'react';
import { Bot, ShieldCheck, Sparkles, Timer, TrendingUp } from 'lucide-react';
import NumberCard from '../../../src/components/charts/NumberCard';
import ChartWidget from '../../../src/components/charts/ChartWidget';
import EmptyState from '../../../src/components/EmptyState';
import { useDemo } from '../store.jsx';
import { AI_KINDS, REVIEW_LABELS } from '../dataset.js';
import { DemoTag, PageHeader, btnGhost, selectClass } from '../ui.jsx';

const REVIEW_STYLES = {
  accepted: 'border-emerald-300 bg-emerald-50 text-emerald-700',
  pending: 'border-amber-300 bg-amber-50 text-amber-800',
  rejected: 'border-red-300 bg-red-50 text-red-700',
};

export default function AIEfficiency() {
  const { data, updateAiRecord } = useDemo();
  const [kindFilter, setKindFilter] = useState('all');
  const [sprintFilter, setSprintFilter] = useState('all');
  const [reviewFilter, setReviewFilter] = useState('all');

  const records = data.aiRecords;
  const totalSuggestions = records.reduce((s, r) => s + r.suggestions, 0);
  const totalAdopted = records.reduce((s, r) => s + r.adopted, 0);
  const totalMinutes = records.reduce((s, r) => s + r.savedMinutes, 0);
  const gatePassed = records.filter((r) => r.gate === 'pass').length;
  const adoptionRate = totalSuggestions ? Math.round((totalAdopted / totalSuggestions) * 100) : 0;

  const filtered = useMemo(() => records.filter((r) => {
    if (kindFilter !== 'all' && r.kind !== kindFilter) return false;
    if (sprintFilter !== 'all' && r.sprintId !== sprintFilter) return false;
    if (reviewFilter !== 'all' && r.review !== reviewFilter) return false;
    return true;
  }), [records, kindFilter, sprintFilter, reviewFilter]);

  const byKind = AI_KINDS.map((kind) => {
    const rs = records.filter((r) => r.kind === kind);
    const sug = rs.reduce((s, r) => s + r.suggestions, 0);
    const ado = rs.reduce((s, r) => s + r.adopted, 0);
    return { kind, sug, ado, rate: sug ? Math.round((ado / sug) * 100) : 0 };
  }).filter((x) => x.sug > 0);

  const maxRate = Math.max(100, ...byKind.map((x) => x.rate));

  return (
    <div>
      <PageHeader title="AI 效能" description="统计合成 AI 辅助记录的建议数、采纳率、节省工时与双闸门结果；所有指标在浏览器内计算。">
        <DemoTag>合成指标 · 未调用真实 AI</DemoTag>
      </PageHeader>

      <div className="mb-4 rounded-xl border border-purple-200 bg-purple-50 p-3 text-xs leading-relaxed text-purple-900">
        本页不连接任何模型服务、不发送网络请求。所有 AI 记录、闸门结论与节省工时均为预置合成数据；下方「复核结论」可编辑并保存到本机浏览器，仅用于演示交互。
      </div>

      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-5">
        <NumberCard title="AI 建议总数" value={totalSuggestions} icon={Sparkles} color="text-purple-600" bgColor="bg-purple-50" />
        <NumberCard title="已采纳建议" value={totalAdopted} icon={Bot} color="text-indigo-600" bgColor="bg-indigo-50" />
        <NumberCard title="建议采纳率" value={adoptionRate + '%'} icon={TrendingUp} color="text-emerald-600" bgColor="bg-emerald-50" />
        <NumberCard title="节省工时" value={(totalMinutes / 60).toFixed(1) + ' h'} subtitle={totalMinutes + ' 分钟（合成）'} icon={Timer} color="text-amber-600" bgColor="bg-amber-50" />
        <NumberCard title="双闸门通过率" value={records.length ? Math.round((gatePassed / records.length) * 100) + '%' : '—'} subtitle={gatePassed + '/' + records.length + ' 条通过'} icon={ShieldCheck} color="text-blue-600" bgColor="bg-blue-50" />
      </div>

      <div className="mb-5 grid gap-4 lg:grid-cols-2">
        <ChartWidget title="按类型采纳率（合成）">
          {byKind.length === 0 ? (
            <div className="py-8 text-center text-sm text-gray-400">暂无记录</div>
          ) : (
            <div className="space-y-3">
              {byKind.map((row) => (
                <div key={row.kind} className="flex items-center gap-3">
                  <span className="w-28 shrink-0 text-xs text-gray-600">{row.kind}</span>
                  <div className="h-3 flex-1 overflow-hidden rounded-full bg-gray-100">
                    <div className="h-full rounded-full bg-purple-500" style={{ width: (row.rate / maxRate) * 100 + '%' }} />
                  </div>
                  <span className="w-24 shrink-0 text-right text-xs text-gray-600">{row.rate}%（{row.ado}/{row.sug}）</span>
                </div>
              ))}
            </div>
          )}
        </ChartWidget>

        <ChartWidget title="按迭代分布（合成）">
          <div className="space-y-3">
            {data.sprints.map((s) => {
              const rs = records.filter((r) => r.sprintId === s.id);
              const sug = rs.reduce((sum, r) => sum + r.suggestions, 0);
              const ado = rs.reduce((sum, r) => sum + r.adopted, 0);
              return (
                <div key={s.id} className="flex items-center gap-3">
                  <span className="w-28 shrink-0 text-xs text-gray-600">{s.name}（{s.status}）</span>
                  <div className="h-3 flex-1 overflow-hidden rounded-full bg-gray-100">
                    <div className="h-full rounded-full bg-indigo-500" style={{ width: (sug ? (ado / sug) * 100 : 0) + '%' }} />
                  </div>
                  <span className="w-24 shrink-0 text-right text-xs text-gray-600">{sug ? Math.round((ado / sug) * 100) : 0}%（{ado}/{sug}）</span>
                </div>
              );
            })}
          </div>
        </ChartWidget>
      </div>

      <div className="mb-3 flex flex-wrap items-end gap-3 rounded-xl border border-gray-200 bg-white p-3 shadow-sm">
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">类型</span>
          <select value={kindFilter} onChange={(e) => setKindFilter(e.target.value)} className={selectClass + ' w-40'} data-testid="ai-filter-kind">
            <option value="all">全部类型</option>
            {AI_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">迭代</span>
          <select value={sprintFilter} onChange={(e) => setSprintFilter(e.target.value)} className={selectClass + ' w-32'} data-testid="ai-filter-sprint">
            <option value="all">全部迭代</option>
            {data.sprints.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">复核结论</span>
          <select value={reviewFilter} onChange={(e) => setReviewFilter(e.target.value)} className={selectClass + ' w-32'} data-testid="ai-filter-review">
            <option value="all">全部</option>
            {Object.entries(REVIEW_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <button
          type="button"
          className={btnGhost}
          onClick={() => { setKindFilter('all'); setSprintFilter('all'); setReviewFilter('all'); }}
          data-testid="ai-filter-clear"
        >
          清空过滤
        </button>
        <span className="ml-auto text-xs text-gray-500" data-testid="ai-filter-count">匹配 {filtered.length} / {records.length} 条</span>
      </div>

      <div className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
        {filtered.length === 0 ? (
          <EmptyState title="没有匹配的 AI 记录" description="调整或清空过滤条件后再试。" />
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-100 text-sm">
              <thead className="bg-gray-50 text-left text-xs font-medium text-gray-500">
                <tr>
                  <th className="px-3 py-2">关联事项</th>
                  <th className="px-3 py-2">类型</th>
                  <th className="px-3 py-2">迭代</th>
                  <th className="px-3 py-2 text-right">建议</th>
                  <th className="px-3 py-2 text-right">采纳</th>
                  <th className="px-3 py-2 text-right">节省(分钟)</th>
                  <th className="px-3 py-2">双闸门</th>
                  <th className="px-3 py-2">复核结论（可编辑）</th>
                  <th className="px-3 py-2">备注</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {filtered.map((r) => {
                  const sprint = data.sprints.find((s) => s.id === r.sprintId);
                  return (
                    <tr key={r.id} className="hover:bg-gray-50">
                      <td className="whitespace-nowrap px-3 py-2 font-mono text-xs text-gray-600">{r.itemKey}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-gray-800">{r.kind}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-gray-600">{sprint?.name || '—'}</td>
                      <td className="px-3 py-2 text-right text-gray-700">{r.suggestions}</td>
                      <td className="px-3 py-2 text-right text-gray-700">{r.adopted}</td>
                      <td className="px-3 py-2 text-right text-gray-700">{r.savedMinutes}</td>
                      <td className="whitespace-nowrap px-3 py-2">
                        <span className={'rounded px-1.5 py-0.5 text-xs ' + (r.gate === 'pass' ? 'bg-emerald-100 text-emerald-700' : 'bg-red-100 text-red-700')}>
                          {r.gate === 'pass' ? '通过' : '拦截'}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2">
                        <select
                          value={r.review || 'pending'}
                          onChange={(e) => updateAiRecord(r.id, { review: e.target.value })}
                          className={'rounded-lg border px-2 py-1 text-xs ' + (REVIEW_STYLES[r.review] || REVIEW_STYLES.pending)}
                          aria-label={'复核结论：' + r.itemKey + ' ' + r.kind}
                          data-testid={'ai-review-' + r.id}
                        >
                          {Object.entries(REVIEW_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                        </select>
                      </td>
                      <td className="px-3 py-2 text-xs text-gray-500">{r.note}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
