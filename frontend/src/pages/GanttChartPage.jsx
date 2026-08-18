import { useEffect, useState, useCallback } from 'react';
import {
  Calendar, ChevronDown, ChevronRight, Edit3, Filter,
  Link2, Milestone, Plus, RefreshCw, Search, Trash2,
  ZoomIn, ZoomOut, ArrowRight, X, CheckCircle2, Clock,
  AlertCircle, GripVertical, Save,
} from 'lucide-react';
import { projectsApi } from '../api/client';
import api from '../api/client';
import { daysBetween } from '../utils/format';

const TASK_COLORS = {
  not_started: '#9ca3af',
  in_progress: '#3b82f6',
  completed: '#10b981',
  on_hold: '#f59e0b',
  cancelled: '#ef4444',
};

const STATUS_LABELS = {
  not_started: '未开始',
  in_progress: '进行中',
  completed: '已完成',
  on_hold: '暂停',
  cancelled: '已取消',
};

const TYPE_LABELS = { task: '任务', milestone: '里程碑', summary: '汇总' };
const TYPE_ICONS = { task: '📋', milestone: '🏁', summary: '📦' };

const EMPTY_TASK_FORM = {
  title: '', description: '', task_type: 'task', status: 'not_started',
  start_date: '', end_date: '', progress: 0, color: '', parent_id: '',
};

const EMPTY_DEP_FORM = { predecessor_id: '', successor_id: '', dep_type: 'finish_to_start', lag_days: 0 };

function computeBounds(tasks) {
  const dated = tasks.filter((t) => t.start_date && t.end_date);
  if (!dated.length) return { minDate: null, totalDays: 30 };
  const starts = dated.map((t) => new Date(t.start_date));
  const ends = dated.map((t) => new Date(t.end_date));
  const min = new Date(Math.min(...starts));
  const max = new Date(Math.max(...ends));
  min.setDate(min.getDate() - 2);
  max.setDate(max.getDate() + 2);
  return { minDate: min, totalDays: daysBetween(min, max) };
}

function buildDateHeaders(minDate, totalDays, dayWidth) {
  if (!minDate || totalDays <= 0) return [];
  const step = Math.max(1, Math.floor(totalDays / 10));
  const headers = [];
  for (let i = 0; i <= totalDays; i += step) {
    const d = new Date(minDate);
    d.setDate(d.getDate() + i);
    headers.push({ label: `${d.getMonth() + 1}/${d.getDate()}`, offset: i * dayWidth });
  }
  return headers;
}

function toggleTask(expandedTasks, taskId, isExpanded, setExpandedTasks) {
  const next = new Set(expandedTasks);
  if (isExpanded) next.delete(taskId);
  else next.add(taskId);
  setExpandedTasks(next);
}

