import { useState, useEffect } from 'react';
import { Bell, Save, Check, X } from 'lucide-react';
import { notificationPreferencesApi } from '../api/client';

const CHANNELS = [
  { value: 'email', label: '邮件' },
  { value: 'in_app', label: '站内通知' },
  { value: 'dingtalk', label: '钉钉' },
  { value: 'wechat', label: '企业微信' },
  { value: 'webhook', label: 'Webhook' },
];

const DEFAULT_EVENT_TYPES = [
  { value: 'work_item.created', label: '事项创建' },
  { value: 'work_item.status_changed', label: '事项状态变更' },
  { value: 'work_item.assigned', label: '事项分配' },
  { value: 'defect.created', label: '缺陷创建' },
  { value: 'defect.resolved', label: '缺陷解决' },
  { value: 'release.created', label: '发布创建' },
  { value: 'release.approved', label: '发布审批通过' },
  { value: 'sprint.started', label: '迭代开始' },
  { value: 'sprint.ended', label: '迭代结束' },
  { value: 'comment.added', label: '评论添加' },
  { value: 'approval.requested', label: '审批请求' },
  { value: 'approval.decided', label: '审批决定' },
];

export default function NotificationPreferences({ userId }) {
  const [preferences, setPreferences] = useState([]);
  const [eventTypes, setEventTypes] = useState(DEFAULT_EVENT_TYPES);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    const load = async () => {
      try {
        const [prefsRes, eventsRes] = await Promise.all([
          notificationPreferencesApi.list(userId),
          notificationPreferencesApi.eventTypes(),
        ]);
        if (prefsRes.data?.length) setPreferences(prefsRes.data);
        if (eventsRes.data?.length) setEventTypes(eventsRes.data);
      } catch {
        // Initialize default preferences
        setPreferences(
          DEFAULT_EVENT_TYPES.map((evt) => ({
            id: Date.now() + Math.random(),
            user_id: userId,
            event_type: evt.value,
            channels: ['in_app'],
            enabled: true,
          }))
        );
      }
    };
    if (userId) load();
    else {
      setPreferences(
        DEFAULT_EVENT_TYPES.map((evt) => ({
          id: Date.now() + Math.random(),
          user_id: null,
          event_type: evt.value,
          channels: ['in_app'],
          enabled: true,
        }))
      );
    }
  }, [userId]);

  const toggleChannel = (eventType, channel) => {
    setPreferences((prev) =>
      prev.map((p) => {
        if (p.event_type !== eventType) return p;
        const channels = p.channels || [];
        const newChannels = channels.includes(channel)
          ? channels.filter((c) => c !== channel)
          : [...channels, channel];
        return { ...p, channels: newChannels };
      })
    );
  };

  const toggleEnabled = (eventType) => {
    setPreferences((prev) =>
      prev.map((p) =>
        p.event_type === eventType ? { ...p, enabled: !p.enabled } : p
      )
    );
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      for (const pref of preferences) {
        if (pref.id && !String(pref.id).startsWith(String(Date.now()))) {
          await notificationPreferencesApi.update(pref.id, pref);
        } else {
          await notificationPreferencesApi.create({ ...pref, user_id: userId });
        }
      }
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch { /* */ }
    setSaving(false);
  };

  const getEventTypeLabel = (value) => {
    return eventTypes.find((e) => e.value === value)?.label || value;
  };

  return (
    <div className="rounded-lg border border-gray-100 bg-white shadow-sm">
      <div className="flex items-center justify-between border-b border-gray-100 px-4 py-3">
        <div className="flex items-center gap-2 text-sm font-semibold text-gray-700">
          <Bell className="w-4 h-4 text-indigo-500" />
          通知偏好设置
        </div>
        <button
          onClick={handleSave}
          disabled={saving}
          className="flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
        >
          {saved ? <Check className="w-3.5 h-3.5" /> : <Save className="w-3.5 h-3.5" />}
          {saved ? '已保存' : saving ? '保存中' : '保存'}
        </button>
      </div>

      <div className="overflow-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-gray-100">
              <th className="py-2.5 px-4 text-left text-xs font-medium text-gray-500">事件类型</th>
              {CHANNELS.map((ch) => (
                <th key={ch.value} className="py-2.5 px-3 text-center text-xs font-medium text-gray-500">
                  {ch.label}
                </th>
              ))}
              <th className="py-2.5 px-3 text-center text-xs font-medium text-gray-500">启用</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-50">
            {preferences.map((pref) => (
              <tr key={pref.event_type} className={pref.enabled ? '' : 'opacity-50'}>
                <td className="py-2.5 px-4 text-sm text-gray-700">{getEventTypeLabel(pref.event_type)}</td>
                {CHANNELS.map((ch) => (
                  <td key={ch.value} className="py-2.5 px-3 text-center">
                    <input
                      type="checkbox"
                      checked={(pref.channels || []).includes(ch.value)}
                      onChange={() => toggleChannel(pref.event_type, ch.value)}
                      disabled={!pref.enabled}
                      className="rounded border-gray-300 text-indigo-600 focus:ring-indigo-500"
                    />
                  </td>
                ))}
                <td className="py-2.5 px-3 text-center">
                  <button
                    onClick={() => toggleEnabled(pref.event_type)}
                    className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      pref.enabled
                        ? 'bg-green-100 text-green-700'
                        : 'bg-gray-100 text-gray-500'
                    }`}
                  >
                    {pref.enabled ? '已启用' : '已禁用'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
