/**
 * VersionManagement — Manage project versions with Affects/Fix tracking.
 */
import { useState, useEffect } from 'react';
import { Plus, Trash2, Edit2, Rocket, Package, CheckCircle2, Clock, Archive, type LucideIcon } from 'lucide-react';
import { versionsApi, projectsApi } from '../api/client';

type VersionStatus = 'unreleased' | 'released' | 'archived';

interface Project {
  id: string;
  name: string;
}

interface Version {
  id: string;
  name: string;
  description?: string;
  status: VersionStatus;
  release_date?: string;
  released_by_name?: string;
  fix_count: number;
  affects_count: number;
}

interface VersionForm {
  name: string;
  description: string;
  release_date: string;
}

const emptyForm: VersionForm = { name: '', description: '', release_date: '' };

const statusIcons: Record<VersionStatus, LucideIcon> = { unreleased: Clock, released: CheckCircle2, archived: Archive };
const statusColors: Record<VersionStatus, string> = { unreleased: 'text-amber-600 bg-amber-50', released: 'text-green-600 bg-green-50', archived: 'text-gray-500 bg-gray-100' };
const statusLabels: Record<VersionStatus, string> = { unreleased: '未发布', released: '已发布', archived: '已归档' };

export default function VersionManagement() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProject, setSelectedProject] = useState('');
  const [versions, setVersions] = useState<Version[]>([]);
  const [loading, setLoading] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<VersionForm>(emptyForm);

  useEffect(() => { projectsApi.list().then(r => setProjects(r.data)); }, []);

  useEffect(() => {
    if (!selectedProject) return;
    setLoading(true);
    versionsApi.list(selectedProject).then(r => setVersions(r.data)).finally(() => setLoading(false));
  }, [selectedProject]);

  const handleSave = async () => {
    try {
      if (editingId) await versionsApi.update(editingId, form);
      else await versionsApi.create(selectedProject, form);
      setShowForm(false); setEditingId(null); setForm(emptyForm);
      const res = await versionsApi.list(selectedProject);
      setVersions(res.data);
    } catch (err) { alert((err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail || '操作失败'); }
  };

  const handleRelease = async (id: string) => {
    if (!confirm('确定发布此版本？')) return;
    try {
      await versionsApi.release(id, { auto_close_work_items: false });
      const res = await versionsApi.list(selectedProject);
      setVersions(res.data);
    } catch (err) { alert((err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail || '发布失败'); }
  };

  const handleDelete = async (id: string) => {
    if (!confirm('确定删除此版本？')) return;
    await versionsApi.delete(id);
    setVersions(versions.filter(v => v.id !== id));
  };

  return (
    <div className="max-w-4xl mx-auto">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-gray-800">版本管理</h1>
          <p className="text-sm text-gray-500 mt-1">管理项目版本，追踪 Affects/Fix Version</p>
        </div>
        {selectedProject && (
          <button onClick={() => { setShowForm(true); setEditingId(null); setForm(emptyForm); }}
            className="flex items-center gap-2 px-4 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 text-sm font-medium">
            <Plus className="w-4 h-4" /> 新建版本
          </button>
        )}
      </div>

      <div className="mb-6">
        <select value={selectedProject} onChange={e => setSelectedProject(e.target.value)}
          className="px-3 py-2 border border-gray-200 rounded-lg text-sm bg-white">
          <option value="">选择项目...</option>
          {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </div>

      {showForm && (
        <div className="bg-white border border-gray-200 rounded-xl p-6 mb-6 shadow-sm">
          <h3 className="text-lg font-semibold mb-4">{editingId ? '编辑版本' : '新建版本'}</h3>
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">版本名称 *</label>
              <input type="text" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })}
                className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm" placeholder="例如：v1.0.0" />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">描述</label>
              <textarea value={form.description} onChange={e => setForm({ ...form, description: e.target.value })}
                className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm" rows={2} />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">计划发布日期</label>
              <input type="date" value={form.release_date} onChange={e => setForm({ ...form, release_date: e.target.value })}
                className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm" />
            </div>
          </div>
          <div className="flex gap-3 mt-4">
            <button onClick={handleSave} className="px-4 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 text-sm font-medium">保存</button>
            <button onClick={() => { setShowForm(false); setEditingId(null); }} className="px-4 py-2 bg-gray-100 text-gray-600 rounded-lg hover:bg-gray-200 text-sm">取消</button>
          </div>
        </div>
      )}

      {loading ? (
        <div className="text-center py-12 text-gray-400">加载中...</div>
      ) : versions.length === 0 ? (
        <div className="text-center py-12">
          <Package className="w-12 h-12 text-gray-300 mx-auto mb-3" />
          <p className="text-gray-500">暂无版本</p>
        </div>
      ) : (
        <div className="space-y-3">
          {versions.map(v => {
            const StatusIcon = statusIcons[v.status] || Clock;
            return (
              <div key={v.id} className="bg-white border border-gray-200 rounded-xl p-4 shadow-sm hover:shadow-md transition-shadow">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-3">
                    <div className={`w-10 h-10 rounded-lg flex items-center justify-center ${statusColors[v.status]}`}>
                      <StatusIcon className="w-5 h-5" />
                    </div>
                    <div>
                      <h3 className="font-semibold text-gray-800">{v.name}</h3>
                      <div className="flex items-center gap-3 text-xs text-gray-400 mt-1">
                        <span className={`px-2 py-0.5 rounded-full ${statusColors[v.status]}`}>{statusLabels[v.status]}</span>
                        {v.release_date && <span>发布日期: {v.release_date}</span>}
                        {v.released_by_name && <span>发布人: {v.released_by_name}</span>}
                      </div>
                      {v.description && <p className="text-sm text-gray-500 mt-1">{v.description}</p>}
                    </div>
                  </div>
                  <div className="flex items-center gap-4">
                    <div className="text-center">
                      <div className="text-lg font-bold text-gray-800">{v.fix_count}</div>
                      <div className="text-[10px] text-gray-400">Fix</div>
                    </div>
                    <div className="text-center">
                      <div className="text-lg font-bold text-gray-800">{v.affects_count}</div>
                      <div className="text-[10px] text-gray-400">Affects</div>
                    </div>
                    <div className="flex items-center gap-1 ml-4">
                      {v.status === 'unreleased' && (
                        <button onClick={() => handleRelease(v.id)} className="p-1.5 text-gray-400 hover:text-green-600 hover:bg-green-50 rounded-lg" title="发布"><Rocket className="w-4 h-4" /></button>
                      )}
                      <button onClick={() => { setForm({ name: v.name, description: v.description || '', release_date: v.release_date || '' }); setEditingId(v.id); setShowForm(true); }}
                        className="p-1.5 text-gray-400 hover:text-indigo-600 hover:bg-indigo-50 rounded-lg"><Edit2 className="w-4 h-4" /></button>
                      <button onClick={() => handleDelete(v.id)} className="p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50 rounded-lg"><Trash2 className="w-4 h-4" /></button>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
