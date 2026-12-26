import { useEffect, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { Plus, FolderKanban, X, Calendar, Sparkles, RefreshCw } from 'lucide-react';
import { projectTemplatesApi, projectsApi } from '../api/client';
import { describeApiError } from '../lib/apiError';

interface Project {
  id: string | number;
  name: string;
  key: string;
  status: string;
  description?: string;
  created_at?: string;
  updated_at?: string;
}

interface NewProject {
  name: string;
  key: string;
  description: string;
  status: string;
  template_id: string;
}

type ProjectTemplate = { id: string; name: string; description?: string | null };

const projectStatusOptions = [
  { value: 'planning', label: '规划中' },
  { value: 'active', label: '进行中' },
  { value: 'completed', label: '已完成' },
  { value: 'archived', label: '已归档' },
];

const statusColors: Record<string, string> = {
  active: 'bg-blue-100 text-blue-700',
  completed: 'bg-green-100 text-green-700',
  archived: 'bg-gray-100 text-gray-500',
};

const statusLabels = Object.fromEntries(projectStatusOptions.map((option) => [option.value, option.label]));

/** 项目列表：真实项目数据、模板化创建入口与初始化向导入口。 */
export default function Projects() {
  const navigate = useNavigate();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  const [showModal, setShowModal] = useState(false);
  const [templates, setTemplates] = useState<ProjectTemplate[]>([]);
  const [templatesError, setTemplatesError] = useState('');
  const [newProject, setNewProject] = useState<NewProject>({ name: '', key: '', description: '', status: 'active', template_id: '' });
  const [createError, setCreateError] = useState('');
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadError('');
    projectsApi.list()
      .then((res) => {
        if (!active) return;
        setProjects((res.data || []) as Project[]);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setProjects([]);
        setLoadError('项目列表加载失败：' + describeApiError(error, '请检查网络后重试'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [reloadKey]);

  useEffect(() => {
    if (!showModal) return;
    let active = true;
    setTemplatesError('');
    projectTemplatesApi.list(true)
      .then((res) => {
        if (!active) return;
        setTemplates((res.data || []) as ProjectTemplate[]);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setTemplates([]);
        setTemplatesError('项目模板加载失败：' + describeApiError(error, '将按无模板方式创建'));
      });
    return () => { active = false; };
  }, [showModal]);

  const openModal = () => {
    setCreateError('');
    setTemplatesError('');
    setShowModal(true);
  };

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    setCreating(true);
    setCreateError('');
    try {
      const payload: Record<string, unknown> = {
        name: newProject.name.trim(),
        key: newProject.key.trim(),
        description: newProject.description.trim(),
        status: newProject.status,
      };
      if (newProject.template_id) payload.template_id = newProject.template_id;
      const res = await projectsApi.create(payload);
      setProjects((current) => [res.data as Project, ...current]);
      setShowModal(false);
      setNewProject({ name: '', key: '', description: '', status: 'active', template_id: '' });
    } catch (error) {
      setCreateError('创建项目失败：' + describeApiError(error, '请检查输入后重试'));
    } finally {
      setCreating(false);
    }
  };

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-xl font-bold text-gray-800">项目列表</h1>
          <p className="text-sm text-gray-500 mt-1">管理所有研发项目</p>
        </div>
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => navigate('/projects/wizard')}
            className="flex items-center gap-2 px-4 py-2.5 rounded-lg border border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100 transition-colors text-sm font-medium"
          >
            <Sparkles className="w-4 h-4" />
            初始化向导
          </button>
          <button
            type="button"
            onClick={openModal}
            className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium"
          >
            <Plus className="w-4 h-4" />
            新建项目
          </button>
        </div>
      </div>

      {loadError && (
        <div role="alert" className="mb-4 flex items-center justify-between gap-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
          <span>{loadError}</span>
          <button
            type="button"
            onClick={() => setReloadKey((key) => key + 1)}
            className="flex items-center gap-1 shrink-0 text-red-700 underline hover:text-red-900"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            重试
          </button>
        </div>
      )}

      {loading && <p className="text-sm text-gray-500">项目加载中...</p>}

      {!loading && !loadError && projects.length === 0 && (
        <div className="bg-white rounded-xl border border-dashed border-gray-300 p-10 text-center text-sm text-gray-500">
          暂无项目，点击「新建项目」或「初始化向导」创建第一个项目
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {!loading && projects.map((project) => (
          <div
            key={project.id}
            onClick={() => navigate('/projects/' + project.id)}
            className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 hover:shadow-md hover:border-indigo-200 cursor-pointer transition-all"
          >
            <div className="flex items-start justify-between mb-3">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-lg bg-indigo-100 flex items-center justify-center">
                  <FolderKanban className="w-5 h-5 text-indigo-600" />
                </div>
                <div>
                  <h3 className="font-semibold text-gray-800">{project.name}</h3>
                  <span className="text-xs text-gray-400 font-mono">{project.key}</span>
                </div>
              </div>
              <span className={'text-xs px-2 py-1 rounded-full font-medium ' + (statusColors[project.status] || 'bg-gray-100 text-gray-600')}>
                {statusLabels[project.status] || project.status}
              </span>
            </div>
            <p className="text-sm text-gray-500 mb-4 line-clamp-2">{project.description || '暂无项目描述'}</p>
            <div className="flex items-center gap-1 text-xs text-gray-400">
              <Calendar className="w-3 h-3" />
              更新于 {project.updated_at || '—'}
            </div>
          </div>
        ))}
      </div>

      {/* Create Modal */}
      {showModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 p-6">
            <div className="flex items-center justify-between mb-5">
              <h3 className="text-lg font-semibold text-gray-800">新建项目</h3>
              <button type="button" onClick={() => setShowModal(false)} className="text-gray-400 hover:text-gray-600">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleCreate} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="project-name">项目名称</label>
                <input
                  id="project-name"
                  type="text"
                  value={newProject.name}
                  onChange={(e) => setNewProject({ ...newProject, name: e.target.value })}
                  placeholder="请输入项目名称"
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="project-key">项目标识 <span className="text-xs font-normal text-gray-400">（留空自动生成）</span></label>
                <input
                  id="project-key"
                  type="text"
                  value={newProject.key}
                  onChange={(e) => setNewProject({ ...newProject, key: e.target.value.toUpperCase() })}
                  placeholder="留空则按名称自动生成"
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="project-description">描述</label>
                <textarea
                  id="project-description"
                  value={newProject.description}
                  onChange={(e) => setNewProject({ ...newProject, description: e.target.value })}
                  placeholder="请输入项目描述"
                  rows={3}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none resize-none"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="project-template">项目模板（可选）</label>
                <select
                  id="project-template"
                  value={newProject.template_id}
                  onChange={(e) => setNewProject({ ...newProject, template_id: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none bg-white"
                >
                  <option value="">不使用模板</option>
                  {templates.map((template) => (
                    <option key={template.id} value={template.id}>{template.name}</option>
                  ))}
                </select>
                {templatesError && <p role="alert" className="mt-1 text-xs text-red-600">{templatesError}</p>}
                <p className="mt-1 text-xs text-gray-400">需要预览模板效果时请使用「初始化向导」</p>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="project-status">状态</label>
                <select
                  id="project-status"
                  value={newProject.status}
                  onChange={(e) => setNewProject({ ...newProject, status: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none bg-white"
                >
                  {projectStatusOptions.map((option) => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                  ))}
                </select>
              </div>
              {createError && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{createError}</p>}
              <div className="flex justify-end gap-3 pt-2">
                <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg transition-colors">
                  取消
                </button>
                <button type="submit" disabled={creating} className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors disabled:opacity-50">
                  {creating ? '创建中...' : '创建'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
