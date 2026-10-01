export type TaskStatus = 'not_started' | 'in_progress' | 'completed' | 'on_hold' | 'cancelled';
export type TaskType = 'task' | 'milestone' | 'summary';
export type DepType = 'finish_to_start' | 'start_to_start' | 'finish_to_finish' | 'start_to_finish';

export interface GanttTask {
  id: string;
  title: string;
  description?: string;
  task_type: TaskType;
  status: TaskStatus;
  start_date?: string | null;
  end_date?: string | null;
  progress?: number;
  color?: string;
  parent_id?: string | null;
}

export interface GanttDependency {
  id: string;
  predecessor_id: string;
  successor_id: string;
  dep_type?: DepType;
  lag_days?: number;
  origin?: 'gantt' | 'work_item_link';
  blocker_done?: boolean | number | null;
}

export interface GanttTimeline {
  tasks: GanttTask[];
  dependencies: GanttDependency[];
}

export interface DateHeader {
  label: string;
  offset: number;
}

export interface TaskForm {
  title: string;
  description: string;
  task_type: TaskType;
  status: TaskStatus;
  start_date: string;
  end_date: string;
  progress: number;
  color: string;
  parent_id: string;
}

export interface DepForm {
  predecessor_id: string;
  successor_id: string;
  dep_type: DepType;
  lag_days: number;
}

export const TASK_COLORS: Record<TaskStatus, string> = {
  not_started: '#9ca3af',
  in_progress: '#3b82f6',
  completed: '#10b981',
  on_hold: '#f59e0b',
  cancelled: '#ef4444',
};

export const STATUS_LABELS: Record<TaskStatus, string> = {
  not_started: '未开始',
  in_progress: '进行中',
  completed: '已完成',
  on_hold: '暂停',
  cancelled: '已取消',
};

export const TYPE_LABELS: Record<TaskType, string> = { task: '任务', milestone: '里程碑', summary: '汇总' };
export const TYPE_ICONS: Record<TaskType, string> = { task: '📋', milestone: '🏁', summary: '📦' };

export const EMPTY_TASK_FORM: TaskForm = {
  title: '', description: '', task_type: 'task', status: 'not_started',
  start_date: '', end_date: '', progress: 0, color: '', parent_id: '',
};

export const EMPTY_DEP_FORM: DepForm = { predecessor_id: '', successor_id: '', dep_type: 'finish_to_start', lag_days: 0 };
