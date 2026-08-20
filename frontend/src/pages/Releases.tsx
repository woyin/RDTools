import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { CalendarDays, ClipboardCheck, Plus, Rocket, ShieldAlert } from 'lucide-react';
import { projectsApi, releasesApi, workItemsApi } from '../api/client';

type ReleaseStatus = 'planning' | 'in_progress' | 'ready' | 'released' | 'cancelled';

interface Project {
  id: string;
  name: string;
  key?: string;
}

interface Release {
  id: string;
  project_id: string;
  name: string;
  version: string;
  status: ReleaseStatus;
  target_date?: string | null;
  risk_summary?: string | null;
}

interface ReleaseForm {
  name: string;
  version: string;
  target_date: string;
  risk_summary: string;
}

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];
const mockReleases: Release[] = [
  {
    id: 'release-1',
    project_id: 'demo-project',
    name: '内部试运行版本',
    version: 'v0.1.0',
    status: 'planning',
    target_date: '2026-05-15',
    risk_summary: '事项池和验证记录需要在发布前跑通。',
  },
];

const statusLabels: Record<ReleaseStatus, string> = {
  planning: '规划中',
  in_progress: '准备中',
  ready: '待发布',
  released: '已发布',
  cancelled: '已取消',
};

export default function Releases() {
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState(mockProjects[0].id);
  const [releases, setReleases] = useState<Release[]>(mockReleases);
  const [workItems, setWorkItems] = useState<unknown[]>([]);
  const [form, setForm] = useState<ReleaseForm>({ name: '', version: '', target_date: '', risk_summary: '' });

  useEffect(() => {
    const loadProjects = async () => {
      try {
        const res = await projectsApi.list();
        if (res.data?.length) {
          setProjects(res.data);
          setSelectedProjectId(res.data[0].id);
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
        const res = await releasesApi.list(selectedProjectId);
        setReleases(res.data?.length ? res.data : []);
      } catch {
        setReleases(mockReleases);
      }
      try {
        const res = await workItemsApi.list({ project_id: selectedProjectId, status: 'done' });
        setWorkItems(res.data || []);
      } catch {
        setWorkItems([]);
      }
    };
    load();
  }, [selectedProjectId]);

  const stats = useMemo(() => ({
    total: releases.length,
    ready: releases.filter((release) => release.status === 'ready').length,
    released: releases.filter((release) => release.status === 'released').length,
  }), [releases]);

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedProjectId || !form.name || !form.version) return;
    const payload = {
      project_id: selectedProjectId,
      name: form.name,
      version: form.version,
      target_date: form.target_date || null,
      risk_summary: form.risk_summary || null,
    };
    try {
      const res = await releasesApi.create(payload);
      setReleases((current) => [res.data, ...current]);
    } catch {
      setReleases((current) => [{ ...payload, id: `local-${Date.now()}`, status: 'planning' }, ...current]);
    }
    setForm({ name: '', version: '', target_date: '', risk_summary: '' });
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">发布</h1>
          <p className="mt-1 text-sm text-gray-500">把完成事项、验证状态、发布风险和发布说明串起来</p>
        </div>
        <select
          value={selectedProjectId || ''}
          onChange={(event) => setSelectedProjectId(event.target.value)}
          className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
        >
          {projects.map((project) => (
            <option key={project.id} value={project.id}>{project.name}</option>
          ))}
        </select>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><Rocket className="h-4 w-4 text-indigo-500" />发布记录</div>
          <p className="mt-3 text-2xl font-semibold text-gray-800">{stats.total}</p>
        </div>
        <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><ClipboardCheck className="h-4 w-4 text-emerald-500" />待发布</div>
          <p className="mt-3 text-2xl font-semibold text-gray-800">{stats.ready}</p>
        </div>
        <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><ShieldAlert className="h-4 w-4 text-amber-500" />可选完成事项</div>
          <p className="mt-3 text-2xl font-semibold text-gray-800">{workItems.length}</p>
        </div>
      </div>

      <form onSubmit={handleCreate} className="grid grid-cols-1 gap-3 rounded-lg border border-gray-100 bg-white p-4 shadow-sm lg:grid-cols-[1fr_140px_160px_1fr_auto]">
        <input
          value={form.name}
          onChange={(event) => setForm({ ...form, name: event.target.value })}
          className="rounded-lg border border-gray-200 px-3 py-2 text-sm outline-none focus:border-indigo-500"
          placeholder="发布名称"
        />
        <input
          value={form.version}
          onChange={(event) => setForm({ ...form, version: event.target.value })}
          className="rounded-lg border border-gray-200 px-3 py-2 text-sm outline-none focus:border-indigo-500"
          placeholder="版本号"
        />
        <input
          type="date"
          value={form.target_date}
          onChange={(event) => setForm({ ...form, target_date: event.target.value })}
          className="rounded-lg border border-gray-200 px-3 py-2 text-sm outline-none focus:border-indigo-500"
        />
        <input
          value={form.risk_summary}
          onChange={(event) => setForm({ ...form, risk_summary: event.target.value })}
          className="rounded-lg border border-gray-200 px-3 py-2 text-sm outline-none focus:border-indigo-500"
          placeholder="风险摘要"
        />
        <button className="inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700">
          <Plus className="h-4 w-4" />
          新建
        </button>
      </form>

      <div className="rounded-lg border border-gray-100 bg-white shadow-sm">
        <div className="border-b border-gray-100 px-5 py-4">
          <h2 className="font-semibold text-gray-800">发布列表</h2>
        </div>
        <div className="divide-y divide-gray-100">
          {releases.map((release) => (
            <div key={release.id} className="grid grid-cols-1 gap-3 px-5 py-4 lg:grid-cols-[1fr_140px_140px_1fr]">
              <div>
                <p className="font-medium text-gray-800">{release.name}</p>
                <p className="mt-1 text-xs text-gray-500">{release.version}</p>
              </div>
              <span className="text-sm text-gray-600">{statusLabels[release.status] || release.status}</span>
              <span className="inline-flex items-center gap-1 text-sm text-gray-500">
                <CalendarDays className="h-4 w-4" />
                {release.target_date || '未设定'}
              </span>
              <p className="text-sm text-gray-500">{release.risk_summary || '暂无风险摘要'}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
