import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { FilterX, Plus } from 'lucide-react';
import EmptyState from '../../../src/components/EmptyState';
import { useDemo } from '../store.jsx';
import { PRIORITY_LABELS, STATUS_LABELS, STATUS_ORDER, TYPE_LABELS } from '../dataset.js';
import { Avatar, DemoTag, PageHeader, PriorityBadge, StatusBadge, TypeBadge, btnGhost, btnPrimary, inputClass, selectClass } from '../ui.jsx';
import { memberMap } from './Overview.jsx';

const EMPTY_FORM = { title: '', type: 'story', priority: 'medium', assignee: 'u1', sprintId: 's2', storyPoints: 2 };

export default function WorkItemList() {
  const { data, addWorkItem } = useDemo();
  const members = memberMap(data);
  const [keyword, setKeyword] = useState('');
  const [type, setType] = useState('all');
  const [status, setStatus] = useState('all');
  const [assignee, setAssignee] = useState('all');
  const [priority, setPriority] = useState('all');
  const [sprintId, setSprintId] = useState('all');
  const [showCreate, setShowCreate] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);

  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return data.workItems.filter((item) => {
      if (kw && !(item.title.toLowerCase().includes(kw) || item.key.toLowerCase().includes(kw))) return false;
      if (type !== 'all' && item.type !== type) return false;
      if (status !== 'all' && item.status !== status) return false;
      if (assignee !== 'all' && item.assignee !== assignee) return false;
      if (priority !== 'all' && item.priority !== priority) return false;
      if (sprintId !== 'all' && item.sprintId !== sprintId) return false;
      return true;
    });
  }, [data.workItems, keyword, type, status, assignee, priority, sprintId]);

  const clearFilters = () => {
    setKeyword(''); setType('all'); setStatus('all'); setAssignee('all'); setPriority('all'); setSprintId('all');
  };

  const submitCreate = (e) => {
    e.preventDefault();
    if (!form.title.trim()) return;
    addWorkItem({ ...form, storyPoints: Number(form.storyPoints) || 1 });
    setForm(EMPTY_FORM);
    setShowCreate(false);
  };

  return (
    <div>
      <PageHeader title="事项池" description="组合过滤、查看验收进度，或新建一条合成事项。">
        <DemoTag />
        <button type="button" className={btnPrimary} onClick={() => setShowCreate((v) => !v)} data-testid="toggle-create-item">
          <Plus className="h-4 w-4" /> 新建合成事项
        </button>
      </PageHeader>

      {showCreate && (
        <form onSubmit={submitCreate} className="mb-4 grid gap-3 rounded-xl border border-indigo-200 bg-indigo-50/60 p-4 shadow-sm sm:grid-cols-2 lg:grid-cols-6" data-testid="create-item-form">
          <label className="text-sm lg:col-span-2">
            <span className="mb-1 block text-xs font-medium text-gray-500">标题（必填）</span>
            <input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} className={inputClass} placeholder="例如：演示新增事项" data-testid="create-item-title" />
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-xs font-medium text-gray-500">类型</span>
            <select value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value })} className={selectClass}>
              {Object.entries(TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-xs font-medium text-gray-500">优先级</span>
            <select value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })} className={selectClass}>
              {Object.entries(PRIORITY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-xs font-medium text-gray-500">负责人</span>
            <select value={form.assignee} onChange={(e) => setForm({ ...form, assignee: e.target.value })} className={selectClass}>
              {data.members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-xs font-medium text-gray-500">迭代</span>
            <select value={form.sprintId} onChange={(e) => setForm({ ...form, sprintId: e.target.value })} className={selectClass}>
              {data.sprints.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-xs font-medium text-gray-500">故事点</span>
            <input type="number" min="0" step="1" value={form.storyPoints} onChange={(e) => setForm({ ...form, storyPoints: e.target.value })} className={inputClass} />
          </label>
          <div className="flex items-end gap-2 lg:col-span-6">
            <button type="submit" className={btnPrimary} data-testid="create-item-submit">创建（写入本地演示数据）</button>
            <button type="button" className={btnGhost} onClick={() => { setShowCreate(false); setForm(EMPTY_FORM); }}>取消</button>
            <span className="text-xs text-gray-500">新事项初始状态为「待办」，仅保存在本机浏览器。</span>
          </div>
        </form>
      )}

      <div className="mb-4 flex flex-wrap items-end gap-3 rounded-xl border border-gray-200 bg-white p-3 shadow-sm">
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">关键词</span>
          <input type="search" value={keyword} onChange={(e) => setKeyword(e.target.value)} placeholder="按标题或编号过滤" className={inputClass + ' w-48'} data-testid="list-filter-keyword" />
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">类型</span>
          <select value={type} onChange={(e) => setType(e.target.value)} className={selectClass + ' w-28'}>
            <option value="all">全部</option>
            {Object.entries(TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">状态</span>
          <select value={status} onChange={(e) => setStatus(e.target.value)} className={selectClass + ' w-28'} data-testid="list-filter-status">
            <option value="all">全部</option>
            {STATUS_ORDER.map((k) => <option key={k} value={k}>{STATUS_LABELS[k]}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">负责人</span>
          <select value={assignee} onChange={(e) => setAssignee(e.target.value)} className={selectClass + ' w-36'}>
            <option value="all">全部成员</option>
            {data.members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">优先级</span>
          <select value={priority} onChange={(e) => setPriority(e.target.value)} className={selectClass + ' w-28'}>
            <option value="all">全部</option>
            {Object.entries(PRIORITY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">迭代</span>
          <select value={sprintId} onChange={(e) => setSprintId(e.target.value)} className={selectClass + ' w-32'}>
            <option value="all">全部迭代</option>
            {data.sprints.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </label>
        <button type="button" onClick={clearFilters} className={btnGhost} data-testid="list-filter-clear">
          <FilterX className="h-4 w-4" /> 清空过滤
        </button>
        <span className="ml-auto text-xs text-gray-500" data-testid="list-filter-count">匹配 {filtered.length} / {data.workItems.length} 项</span>
      </div>

      <div className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
        {filtered.length === 0 ? (
          <EmptyState title="没有匹配的事项" description="调整或清空过滤条件后再试。" />
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-100 text-sm">
              <thead className="bg-gray-50 text-left text-xs font-medium text-gray-500">
                <tr>
                  <th className="px-3 py-2">编号</th>
                  <th className="px-3 py-2">标题</th>
                  <th className="px-3 py-2">类型</th>
                  <th className="px-3 py-2">状态</th>
                  <th className="px-3 py-2">优先级</th>
                  <th className="px-3 py-2">负责人</th>
                  <th className="px-3 py-2">迭代</th>
                  <th className="px-3 py-2 text-right">故事点</th>
                  <th className="px-3 py-2">验收</th>
                  <th className="px-3 py-2">更新时间</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {filtered.map((item) => {
                  const sprint = data.sprints.find((s) => s.id === item.sprintId);
                  const passed = item.acceptance.filter((a) => a.passed).length;
                  return (
                    <tr key={item.id} className="hover:bg-gray-50">
                      <td className="whitespace-nowrap px-3 py-2 font-mono text-xs text-gray-500">{item.key}</td>
                      <td className="px-3 py-2">
                        <Link to={'/work-items/' + item.id} className="font-medium text-gray-800 hover:text-indigo-600" data-testid={'list-item-link-' + item.key}>
                          {item.title}
                        </Link>
                        {item.labels.length > 0 && (
                          <div className="mt-0.5 flex flex-wrap gap-1">
                            {item.labels.map((l) => <span key={l} className="rounded bg-gray-100 px-1 text-xs text-gray-500">{l}</span>)}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2"><TypeBadge type={item.type} /></td>
                      <td className="px-3 py-2"><StatusBadge status={item.status} /></td>
                      <td className="px-3 py-2"><PriorityBadge priority={item.priority} /></td>
                      <td className="px-3 py-2">
                        <span className="inline-flex items-center gap-1 text-gray-700">
                          <Avatar member={members[item.assignee]} /> <span className="text-xs text-gray-600">{members[item.assignee]?.name || '未分配'}</span>
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-gray-600">{sprint?.name || '—'}</td>
                      <td className="px-3 py-2 text-right text-gray-700">{item.storyPoints ?? '—'}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-gray-600">
                        {item.acceptance.length ? passed + '/' + item.acceptance.length + ' 通过' : '未定义'}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-gray-400">{item.updatedAt}</td>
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
