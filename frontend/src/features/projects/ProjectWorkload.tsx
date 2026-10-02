import { useEffect, useMemo, useState } from 'react';
import { projectsApi, sprintsApi, teamsApi } from '../../api/client';

type WorkloadMember = {
  user_id: string;
  user_name: string;
  capacity_share: number | null;
  capacity_hours: number | null;
  planned_hours: number;
  story_points: number;
  overloaded: boolean | null;
  load_complete: boolean;
  visibility_complete: boolean;
  unknown_estimate_count: number;
  unplanned_work_item_count: number;
  overdue_work_item_count: number;
  review_slots_used: number;
  review_slots_capacity: number | null;
  review_slots_unplanned_count: number;
};

type Workload = {
  date_from: string;
  date_to: string;
  as_of: string;
  working_days: number[];
  visibility_complete: boolean;
  unassigned_work_item_count: number;
  agent_work_item_count: number;
  members: WorkloadMember[];
};

type ProjectUser = {
  id: string;
  username: string;
  full_name?: string | null;
  user_kind?: string;
};

type CapacityRecord = {
  id: string;
  user_id: string;
  sprint_id: string | null;
  available_hours_per_day: number | null;
  capacity_share: number | null;
  unavailable_dates: string[];
  max_review_slots: number | null;
  revision: number;
};

type MemberDraft = {
  availableHours: string;
  capacitySharePercent: string;
  unavailableDates: string[];
  newDate: string;
};

const WEEKDAYS = [
  { value: 0, label: '周一' },
  { value: 1, label: '周二' },
  { value: 2, label: '周三' },
  { value: 3, label: '周四' },
  { value: 4, label: '周五' },
  { value: 5, label: '周六' },
  { value: 6, label: '周日' },
];

function localDate(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function displayName(user: ProjectUser): string {
  return user.full_name || user.username;
}

function errorMessage(error: unknown): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response;
  if (typeof response?.data?.detail === 'string') return response.data.detail;
  if (response?.status) return `请求失败（HTTP ${response.status}）`;
  return error instanceof Error ? error.message : '网络请求失败';
}

function isValidIsoDate(value: string): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(value)
    && !Number.isNaN(Date.parse(`${value}T00:00:00Z`))
    && new Date(`${value}T00:00:00Z`).toISOString().startsWith(value);
}

