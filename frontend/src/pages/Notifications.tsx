import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Bell, Mail, MessageSquare, Plus, Send, Webhook, X, type LucideIcon } from 'lucide-react';
import { notificationsApi, projectsApi } from '../api/client';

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
  target: string;
  is_active: boolean;
}

interface NotificationRecord {
  id: string;
  project_id: string;
  channel_id: string;
  title: string;
  message: string;
  status: string;
  provider_response?: string;
}

interface ChannelForm {
  name: string;
  channel_type: ChannelType;
  target: string;
}

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台' }];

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

const mockChannels: NotificationChannel[] = [
  { id: 'channel-1', project_id: 'demo-project', name: '默认站内通知', channel_type: 'in_app', target: '', is_active: true },
  { id: 'channel-2', project_id: 'demo-project', name: '发布 Webhook', channel_type: 'webhook', target: 'https://example.com/webhook', is_active: true },
];

const mockNotifications: NotificationRecord[] = [
  { id: 'n-1', project_id: 'demo-project', channel_id: 'channel-1', title: '发布就绪', message: 'v1.0 已进入发布准备。', status: 'sent', provider_response: 'delivered via in_app' },
];

export default function Notifications() {
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState<string>(mockProjects[0].id);
  const [channels, setChannels] = useState<NotificationChannel[]>(mockChannels);
  const [notifications, setNotifications] = useState<NotificationRecord[]>(mockNotifications);
  const [showModal, setShowModal] = useState(false);
  const [form, setForm] = useState<ChannelForm>({ name: '', channel_type: 'in_app', target: '' });

  useEffect(() => {
    const loadProjects = async () => {
      try {
        const res = await projectsApi.list();
        if (res.data?.length) {
          setProjects(res.data);
          setSelectedProjectId((current) => current || res.data[0].id);
        }
      } catch {
        setProjects(mockProjects);
      }
    };
    loadProjects();
  }, []);

  useEffect(() => {
    if (!selectedProjectId) return;
    const load = async () => {
      try {
        const [channelRes, notificationRes] = await Promise.all([
          notificationsApi.listChannels(selectedProjectId),
          notificationsApi.list(selectedProjectId),
        ]);
        setChannels(channelRes.data?.length ? channelRes.data : []);
        setNotifications(notificationRes.data?.length ? notificationRes.data : []);
      } catch {
        setChannels(mockChannels);
        setNotifications(mockNotifications);
      }
    };
    load();
  }, [selectedProjectId]);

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
      setChannels([{ ...payload, id: `channel-${channels.length + 1}` }, ...channels]);
    }
    setShowModal(false);
    setForm({ name: '', channel_type: 'in_app', target: '' });
  };

  const sendTest = async (channel: NotificationChannel) => {
    try {
      const res = await notificationsApi.send({
        project_id: selectedProjectId,
        channel_id: channel.id,
        title: '测试通知',
        message: `来自 ${channel.name} 的测试通知`,
      });
      setNotifications([res.data, ...notifications]);
    } catch {
      setNotifications([{
        id: `n-${notifications.length + 1}`,
        project_id: selectedProjectId,
        channel_id: channel.id,
        title: '测试通知',
        message: `来自 ${channel.name} 的测试通知`,
        status: 'sent',
        provider_response: `delivered via ${channel.channel_type}`,
      }, ...notifications]);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">通知集成</h1>
          <p className="text-sm text-gray-500 mt-1">配置站内、Webhook、邮件和 Slack 通知渠道，并查看发送记录</p>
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
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm"><div className="text-sm text-gray-500">渠道数</div><div className="mt-3 text-2xl font-bold text-gray-800">{counts.channels}</div></div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm"><div className="text-sm text-gray-500">启用渠道</div><div className="mt-3 text-2xl font-bold text-gray-800">{counts.active}</div></div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm"><div className="text-sm text-gray-500">已发送</div><div className="mt-3 text-2xl font-bold text-gray-800">{counts.sent}</div></div>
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
          </div>
        </div>

        <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
          <div className="p-4 border-b border-gray-100"><h2 className="font-semibold text-gray-800">发送记录</h2></div>
          <div className="divide-y divide-gray-100">
            {notifications.map((notification) => (
              <div key={notification.id} className="p-4">
                <div className="flex items-center justify-between gap-3">
                  <div className="font-medium text-gray-800">{notification.title}</div>
                  <span className="text-xs px-2 py-0.5 rounded-full bg-green-100 text-green-700">{notification.status}</span>
                </div>
                <p className="mt-2 text-sm text-gray-500">{notification.message}</p>
                <p className="mt-2 text-xs text-gray-400">{notification.provider_response}</p>
              </div>
            ))}
            {!notifications.length && <div className="p-10 text-center text-sm text-gray-500">暂无通知记录</div>}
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
