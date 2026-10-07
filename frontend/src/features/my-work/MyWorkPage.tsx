import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ClipboardList, Loader2, X } from 'lucide-react';
import { projectsApi, searchApi } from '../../api/client';
import { describeApiError } from '../../lib/apiError';
import EmptyState from '../../components/EmptyState';
import { useWorkItemBrief } from '../work-item-brief/useWorkItemBrief';
import { WorkItemDetail } from '../work-item-detail/WorkItemDetailPage';
import { BriefEditor } from '../work-item-brief/BriefEditor';
import {
  MY_WORK_GROUP_ORDER,
  MY_WORK_GROUP_TITLES,
  emptyGroups,
  isOverdue,
  priorityLabel,
  statusLabel,
  toGroups,
  totalItems,
  type MyWorkGroupResult,
  type MyWorkGroups,
  type MyWorkItem,
} from './grouping';
import { buildMyWorkQueries } from './queries';

interface ProjectInfo {
  key: string;
  name: string;
}

function toMyWorkItem(raw: Record<string, unknown>): MyWorkItem {
  return {
    id: String(raw.id),
    key: raw.canonical_key !== undefined ? (raw.canonical_key as string | null) : (raw.key as string | null),
    title: String(raw.title ?? ''),
    status: String(raw.status ?? ''),
    priority: String(raw.priority ?? ''),
    due_date: (raw.due_date as string | null) ?? null,
    project_id: (raw.project_id as string | null) ?? null,
  };
}

export default function MyWorkPage() {
  const [groups, setGroups] = useState<MyWorkGroups>(emptyGroups);
  const [projects, setProjects] = useState<Record<string, ProjectInfo>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<MyWorkItem | null>(null);
  const brief = useWorkItemBrief();
  const reloadRef = useRef<() => void>(() => {});

  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const queries = buildMyWorkQueries(new Date());
      const projectRes = await projectsApi.list();
      const projectMap: Record<string, ProjectInfo> = {};
      for (const p of projectRes.data as Array<{ id: string; key: string; name: string }>) {
        projectMap[p.id] = { key: p.key, name: p.name };
      }
      setProjects(projectMap);

      const results: MyWorkGroupResult[] = await Promise.all(
        queries.map(async ({ id, rql }) => {
          // 数量取接口的 total（可能远大于本页）；显示条数由 toGroups 截断。
          const res = await searchApi.rqlSearch({ rql, page: 1, page_size: 50 });
          const body = res.data as { items?: unknown[]; total?: number };
          const items = ((body.items ?? []) as Record<string, unknown>[]).map(toMyWorkItem);
          return { id, rql, items, total: body.total ?? items.length };
        }),
      );
      setGroups(toGroups(results));
    } catch (err) {
      setError(describeApiError(err));
      setGroups(emptyGroups());
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const run = () => { void reload(); };
    run();
    reloadRef.current = run;
    // 刷新：页面重新获得焦点时重新查询。
    window.addEventListener('focus', run);
    return () => window.removeEventListener('focus', run);
  }, [reload]);

  const total = totalItems(groups);
  const today = new Date();
  const onChanged = useCallback(() => { void reload(); }, [reload]);

  return (
    <div className="mx-auto max-w-5xl p-6" data-testid="my-work-page">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold text-gray-900 dark:text-gray-100">我的工作</h1>
        {loading && <Loader2 className="h-4 w-4 animate-spin text-gray-400" aria-label="加载中" />}
      </div>
      {error && (
        <p role="alert" className="mt-3 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-900/40 dark:text-red-300">{error}</p>
      )}

      {!loading && !error && total === 0 && (
        <EmptyState
          icon={ClipboardList}
          title="没有进行中的工作"
          description="分配给你或由你报告的事项会出现在这里"
        />
      )}

      <div className="mt-4 space-y-6">
        {MY_WORK_GROUP_ORDER.map((groupId) => {
          const group = groups[groupId];
          if (group.total === 0) return null;
          return (
            <section key={groupId} data-testid={`group-${groupId}`}>
              <h2 className="flex items-center gap-2 text-sm font-semibold text-gray-700 dark:text-gray-300">
                {MY_WORK_GROUP_TITLES[groupId]}
                <span
                  data-testid={`group-count-${groupId}`}
                  className="rounded-full bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-600 dark:bg-gray-700 dark:text-gray-300"
                >
                  {group.total}
                </span>
              </h2>
              <ul className="mt-2 divide-y divide-gray-100 rounded-lg border border-gray-100 bg-white shadow-sm dark:divide-gray-700 dark:border-gray-700 dark:bg-gray-800">
                {group.items.map((item) => {
                  const overdue = groupId === 'overdue' || isOverdue(item.due_date, today);
                  return (
                    <li key={item.id}>
                      <button
                        type="button"
                        data-testid={`my-work-row-${item.key ?? item.id}`}
                        onClick={() => setSelected(item)}
                        className="flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm hover:bg-gray-50 dark:hover:bg-gray-700/50"
                      >
                        <span className="w-24 shrink-0 font-mono text-xs text-gray-500 dark:text-gray-400">{item.key ?? '—'}</span>
                        <span className="min-w-0 flex-1 truncate font-medium text-gray-900 dark:text-gray-100" title={item.title}>{item.title}</span>
                        <span className="w-28 shrink-0 truncate text-xs text-gray-500 dark:text-gray-400">
                          {item.project_id ? projects[item.project_id]?.name ?? '—' : '—'}
                        </span>
                        <span className="w-16 shrink-0 text-xs text-gray-600 dark:text-gray-300">{statusLabel(item.status)}</span>
                        <span className="w-12 shrink-0 text-xs text-gray-600 dark:text-gray-300">{priorityLabel(item.priority)}</span>
                        <span className={`w-24 shrink-0 text-xs ${overdue ? 'text-red-600 dark:text-red-400' : 'text-gray-500 dark:text-gray-400'}`}>
                          {item.due_date ? item.due_date.slice(0, 10) : '—'}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
              {group.total > group.items.length && (
                <Link
                  to={`/work-items?q=${encodeURIComponent(group.rql)}`}
                  data-testid={`group-more-${groupId}`}
                  className="mt-1.5 inline-block text-xs font-medium text-blue-600 hover:underline dark:text-blue-400"
                >
                  共 {group.total} 条，查看全部
                </Link>
              )}
            </section>
          );
        })}
      </div>

      {selected && (
        <aside className="mt-6 rounded-lg border border-gray-100 bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800" data-testid="my-work-detail">
          <div className="flex justify-end px-3 pt-3">
            <button type="button" onClick={() => setSelected(null)} aria-label="关闭事项详情">
              <X className="h-4 w-4 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200" />
            </button>
          </div>
          <div className="px-4 pb-4">
            <WorkItemDetail key={selected.id} itemId={selected.id} onChanged={onChanged} />
            <BriefEditor brief={brief} selected={selected} onChanged={onChanged} />
          </div>
        </aside>
      )}
    </div>
  );
}
