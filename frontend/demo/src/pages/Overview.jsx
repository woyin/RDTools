import { Link } from 'react-router-dom';
import { CheckCircle2, CircleDot, ClipboardCheck, ListTodo, Sparkles } from 'lucide-react';
import NumberCard from '../../../src/components/charts/NumberCard';
import EmptyState from '../../../src/components/EmptyState';
import { useDemo } from '../store.jsx';
import { PRIORITY_LABELS, STATUS_LABELS, STATUS_ORDER, TYPE_LABELS, TYPE_COLORS } from '../dataset.js';
import { Avatar, DemoTag, PageHeader, PriorityBadge, StatusBadge, TypeBadge, btnGhost } from '../ui.jsx';

export function memberMap(data) {
  const map = {};
  data.members.forEach((m) => { map[m.id] = m; });
  return map;
}

export default function Overview() {
  const { data } = useDemo();
  const members = memberMap(data);
  const items = data.workItems;
  const currentSprint = data.sprints.find((s) => s.id === data.project.currentSprintId) || data.sprints[0];
  const sprintItems = items.filter((i) => i.sprintId === currentSprint?.id);
  const planned = sprintItems.reduce((sum, i) => sum + (Number(i.storyPoints) || 0), 0);
  const completed = sprintItems.filter((i) => i.status === 'done').reduce((sum, i) => sum + (Number(i.storyPoints) || 0), 0);
  const percent = planned > 0 ? Math.round((completed / planned) * 100) : 0;

  const statusCounts = STATUS_ORDER.map((s) => ({ status: s, count: items.filter((i) => i.status === s).length }));
  const typeCounts = Object.keys(TYPE_LABELS).map((t) => ({ type: t, count: items.filter((i) => i.type === t).length }));
  const accTotal = items.reduce((sum, i) => sum + i.acceptance.length, 0);
  const accPassed = items.reduce((sum, i) => sum + i.acceptance.filter((a) => a.passed).length, 0);
  const aiSuggestions = data.aiRecords.reduce((sum, r) => sum + r.suggestions, 0);
  const aiAdopted = data.aiRecords.reduce((sum, r) => sum + r.adopted, 0);
  const recent = [...items].sort((a, b) => String(b.updatedAt).localeCompare(String(a.updatedAt))).slice(0, 5);

  return (
    <div>
      <PageHeader
        title="项目概览"
        description={data.project.name + ' · 项目键 ' + data.project.key}
      >
        <DemoTag />
        <Link to="/board" className={btnGhost}>前往看板</Link>
        <Link to="/reports" className={btnGhost}>查看迭代报告</Link>
      </PageHeader>

      <div className="mb-5 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="max-w-2xl">
            <h3 className="text-base font-semibold text-gray-900">{data.project.name}</h3>
            <p className="mt-1 text-sm text-gray-600">{data.project.description}</p>
          </div>
          <div className="min-w-[240px] rounded-lg bg-indigo-50 p-4">
            <div className="flex items-center justify-between text-sm">
              <span className="font-medium text-indigo-900">{currentSprint?.name}（{currentSprint?.status}）</span>
              <span className="font-semibold text-indigo-700">{completed}/{planned} 点</span>
            </div>
            <div className="mt-2 h-2.5 w-full overflow-hidden rounded-full bg-indigo-100">
              <div className="h-full rounded-full bg-indigo-600 transition-all" style={{ width: percent + '%' }} />
            </div>
            <p className="mt-1.5 text-xs text-indigo-800">当前迭代完成度 {percent}% · 周期 {currentSprint?.start} ~ {currentSprint?.end}</p>
          </div>
        </div>
      </div>

      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-6">
        <NumberCard title="工作项总数" value={items.length} icon={ListTodo} />
        <NumberCard title="进行中" value={statusCounts.find((s) => s.status === 'in_progress')?.count || 0} icon={CircleDot} color="text-blue-600" bgColor="bg-blue-50" />
        <NumberCard title="待验收" value={statusCounts.find((s) => s.status === 'review')?.count || 0} icon={ClipboardCheck} color="text-amber-600" bgColor="bg-amber-50" />
        <NumberCard title="已完成" value={statusCounts.find((s) => s.status === 'done')?.count || 0} icon={CheckCircle2} color="text-emerald-600" bgColor="bg-emerald-50" />
        <NumberCard title="验收项通过率" value={accTotal ? Math.round((accPassed / accTotal) * 100) + '%' : '—'} subtitle={accPassed + '/' + accTotal + ' 项通过'} />
        <NumberCard title="AI 建议采纳率" value={aiSuggestions ? Math.round((aiAdopted / aiSuggestions) * 100) + '%' : '—'} subtitle={aiAdopted + '/' + aiSuggestions + ' 条采纳'} icon={Sparkles} color="text-purple-600" bgColor="bg-purple-50" />
      </div>

      <div className="mb-5 grid gap-4 lg:grid-cols-2">
        <section className="min-w-0 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
          <h3 className="mb-3 text-sm font-semibold text-gray-800">状态分布</h3>
          <div className="space-y-3">
            {statusCounts.map(({ status, count }) => (
              <div key={status} className="flex items-center gap-3">
                <span className="w-16 text-xs text-gray-600">{STATUS_LABELS[status]}</span>
                <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-gray-100">
                  <div
                    className="h-full rounded-full bg-indigo-500"
                    style={{ width: (items.length ? (count / items.length) * 100 : 0) + '%' }}
                  />
                </div>
                <span className="w-6 text-right text-xs font-medium text-gray-700">{count}</span>
              </div>
            ))}
          </div>
          <h3 className="mb-2 mt-5 text-sm font-semibold text-gray-800">类型分布</h3>
          <div className="flex flex-wrap gap-2">
            {typeCounts.map(({ type, count }) => (
              <span key={type} className={'inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium ' + TYPE_COLORS[type]}>
                {TYPE_LABELS[type]} · {count}
              </span>
            ))}
          </div>
        </section>

        <section className="min-w-0 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
          <h3 className="mb-3 text-sm font-semibold text-gray-800">最近更新（合成记录）</h3>
          {recent.length === 0 ? (
            <EmptyState title="暂无事项" description="可以在事项池中新建一条合成事项。" />
          ) : (
            <ul className="divide-y divide-gray-100">
              {recent.map((item) => (
                <li key={item.id} className="flex min-w-0 items-center gap-2 py-2">
                  <TypeBadge type={item.type} />
                  <span className="font-mono text-xs text-gray-500">{item.key}</span>
                  <Link to={'/work-items/' + item.id} className="min-w-0 flex-1 truncate text-sm text-gray-800 hover:text-indigo-600">
                    {item.title}
                  </Link>
                  <PriorityBadge priority={item.priority} />
                  <StatusBadge status={item.status} />
                  <span className="hidden text-xs text-gray-400 sm:inline">{item.updatedAt}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="min-w-0 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
          <h3 className="mb-3 text-sm font-semibold text-gray-800">团队成员（虚构）</h3>
          <ul className="grid gap-2 sm:grid-cols-2">
            {data.members.map((m) => (
              <li key={m.id} className="flex items-center gap-2 rounded-lg border border-gray-100 bg-gray-50 px-3 py-2">
                <Avatar member={m} />
                <div>
                  <div className="text-sm font-medium text-gray-800">{m.name}</div>
                  <div className="text-xs text-gray-500">{m.role}</div>
                </div>
                <span className="ml-auto text-xs text-gray-500">{items.filter((i) => i.assignee === m.id).length} 项</span>
              </li>
            ))}
          </ul>
        </section>

        <section className="min-w-0 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
          <h3 className="mb-3 text-sm font-semibold text-gray-800">迭代列表</h3>
          <ul className="space-y-2">
            {data.sprints.map((s) => {
              const sItems = items.filter((i) => i.sprintId === s.id);
              const sDone = sItems.filter((i) => i.status === 'done').length;
              return (
                <li key={s.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-gray-100 px-3 py-2 text-sm">
                  <span className="font-medium text-gray-800">{s.name}</span>
                  <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-600">{s.status}</span>
                  <span className="text-xs text-gray-500">{s.start} ~ {s.end}</span>
                  <span className="ml-auto text-xs text-gray-500">{sItems.length} 项 · 完成 {sDone}</span>
                </li>
              );
            })}
          </ul>
          <p className="mt-3 text-xs text-gray-400">
            优先级图例：{Object.values(PRIORITY_LABELS).join(' / ')}；成员：{Object.values(members).map((m) => m.name).join('、')}
          </p>
        </section>
      </div>
    </div>
  );
}
