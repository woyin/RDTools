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

const statusLabels: Record<ReleaseStatus, string> = {
  planning: '规划中',
  in_progress: '准备中',
  ready: '待发布',
  released: '已发布',
  cancelled: '已取消',
};

/** 展示项目发布记录，并在项目切换时更新发布与事项数据。 */
export default function Releases() {
  const requestedProjectId = new URLSearchParams(window.location.search).get('project_id');
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [releases, setReleases] = useState<Release[]>([]);
  const [workItems, setWorkItems] = useState<unknown[] | null>(null);
  const [form, setForm] = useState<ReleaseForm>({ name: '', version: '', target_date: '', risk_summary: '' });
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState('');
  const [projectLoading, setProjectLoading] = useState(true);
  const [projectError, setProjectError] = useState('');
  const [listLoading, setListLoading] = useState(false);
  const [loadedProjectId, setLoadedProjectId] = useState<string | null>(null);
  const listPending = !!selectedProjectId && (listLoading || loadedProjectId !== selectedProjectId);
  const [listError, setListError] = useState('');
  const [workItemsError, setWorkItemsError] = useState('');
  const [projectReload, setProjectReload] = useState(0);
  const [listReload, setListReload] = useState(0);

  useEffect(() => {
    let active = true;
    setProjectLoading(true);
    setProjectError('');
    const loadProjects = async () => {
      try {
        const res = await projectsApi.list();
        if (!active) return;
        setProjects(res.data);
        const preferred = requestedProjectId || localStorage.getItem('selectedProjectId');
        const selected = res.data.find((project: Project) => project.id === preferred) || res.data[0];
        setSelectedProjectId(selected?.id ?? null);
      } catch {
        if (active) setProjectError('项目加载失败，请重试');
      } finally {
        if (active) setProjectLoading(false);
      }
    };
    void loadProjects();
    return () => { active = false; };
  }, [projectReload, requestedProjectId]);

  useEffect(() => {
    if (!selectedProjectId) return;
    let active = true;
    setListLoading(true);
    setListError('');
    setWorkItems(null);
    setWorkItemsError('');
    const loadReleases = async () => {
      try {
        const res = await releasesApi.list(selectedProjectId);
        if (active) setReleases(res.data);
      } catch {
        if (active) setListError('发布加载失败，请刷新重试');
      } finally {
        if (active) {
          setLoadedProjectId(selectedProjectId);
          setListLoading(false);
        }
      }
    };
    const loadWorkItems = async () => {
      try {
        const res = await workItemsApi.list({ project_id: selectedProjectId, status: 'done' });
        if (active) setWorkItems(res.data);
      } catch {
        if (active) setWorkItemsError('完成事项加载失败，数量未知，请刷新重试');
      }
    };
    void loadReleases();
    void loadWorkItems();
    return () => { active = false; };
  }, [selectedProjectId, listReload]);

  const changeProject = (projectId: string) => {
    setLoadedProjectId(null);
    setSelectedProjectId(projectId);
    localStorage.setItem('selectedProjectId', projectId);
    setReleases([]);
    setWorkItems(null);
    setListError('');
    setWorkItemsError('');
    setCreateError('');
  };

  const stats = useMemo(() => ({
    total: releases.length,
    ready: releases.filter((release) => release.status === 'ready').length,
    released: releases.filter((release) => release.status === 'released').length,
  }), [releases]);

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    if (creating || listPending || projectLoading || projectError || !selectedProjectId || !form.name || !form.version) return;
    setCreating(true);
    setCreateError('');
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
      setForm({ name: '', version: '', target_date: '', risk_summary: '' });
    } catch {
      setCreateError('创建发布未确认，请保留内容并刷新核对后重试');
    } finally {
      setCreating(false);
    }
  };

  const renderReleaseStatus = () => (
    <>
      {(projectLoading || listPending) && <p role="status">加载中…</p>}
      {projectError && <p role="alert" className="text-sm text-red-700">{projectError}</p>}
      {listError && <p role="alert" className="text-sm text-red-700">{listError}{releases.length > 0 ? '（当前数据已过期）' : ''}</p>}
      {workItemsError && <p role="alert" className="text-sm text-red-700">{workItemsError}</p>}
      {!projectLoading && !projectError && projects.length === 0 && <p>暂无可用项目</p>}
    </>
  );

  const renderReleaseMetrics = () => (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
      <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm text-gray-500"><Rocket className="h-4 w-4 text-indigo-500" />发布记录</div>
        <p className="mt-3 text-2xl font-semibold text-gray-800">{selectedProjectId && !listPending && !listError ? stats.total : '—'}</p>
      </div>
      <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm text-gray-500"><ClipboardCheck className="h-4 w-4 text-emerald-500" />待发布</div>
        <p className="mt-3 text-2xl font-semibold text-gray-800">{selectedProjectId && !listPending && !listError ? stats.ready : '—'}</p>
      </div>
      <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm text-gray-500"><ShieldAlert className="h-4 w-4 text-amber-500" />可选完成事项</div>
        <p className="mt-3 text-2xl font-semibold text-gray-800">{workItems?.length ?? '—'}</p>
      </div>
    </div>
  );

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">发布</h1>
          <p className="mt-1 text-sm text-gray-500">把完成事项、验证状态、发布风险和发布说明串起来</p>
        </div>
        <div className="flex items-center gap-2">
        <button type="button" disabled={creating || projectLoading || listPending} onClick={() => {
          setCreateError('');
          if (projectError) setProjectReload((value) => value + 1);
          else {
            setListLoading(true);
            setListReload((value) => value + 1);
          }
        }} className="rounded-lg border px-3 py-2 text-sm disabled:opacity-50">刷新</button>
        <select
          aria-label="项目"
          disabled={creating || projectLoading}
          value={selectedProjectId || ''}
          onChange={(event) => changeProject(event.target.value)}
          className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
        >
          {projects.map((project) => (
            <option key={project.id} value={project.id}>{project.name}</option>
          ))}
        </select>
        </div>
      </div>

      {renderReleaseStatus()}

      {renderReleaseMetrics()}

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
        <button disabled={creating || projectLoading || !!projectError || listPending || !selectedProjectId} className="inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50">
          <Plus className="h-4 w-4" />
          {creating ? '创建中…' : '新建'}
        </button>
      </form>
      {createError && <p role="alert" className="text-sm text-red-700">{createError}</p>}

      <div className="rounded-lg border border-gray-100 bg-white shadow-sm">
        <div className="border-b border-gray-100 px-5 py-4">
          <h2 className="font-semibold text-gray-800">发布列表</h2>
        </div>
        <div className="divide-y divide-gray-100">
          {selectedProjectId && !projectLoading && !listPending && !listError && releases.length === 0 && <p className="px-5 py-4 text-sm text-gray-500">暂无发布记录</p>}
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