export default function GanttChartPage() {
  const [projects, setProjects] = useState([]);
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [timeline, setTimeline] = useState({ tasks: [], dependencies: [] });
  const [loading, setLoading] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [showForm, setShowForm] = useState(false);
  const [editingTask, setEditingTask] = useState(null);
  const [showDepForm, setShowDepForm] = useState(false);
  const [expandedTasks, setExpandedTasks] = useState(new Set());
  const [form, setForm] = useState(EMPTY_TASK_FORM);
  const [depForm, setDepForm] = useState(EMPTY_DEP_FORM);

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
      const data = { ...form, project_id: selectedProjectId };
      if (!data.parent_id) delete data.parent_id;
      if (!data.start_date) delete data.start_date;
      if (!data.end_date) delete data.end_date;
      await api.post('/gantt/tasks', data);
      setShowForm(false);
      setForm(EMPTY_TASK_FORM);
      loadTimeline();
    } catch (err) { alert('创建失败: ' + (err.response?.data?.detail || err.message)); }
  };

  const handleUpdateTask = async () => {
    if (!editingTask) return;
    try {
      await api.put(`/gantt/tasks/${editingTask.id}`, form);
      setEditingTask(null);
      setForm(EMPTY_TASK_FORM);
      loadTimeline();
    } catch (err) { alert('更新失败: ' + err.message); }
  };

  const handleDeleteTask = async (taskId) => {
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
    } catch (err) { alert('创建依赖失败: ' + (err.response?.data?.detail || err.message)); }
  };

  const handleDeleteDependency = async (depId) => {
    try { await api.delete(`/gantt/dependencies/${depId}`); loadTimeline(); } catch { /* empty */ }
  };

  const startEdit = (task) => {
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

  const depMap = {};
  timeline.dependencies.forEach((d) => {
    depMap[d.predecessor_id] = depMap[d.predecessor_id] || [];
    depMap[d.predecessor_id].push(d);
  });

  const taskMap = {};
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

function TimelineContent({
  loading, selectedProjectId, timeline, minDate, dayWidth, barWidth,
  dateHeaders, todayOffset, expandedTasks, setExpandedTasks, rootTasks,
  depMap, taskMap, onStartEdit, onDeleteTask, onDeleteDependency,
}) {
  if (loading) return <div className="text-center py-12 text-gray-500">加载中...</div>;
  if (!selectedProjectId) return <div className="text-center py-12 text-gray-500">请选择项目查看甘特图</div>;
  if (timeline.tasks.length === 0) {
    return (
      <div className="text-center py-12 text-gray-500">
        <Calendar className="w-12 h-12 mx-auto mb-3 opacity-40" />
        <p>暂无任务</p>
        <p className="text-sm mt-1">点击"新建任务"开始规划项目时间线</p>
      </div>
    );
  }

  return (
    <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
      <TimelineHeader dateHeaders={dateHeaders} barWidth={barWidth} todayOffset={todayOffset} />
      <div className="divide-y divide-gray-100 dark:divide-gray-700">
        {rootTasks.map((task) => {
          const children = timeline.tasks.filter((t) => t.parent_id === task.id);
          const isExpanded = expandedTasks.has(task.id);
          return (
            <div key={task.id}>
              <TaskRow
                task={task}
                minDate={minDate}
                dayWidth={dayWidth}
                barWidth={barWidth}
                onStartEdit={onStartEdit}
                onDelete={onDeleteTask}
                hasChildren={children.length > 0}
                isExpanded={isExpanded}
                onToggle={() => toggleTask(expandedTasks, task.id, isExpanded, setExpandedTasks)}
                dependencies={depMap[task.id] || []}
                taskMap={taskMap}
              />
              {isExpanded && children.map((child) => (
                <TaskRow
                  key={child.id}
                  task={child}
                  minDate={minDate}
                  dayWidth={dayWidth}
                  barWidth={barWidth}
                  onStartEdit={onStartEdit}
                  onDelete={onDeleteTask}
                  isChild
                  dependencies={depMap[child.id] || []}
                  taskMap={taskMap}
                />
              ))}
            </div>
          );
        })}
      </div>
      <DependencyLegend dependencies={timeline.dependencies} taskMap={taskMap} onDelete={onDeleteDependency} />
    </div>
  );
}

function TimelineHeader({ dateHeaders, barWidth, todayOffset }) {
  return (
    <div className="flex border-b border-gray-200 dark:border-gray-700">
      <div className="w-56 shrink-0 px-4 py-2 text-sm font-medium text-gray-600 dark:text-gray-300 border-r border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-900">任务名称</div>
      <div className="flex-1 relative h-8 bg-gray-50 dark:bg-gray-900 overflow-hidden" style={{ minWidth: barWidth }}>
        {dateHeaders.map((h, i) => (
          <span key={i} className="absolute top-1 text-xs text-gray-400 -translate-x-1/2" style={{ left: h.offset }}>{h.label}</span>
        ))}
        {todayOffset > 0 && todayOffset < barWidth && (
          <div className="absolute top-0 bottom-0 w-0.5 bg-red-400 z-10" style={{ left: todayOffset }}>
            <div className="absolute -top-0.5 -left-1.5 w-3 h-3 bg-red-500 rounded-full" />
          </div>
        )}
      </div>
    </div>
  );
}

function DependencyLegend({ dependencies, taskMap, onDelete }) {
  if (dependencies.length === 0) return null;
  return (
    <div className="px-4 py-2 border-t border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-900">
      <span className="text-xs font-medium text-gray-500">依赖关系 ({dependencies.length})</span>
      <div className="flex flex-wrap gap-2 mt-1">
        {dependencies.map((dep) => (
          <span key={dep.id} className="inline-flex items-center gap-1 text-xs text-gray-500 bg-white dark:bg-gray-800 px-2 py-0.5 rounded border border-gray-200 dark:border-gray-700">
            {taskMap[dep.predecessor_id]?.title?.substring(0, 10) || '...'}
            <ArrowRight className="w-3 h-3" />
            {taskMap[dep.successor_id]?.title?.substring(0, 10) || '...'}
            <button onClick={() => onDelete(dep.id)} className="text-red-400 hover:text-red-600 ml-1"><X className="w-3 h-3" /></button>
          </span>
        ))}
      </div>
    </div>
  );
}

function TaskFormModal({ editingTask, form, setForm, onClose, onSubmit }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
      <div className="bg-white dark:bg-gray-800 rounded-2xl max-w-lg w-full shadow-xl p-6" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-5">
          <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">{editingTask ? '编辑任务' : '新建任务'}</h2>
          <button onClick={onClose} className="p-1.5 text-gray-400 hover:text-gray-600 rounded"><X className="w-5 h-5" /></button>
        </div>
        <div className="space-y-3">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">任务名称 *</label>
            <input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">类型</label>
              <select value={form.task_type} onChange={(e) => setForm({ ...form, task_type: e.target.value })} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200">
                <option value="task">任务</option>
                <option value="milestone">里程碑</option>
                <option value="summary">汇总</option>
              </select>
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">状态</label>
              <select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200">
                {Object.entries(STATUS_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">开始日期</label>
              <input type="date" value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value })} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">结束日期</label>
              <input type="date" value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" />
            </div>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">进度 ({Math.round(form.progress * 100)}%)</label>
            <input type="range" min="0" max="1" step="0.05" value={form.progress} onChange={(e) => setForm({ ...form, progress: parseFloat(e.target.value) })} className="w-full" />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">颜色</label>
            <input type="color" value={form.color || '#3b82f6'} onChange={(e) => setForm({ ...form, color: e.target.value })} className="w-8 h-8 rounded cursor-pointer" />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">描述</label>
            <textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} rows={2} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" />
          </div>
        </div>
        <div className="flex justify-end gap-3 mt-5">
          <button onClick={onClose} className="px-4 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg">取消</button>
          <button onClick={onSubmit} className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">{editingTask ? '更新' : '创建'}</button>
        </div>
      </div>
    </div>
  );
}

