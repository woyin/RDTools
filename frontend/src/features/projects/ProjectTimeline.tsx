import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ganttApi, projectsApi, workItemsApi } from '../../api/client';

type Milestone = { id: string; name: string; status: string; due_date?: string | null };
type TimelineItem = {
  id: string;
  key?: string | null;
  title: string;
  type: string;
  status: string;
  status_category: string;
  revision: number;
  owner_name?: string | null;
  parent_key?: string | null;
  parent_title?: string | null;
  start_date?: string | null;
  due_date?: string | null;
  milestone_id?: string | null;
};
type Timeline = {
  items: TimelineItem[];
  milestones: Milestone[];
  dependencies: Array<{ id: string; source_id: string; target_id: string; source_title: string; target_title: string }>;
  undated_item_count: number;
};
type MigrationReport = {
  tasks: {
    total: number;
    mapped: number;
    mapped_with_notes: number;
    unmapped: number;
    items: Array<{
      legacy_id: string;
      title: string;
      target_entity_type?: string | null;
      target_entity_id?: string | null;
      mapping_status: string;
      notes?: string | null;
    }>;
  };
  dependencies: {
    total: number;
    projected: number;
    compatibility_only: number;
    items: Array<{
      legacy_id: string;
      dep_type: string;
      lag_days: number;
      mapping_status: string;
      notes?: string | null;
    }>;
  };
};
type Draft = { start: string; due: string; milestone: string };

function errorMessage(error: unknown): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  return error instanceof Error ? error.message : '请求失败';
}

function dayNumber(value: string): number {
  return Date.parse(`${value}T00:00:00Z`);
}

function dayLabel(value?: string | null): string {
  return value || '未排期';
}

/** Draw the editable date range on the current axis, or show its date labels. */
function TimelineInterval({ axis, start, due }: { axis: { min: number; span: number } | null; start?: string | null; due?: string | null }) {
  const left = axis && start ? Math.max(0, (dayNumber(start) - axis.min) / axis.span * 100) : 0;
  const width = axis && start && due
    ? Math.max(1, (dayNumber(due) - dayNumber(start)) / axis.span * 100)
    : 0;
  return start && due && axis
    ? <div className="relative h-5 rounded bg-slate-100"><div className="absolute top-1 h-3 rounded bg-indigo-500" style={{ left: `${left}%`, width: `${Math.min(width, 100 - left)}%` }} title={`${dayLabel(start)} ~ ${dayLabel(due)}`} /></div>
    : <span className="text-xs text-amber-700">{dayLabel(start)} 至 {dayLabel(due)}</span>;
}

