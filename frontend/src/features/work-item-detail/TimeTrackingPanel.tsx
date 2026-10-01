import { useCallback, useEffect, useState } from 'react';
import { authApi, timeLogsApi } from '../../api/client';

type ActivityType = 'development' | 'testing' | 'review' | 'meeting' | 'other';

type TimeLog = {
  id: string;
  user_id: string;
  hours: number;
  logged_date: string;
  description: string | null;
  activity_type: ActivityType;
};

type EstimateUpdate = {
  original_estimate: number | null;
  remaining_estimate: number | null;
};

type Props = {
  workItemId: string;
  revision: number;
  originalEstimate: number | null;
  remainingEstimate: number | null;
  onSaveEstimates: (values: EstimateUpdate) => Promise<void>;
};

const activityLabels: Record<ActivityType, string> = {
  development: '开发',
  testing: '测试',
  review: '评审',
  meeting: '会议',
  other: '其他',
};

const localToday = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
};

export default function TimeTrackingPanel({
  workItemId,
  revision,
  originalEstimate,
  remainingEstimate,
  onSaveEstimates,
}: Props) {
  const [logs, setLogs] = useState<TimeLog[]>([]);
  const [totalHours, setTotalHours] = useState(0);
  const [currentUser, setCurrentUser] = useState<{ id: string; role: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [hours, setHours] = useState('');
  const [loggedDate, setLoggedDate] = useState(localToday);
  const [activityType, setActivityType] = useState<ActivityType>('development');
  const [description, setDescription] = useState('');
  const [editing, setEditing] = useState<TimeLog | null>(null);
  const [editHours, setEditHours] = useState('');
  const [editDate, setEditDate] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [originalDraft, setOriginalDraft] = useState(originalEstimate?.toString() ?? '');
  const [remainingDraft, setRemainingDraft] = useState(remainingEstimate?.toString() ?? '');

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [list, summary, profile] = await Promise.all([
        timeLogsApi.list(workItemId),
        timeLogsApi.summary(workItemId),
        authApi.me(),
      ]);
      setLogs(list.data as TimeLog[]);
      setTotalHours(Number((summary.data as { total_hours?: number }).total_hours ?? 0));
      const user = profile.data as { id?: string; role?: string };
      setCurrentUser(user.id ? { id: user.id, role: user.role ?? '' } : null);
      setError('');
    } catch {
      setError('工时记录加载失败，请检查权限或重试。');
    } finally {
      setLoading(false);
    }
  }, [workItemId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    setOriginalDraft(originalEstimate?.toString() ?? '');
    setRemainingDraft(remainingEstimate?.toString() ?? '');
  }, [originalEstimate, remainingEstimate, revision]);

  const addLog = async () => {
    const numericHours = Number(hours);
    if (!Number.isFinite(numericHours) || numericHours <= 0 || !loggedDate) {
      setError('工时必须是大于 0 的有限数值，并填写日期。');
      return;
    }
    setSaving(true);
    try {
      await timeLogsApi.create({
        work_item_id: workItemId,
        hours: numericHours,
        logged_date: loggedDate,
        description: description.trim() || null,
        activity_type: activityType,
      });
      setHours('');
      setDescription('');
      await load();
    } catch {
      setError('工时登记失败；输入仍保留，请检查项目权限后重试。');
    } finally {
      setSaving(false);
    }
  };

  const beginEdit = (log: TimeLog) => {
    setEditing(log);
    setEditHours(String(log.hours));
    setEditDate(log.logged_date);
    setEditDescription(log.description ?? '');
    setError('');
  };

  const saveEdit = async () => {
    if (!editing) return;
    const numericHours = Number(editHours);
    if (!Number.isFinite(numericHours) || numericHours <= 0 || !editDate) {
      setError('工时必须是大于 0 的有限数值，并填写日期。');
      return;
    }
    setSaving(true);
    try {
      await timeLogsApi.update(editing.id, {
        hours: numericHours,
        logged_date: editDate,
        description: editDescription.trim() || null,
      });
      setEditing(null);
      await load();
    } catch {
      setError('工时修改失败；内容仍保留，请检查权限后重试。');
    } finally {
      setSaving(false);
    }
  };

  const removeLog = async (log: TimeLog) => {
    setSaving(true);
    try {
      await timeLogsApi.delete(log.id);
      await load();
    } catch {
      setError('工时删除失败，请检查权限后重试。');
    } finally {
      setSaving(false);
    }
  };

  const saveEstimates = async () => {
    const parseEstimate = (value: string) => {
      if (!value.trim()) return null;
      const parsed = Number(value);
      return Number.isFinite(parsed) && parsed >= 0 ? parsed : undefined;
    };
    const original = parseEstimate(originalDraft);
    const remaining = parseEstimate(remainingDraft);
    if (original === undefined || remaining === undefined) {
      setError('估算必须为空或大于等于 0 的有限小时数。');
      return;
    }
    setSaving(true);
    try {
      await onSaveEstimates({ original_estimate: original, remaining_estimate: remaining });
      setError('');
    } catch {
      setError('估算保存失败；输入仍保留，请刷新并重试。');
    } finally {
      setSaving(false);
    }
  };

  const mayEdit = (log: TimeLog) =>
    currentUser?.role === 'admin' || currentUser?.id === log.user_id;
  const inputClass = 'min-w-0 rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-2 py-1 text-sm text-gray-800 dark:text-gray-100';

  return (
    <section className="rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-4" data-testid="detail-time-tracking">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">工时与估算</h3>
        <span className="text-sm text-gray-600 dark:text-gray-300" data-testid="time-log-total">实际工时 {totalHours} 小时</span>
      </div>
      {error && <p role="alert" className="mb-3 text-sm text-red-600 dark:text-red-400">{error}</p>}
      <div className="mb-4 grid grid-cols-1 gap-2 sm:grid-cols-[1fr_1fr_auto]">
        <label className="text-xs text-gray-500">原始估算（小时）
          <input aria-label="原始估算（小时）" type="number" min="0" step="0.25" value={originalDraft} onChange={(event) => setOriginalDraft(event.target.value)} className={`${inputClass} mt-1 w-full`} />
        </label>
        <label className="text-xs text-gray-500">剩余估算（小时）
          <input aria-label="剩余估算（小时）" type="number" min="0" step="0.25" value={remainingDraft} onChange={(event) => setRemainingDraft(event.target.value)} className={`${inputClass} mt-1 w-full`} />
        </label>
        <button type="button" onClick={() => void saveEstimates()} disabled={saving} className="self-end rounded bg-gray-700 px-3 py-1.5 text-sm text-white disabled:opacity-50" data-testid="save-estimates">保存估算</button>
      </div>

      {loading ? <p className="text-sm text-gray-500">正在加载工时…</p> : (
        <ul className="mb-4 divide-y divide-gray-100 dark:divide-gray-700" data-testid="time-log-list">
          {logs.map((log) => (
            <li key={log.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
              {editing?.id === log.id ? (
                <>
                  <input aria-label="修改工时" type="number" min="0.01" step="0.25" value={editHours} onChange={(event) => setEditHours(event.target.value)} className={`${inputClass} w-24`} />
                  <input aria-label="修改日期" type="date" value={editDate} onChange={(event) => setEditDate(event.target.value)} className={inputClass} />
                  <input aria-label="修改说明" value={editDescription} onChange={(event) => setEditDescription(event.target.value)} className={`${inputClass} flex-1`} />
                  <button type="button" onClick={() => void saveEdit()} disabled={saving} className="text-blue-600 disabled:opacity-50">保存</button>
                  <button type="button" onClick={() => setEditing(null)} disabled={saving} className="text-gray-500">取消</button>
                </>
              ) : (
                <>
                  <span className="font-medium">{log.hours} 小时</span>
                  <span className="text-gray-500">{log.logged_date}</span>
                  <span className="text-gray-500">{activityLabels[log.activity_type] ?? log.activity_type}</span>
                  {log.description && <span className="min-w-0 flex-1 truncate">{log.description}</span>}
                  {mayEdit(log) && <div className="ml-auto flex gap-2">
                    <button type="button" onClick={() => beginEdit(log)} className="text-blue-600" aria-label="修改工时记录">修改</button>
                    <button type="button" onClick={() => void removeLog(log)} disabled={saving} className="text-red-600 disabled:opacity-50" aria-label="删除工时记录">删除</button>
                  </div>}
                </>
              )}
            </li>
          ))}
          {logs.length === 0 && <li className="py-2 text-sm text-gray-500">暂无工时记录</li>}
        </ul>
      )}

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-[100px_150px_130px_1fr_auto]" data-testid="time-log-create">
        <label className="sr-only" htmlFor="time-log-hours">登记工时</label>
        <input id="time-log-hours" aria-label="登记工时" type="number" min="0.01" step="0.25" placeholder="小时" value={hours} onChange={(event) => setHours(event.target.value)} className={inputClass} />
        <label className="sr-only" htmlFor="time-log-date">工时日期</label>
        <input id="time-log-date" aria-label="工时日期" type="date" value={loggedDate} onChange={(event) => setLoggedDate(event.target.value)} className={inputClass} />
        <label className="sr-only" htmlFor="time-log-activity">工时类型</label>
        <select id="time-log-activity" aria-label="工时类型" value={activityType} onChange={(event) => setActivityType(event.target.value as ActivityType)} className={inputClass}>
          {Object.entries(activityLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <label className="sr-only" htmlFor="time-log-description">工时说明</label>
        <input id="time-log-description" aria-label="工时说明" placeholder="说明（可选）" value={description} onChange={(event) => setDescription(event.target.value)} className={inputClass} />
        <button type="button" onClick={() => void addLog()} disabled={saving} className="rounded bg-blue-600 px-3 py-1 text-sm text-white disabled:opacity-50" data-testid="create-time-log">登记工时</button>
      </div>
    </section>
  );
}
