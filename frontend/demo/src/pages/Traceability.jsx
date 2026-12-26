import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronDown, ChevronRight, FilterX } from 'lucide-react';
import EmptyState from '../../../src/components/EmptyState';
import { useDemo } from '../store.jsx';
import { STATUS_LABELS } from '../dataset.js';
import { Avatar, DemoTag, PageHeader, StatusBadge, TypeBadge, btnGhost, inputClass, selectClass } from '../ui.jsx';
import { memberMap } from './Overview.jsx';

export function traceStatus(item) {
  if (item.acceptance.length === 0) return 'no-criteria';
  if (item.acceptance.some((a) => !a.passed)) return 'failed';
  if (item.evidence.filter((e) => e.status === 'verified').length === 0) return 'weak';
  return 'traceable';
}

const TRACE_META = {
  traceable: { label: '可追溯', cls: 'bg-emerald-100 text-emerald-700' },
  failed: { label: '存在未通过', cls: 'bg-red-100 text-red-700' },
  weak: { label: '证据不足', cls: 'bg-amber-100 text-amber-800' },
  'no-criteria': { label: '未定义验收', cls: 'bg-gray-100 text-gray-600' },
};

export default function Traceability() {
  const { data, updateAcceptance, updateEvidence } = useDemo();
  const members = memberMap(data);
  const [statusFilter, setStatusFilter] = useState('all');
  const [assignee, setAssignee] = useState('all');
  const [keyword, setKeyword] = useState('');
  const [expanded, setExpanded] = useState({});

  const rows = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return data.workItems
      .filter((i) => i.type === 'requirement' || i.type === 'story')
      .filter((i) => {
        if (kw && !(i.title.toLowerCase().includes(kw) || i.key.toLowerCase().includes(kw))) return false;
        if (assignee !== 'all' && i.assignee !== assignee) return false;
        if (statusFilter !== 'all' && traceStatus(i) !== statusFilter) return false;
        return true;
      });
  }, [data.workItems, keyword, assignee, statusFilter]);

  const allReqs = data.workItems.filter((i) => i.type === 'requirement' || i.type === 'story');
  const accTotal = allReqs.reduce((s, i) => s + i.acceptance.length, 0);
  const accPassed = allReqs.reduce((s, i) => s + i.acceptance.filter((a) => a.passed).length, 0);
  const evTotal = allReqs.reduce((s, i) => s + i.evidence.length, 0);
  const evVerified = allReqs.reduce((s, i) => s + i.evidence.filter((e) => e.status === 'verified').length, 0);
  const traceable = allReqs.filter((i) => traceStatus(i) === 'traceable').length;

  const clearFilters = () => { setStatusFilter('all'); setAssignee('all'); setKeyword(''); };

  return (
    <div>
      <PageHeader title="验收追溯" description="将需求/故事、验收标准与验收证据建立追溯；勾选或下拉修改立即保存到本机浏览器。">
        <DemoTag />
      </PageHeader>

      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
          <p className="text-sm text-gray-500">需求/故事条目</p>
          <p className="mt-1 text-2xl font-semibold text-gray-800">{allReqs.length}</p>
          <p className="mt-0.5 text-xs text-gray-400">完全可追溯 {traceable} 条</p>
        </div>
        <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
          <p className="text-sm text-gray-500">验收标准通过率</p>
          <p className="mt-1 text-2xl font-semibold text-gray-800">{accTotal ? Math.round((accPassed / accTotal) * 100) + '%' : '—'}</p>
          <p className="mt-0.5 text-xs text-gray-400">{accPassed}/{accTotal} 项通过</p>
        </div>
        <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
          <p className="text-sm text-gray-500">证据核验率</p>
          <p className="mt-1 text-2xl font-semibold text-gray-800">{evTotal ? Math.round((evVerified / evTotal) * 100) + '%' : '—'}</p>
          <p className="mt-0.5 text-xs text-gray-400">{evVerified}/{evTotal} 条已核验</p>
        </div>
        <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
          <p className="text-sm text-gray-500">追溯判定规则</p>
          <p className="mt-1 text-xs leading-relaxed text-gray-600">全部验收项通过且至少一条已核验证据 → 可追溯；存在未通过项 → 存在未通过；其余 → 证据不足。</p>
        </div>
      </div>

      <div className="mb-4 flex flex-wrap items-end gap-3 rounded-xl border border-gray-200 bg-white p-3 shadow-sm">
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">关键词</span>
          <input type="search" value={keyword} onChange={(e) => setKeyword(e.target.value)} placeholder="按标题或编号过滤" className={inputClass + ' w-48'} data-testid="trace-filter-keyword" />
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">追溯状态</span>
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className={selectClass + ' w-36'} data-testid="trace-filter-status">
            <option value="all">全部状态</option>
            <option value="traceable">可追溯</option>
            <option value="failed">存在未通过</option>
            <option value="weak">证据不足</option>
            <option value="no-criteria">未定义验收</option>
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">负责人</span>
          <select value={assignee} onChange={(e) => setAssignee(e.target.value)} className={selectClass + ' w-36'}>
            <option value="all">全部成员</option>
            {data.members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
        </label>
        <button type="button" onClick={clearFilters} className={btnGhost} data-testid="trace-filter-clear">
          <FilterX className="h-4 w-4" /> 清空过滤
        </button>
        <span className="ml-auto text-xs text-gray-500" data-testid="trace-filter-count">匹配 {rows.length} / {allReqs.length} 条</span>
      </div>

      <div className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
        {rows.length === 0 ? (
          <EmptyState title="没有匹配的追溯条目" description="调整或清空过滤条件后再试。" />
        ) : (
          <ul className="divide-y divide-gray-100">
            {rows.map((item) => {
              const st = traceStatus(item);
              const meta = TRACE_META[st];
              const open = Boolean(expanded[item.id]);
              const passed = item.acceptance.filter((a) => a.passed).length;
              const verified = item.evidence.filter((e) => e.status === 'verified').length;
              return (
                <li key={item.id} data-testid={'trace-row-' + item.key}>
                  <div className="flex flex-wrap items-center gap-2 px-3 py-3">
                    <button
                      type="button"
                      onClick={() => setExpanded((prev) => ({ ...prev, [item.id]: !prev[item.id] }))}
                      className="rounded p-1 text-gray-400 hover:bg-gray-100"
                      aria-label={(open ? '收起' : '展开') + ' ' + item.key}
                      data-testid={'trace-expand-' + item.key}
                    >
                      {open ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                    </button>
                    <TypeBadge type={item.type} />
                    <span className="font-mono text-xs text-gray-500">{item.key}</span>
                    <Link to={'/work-items/' + item.id} className="min-w-0 flex-1 truncate text-sm font-medium text-gray-800 hover:text-indigo-600">
                      {item.title}
                    </Link>
                    <span className="text-xs text-gray-500">验收 {passed}/{item.acceptance.length}</span>
                    <span className="text-xs text-gray-500">证据 {verified}/{item.evidence.length}</span>
                    <span className={'rounded-full px-2 py-0.5 text-xs font-medium ' + meta.cls}>{meta.label}</span>
                    <Avatar member={members[item.assignee]} />
                    <StatusBadge status={item.status} />
                  </div>
                  {open && (
                    <div className="grid gap-3 border-t border-gray-100 bg-gray-50/70 px-4 py-3 md:grid-cols-2">
                      <div>
                        <h4 className="mb-1.5 text-xs font-semibold text-gray-600">验收标准（点击勾选）</h4>
                        {item.acceptance.length === 0 && <p className="text-xs text-gray-400">尚未定义验收标准，可到事项详情页添加。</p>}
                        <ul className="space-y-1.5">
                          {item.acceptance.map((a) => (
                            <li key={a.id} className="flex items-start gap-2 rounded border border-gray-200 bg-white px-2.5 py-1.5 text-sm">
                              <label className="demo-check-label flex min-w-0 flex-1 items-start gap-2">
                                <input
                                  type="checkbox"
                                  checked={a.passed}
                                  onChange={(e) => updateAcceptance(item.id, a.id, { passed: e.target.checked })}
                                  className="mt-0.5 h-4 w-4 rounded border-gray-300 text-indigo-600"
                                  aria-label={'验收标准：' + a.text}
                                  data-testid={'trace-acc-' + a.id}
                                />
                                <span className={a.passed ? 'text-gray-500 line-through' : 'text-gray-800'}>{a.text}</span>
                              </label>
                            </li>
                          ))}
                        </ul>
                      </div>
                      <div>
                        <h4 className="mb-1.5 text-xs font-semibold text-gray-600">验收证据（切换核验状态）</h4>
                        {item.evidence.length === 0 && <p className="text-xs text-gray-400">尚无验收证据，可到事项详情页登记。</p>}
                        <ul className="space-y-1.5">
                          {item.evidence.map((ev) => (
                            <li key={ev.id} className="flex flex-wrap items-center gap-2 rounded border border-gray-200 bg-white px-2.5 py-1.5 text-sm">
                              <span className="text-gray-800">{ev.title}</span>
                              <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600">{ev.kind}</span>
                              <select
                                value={ev.status}
                                onChange={(e) => updateEvidence(item.id, ev.id, { status: e.target.value })}
                                className={'ml-auto rounded border px-2 py-0.5 text-xs ' + (ev.status === 'verified' ? 'border-emerald-300 bg-emerald-50 text-emerald-700' : 'border-amber-300 bg-amber-50 text-amber-800')}
                                aria-label={'证据状态：' + ev.title}
                                data-testid={'trace-ev-' + ev.id}
                              >
                                <option value="pending">待核验</option>
                                <option value="verified">已核验</option>
                              </select>
                              {ev.note && <span className="w-full text-xs text-gray-500">{ev.note}</span>}
                            </li>
                          ))}
                        </ul>
                      </div>
                      <div className="text-xs text-gray-400 md:col-span-2">
                        当前事项状态：{STATUS_LABELS[item.status]} · 最后更新 {item.updatedAt}
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}
