/**
 * ComponentManagement — Manage project components (functional modules).
 */
import { useState, useEffect } from 'react';
import { useParams } from 'react-router-dom';
import { Plus, Trash2, Edit2, Users, Package } from 'lucide-react';
import { componentsApi, projectsApi, teamsApi } from '../api/client';

interface Component {
  id: string;
  name: string;
  description?: string;
  lead_id?: string;
  lead_name?: string;
  work_item_count: number;
}

interface Project {
  id: string;
  name: string;
}

interface User {
  id: string;
  username: string;
  full_name?: string;
}

interface ComponentForm {
  name: string;
  description: string;
  lead_id: string;
}

const emptyForm: ComponentForm = { name: '', description: '', lead_id: '' };

export default function ComponentManagement() {
  const { projectId } = useParams();
  const [components, setComponents] = useState<Component[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProject, setSelectedProject] = useState(projectId || '');
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<ComponentForm>(emptyForm);

  useEffect(() => {
    projectsApi.list().then(r => setProjects(r.data)).finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (!selectedProject) return;
    setLoading(true);
    Promise.all([
      componentsApi.list(selectedProject).then(r => setComponents(r.data)),
      teamsApi.listUsers(selectedProject).then(r => setUsers(r.data)).catch(() => {}),
    ]).finally(() => setLoading(false));
  }, [selectedProject]);

  const handleSave = async () => {
    try {
      if (editingId) {
        await componentsApi.update(editingId, form);
      } else {
        await componentsApi.create(selectedProject, form);
      }
      setShowForm(false);
      setEditingId(null);
      setForm(emptyForm);
      const res = await componentsApi.list(selectedProject);
      setComponents(res.data);
    } catch (err) {
      alert((err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail || '操作失败');
    }
  };

  const handleEdit = (comp: Component) => {
    setForm({ name: comp.name, description: comp.description || '', lead_id: comp.lead_id || '' });
    setEditingId(comp.id);
    setShowForm(true);
  };

  const handleDelete = async (id: string) => {
    if (!confirm('确定删除此组件？关联的工作项链接也会被删除。')) return;
    await componentsApi.delete(id);
    setComponents(components.filter(c => c.id !== id));
  };

  return (
    <div className="max-w-4xl mx-auto">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-gray-800">组件管理</h1>
          <p className="text-sm text-gray-500 mt-1">管理项目中的功能模块，并关联到工作项</p>
        </div>
        {selectedProject && (
          <button onClick={() => { setShowForm(true); setEditingId(null); setForm(emptyForm); }}
            className="flex items-center gap-2 px-4 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium">
            <Plus className="w-4 h-4" /> 新建组件
          </button>
        )}
      </div>

      {/* Project selector */}
      <div className="mb-6">
        <select value={selectedProject} onChange={e => setSelectedProject(e.target.value)}
          className="px-3 py-2 border border-gray-200 rounded-lg text-sm bg-white">
          <option value="">选择项目...</option>
          {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </div>

      {/* Form */}
      {showForm && (
        <div className="bg-white border border-gray-200 rounded-xl p-6 mb-6 shadow-sm">
          <h3 className="text-lg font-semibold mb-4">{editingId ? '编辑组件' : '新建组件'}</h3>
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">名称 *</label>
              <input type="text" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })}
                className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm" placeholder="例如：认证模块" />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">描述</label>
              <textarea value={form.description} onChange={e => setForm({ ...form, description: e.target.value })}
                className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm" rows={2} placeholder="组件描述..." />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">负责人</label>
              <select value={form.lead_id} onChange={e => setForm({ ...form, lead_id: e.target.value })}
                className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm bg-white">
                <option value="">未指定</option>
                {users.map(u => <option key={u.id} value={u.id}>{u.full_name || u.username}</option>)}
              </select>
            </div>
          </div>
          <div className="flex gap-3 mt-4">
            <button onClick={handleSave} className="px-4 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 text-sm font-medium">保存</button>
            <button onClick={() => { setShowForm(false); setEditingId(null); }} className="px-4 py-2 bg-gray-100 text-gray-600 rounded-lg hover:bg-gray-200 text-sm">取消</button>
          </div>
        </div>
      )}

      {/* Component list */}
      {loading ? (
        <div className="text-center py-12 text-gray-400">加载中...</div>
      ) : components.length === 0 ? (
        <div className="text-center py-12">
          <Package className="w-12 h-12 text-gray-300 mx-auto mb-3" />
          <p className="text-gray-500">暂无组件</p>
          <p className="text-sm text-gray-400 mt-1">组件用于对项目进行功能模块划分</p>
        </div>
      ) : (
        <div className="bg-white border border-gray-200 rounded-xl overflow-hidden shadow-sm">
          <table className="w-full">
            <thead className="bg-gray-50 border-b border-gray-200">
              <tr>
                <th className="px-4 py-3 text-left text-xs font-semibold text-gray-500 uppercase">组件</th>
                <th className="px-4 py-3 text-left text-xs font-semibold text-gray-500 uppercase">负责人</th>
                <th className="px-4 py-3 text-center text-xs font-semibold text-gray-500 uppercase">工作项数</th>
                <th className="px-4 py-3 text-right text-xs font-semibold text-gray-500 uppercase">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {components.map(comp => (
                <tr key={comp.id} className="hover:bg-gray-50">
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <Package className="w-4 h-4 text-indigo-500" />
                      <div>
                        <div className="text-sm font-medium text-gray-800">{comp.name}</div>
                        {comp.description && <div className="text-xs text-gray-400 mt-0.5">{comp.description}</div>}
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    {comp.lead_name ? (
                      <span className="inline-flex items-center gap-1 text-sm text-gray-600">
                        <Users className="w-3.5 h-3.5" /> {comp.lead_name}
                      </span>
                    ) : <span className="text-sm text-gray-400">—</span>}
                  </td>
                  <td className="px-4 py-3 text-center">
                    <span className="inline-flex items-center justify-center min-w-[28px] h-6 px-2 bg-gray-100 text-gray-600 rounded-full text-xs font-medium">
                      {comp.work_item_count}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="flex items-center justify-end gap-1">
                      <button onClick={() => handleEdit(comp)} className="p-1.5 text-gray-400 hover:text-indigo-600 hover:bg-indigo-50 rounded-lg"><Edit2 className="w-4 h-4" /></button>
                      <button onClick={() => handleDelete(comp.id)} className="p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50 rounded-lg"><Trash2 className="w-4 h-4" /></button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
