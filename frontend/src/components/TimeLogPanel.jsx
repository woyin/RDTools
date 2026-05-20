import { useState, useEffect } from 'react';
import { Clock, Plus, Trash2, X } from 'lucide-react';
import { timeLogsApi } from '../api/client';

const ACTIVITY_TYPES = [
  { value: 'development', label: '开发' },
  { value: 'testing', label: '测试' },
  { value: 'design', label: '设计' },
  { value: 'review', label: '评审' },
  { value: 'meeting', label: '会议' },
  { value: 'documentation', label: '文档' },
  { value: 'other', label: '其他' },
];

export default function TimeLogPanel({ workItemId }) {
  const [logs, setLogs] = useState([]);
  const [summary, setSummary] = useState({ total_hours: 0, by_activity: {} });
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({
    hours: '',
    date: new Date().toISOString().slice(0, 10),
    activity_type: 'development',
    description: '',
  });

  useEffect(() => {
    const load = async () => {
      try {
        const [logsRes, sumRes] = await Promise.all([
          timeLogsApi.list(workItemId),
          timeLogsApi.summary(workItemId),
        ]);
        setLogs(logsRes.data || []);
        setSummary(sumRes.data || { total_hours: 0, by_activity: {} });
      } catch {
        setLogs([]);
        setSummary({ total_hours: 0, by_activity: {} });
      }
    };
    if (workItemId) load();
  }, [workItemId]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.hours || !form.date) return;
    const payload = { ...form, hours: parseFloat(form.hours), work_item_id: workItemId };
    try {
      const res = await timeLogsApi.create(payload);
      setLogs((prev) => [...prev, res.data]);
    } catch {
      setLogs((prev) => [...prev, { ...payload, id: Date.now(), created_at: new Date().toISOString() }]);
    }
    setForm({ hours: '', date: new Date().toISOString().slice(0, 10), activity_type: 'development', description: '' });
    setShowForm(false);
  };

  const handleDelete = async (id) => {
    try { await timeLogsApi.delete(id); } catch { /* */ }
    setLogs((prev) => prev.filter((l) => l.id !== id));
  };

  const activityLabel = (type) => ACTIVITY_TYPES.find((a) => a.value === type)?.label || type;

  return (
    <div className="rounded-lg border border-gray-100 bg-white shadow-sm">
      <div className="flex items-center justify-between border-b border-gray-100 px-4 py-3">
        <div className="flex items-center gap-2 text-sm font-semibold text-gray-700">
          <Clock className="w-4 h-4 text-indigo-500" />
          工时记录
        </div>
        <button
          onClick={() => setShowForm(!showForm)}
          className="flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
        >
          {showForm ? <X className="w-3.5 h-3.5" /> : <Plus className="w-3.5 h-3.5" />}
          {showForm ? '取消' : '记录工时'}
        </button>
      </div>

      {/* Summary */}
      <div className="border-b border-gray-100 px-4 py-3">
        <div className="flex items-center gap-4">
          <div>
            <p className="text-xs text-gray-500">总工时</p>
            <p className="text-lg font-semibold text-gray-800">{summary.total_hours}h</p>
          </div>
          {Object.entries(summary.by_activity || {}).map(([type, hours]) => (
            <div key={type} className="rounded-lg bg-gray-50 px-3 py-1.5">
              <p className="text-xs text-gray-500">{activityLabel(type)}</p>
              <p className="text-sm font-medium text-gray-700">{hours}h</p>
            </div>
          ))}
        </div>
      </div>

      {/* Add Form */}
      {showForm && (
        <form onSubmit={handleSubmit} className="border-b border-gray-100 px-4 py-3 space-y-3">
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="block text-xs text-gray-500 mb-1">工时 (小时)</label>
              <input
                type="number"
                step="0.5"
                min="0.5"
                value={form.hours}
                onChange={(e) => setForm({ ...form, hours: e.target.value })}
                className="w-full rounded-md border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-500"
                placeholder="1.5"
                required
              />
            </div>
            <div>
              <label className="block text-xs text-gray-500 mb-1">日期</label>
              <input
                type="date"
                value={form.date}
                onChange={(e) => setForm({ ...form, date: e.target.value })}
                className="w-full rounded-md border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-500"
                required
              />
            </div>
            <div>
              <label className="block text-xs text-gray-500 mb-1">活动类型</label>
              <select
                value={form.activity_type}
                onChange={(e) => setForm({ ...form, activity_type: e.target.value })}
                className="w-full rounded-md border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-500"
              >
                {ACTIVITY_TYPES.map((t) => (
                  <option key={t.value} value={t.value}>{t.label}</option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">描述</label>
            <input
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              className="w-full rounded-md border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-500"
              placeholder="简要说明..."
            />
          </div>
          <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-indigo-700">
            提交
          </button>
        </form>
      )}

      {/* Log List */}
      <div className="max-h-64 overflow-auto">
        {logs.length === 0 ? (
          <div className="px-4 py-6 text-center text-sm text-gray-400">暂无工时记录</div>
        ) : (
          <div className="divide-y divide-gray-50">
            {logs.map((log) => (
              <div key={log.id} className="flex items-center justify-between px-4 py-2.5">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-gray-800">{log.hours}h</span>
                    <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600">
                      {activityLabel(log.activity_type)}
                    </span>
                  </div>
                  {log.description && <p className="mt-0.5 text-xs text-gray-500">{log.description}</p>}
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-xs text-gray-400">{log.date}</span>
                  <button onClick={() => handleDelete(log.id)} className="text-gray-300 hover:text-red-500">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
