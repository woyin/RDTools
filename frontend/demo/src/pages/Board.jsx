import { useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronLeft, ChevronRight, FilterX } from 'lucide-react';
import { useDemo } from '../store.jsx';
import { PRIORITY_LABELS, STATUS_LABELS, STATUS_ORDER, TYPE_LABELS } from '../dataset.js';
import { Avatar, DemoTag, PageHeader, PriorityBadge, TypeBadge, btnGhost, inputClass, selectClass } from '../ui.jsx';
import { memberMap } from './Overview.jsx';

const WIP_LIMIT = { in_progress: 3, review: 3 };

export default function Board() {
  const { data, moveWorkItem } = useDemo();
  const members = memberMap(data);
  const [keyword, setKeyword] = useState('');
  const [assignee, setAssignee] = useState('all');
  const [priority, setPriority] = useState('all');
  const [sprintId, setSprintId] = useState('all');
  const [type, setType] = useState('all');
  const [draggingId, setDraggingId] = useState(null);
  const [dragOverColumn, setDragOverColumn] = useState(null);
  const draggingRef = useRef(null);

  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return data.workItems.filter((item) => {
      if (kw && !(item.title.toLowerCase().includes(kw) || item.key.toLowerCase().includes(kw))) return false;
      if (assignee !== 'all' && item.assignee !== assignee) return false;
      if (priority !== 'all' && item.priority !== priority) return false;
      if (sprintId !== 'all' && item.sprintId !== sprintId) return false;
      if (type !== 'all' && item.type !== type) return false;
      return true;
    });
  }, [data.workItems, keyword, assignee, priority, sprintId, type]);

  const hasFilter = Boolean(keyword.trim()) || assignee !== 'all' || priority !== 'all' || sprintId !== 'all' || type !== 'all';
  const clearFilters = () => {
    setKeyword('');
    setAssignee('all');
    setPriority('all');
    setSprintId('all');
    setType('all');
  };

  const handleDrop = (status) => {
    const id = draggingRef.current;
    if (id) moveWorkItem(id, status);
    draggingRef.current = null;
    setDraggingId(null);
    setDragOverColumn(null);
  };

  const shift = (item, dir) => {
    const idx = STATUS_ORDER.indexOf(item.status);
    const next = STATUS_ORDER[idx + dir];
    if (next) moveWorkItem(item.id, next);
  };

  return (
    <div>
      <PageHeader title="看板" description="拖拽卡片或使用卡片上的左右按钮切换状态，变更立即保存在本机浏览器。">
        <DemoTag />
      </PageHeader>

      <div className="mb-4 flex flex-wrap items-end gap-3 rounded-xl border border-gray-200 bg-white p-3 shadow-sm">
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">关键词</span>
          <input
            type="search"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="按标题或编号过滤"
            className={inputClass + ' w-48'}
            data-testid="board-filter-keyword"
          />
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">负责人</span>
          <select value={assignee} onChange={(e) => setAssignee(e.target.value)} className={selectClass + ' w-36'} data-testid="board-filter-assignee">
            <option value="all">全部成员</option>
            {data.members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">优先级</span>
          <select value={priority} onChange={(e) => setPriority(e.target.value)} className={selectClass + ' w-28'} data-testid="board-filter-priority">
            <option value="all">全部</option>
            {Object.entries(PRIORITY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">类型</span>
          <select value={type} onChange={(e) => setType(e.target.value)} className={selectClass + ' w-28'} data-testid="board-filter-type">
            <option value="all">全部</option>
            {Object.entries(TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500">迭代</span>
          <select value={sprintId} onChange={(e) => setSprintId(e.target.value)} className={selectClass + ' w-32'} data-testid="board-filter-sprint">
            <option value="all">全部迭代</option>
            {data.sprints.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </label>
        {hasFilter && (
          <button type="button" onClick={clearFilters} className={btnGhost} data-testid="board-filter-clear">
            <FilterX className="h-4 w-4" /> 清空过滤
          </button>
        )}
        <span className="ml-auto text-xs text-gray-500" data-testid="board-filter-count">匹配 {filtered.length} / {data.workItems.length} 项</span>
      </div>

      <div className="grid gap-3 lg:grid-cols-4">
        {STATUS_ORDER.map((status) => {
          const columnItems = filtered.filter((i) => i.status === status);
          const overLimit = WIP_LIMIT[status] && columnItems.length > WIP_LIMIT[status];
          return (
            <section
              key={status}
              data-testid={'board-column-' + status}
              onDragOver={(e) => { e.preventDefault(); setDragOverColumn(status); }}
              onDragLeave={() => setDragOverColumn((cur) => (cur === status ? null : cur))}
              onDrop={(e) => { e.preventDefault(); handleDrop(status); }}
              className={
                'flex min-h-[240px] flex-col rounded-xl border bg-gray-100/70 p-2 transition-colors ' +
                (dragOverColumn === status ? 'border-indigo-400 bg-indigo-50' : 'border-gray-200')
              }
            >
              <header className="mb-2 flex items-center justify-between px-1">
                <h3 className="text-sm font-semibold text-gray-800">{STATUS_LABELS[status]}</h3>
                <span className={'rounded-full px-2 py-0.5 text-xs font-medium ' + (overLimit ? 'bg-red-100 text-red-700' : 'bg-white text-gray-600')}>
                  {columnItems.length}{WIP_LIMIT[status] ? ' / ' + WIP_LIMIT[status] : ''}
                </span>
              </header>
              {overLimit && <p className="mb-2 px-1 text-xs text-red-600">超过 WIP 建议上限（仅提示，不阻止流转）</p>}
              <div className="flex flex-1 flex-col gap-2">
                {columnItems.length === 0 && (
                  <div className="rounded-lg border border-dashed border-gray-300 p-4 text-center text-xs text-gray-400">
                    暂无事项，可拖拽卡片到此列
                  </div>
                )}
                {columnItems.map((item) => {
                  const idx = STATUS_ORDER.indexOf(item.status);
                  return (
                    <article
                      key={item.id}
                      draggable
                      onDragStart={(e) => {
                        draggingRef.current = item.id;
                        setDraggingId(item.id);
                        e.dataTransfer.effectAllowed = 'move';
                        try { e.dataTransfer.setData('text/plain', item.id); } catch { /* 某些浏览器不支持 */ }
                      }}
                      onDragEnd={() => { draggingRef.current = null; setDraggingId(null); setDragOverColumn(null); }}
                      data-testid={'board-card-' + item.key}
                      className={
                        'cursor-grab rounded-lg border bg-white p-2.5 shadow-sm transition-shadow hover:border-indigo-300 active:cursor-grabbing ' +
                        (draggingId === item.id ? 'border-indigo-400 opacity-50' : 'border-gray-200')
                      }
                    >
                      <div className="mb-1 flex flex-wrap items-center gap-1">
                        <TypeBadge type={item.type} />
                        <span className="font-mono text-xs text-gray-500">{item.key}</span>
                        <PriorityBadge priority={item.priority} />
                        {item.storyPoints != null && <span className="text-xs text-gray-500">{item.storyPoints} 点</span>}
                      </div>
                      <Link
                        to={'/work-items/' + item.id}
                        className="block text-sm text-gray-800 hover:text-indigo-600"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {item.title}
                      </Link>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1">
                        {item.labels.map((label) => (
                          <span key={label} className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600">{label}</span>
                        ))}
                        <span className="ml-auto flex items-center gap-1">
                          <Avatar member={members[item.assignee]} />
                        </span>
                      </div>
                      <div className="mt-2 flex items-center justify-between border-t border-gray-100 pt-1.5">
                        <button
                          type="button"
                          onClick={() => shift(item, -1)}
                          disabled={idx <= 0}
                          aria-label={'将 ' + item.key + ' 移到上一状态'}
                          data-testid={'move-left-' + item.key}
                          className="inline-flex items-center rounded px-1.5 py-0.5 text-xs text-gray-500 hover:bg-gray-100 disabled:opacity-30"
                        >
                          <ChevronLeft className="h-3.5 w-3.5" /> 上一状态
                        </button>
                        <button
                          type="button"
                          onClick={() => shift(item, 1)}
                          disabled={idx >= STATUS_ORDER.length - 1}
                          aria-label={'将 ' + item.key + ' 移到下一状态'}
                          data-testid={'move-right-' + item.key}
                          className="inline-flex items-center rounded px-1.5 py-0.5 text-xs text-gray-500 hover:bg-gray-100 disabled:opacity-30"
                        >
                          下一状态 <ChevronRight className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}