export default function ProjectWorkload({ projectId }: { projectId: string }) {
  const today = localDate(new Date());
  const endOfWindow = new Date();
  endOfWindow.setDate(endOfWindow.getDate() + 13);
  const [dateFrom, setDateFrom] = useState(today);
  const [dateTo, setDateTo] = useState(localDate(endOfWindow));
  const [asOf, setAsOf] = useState(today);
  const [reloadVersion, setReloadVersion] = useState(0);
  const [loading, setLoading] = useState(true);
  const [workload, setWorkload] = useState<Workload | null>(null);
  const [users, setUsers] = useState<ProjectUser[]>([]);
  const [capacities, setCapacities] = useState<CapacityRecord[]>([]);
  const [workingDays, setWorkingDays] = useState<number[]>([0, 1, 2, 3, 4]);
  const [blockOnDependencies, setBlockOnDependencies] = useState(false);
  const [memberDrafts, setMemberDrafts] = useState<Record<string, MemberDraft>>({});
  const [workloadError, setWorkloadError] = useState('');
  const [configurationError, setConfigurationError] = useState('');
  const [actionError, setActionError] = useState('');
  const [actionNotice, setActionNotice] = useState('');

  useEffect(() => {
    let active = true;
    setLoading(true);
    setWorkloadError('');
    setConfigurationError('');
    void Promise.allSettled([
      projectsApi.workload(projectId, { date_from: dateFrom, date_to: dateTo, as_of: asOf }),
      projectsApi.get(projectId),
      teamsApi.listUsers(projectId),
      sprintsApi.listCapacities(projectId),
    ]).then(([workloadResult, projectResult, usersResult, capacityResult]) => {
      if (!active) return;
      if (workloadResult.status === 'fulfilled') {
        setWorkload(workloadResult.value.data as Workload);
      } else {
        setWorkload(null);
        setWorkloadError(errorMessage(workloadResult.reason));
      }

      const configurationErrors: string[] = [];
      if (projectResult.status === 'fulfilled') {
        const project = projectResult.value.data as {
          working_days?: number[];
          block_on_dependencies?: boolean;
        };
        setWorkingDays(project.working_days?.length ? project.working_days : [0, 1, 2, 3, 4]);
        setBlockOnDependencies(project.block_on_dependencies ?? false);
      } else configurationErrors.push(`项目设置加载失败：${errorMessage(projectResult.reason)}`);

      if (usersResult.status === 'fulfilled') {
        setUsers((usersResult.value.data || []) as ProjectUser[]);
      } else {
        setUsers([]);
        configurationErrors.push(`项目成员加载失败：${errorMessage(usersResult.reason)}`);
      }

      if (capacityResult.status === 'fulfilled') {
        const projectCapacities = ((capacityResult.value.data || []) as CapacityRecord[])
          .filter((capacity) => capacity.sprint_id == null);
        setCapacities(projectCapacities);
        const capacityByUser = new Map(projectCapacities.map((capacity) => [capacity.user_id, capacity]));
        if (usersResult.status === 'fulfilled') {
          const humanUsers = (usersResult.value.data as ProjectUser[])
            .filter((user) => user.user_kind !== 'agent');
          setMemberDrafts(Object.fromEntries(humanUsers.map((user) => {
            const capacity = capacityByUser.get(user.id);
            return [user.id, {
              availableHours: capacity?.available_hours_per_day == null ? '' : String(capacity.available_hours_per_day),
              capacitySharePercent: capacity?.capacity_share == null ? '' : String(capacity.capacity_share * 100),
              unavailableDates: [...(capacity?.unavailable_dates || [])].sort(),
              newDate: '',
            } satisfies MemberDraft];
          })));
        }
      } else {
        setCapacities([]);
        configurationErrors.push(`成员容量加载失败：${errorMessage(capacityResult.reason)}`);
      }
      setConfigurationError(configurationErrors.join('；'));
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [projectId, dateFrom, dateTo, asOf, reloadVersion]);

  const humanUsers = useMemo(
    () => users.filter((user) => user.user_kind !== 'agent'),
    [users],
  );
  const workloadByUser = useMemo(
    () => new Map((workload?.members || []).map((member) => [member.user_id, member])),
    [workload],
  );
  const capacityByUser = useMemo(
    () => new Map(capacities.map((capacity) => [capacity.user_id, capacity])),
    [capacities],
  );

  const updateDraft = (userId: string, update: (draft: MemberDraft) => MemberDraft) => {
    setMemberDrafts((current) => {
      const draft = current[userId];
      return draft ? { ...current, [userId]: update(draft) } : current;
    });
  };

  const saveProjectRules = async () => {
    setActionError('');
    setActionNotice('');
    if (workingDays.length === 0) {
      setActionError('至少选择一个工作日');
      return;
    }
    try {
      await projectsApi.update(projectId, {
        working_days: [...workingDays].sort((a, b) => a - b),
        block_on_dependencies: blockOnDependencies,
      });
      setActionNotice('项目工作日与依赖规则已保存');
      setReloadVersion((version) => version + 1);
    } catch (error: unknown) {
      setActionError(`保存项目规则失败：${errorMessage(error)}`);
    }
  };

  const saveCapacity = async (user: ProjectUser) => {
    const draft = memberDrafts[user.id];
    if (!draft) return;
    setActionError('');
    setActionNotice('');
    const hours = draft.availableHours.trim() === '' ? null : Number(draft.availableHours);
    const sharePercent = draft.capacitySharePercent.trim() === '' ? null : Number(draft.capacitySharePercent);
    if (hours !== null && (!Number.isFinite(hours) || hours < 0)) {
      setActionError(`${displayName(user)}的每日工时必须是非负数字`);
      return;
    }
    if (sharePercent !== null && (!Number.isFinite(sharePercent) || sharePercent < 0 || sharePercent > 100)) {
      setActionError(`${displayName(user)}的项目份额必须在 0% 到 100% 之间`);
      return;
    }
    const capacity = capacityByUser.get(user.id);
    try {
      await sprintsApi.upsertCapacity(projectId, {
        user_id: user.id,
        available_hours_per_day: hours,
        capacity_share: sharePercent === null ? null : sharePercent / 100,
        unavailable_dates: draft.unavailableDates,
        max_review_slots: capacity?.max_review_slots ?? null,
        ...(capacity ? { expected_revision: capacity.revision } : {}),
      });
      setActionNotice(`${displayName(user)}的容量设置已保存`);
      setReloadVersion((version) => version + 1);
    } catch (error: unknown) {
      setActionError(`保存${displayName(user)}的容量失败：${errorMessage(error)}`);
    }
  };

  const addUnavailableDate = (userId: string) => {
    const draft = memberDrafts[userId];
    if (!draft?.newDate || !isValidIsoDate(draft.newDate)) return;
    updateDraft(userId, (current) => ({
      ...current,
      unavailableDates: [...new Set([...current.unavailableDates, current.newDate])].sort(),
      newDate: '',
    }));
  };

  return (
    <section className="space-y-6" aria-label="项目人员负荷">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-gray-900 dark:text-gray-100">人员负荷与容量</h2>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">按剩余估算小时分配负荷，故事点、评审容量与未知工作单独显示。</p>
        </div>
        {loading && <span role="status" className="text-sm text-gray-500 dark:text-gray-400">正在更新负荷…</span>}
      </header>

      <div className="grid gap-3 rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 sm:grid-cols-3">
        <label className="space-y-1 text-xs text-gray-600 dark:text-gray-300">
          <span>开始日期</span>
          <input aria-label="开始日期" type="date" value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} className="block w-full rounded border border-gray-300 dark:border-gray-600 px-2 py-1.5 text-sm" />
        </label>
        <label className="space-y-1 text-xs text-gray-600 dark:text-gray-300">
          <span>结束日期</span>
          <input aria-label="结束日期" type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} className="block w-full rounded border border-gray-300 dark:border-gray-600 px-2 py-1.5 text-sm" />
        </label>
        <label className="space-y-1 text-xs text-gray-600 dark:text-gray-300">
          <span>计算基准日 as_of</span>
          <input aria-label="计算基准日 as_of" type="date" value={asOf} onChange={(event) => setAsOf(event.target.value)} className="block w-full rounded border border-gray-300 dark:border-gray-600 px-2 py-1.5 text-sm" />
        </label>
      </div>

      {workloadError && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          <p>人员负荷加载失败：{workloadError}</p>
          <button type="button" onClick={() => setReloadVersion((version) => version + 1)} className="mt-2 font-medium underline">重试</button>
        </div>
      )}
      {!workloadError && workload && !workload.visibility_complete && (
        <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          部分事项不可见，当前人员负荷覆盖不完整，不能据此判断成员空闲。
        </p>
      )}
      {configurationError && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{configurationError}</p>}
      {actionError && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{actionError}</p>}
      {actionNotice && <p role="status" className="rounded-lg border border-green-200 bg-green-50 p-3 text-sm text-green-800">{actionNotice}</p>}

      {workload && (
        <>
          <div className="flex flex-wrap gap-2 text-xs text-gray-600 dark:text-gray-300">
            <span className="rounded bg-slate-100 px-2 py-1">区间 {workload.date_from} 至 {workload.date_to}</span>
            <span className="rounded bg-slate-100 px-2 py-1">未分配事项 {workload.unassigned_work_item_count}</span>
            <span className="rounded bg-slate-100 px-2 py-1">智能体事项 {workload.agent_work_item_count}</span>
          </div>
          <div className="overflow-x-auto rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800">
            <table className="w-full min-w-[900px] text-left text-sm">
              <thead className="bg-gray-50 dark:bg-gray-850 text-xs text-gray-500 dark:text-gray-400">
                <tr>
                  <th className="p-3">成员</th>
                  <th className="p-3">区间容量</th>
                  <th className="p-3">计划工时</th>
                  <th className="p-3">故事点</th>
                  <th className="p-3">负荷</th>
                  <th className="p-3">排期问题</th>
                  <th className="p-3">评审槽位</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {workload.members.length === 0 && (
                  <tr><td colSpan={7} className="p-6 text-center text-gray-500 dark:text-gray-400">该区间没有已知的人类执行负荷</td></tr>
                )}
                {workload.members.map((member) => (
                  <tr key={member.user_id}>
                    <td className="p-3 font-medium text-gray-800 dark:text-gray-100">{member.user_name}</td>
                    <td className="p-3">{member.capacity_hours == null ? '未知' : `${member.capacity_hours} 小时`}</td>
                    <td className="p-3">{member.planned_hours} 小时</td>
                    <td className="p-3">{member.story_points}</td>
                    <td className="p-3">
                      {member.overloaded === null ? '无法判断' : member.overloaded ? '超负荷' : '未超负荷'}
                    </td>
                    <td className="p-3 text-xs text-gray-600 dark:text-gray-300">
                      未知估算 {member.unknown_estimate_count} · 未排期 {member.unplanned_work_item_count} · 逾期 {member.overdue_work_item_count}
                    </td>
                    <td className="p-3 text-xs text-gray-600 dark:text-gray-300">
                      {member.review_slots_used} / {member.review_slots_capacity ?? '未知'}
                      {member.review_slots_unplanned_count > 0 && ` · 未排期 ${member.review_slots_unplanned_count}`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      <fieldset disabled={loading || Boolean(configurationError)} className="space-y-4 rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-4">
        <div>
          <h3 className="font-semibold text-gray-800 dark:text-gray-100">项目排期与依赖规则</h3>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">工作日用于剩余估算的日期分摊与容量计算；依赖规则默认只显示未完成前置风险。</p>
        </div>
        <div className="flex flex-wrap gap-3">
          {WEEKDAYS.map((day) => (
            <label key={day.value} className="flex items-center gap-1.5 text-sm text-gray-700 dark:text-gray-200">
              <input
                type="checkbox"
                aria-label={`${day.label}工作日`}
                checked={workingDays.includes(day.value)}
                onChange={(event) => setWorkingDays((current) => event.target.checked
                  ? [...current, day.value].sort((a, b) => a - b)
                  : current.filter((value) => value !== day.value))}
              />
              {day.label}
            </label>
          ))}
        </div>
        <label className="flex items-start gap-2 text-sm text-gray-700 dark:text-gray-200">
          <input
            type="checkbox"
            aria-label="未完成前置事项时禁止开始或完成"
            checked={blockOnDependencies}
            onChange={(event) => setBlockOnDependencies(event.target.checked)}
          />
          <span>存在未完成的前置事项时，禁止开始或完成依赖事项</span>
        </label>
        <button type="button" onClick={saveProjectRules} className="rounded bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700">保存项目规则</button>
      </fieldset>

      <fieldset disabled={loading || Boolean(configurationError)} className="space-y-3">
        <div>
          <h3 className="font-semibold text-gray-800 dark:text-gray-100">成员容量配置</h3>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">容量份额表示此项目可用的成员总工时比例；留空表示未知。不可用日期会同时扣减计划日与可用容量。</p>
        </div>
        {humanUsers.length === 0 && !configurationError && (
          <p className="rounded-lg border border-dashed border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 p-6 text-center text-sm text-gray-500 dark:text-gray-400">当前项目没有可配置容量的人类成员。</p>
        )}
        {humanUsers.map((user) => {
          const name = displayName(user);
          const draft = memberDrafts[user.id] ?? {
            availableHours: '', capacitySharePercent: '', unavailableDates: [], newDate: '',
          };
          const row = workloadByUser.get(user.id);
          return (
            <article key={user.id} className="grid gap-4 rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 lg:grid-cols-[1fr_1fr_1fr_2fr_auto] lg:items-end">
              <div>
                <h4 className="text-sm font-semibold text-gray-800 dark:text-gray-100">{name}</h4>
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                  {row ? `区间计划 ${row.planned_hours} 小时 · 容量 ${row.capacity_hours == null ? '未知' : `${row.capacity_hours} 小时`}` : '当前负荷数据不可用'}
                </p>
              </div>
              <label className="space-y-1 text-xs text-gray-600 dark:text-gray-300">
                <span>每日可用工时</span>
                <input
                  aria-label={`${name} 每日工时`}
                  type="number"
                  min="0"
                  step="0.25"
                  value={draft.availableHours}
                  onChange={(event) => updateDraft(user.id, (current) => ({ ...current, availableHours: event.target.value }))}
                  className="block w-full rounded border border-gray-300 dark:border-gray-600 px-2 py-1.5 text-sm"
                />
              </label>
              <label className="space-y-1 text-xs text-gray-600 dark:text-gray-300">
                <span>项目容量份额（%）</span>
                <input
                  aria-label={`${name} 项目容量份额（%）`}
                  type="number"
                  min="0"
                  max="100"
                  step="1"
                  value={draft.capacitySharePercent}
                  onChange={(event) => updateDraft(user.id, (current) => ({ ...current, capacitySharePercent: event.target.value }))}
                  className="block w-full rounded border border-gray-300 dark:border-gray-600 px-2 py-1.5 text-sm"
                />
              </label>
              <div className="space-y-2">
                <label className="block space-y-1 text-xs text-gray-600 dark:text-gray-300">
                  <span>添加不可用日期</span>
                  <input
                    aria-label={`${name} 添加不可用日期`}
                    type="date"
                    value={draft.newDate}
                    onChange={(event) => updateDraft(user.id, (current) => ({ ...current, newDate: event.target.value }))}
                    className="rounded border border-gray-300 dark:border-gray-600 px-2 py-1.5 text-sm"
                  />
                  <button type="button" onClick={() => addUnavailableDate(user.id)} className="ml-2 rounded border border-gray-300 dark:border-gray-600 px-2 py-1.5 text-xs hover:bg-gray-50 dark:hover:bg-gray-700">添加日期</button>
                </label>
                <ul className="flex flex-wrap gap-2">
                  {draft.unavailableDates.map((date) => (
                    <li key={date} className="flex items-center gap-1 rounded bg-amber-50 px-2 py-1 text-xs text-amber-900">
                      {date}
                      <button
                        type="button"
                        aria-label={`移除 ${name} 不可用日期 ${date}`}
                        onClick={() => updateDraft(user.id, (current) => ({
                          ...current,
                          unavailableDates: current.unavailableDates.filter((value) => value !== date),
                        }))}
                        className="font-semibold"
                      >×</button>
                    </li>
                  ))}
                </ul>
              </div>
              <button type="button" onClick={() => void saveCapacity(user)} className="rounded bg-slate-800 px-3 py-2 text-xs font-medium text-white hover:bg-slate-900">保存 {name} 容量</button>
            </article>
          );
        })}
      </fieldset>
    </section>
  );
}
