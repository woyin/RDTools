export type WhyCategory =
  | 'human' | 'process' | 'technology' | 'resource' | 'communication' | 'environment' | 'other';

export type AnalysisStatus = 'draft' | 'in_progress' | 'completed' | 'verified';

export type ActionPriority = 'high' | 'medium' | 'low';

export interface WhyStep {
  id: string | number;
  level: number;
  question: string;
  answer?: string;
  evidence?: string;
  is_root_cause: boolean;
  ai_suggested?: boolean;
}

export interface CorrectiveAction {
  id: string | number;
  title: string;
  description?: string;
  priority: ActionPriority;
  status: 'pending' | 'done';
  due_date?: string;
  target_why_level?: number;
}

export interface FiveWhysAnalysis {
  id: string | number;
  project_id?: string | number;
  title: string;
  problem_statement: string;
  occurrence_context?: string;
  description?: string;
  status: AnalysisStatus;
  root_cause_summary?: string;
  root_cause_category?: WhyCategory;
  why_chain?: WhyStep[];
  actions?: CorrectiveAction[];
}

export interface FiveWhysSummary {
  total_analyses: number;
  by_status?: Partial<Record<AnalysisStatus, number>>;
  open_actions?: number;
}

export interface CreateForm {
  title: string;
  problem_statement: string;
  description: string;
  occurrence_context: string;
}

export interface ActionForm {
  title: string;
  description: string;
  priority: ActionPriority;
  due_date: string;
}

export const CATEGORY_LABELS: Record<WhyCategory, string> = {
  human: '人为因素', process: '流程问题', technology: '技术问题',
  resource: '资源不足', communication: '沟通问题', environment: '环境问题', other: '其他',
};
export const CATEGORY_COLORS: Record<WhyCategory, string> = {
  human: 'bg-amber-100 text-amber-700', process: 'bg-blue-100 text-blue-700',
  technology: 'bg-purple-100 text-purple-700', resource: 'bg-orange-100 text-orange-700',
  communication: 'bg-pink-100 text-pink-700', environment: 'bg-teal-100 text-teal-700',
  other: 'bg-gray-100 text-gray-600',
};
export const STATUS_LABELS: Record<AnalysisStatus, string> = { draft: '草稿', in_progress: '进行中', completed: '已完成', verified: '已验证' };
export const STATUS_COLORS: Record<AnalysisStatus, string> = { draft: 'bg-gray-100 text-gray-700', in_progress: 'bg-blue-100 text-blue-700', completed: 'bg-emerald-100 text-emerald-700', verified: 'bg-indigo-100 text-indigo-700' };
export const WHY_COLORS = ['#3b82f6', '#8b5cf6', '#ec4899', '#f59e0b', '#ef4444', '#6366f1'];

export const EMPTY_CREATE_FORM: CreateForm = { title: '', problem_statement: '', description: '', occurrence_context: '' };
export const EMPTY_ACTION_FORM: ActionForm = { title: '', description: '', priority: 'medium', due_date: '' };
