import { useEffect, useState, useCallback } from 'react';
import {
  Calendar, Link2, Plus, RefreshCw, ZoomIn, ZoomOut,
} from 'lucide-react';
import { projectsApi } from '../../api/client';
import api from '../../api/client';
import { daysBetween } from '../../utils/format';
import {
  TASK_COLORS, EMPTY_TASK_FORM, EMPTY_DEP_FORM,
  type DateHeader, type DepForm, type GanttDependency, type GanttTask, type GanttTimeline, type TaskForm,
} from './constants';
import { TimelineContent } from './timeline';
import { TaskFormModal, DepFormModal } from './modals';

interface Project {
  id: string;
  name: string;
}

function computeBounds(tasks: GanttTask[]) {
  const dated = tasks.filter((t) => t.start_date && t.end_date);
  if (!dated.length) return { minDate: null as Date | null, totalDays: 30 };
  const starts = dated.map((t) => new Date(t.start_date as string));
  const ends = dated.map((t) => new Date(t.end_date as string));
  const min = new Date(Math.min(...starts.map((d) => d.getTime())));
  const max = new Date(Math.max(...ends.map((d) => d.getTime())));
  min.setDate(min.getDate() - 2);
  max.setDate(max.getDate() + 2);
  return { minDate: min, totalDays: daysBetween(min, max) };
}

function buildDateHeaders(minDate: Date | null, totalDays: number, dayWidth: number): DateHeader[] {
  if (!minDate || totalDays <= 0) return [];
  const step = Math.max(1, Math.floor(totalDays / 10));
  const headers: DateHeader[] = [];
  for (let i = 0; i <= totalDays; i += step) {
    const d = new Date(minDate);
    d.setDate(d.getDate() + i);
    headers.push({ label: `${d.getMonth() + 1}/${d.getDate()}`, offset: i * dayWidth });
  }
  return headers;
}