/** Edit scheduling fields against the project timeline and its milestones. */
export default function ProjectTimeline({ projectId }: { projectId: string }) {
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [migrationReport, setMigrationReport] = useState<MigrationReport | null>(null);
  const [migrationError, setMigrationError] = useState('');
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [savingId, setSavingId] = useState('');
  const [actionError, setActionError] = useState('');
  const [notice, setNotice] = useState('');
  const [newMilestoneName, setNewMilestoneName] = useState('');
  const [newMilestoneDate, setNewMilestoneDate] = useState('');
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    setMigrationError('');
    projectsApi.timeline(projectId).then((response) => {
      if (!active) return;
      const data = response.data as Timeline;
      setTimeline(data);
      setDrafts(Object.fromEntries(data.items.map((item) => [item.id, {
        start: item.start_date || '',
        due: item.due_date || '',
        milestone: item.milestone_id || '',
      }])));
    }).catch((reason: unknown) => {
      if (active) {
        setTimeline(null);
        setError(errorMessage(reason));
      }
    }).finally(() => { if (active) setLoading(false); });
    ganttApi.getMigrationReport(projectId).then((response) => {
      if (active) setMigrationReport(response.data as MigrationReport);
    }).catch((reason: unknown) => {
      if (active) setMigrationError(errorMessage(reason));
    });
    return () => { active = false; };
  }, [projectId, reload]);

  const axis = useMemo(() => {
    const dated = (timeline?.items || []).flatMap((item) => [item.start_date, item.due_date])
      .filter((value): value is string => Boolean(value));
    if (dated.length === 0) return null;
    const min = Math.min(...dated.map(dayNumber));
    const max = Math.max(...dated.map(dayNumber));
    return { min, span: Math.max(1, max - min) };
  }, [timeline]);

  const saveItem = async (item: TimelineItem) => {
    const draft = drafts[item.id];
    if (!draft) return;
    setSavingId(item.id);
    setActionError('');
    setNotice('');
    try {
      const response = await workItemsApi.update(item.id, {
        start_date: draft.start || null,
        due_date: draft.due || null,
        milestone_id: draft.milestone || null,
        expected_revision: item.revision,
      });
      const updated = response.data as TimelineItem;
      setTimeline((current) => current ? {
        ...current,
        items: current.items.map((entry) => entry.id === item.id ? {
          ...entry,
          revision: updated.revision,
          start_date: updated.start_date,
          due_date: updated.due_date,
          milestone_id: updated.milestone_id,
        } : entry),
      } : current);
      setNotice(`${item.key || item.title} 的计划已保存`);
    } catch (reason: unknown) {
      setActionError(`保存 ${item.key || item.title} 失败：${errorMessage(reason)}`);
    } finally {
      setSavingId('');
    }
  };

  const createMilestone = async () => {
    if (!newMilestoneName.trim()) return;
    setActionError('');
    setNotice('');
    try {
      await projectsApi.createMilestone(projectId, {
        name: newMilestoneName.trim(),
        due_date: newMilestoneDate ? `${newMilestoneDate}T00:00:00` : null,
      });
      setNewMilestoneName('');
      setNewMilestoneDate('');
      setNotice('里程碑已创建');
      setReload((value) => value + 1);
    } catch (reason: unknown) {
      setActionError(`创建里程碑失败：${errorMessage(reason)}`);
    }
  };

  if (loading) return <p role="status" className="p-6 text-sm text-gray-500">正在加载项目时间线…</p>;
  if (error || !timeline) {
    return (
      <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">
        <p>项目时间线加载失败：{error || '响应不可用'}</p>
        <button type="button" onClick={() => setReload((value) => value + 1)} className="mt-2 underline">重试</button>
      </div>
    );
  }

  return (
    <section className="space-y-5" aria-label="项目时间线" data-testid="project-timeline">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-gray-900">项目时间线</h2>
          <p className="mt-1 text-sm text-gray-500">日期、负责人、状态和事项依赖都来自项目事项；日期计划不会自动改变事项状态。</p>
        </div>
        <div className="flex gap-2 text-xs text-gray-600">
          <span className="rounded bg-slate-100 px-2 py-1">事项 {timeline.items.length}</span>
          <span className="rounded bg-amber-50 px-2 py-1">未排期 {timeline.undated_item_count}</span>
          <span className="rounded bg-indigo-50 px-2 py-1">里程碑 {timeline.milestones.length}</span>
        </div>
      </header>

      {actionError && <p role="alert" className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{actionError}</p>}
      {notice && <p role="status" className="rounded border border-green-200 bg-green-50 p-3 text-sm text-green-800">{notice}</p>}

      <div className="overflow-x-auto rounded-xl border border-gray-200 bg-white">
        <table className="w-full min-w-[1000px] text-left text-sm">
          <thead className="bg-gray-50 text-xs text-gray-500">
            <tr>
              <th className="p-3">事项 / 负责人 / 上级</th>
              <th className="p-3">开始日期</th>
              <th className="p-3">截止日期</th>
              <th className="p-3">里程碑</th>
              <th className="p-3">状态分类</th>
              <th className="p-3">计划区间</th>
              <th className="p-3">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {timeline.items.length === 0 && <tr><td colSpan={7} className="p-8 text-center text-gray-500">该项目暂无事项</td></tr>}
            {timeline.items.map((item) => {
              const draft = drafts[item.id] || { start: '', due: '', milestone: '' };
              const start = draft.start || item.start_date;
              const due = draft.due || item.due_date;
              return (
                <tr key={item.id} data-testid={`timeline-item-${item.key || item.id}`}>
                  <td className="p-3">
                    {item.key && <Link to={`/browse/${item.key}`} className="mr-2 font-mono text-xs text-blue-600">{item.key}</Link>}
                    <span className="font-medium text-gray-800">{item.title}</span>
                    <p className="mt-1 text-xs text-gray-500">{item.type} · {item.status}</p>
                    <p className="mt-1 text-xs text-gray-500">负责人：{item.owner_name || '未分配'}{item.parent_title ? ` · 上级：${item.parent_key ? `${item.parent_key} ` : ''}${item.parent_title}` : ''}</p>
                  </td>
                  <td className="p-3"><input aria-label={`${item.key || item.title} 开始日期`} type="date" value={draft.start} onChange={(event) => setDrafts((current) => ({ ...current, [item.id]: { ...draft, start: event.target.value } }))} className="rounded border border-gray-300 px-2 py-1 text-xs" /></td>
                  <td className="p-3"><input aria-label={`${item.key || item.title} 截止日期`} type="date" value={draft.due} onChange={(event) => setDrafts((current) => ({ ...current, [item.id]: { ...draft, due: event.target.value } }))} className="rounded border border-gray-300 px-2 py-1 text-xs" /></td>
                  <td className="p-3"><select aria-label={`${item.key || item.title} 里程碑`} value={draft.milestone} onChange={(event) => setDrafts((current) => ({ ...current, [item.id]: { ...draft, milestone: event.target.value } }))} className="max-w-40 rounded border border-gray-300 px-2 py-1 text-xs"><option value="">未关联</option>{timeline.milestones.map((milestone) => <option key={milestone.id} value={milestone.id}>{milestone.name}</option>)}</select></td>
                  <td className="p-3 text-xs">{item.status_category === 'done' ? '已完成' : item.status_category === 'in_progress' ? '进行中' : '待处理'}</td>
                  <td className="p-3">
                    <TimelineInterval axis={axis} start={start} due={due} />
                  </td>
                  <td className="p-3"><button type="button" disabled={savingId === item.id} onClick={() => void saveItem(item)} className="rounded bg-indigo-600 px-2.5 py-1 text-xs text-white disabled:opacity-50">{savingId === item.id ? '保存中…' : '保存'}</button></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <section className="grid gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <h3 className="font-semibold text-gray-800">里程碑</h3>
          {timeline.milestones.length === 0
            ? <p className="mt-2 text-sm text-gray-500">该项目暂无里程碑</p>
            : <ul className="mt-2 space-y-2">{timeline.milestones.map((milestone) => <li key={milestone.id} className="flex justify-between text-sm"><span>{milestone.name}</span><span className="text-gray-500">{milestone.due_date?.slice(0, 10) || '未设置日期'} · {milestone.status}</span></li>)}</ul>}
          <div className="mt-4 flex flex-wrap gap-2">
            <input aria-label="新里程碑名称" value={newMilestoneName} onChange={(event) => setNewMilestoneName(event.target.value)} placeholder="里程碑名称" className="rounded border border-gray-300 px-2 py-1.5 text-sm" />
            <input aria-label="新里程碑日期" type="date" value={newMilestoneDate} onChange={(event) => setNewMilestoneDate(event.target.value)} className="rounded border border-gray-300 px-2 py-1.5 text-sm" />
            <button type="button" onClick={() => void createMilestone()} className="rounded bg-slate-800 px-3 py-1.5 text-xs text-white">新建里程碑</button>
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <h3 className="font-semibold text-gray-800">阻塞依赖</h3>
          {timeline.dependencies.length === 0
            ? <p className="mt-2 text-sm text-gray-500">该项目暂无阻塞依赖</p>
            : <ul className="mt-2 space-y-2">{timeline.dependencies.map((dependency) => <li key={dependency.id} data-testid={`timeline-dependency-${dependency.id}`} className="text-sm"><span>{dependency.source_title}</span><span className="mx-2 text-indigo-600">阻塞 →</span><span>{dependency.target_title}</span></li>)}</ul>}
        </div>
      </section>

      <details className="rounded-xl border border-gray-200 bg-white p-4">
        <summary className="cursor-pointer font-semibold text-gray-800">历史甘特迁移情况</summary>
        {migrationError && <p role="alert" className="mt-3 text-sm text-red-700">迁移报告加载失败：{migrationError}</p>}
        {migrationReport && migrationReport.tasks.total === 0 && migrationReport.dependencies.total === 0 && (
          <p className="mt-3 text-sm text-gray-600">没有历史甘特记录；空项目无需数据转换，之后的计划直接使用事项和里程碑。</p>
        )}
        {migrationReport && (migrationReport.tasks.total > 0 || migrationReport.dependencies.total > 0) && (
          <div className="mt-3 space-y-4 text-sm">
            <p className="text-gray-600">
              任务：映射 {migrationReport.tasks.mapped}、带说明 {migrationReport.tasks.mapped_with_notes}、未映射 {migrationReport.tasks.unmapped}；
              依赖：投影 {migrationReport.dependencies.projected}、兼容保留 {migrationReport.dependencies.compatibility_only}。
            </p>
            {migrationReport.tasks.items.filter((item) => item.mapping_status !== 'mapped').length > 0 && (
              <div>
                <h3 className="font-medium text-gray-800">需要处理的旧任务</h3>
                <ul className="mt-2 space-y-2">{migrationReport.tasks.items.filter((item) => item.mapping_status !== 'mapped').map((item) => (
                  <li key={item.legacy_id} className="rounded bg-amber-50 p-2">
                    <span className="font-medium">{item.title}</span>
                    <span className="ml-2 font-mono text-xs text-gray-500">{item.legacy_id}</span>
                    {item.notes && <p className="mt-1 text-xs text-amber-900">{item.notes}</p>}
                  </li>
                ))}</ul>
              </div>
            )}
            {migrationReport.dependencies.items.filter((item) => item.mapping_status !== 'projected').length > 0 && (
              <div>
                <h3 className="font-medium text-gray-800">兼容保留的旧依赖</h3>
                <ul className="mt-2 space-y-2">{migrationReport.dependencies.items.filter((item) => item.mapping_status !== 'projected').map((item) => (
                  <li key={item.legacy_id} className="rounded bg-amber-50 p-2">
                    <span>{item.dep_type}，滞后 {item.lag_days} 天</span>
                    <span className="ml-2 font-mono text-xs text-gray-500">{item.legacy_id}</span>
                    {item.notes && <p className="mt-1 text-xs text-amber-900">{item.notes}</p>}
                  </li>
                ))}</ul>
              </div>
            )}
          </div>
        )}
      </details>
    </section>
  );
}
