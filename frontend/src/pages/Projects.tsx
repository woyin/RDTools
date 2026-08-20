import { useState, useEffect, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { Plus, FolderKanban, X, Calendar } from 'lucide-react';
import { projectsApi } from '../api/client';

interface Project {
  id: number;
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
}

const mockProjects: Project[] = [
  { id: 1, name: '智能客服系统', key: 'ICS', status: '进行中', description: '基于AI的智能客户服务系统，支持多渠道接入和自动回复', created_at: '2024-01-01', updated_at: '2024-01-15' },
  { id: 2, name: '数据分析平台', key: 'DAP', status: '规划中', description: '企业级数据分析和可视化平台，支持实时数据处理', created_at: '2024-01-05', updated_at: '2024-01-14' },
  { id: 3, name: '移动办公APP', key: 'MOA', status: '进行中', description: '移动端办公应用，包含审批、日程、通讯等功能', created_at: '2024-01-03', updated_at: '2024-01-13' },
  { id: 4, name: '供应链管理系统', key: 'SCM', status: '已完成', description: '端到端供应链管理解决方案', created_at: '2023-11-01', updated_at: '2024-01-10' },
  { id: 5, name: '人力资源平台', key: 'HRP', status: '规划中', description: '一体化人力资源管理平台', created_at: '2024-01-10', updated_at: '2024-01-12' },
  { id: 6, name: 'IoT监控系统', key: 'IOT', status: '已归档', description: '物联网设备监控和管理平台', created_at: '2023-06-01', updated_at: '2023-12-20' },
];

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

export default function Projects() {
  const navigate = useNavigate();
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [showModal, setShowModal] = useState(false);
  const [newProject, setNewProject] = useState<NewProject>({ name: '', key: '', description: '', status: 'active' });

  useEffect(() => {
    const load = async () => {
      try {
        const res = await projectsApi.list();
        if (res.data?.length) setProjects(res.data);
      } catch { /* keep mock projects */ }
    };
    load();
  }, []);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const res = await projectsApi.create(newProject);
      setProjects([res.data, ...projects]);
    } catch {
      const mock: Project = { ...newProject, id: Date.now(), created_at: new Date().toISOString().split('T')[0], updated_at: new Date().toISOString().split('T')[0] };
      setProjects([mock, ...projects]);
    }
    setShowModal(false);
    setNewProject({ name: '', key: '', description: '', status: 'active' });
  };

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-xl font-bold text-gray-800">项目列表</h1>
          <p className="text-sm text-gray-500 mt-1">管理所有研发项目</p>
        </div>
        <button
          onClick={() => setShowModal(true)}
          className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium"
        >
          <Plus className="w-4 h-4" />
          新建项目
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {projects.map((project) => (
          <div
            key={project.id}
            onClick={() => navigate(`/projects/${project.id}`)}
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
              <span className={`text-xs px-2 py-1 rounded-full font-medium ${statusColors[project.status] || 'bg-gray-100 text-gray-600'}`}>
                {statusLabels[project.status] || project.status}
              </span>
            </div>
            <p className="text-sm text-gray-500 mb-4 line-clamp-2">{project.description}</p>
            <div className="flex items-center gap-1 text-xs text-gray-400">
              <Calendar className="w-3 h-3" />
              更新于 {project.updated_at}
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
              <button onClick={() => setShowModal(false)} className="text-gray-400 hover:text-gray-600">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleCreate} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">项目名称</label>
                <input
                  type="text"
                  value={newProject.name}
                  onChange={(e) => setNewProject({ ...newProject, name: e.target.value })}
                  placeholder="请输入项目名称"
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">项目标识 <span className="text-xs font-normal text-gray-400">（留空自动生成）</span></label>
                <input
                  type="text"
                  value={newProject.key}
                  onChange={(e) => setNewProject({ ...newProject, key: e.target.value.toUpperCase() })}
                  placeholder="留空则按名称自动生成"
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">描述</label>
                <textarea
                  value={newProject.description}
                  onChange={(e) => setNewProject({ ...newProject, description: e.target.value })}
                  placeholder="请输入项目描述"
                  rows={3}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none resize-none"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">状态</label>
                <select
                  value={newProject.status}
                  onChange={(e) => setNewProject({ ...newProject, status: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                >
                  {projectStatusOptions.map((option) => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                  ))}
                </select>
              </div>
              <div className="flex justify-end gap-3 pt-2">
                <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg transition-colors">
                  取消
                </button>
                <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors">
                  创建
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