function DepFormModal({ depForm, setDepForm, tasks, onClose, onSubmit }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
      <div className="bg-white dark:bg-gray-800 rounded-2xl max-w-md w-full shadow-xl p-6" onClick={(e) => e.stopPropagation()}>
        <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100 mb-4">添加依赖关系</h2>
        <div className="space-y-3">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">前置任务</label>
            <select value={depForm.predecessor_id} onChange={(e) => setDepForm({ ...depForm, predecessor_id: e.target.value })} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200">
              <option value="">选择前置任务</option>
              {tasks.map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">后续任务</label>
            <select value={depForm.successor_id} onChange={(e) => setDepForm({ ...depForm, successor_id: e.target.value })} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200">
              <option value="">选择后续任务</option>
              {tasks.map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">依赖类型</label>
            <select value={depForm.dep_type} onChange={(e) => setDepForm({ ...depForm, dep_type: e.target.value })} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200">
              <option value="finish_to_start">完成→开始 (FS)</option>
              <option value="start_to_start">开始→开始 (SS)</option>
              <option value="finish_to_finish">完成→完成 (FF)</option>
              <option value="start_to_finish">开始→完成 (SF)</option>
            </select>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">延迟天数</label>
            <input type="number" min="0" value={depForm.lag_days} onChange={(e) => setDepForm({ ...depForm, lag_days: parseInt(e.target.value) || 0 })} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" />
          </div>
        </div>
        <div className="flex justify-end gap-3 mt-5">
          <button onClick={onClose} className="px-4 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg">取消</button>
          <button onClick={onSubmit} className="px-4 py-2 text-sm bg-emerald-600 text-white rounded-lg hover:bg-emerald-700">创建</button>
        </div>
      </div>
    </div>
  );
}

function TaskRow({ task, minDate, dayWidth, barWidth, onStartEdit, onDelete, hasChildren, isExpanded, onToggle, isChild, dependencies, taskMap }) {
  if (!minDate || !task.start_date || !task.end_date) {
    return (
      <div className="flex">
        <TaskLabel
          task={task}
          isChild={isChild}
          hasChildren={hasChildren}
          isExpanded={isExpanded}
          onToggle={onToggle}
          onStartEdit={onStartEdit}
          onDelete={onDelete}
          dimmed
        />
        <div className="flex-1 h-10 flex items-center px-2 text-xs text-gray-400" style={{ minWidth: barWidth }}>未设置日期</div>
      </div>
    );
  }

  const offsetDays = daysBetween(minDate, task.start_date);
  const durationDays = Math.max(daysBetween(task.start_date, task.end_date), 1);
  const left = offsetDays * dayWidth;
  const width = durationDays * dayWidth;
  const color = task.color || TASK_COLORS[task.status] || '#9ca3af';

  return (
    <div className="flex group hover:bg-gray-50 dark:hover:bg-gray-750">
      <TaskLabel
        task={task}
        isChild={isChild}
        hasChildren={hasChildren}
        isExpanded={isExpanded}
        onToggle={onToggle}
        onStartEdit={onStartEdit}
        onDelete={onDelete}
      />
      <div className="flex-1 relative h-10 flex items-center" style={{ minWidth: barWidth }}>
        <TaskBar task={task} left={left} width={width} color={color} onStartEdit={onStartEdit} />
        {dependencies.map((dep) => (
          <DependencyDot key={dep.id} dep={dep} x={left + width - 1} taskMap={taskMap} />
        ))}
      </div>
    </div>
  );
}

function TaskLabel({ task, isChild, hasChildren, isExpanded, onToggle, onStartEdit, onDelete, dimmed }) {
  const icon = TYPE_ICONS[task.task_type] || '📋';
  const toggleButton = hasChildren
    ? (
      <button onClick={onToggle} className="text-gray-400">
        {isExpanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
      </button>
    )
    : (dimmed || isChild ? null : <span className="w-3.5" />);
  const actionClass = dimmed
    ? 'ml-auto flex gap-1'
    : 'ml-auto flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity';

  return (
    <div className={`w-56 shrink-0 px-4 py-2 text-sm text-gray-700 dark:text-gray-300 border-r border-gray-200 dark:border-gray-700 flex items-center gap-2 ${isChild ? 'pl-8' : ''}`}>
      {toggleButton}
      <span className={dimmed ? undefined : 'truncate'}>{icon} {task.title}</span>
      <div className={actionClass}>
        <button onClick={() => onStartEdit(task)} className="p-0.5 text-gray-400 hover:text-indigo-600"><Edit3 className="w-3 h-3" /></button>
        <button onClick={() => onDelete(task.id)} className="p-0.5 text-gray-400 hover:text-red-600"><Trash2 className="w-3 h-3" /></button>
      </div>
    </div>
  );
}

function TaskBar({ task, left, width, color, onStartEdit }) {
  return (
    <div
      className="absolute h-6 rounded-md flex items-center px-2 text-xs text-white font-medium truncate cursor-pointer hover:ring-2 hover:ring-indigo-300 transition-shadow"
      style={{ left, width: Math.max(width, 8), backgroundColor: color }}
      onClick={() => onStartEdit(task)}
      title={`${task.start_date} ~ ${task.end_date} | ${STATUS_LABELS[task.status] || task.status}`}
    >
      {task.progress > 0 && (
        <div className="absolute left-0 top-0 bottom-0 bg-black/20 rounded-l-md" style={{ width: `${task.progress * 100}%` }} />
      )}
      {width > 50 ? task.title : ''}
    </div>
  );
}

function DependencyDot({ dep, x, taskMap }) {
  const successorTitle = taskMap[dep.successor_id]?.title || '...';
  return (
    <div
      className="absolute w-2 h-2 bg-emerald-500 rounded-full"
      style={{ left: x, top: 14 }}
      title={`→ ${successorTitle}`}
    />
  );
}
