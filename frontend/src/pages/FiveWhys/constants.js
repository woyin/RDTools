export const CATEGORY_LABELS = {
  human: '人为因素', process: '流程问题', technology: '技术问题',
  resource: '资源不足', communication: '沟通问题', environment: '环境问题', other: '其他',
};
export const CATEGORY_COLORS = {
  human: 'bg-amber-100 text-amber-700', process: 'bg-blue-100 text-blue-700',
  technology: 'bg-purple-100 text-purple-700', resource: 'bg-orange-100 text-orange-700',
  communication: 'bg-pink-100 text-pink-700', environment: 'bg-teal-100 text-teal-700',
  other: 'bg-gray-100 text-gray-600',
};
export const STATUS_LABELS = { draft: '草稿', in_progress: '进行中', completed: '已完成', verified: '已验证' };
export const STATUS_COLORS = { draft: 'bg-gray-100 text-gray-700', in_progress: 'bg-blue-100 text-blue-700', completed: 'bg-emerald-100 text-emerald-700', verified: 'bg-indigo-100 text-indigo-700' };
export const WHY_COLORS = ['#3b82f6', '#8b5cf6', '#ec4899', '#f59e0b', '#ef4444', '#6366f1'];

export const EMPTY_CREATE_FORM = { title: '', problem_statement: '', description: '', occurrence_context: '' };
export const EMPTY_ACTION_FORM = { title: '', description: '', priority: 'medium', due_date: '' };