export default function GanttChartPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [timeline, setTimeline] = useState<GanttTimeline>({ tasks: [], dependencies: [] });
  const [loading, setLoading] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [showForm, setShowForm] = useState(false);
  const [editingTask, setEditingTask] = useState<GanttTask | null>(null);
  const [showDepForm, setShowDepForm] = useState(false);
  const [expandedTasks, setExpandedTasks] = useState<Set<string>>(new Set());
  const [form, setForm] = useState<TaskForm>(EMPTY_TASK_FORM);
  const [depForm, setDepForm] = useState<DepForm>(EMPTY_DEP_FORM);

  const loadProjects = useCallback(async () => {
    try {
      const res = await projectsApi.list();
      setProjects(res.data || []);
      if (res.data?.length) setSelectedProjectId((current) => current || res.data[0].id);
    } catch { /* empty */ }
  }, []);

  const loadTimeline = useCallback(async () => {
    if (!selectedProjectId) return;
    setLoading(true);
    try {
      const res = await api.get(`/gantt/projects/${selectedProjectId}/timeline`);
      setTimeline(res.data || { tasks: [], dependencies: [] });
    } catch {
      setTimeline({ tasks: [], dependencies: [] });
    } finally {
      setLoading(false);
    }
  }, [selectedProjectId]);

  useEffect(() => { loadProjects(); }, [loadProjects]);
  useEffect(() => { if (selectedProjectId) loadTimeline(); }, [selectedProjectId, loadTimeline]);

  const closeTaskForm = () => {
    setShowForm(false);
    setEditingTask(null);
  };

  const openCreateForm = () => {
    setEditingTask(null);
    setForm(EMPTY_TASK_FORM);
    setShowForm(true);
  };

  const handleCreateTask = async () => {
    if (!form.title || !selectedProjectId) return;
    try {
      const data: Record<string, unknown> = { ...form, project_id: selectedProjectId };
      if (!data.parent_id) delete data.parent_id;
      if (!data.start_date) delete data.start_date;
      if (!data.end_date) delete data.end_date;
      await api.post('/gantt/tasks', data);
      setShowForm(false);
      setForm(EMPTY_TASK_FORM);
      loadTimeline();
    } catch (err) { alert('创建失败: ' + ((err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail || (err as Error).message)); }
  };

  const handleUpdateTask = async () => {
    if (!editingTask) return;
    try {
      await api.put(`/gantt/tasks/${editingTask.id}`, form);
      setEditingTask(null);
      setForm(EMPTY_TASK_FORM);
      loadTimeline();
    } catch (err) { alert('更新失败: ' + (err as Error).message); }
  };

  const handleDeleteTask = async (taskId: string) => {
    if (!confirm('确定删除此任务？')) return;
    try { await api.delete(`/gantt/tasks/${taskId}`); loadTimeline(); } catch { /* empty */ }
  };

  const handleCreateDependency = async () => {
    if (!depForm.predecessor_id || !depForm.successor_id) return;
    try {
      await api.post('/gantt/dependencies', depForm);
      setShowDepForm(false);
      setDepForm(EMPTY_DEP_FORM);
      loadTimeline();
    } catch (err) { alert('创建依赖失败: ' + ((err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail || (err as Error).message)); }
  };

  const handleDeleteDependency = async (depId: string) => {
    try { await api.delete(`/gantt/dependencies/${depId}`); loadTimeline(); } catch { /* empty */ }
  };

  const startEdit = (task: GanttTask) => {
    setEditingTask(task);
    setForm({
      title: task.title, description: task.description || '', task_type: task.task_type,
      status: task.status, start_date: task.start_date || '', end_date: task.end_date || '',
      progress: task.progress || 0, color: task.color || '', parent_id: task.parent_id || '',
    });
    setShowForm(true);
  };

  const { minDate, totalDays } = computeBounds(timeline.tasks);
  const barWidth = Math.max(40, 280 * zoom);
  const dayWidth = barWidth / totalDays;
  const dateHeaders = buildDateHeaders(minDate, totalDays, dayWidth);

  const depMap: Record<string, GanttDependency[]> = {};
  timeline.dependencies.forEach((d) => {
    depMap[d.predecessor_id] = depMap[d.predecessor_id] || [];
    depMap[d.predecessor_id].push(d);
  });

  const taskMap: Record<string, GanttTask> = {};
  timeline.tasks.forEach((t) => { taskMap[t.id] = t; });

  const todayOffset = minDate ? daysBetween(minDate, new Date()) * dayWidth : 0;
  const rootTasks = timeline.tasks.filter((t) => !t.parent_id);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Calendar className="w-6 h-6 text-indigo-600" />
          <h1 className="text-xl font-semibold text-gray-800 dark:text-gray-100">甘特图</h1>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={selectedProjectId}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-1.5 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
          >
            <option value="">选择项目</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <button onClick={openCreateForm} className="flex items-center gap-1.5 px-3 py-1.5 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">
            <Plus className="w-4 h-4" /> 新建任务
          </button>
          <button onClick={() => setShowDepForm(true)} className="flex items-center gap-1.5 px-3 py-1.5 text-sm bg-emerald-600 text-white rounded-lg hover:bg-emerald-700">
            <Link2 className="w-4 h-4" /> 添加依赖
          </button>
          <div className="flex items-center gap-1 ml-2">
            <button onClick={() => setZoom(Math.max(0.5, zoom - 0.25))} className="p-1.5 text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 rounded"><ZoomOut className="w-4 h-4" /></button>
            <span className="text-xs text-gray-500 w-8 text-center">{Math.round(zoom * 100)}%</span>
            <button onClick={() => setZoom(Math.min(3, zoom + 0.25))} className="p-1.5 text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 rounded"><ZoomIn className="w-4 h-4" /></button>
          </div>
          <button onClick={loadTimeline} className="p-1.5 text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 rounded"><RefreshCw className="w-4 h-4" /></button>
        </div>
      </div>

      <TimelineContent
        loading={loading}
        selectedProjectId={selectedProjectId}
        timeline={timeline}
        minDate={minDate}
        dayWidth={dayWidth}
        barWidth={barWidth}
        dateHeaders={dateHeaders}
        todayOffset={todayOffset}
        expandedTasks={expandedTasks}
        setExpandedTasks={setExpandedTasks}
        rootTasks={rootTasks}
        depMap={depMap}
        taskMap={taskMap}
        onStartEdit={startEdit}
        onDeleteTask={handleDeleteTask}
        onDeleteDependency={handleDeleteDependency}
      />

      {showForm && (
        <TaskFormModal
          editingTask={editingTask}
          form={form}
          setForm={setForm}
          onClose={closeTaskForm}
          onSubmit={editingTask ? handleUpdateTask : handleCreateTask}
        />
      )}

      {showDepForm && (
        <DepFormModal
          depForm={depForm}
          setDepForm={setDepForm}
          tasks={timeline.tasks}
          onClose={() => setShowDepForm(false)}
          onSubmit={handleCreateDependency}
        />
      )}
    </div>
  );
}
