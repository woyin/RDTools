import { ChevronDown, ChevronRight, Edit3, Trash2, X, ArrowRight } from 'lucide-react';
import { Calendar } from 'lucide-react';
import { daysBetween } from '../../utils/format';
import { TASK_COLORS, STATUS_LABELS, TYPE_ICONS, type DateHeader, type GanttDependency, type GanttTask } from './constants';

export function TimelineContent({
  loading, selectedProjectId, timeline, minDate, dayWidth, barWidth,
  dateHeaders, todayOffset, expandedTasks, setExpandedTasks, rootTasks,
  depMap, taskMap, onStartEdit, onDeleteTask, onDeleteDependency,
}: {
  loading: boolean;
  selectedProjectId: string;
  timeline: { tasks: GanttTask[]; dependencies: GanttDependency[] };
  minDate: Date | null;
  dayWidth: number;
  barWidth: number;
  dateHeaders: DateHeader[];
  todayOffset: number;
  expandedTasks: Set<string>;
  setExpandedTasks: (value: Set<string>) => void;
  rootTasks: GanttTask[];
  depMap: Record<string, GanttDependency[]>;
  taskMap: Record<string, GanttTask>;
  onStartEdit: (task: GanttTask) => void;
  onDeleteTask: (taskId: string) => void;
  onDeleteDependency: (depId: string) => void;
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

function toggleTask(expandedTasks: Set<string>, taskId: string, isExpanded: boolean, setExpandedTasks: (value: Set<string>) => void) {
  const next = new Set(expandedTasks);
  if (isExpanded) next.delete(taskId);
  else next.add(taskId);
  setExpandedTasks(next);
}

function TimelineHeader({ dateHeaders, barWidth, todayOffset }: {
  dateHeaders: DateHeader[];
  barWidth: number;
  todayOffset: number;
}) {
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

function DependencyLegend({ dependencies, taskMap, onDelete }: {
  dependencies: GanttDependency[];
  taskMap: Record<string, GanttTask>;
  onDelete: (depId: string) => void;
}) {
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
            {dep.origin === 'work_item_link' && <span className="text-indigo-600">事项阻塞</span>}
            <button onClick={() => onDelete(dep.id)} className="text-red-400 hover:text-red-600 ml-1"><X className="w-3 h-3" /></button>
          </span>
        ))}
      </div>
    </div>
  );
}

function TaskRow({ task, minDate, dayWidth, barWidth, onStartEdit, onDelete, hasChildren = false, isExpanded = false, onToggle, isChild = false, dependencies, taskMap }: {
  task: GanttTask;
  minDate: Date | null;
  dayWidth: number;
  barWidth: number;
  onStartEdit: (task: GanttTask) => void;
  onDelete: (taskId: string) => void;
  hasChildren?: boolean;
  isExpanded?: boolean;
  onToggle?: () => void;
  isChild?: boolean;
  dependencies: GanttDependency[];
  taskMap: Record<string, GanttTask>;
}) {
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

function TaskLabel({ task, isChild, hasChildren, isExpanded, onToggle, onStartEdit, onDelete, dimmed }: {
  task: GanttTask;
  isChild?: boolean;
  hasChildren?: boolean;
  isExpanded?: boolean;
  onToggle?: () => void;
  onStartEdit: (task: GanttTask) => void;
  onDelete: (taskId: string) => void;
  dimmed?: boolean;
}) {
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

function TaskBar({ task, left, width, color, onStartEdit }: {
  task: GanttTask;
  left: number;
  width: number;
  color: string;
  onStartEdit: (task: GanttTask) => void;
}) {
  return (
    <div
      className="absolute h-6 rounded-md flex items-center px-2 text-xs text-white font-medium truncate cursor-pointer hover:ring-2 hover:ring-indigo-300 transition-shadow"
      style={{ left, width: Math.max(width, 8), backgroundColor: color }}
      onClick={() => onStartEdit(task)}
      title={`${task.start_date} ~ ${task.end_date} | ${STATUS_LABELS[task.status] || task.status}`}
    >
      {task.progress !== undefined && task.progress > 0 && (
        <div className="absolute left-0 top-0 bottom-0 bg-black/20 rounded-l-md" style={{ width: `${task.progress * 100}%` }} />
      )}
      {width > 50 ? task.title : ''}
    </div>
  );
}

function DependencyDot({ dep, x, taskMap }: {
  dep: GanttDependency;
  x: number;
  taskMap: Record<string, GanttTask>;
}) {
  const successorTitle = taskMap[dep.successor_id]?.title || '...';
  return (
    <div
      className="absolute w-2 h-2 bg-emerald-500 rounded-full"
      style={{ left: x, top: 14 }}
      title={`→ ${successorTitle}`}
    />
  );
}
