import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bell, CheckCheck, Mail, MessageSquare, Plus, Send, Webhook, X, type LucideIcon } from 'lucide-react';
import { notificationsApi, projectsApi, workItemsApi } from '../api/client';

type ChannelType = 'in_app' | 'webhook' | 'email' | 'slack';

interface Project {
  id: string;
  name: string;
}

interface NotificationChannel {
  id: string;
  project_id: string;
  name: string;
  channel_type: ChannelType;
  target: string | null;
  is_active: boolean;
}

interface NotificationRecord {
  id: string;
  project_id: string;
  channel_id: string | null;
  title: string;
  message: string;
  status: string;
  provider_response?: string | null;
  read_at: string | null;
  related_entity_type: string | null;
  related_entity_id: string | null;
  created_at: string;
}

interface ChannelForm {
  name: string;
  channel_type: ChannelType;
  target: string;
}

// The header badge lives in MainLayout; tell it an in-app read state changed so
// the unread count refreshes immediately instead of on the next poll.
export const NOTIFICATIONS_CHANGED_EVENT = 'rdtools:notifications-changed';

function notifyReadStateChanged() {
  document.dispatchEvent(new CustomEvent(NOTIFICATIONS_CHANGED_EVENT));
}

const channelLabels: Record<ChannelType, string> = {
  in_app: '站内通知',
  webhook: 'Webhook',
  email: '邮件',
  slack: 'Slack',
};

const channelIcons: Record<ChannelType, LucideIcon> = {
  in_app: Bell,
  webhook: Webhook,
  email: Mail,
  slack: MessageSquare,
};

