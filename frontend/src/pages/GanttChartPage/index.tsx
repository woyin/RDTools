import { useEffect, useState } from 'react';
import { Calendar } from 'lucide-react';
import { projectsApi } from '../../api/client';
import ProjectTimeline from '../../features/projects/ProjectTimeline';

type Project = { id: string; name: string; key: string };

export default function GanttChartPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    projectsApi.list().then((response) => {
      if (!active) return;
      const available = (response.data || []) as Project[];
      setProjects(available);
      setSelectedProjectId((current) => current || available[0]?.id || '');
    }).catch((reason: unknown) => {
      if (!active) return;
      const detail = (reason as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : '项目列表加载失败');
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Calendar className="h-6 w-6 text-indigo-600" />
          <div>
            <h1 className="text-xl font-semibold text-gray-800 dark:text-gray-100">项目时间线</h1>
            <p className="text-sm text-gray-500">事项、依赖和里程碑共用项目计划数据</p>
          </div>
        </div>
        <label className="flex items-center gap-2 text-sm text-gray-600">
          项目
          <select
            aria-label="选择项目"
            value={selectedProjectId}
            onChange={(event) => setSelectedProjectId(event.target.value)}
            disabled={loading}
            className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 dark:bg-gray-800 dark:text-gray-200"
          >
            <option value="">选择项目</option>
            {projects.map((project) => <option key={project.id} value={project.id}>{project.key} · {project.name}</option>)}
          </select>
        </label>
      </header>
      {error && <p role="alert" className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {loading && <p role="status" className="py-6 text-center text-sm text-gray-500">正在加载项目…</p>}
      {!loading && !error && !selectedProjectId && <p className="rounded border border-gray-200 bg-white p-6 text-sm text-gray-500">当前没有可查看的项目</p>}
      {!loading && !error && selectedProjectId && <ProjectTimeline key={selectedProjectId} projectId={selectedProjectId} />}
    </div>
  );
}
