export const TASK_COLORS = {
  not_started: '#9ca3af',
  in_progress: '#3b82f6',
  completed: '#10b981',
  on_hold: '#f59e0b',
  cancelled: '#ef4444',
};

export const STATUS_LABELS = {
  not_started: '未开始',
  in_progress: '进行中',
  completed: '已完成',
  on_hold: '暂停',
  cancelled: '已取消',
};

export const TYPE_LABELS = { task: '任务', milestone: '里程碑', summary: '汇总' };
export const TYPE_ICONS = { task: '📋', milestone: '🏁', summary: '📦' };

export const EMPTY_TASK_FORM = {
  title: '', description: '', task_type: 'task', status: 'not_started',
  start_date: '', end_date: '', progress: 0, color: '', parent_id: '',
};

export const EMPTY_DEP_FORM = { predecessor_id: '', successor_id: '', dep_type: 'finish_to_start', lag_days: 0 };