export default function Notifications() {
  const navigate = useNavigate();
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>('');
  const [channels, setChannels] = useState<NotificationChannel[]>([]);
  const [notifications, setNotifications] = useState<NotificationRecord[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [showModal, setShowModal] = useState(false);
  const [form, setForm] = useState<ChannelForm>({ name: '', channel_type: 'in_app', target: '' });

  useEffect(() => {
    const loadProjects = async () => {
      try {
        const res = await projectsApi.list();
        const list: Project[] = res.data ?? [];
        setProjects(list);
        setSelectedProjectId((current) => current || list[0]?.id || '');
      } catch {
        setProjects([]);
      }
    };
    loadProjects();
  }, []);

  const reloadNotifications = useCallback(async (projectId: string) => {
    if (!projectId) return;
    try {
      const [notificationRes, unreadRes] = await Promise.all([
        notificationsApi.list(projectId),
        notificationsApi.unreadCount(projectId),
      ]);
      setNotifications(notificationRes.data ?? []);
      setUnreadCount(unreadRes.data?.count ?? 0);
    } catch {
      setNotifications([]);
      setUnreadCount(0);
    }
  }, []);

  useEffect(() => {
    if (!selectedProjectId) return;
    const load = async () => {
      try {
        const channelRes = await notificationsApi.listChannels(selectedProjectId);
        setChannels(channelRes.data ?? []);
      } catch {
        setChannels([]);
      }
      await reloadNotifications(selectedProjectId);
    };
    load();
  }, [selectedProjectId, reloadNotifications]);

  const counts = useMemo(() => ({
    channels: channels.length,
    active: channels.filter((channel) => channel.is_active).length,
    sent: notifications.filter((notification) => notification.status === 'sent').length,
  }), [channels, notifications]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    const payload = { ...form, project_id: selectedProjectId, is_active: true };
    try {
      const res = await notificationsApi.createChannel(payload);
      setChannels([res.data, ...channels]);
    } catch {
      // 创建失败保持表单打开由后端错误提示；这里仅关闭弹窗。
    }
    setShowModal(false);
    setForm({ name: '', channel_type: 'in_app', target: '' });
  };

  const sendTest = async (channel: NotificationChannel) => {
    try {
      await notificationsApi.send({
        project_id: selectedProjectId,
        channel_id: channel.id,
        title: '测试通知',
        message: `来自 ${channel.name} 的测试通知`,
      });
      await reloadNotifications(selectedProjectId);
    } catch {
      // 发送失败静默处理；记录会在刷新后出现。
    }
  };

  const openNotification = async (notification: NotificationRecord) => {
    if (!notification.read_at) {
      try {
        await notificationsApi.markRead(notification.id);
      } catch {
        // 标记已读失败不阻断跳转。
      }
      setUnreadCount((count) => Math.max(0, count - 1));
      notifyReadStateChanged();
      setNotifications((list) =>
        list.map((item) =>
          item.id === notification.id
            ? { ...item, read_at: new Date().toISOString() }
            : item,
        ),
      );
    }
    if (notification.related_entity_type === 'work_item' && notification.related_entity_id) {
      try {
        const res = await workItemsApi.get(notification.related_entity_id);
        const key = res.data?.key || res.data?.canonical_key;
        if (key) {
          navigate(`/browse/${key}`);
          return;
        }
      } catch {
        // 取不到事项时退回列表视图。
      }
    }
  };

  const markAllRead = async () => {
    if (!selectedProjectId) return;
    try {
      await notificationsApi.markAllRead(selectedProjectId);
    } catch {
      // 忽略错误，仍按已读刷新本地状态。
    }
    notifyReadStateChanged();
    await reloadNotifications(selectedProjectId);
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">通知中心</h1>
          <p className="text-sm text-gray-500 mt-1">查看站内通知与未读消息，配置 Webhook、邮件和 Slack 通知渠道</p>
        </div>
        <div className="flex items-center gap-3">
          <select value={selectedProjectId || ''} onChange={(e) => setSelectedProjectId(e.target.value)} className="px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none focus:ring-2 focus:ring-indigo-500">
            {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
          </select>
          <button onClick={() => setShowModal(true)} className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium">
            <Plus className="w-4 h-4" />
            新建渠道
          </button>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <div data-testid="unread-badge" className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="text-sm text-gray-500">未读通知</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{unreadCount}</div>
        </div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm"><div className="text-sm text-gray-500">渠道数</div><div className="mt-3 text-2xl font-bold text-gray-800">{counts.channels}</div></div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm"><div className="text-sm text-gray-500">启用渠道</div><div className="mt-3 text-2xl font-bold text-gray-800">{counts.active}</div></div>
      </div>

      <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
        <div className="p-4 border-b border-gray-100 flex items-center justify-between">
          <h2 className="font-semibold text-gray-800">站内通知</h2>
          <button onClick={markAllRead} data-testid="mark-all-read" className="flex items-center gap-1 px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-100 rounded-lg">
            <CheckCheck className="w-4 h-4" />
            全部已读
          </button>
        </div>
        <div className="divide-y divide-gray-100">
          {notifications.map((notification) => {
            const unread = !notification.read_at;
            const clickable = notification.related_entity_type === 'work_item' && notification.related_entity_id;
            return (
              <button
                key={notification.id}
                type="button"
                onClick={() => openNotification(notification)}
                data-testid="notification-row"
                className={`w-full text-left p-4 flex items-start justify-between gap-3 ${clickable ? 'cursor-pointer hover:bg-gray-50' : 'cursor-default'}`}
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    {unread && <span className="w-2 h-2 rounded-full bg-indigo-600 shrink-0" data-testid="unread-dot" />}
                    <div className={`font-medium truncate ${unread ? 'text-gray-900' : 'text-gray-600'}`}>{notification.title}</div>
                  </div>
                  <p className="mt-1 text-sm text-gray-500">{notification.message}</p>
                  <p className="mt-1 text-xs text-gray-400">{new Date(notification.created_at).toLocaleString()}</p>
                </div>
                <span className={`shrink-0 text-xs px-2 py-0.5 rounded-full ${unread ? 'bg-indigo-100 text-indigo-700' : 'bg-gray-100 text-gray-500'}`}>{unread ? '未读' : '已读'}</span>
              </button>
            );
          })}
          {!notifications.length && <div className="p-10 text-center text-sm text-gray-500">暂无通知记录</div>}
        </div>
      </div>

      <div className="grid grid-cols-[420px_1fr] gap-6">
        <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
          <div className="p-4 border-b border-gray-100"><h2 className="font-semibold text-gray-800">通知渠道</h2></div>
          <div className="divide-y divide-gray-100">
            {channels.map((channel) => {
              const Icon = channelIcons[channel.channel_type] || Bell;
              return (
                <div key={channel.id} className="p-4 flex items-center justify-between gap-4">
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-9 h-9 rounded-lg bg-indigo-50 flex items-center justify-center"><Icon className="w-4 h-4 text-indigo-600" /></div>
                    <div className="min-w-0">
                      <div className="font-medium text-gray-800 truncate">{channel.name}</div>
                      <div className="text-xs text-gray-400">{channelLabels[channel.channel_type]} · {channel.target || '默认'}</div>
                    </div>
                  </div>
                  <button onClick={() => sendTest(channel)} className="shrink-0 flex items-center gap-1 px-3 py-2 text-sm bg-gray-900 text-white rounded-lg hover:bg-gray-800">
                    <Send className="w-4 h-4" />
                    测试
                  </button>
                </div>
              );
            })}
            {!channels.length && <div className="p-8 text-center text-sm text-gray-500">暂无渠道</div>}
          </div>
        </div>
      </div>

      {showModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-lg mx-4 p-6">
            <div className="flex items-center justify-between mb-5">
              <h3 className="text-lg font-semibold text-gray-800">新建通知渠道</h3>
              <button onClick={() => setShowModal(false)} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
            </div>
            <form onSubmit={handleCreate} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">名称</label>
                <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" required />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">类型</label>
                <select value={form.channel_type} onChange={(e) => setForm({ ...form, channel_type: e.target.value as ChannelType })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white">
                  {Object.entries(channelLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">目标</label>
                <input value={form.target} onChange={(e) => setForm({ ...form, target: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" placeholder="Webhook URL、邮箱或 Slack Channel" />
              </div>
              <div className="flex justify-end gap-3 pt-2">
                <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
                <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">创建</button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
