export type AssessmentCategory = 'delivery' | 'quality' | 'process' | 'team' | 'innovation' | 'risk_control';

export type AssessmentStatus = 'draft' | 'in_progress' | 'completed' | 'cancelled';

export type PeriodType = 'monthly' | 'quarterly' | 'yearly';

export interface Project {
  id: string;
  name: string;
}

export interface User {
  id: string;
  username: string;
  full_name?: string;
}

export interface Dimension {
  id: string;
  name: string;
  category: AssessmentCategory;
  weight: number;
  sort_order: number;
  auto_score_rule?: string | null;
  max_score?: number;
}

export interface Template {
  id: string;
  name: string;
  description?: string;
  period_type: PeriodType;
  is_active: boolean;
  dimensions?: Dimension[];
}

export interface DimensionScore {
  id: string;
  dimension_id: string;
  dimension_name: string;
  dimension_category?: AssessmentCategory;
  weight?: number;
  max_score: number;
  auto_score?: number | null;
  manual_score?: number | null;
  score: number;
  evidence?: string;
  comment?: string;
}

export interface AssessmentRecord {
  id: string;
  template_id?: string;
  project_id?: string;
  pm_user_id?: string;
  pm_user_name?: string;
  project_name?: string;
  period_start?: string;
  period_end?: string;
  status: AssessmentStatus;
  level?: string;
  total_score?: number | null;
  dimension_scores?: DimensionScore[];
}

export interface RankingItem {
  pm_user_id: string;
  pm_user_name?: string;
  avg_score?: number | null;
  project_count: number;
  level?: string;
}

export interface DashboardData {
  status_counts?: Partial<Record<AssessmentStatus, number>>;
  level_distribution?: { level: string; count: number; avg_score?: number | null }[];
  recent_records?: AssessmentRecord[];
}

export interface NewRecord {
  template_id: string;
  project_id: string;
  pm_user_id: string;
  period_start: string;
  period_end: string;
}

export interface ManualScoreModalData {
  recordId: string;
  dimensionId: string;
  dimensionName: string;
  currentAutoScore?: number | null;
}

export const CATEGORY_LABELS: Record<AssessmentCategory, string> = {
  delivery: '交付能力',
  quality: '质量管控',
  process: '流程规范',
  team: '团队管理',
  innovation: '创新改进',
  risk_control: '风险管控',
};

export const CATEGORY_COLORS: Record<AssessmentCategory, string> = {
  delivery: 'bg-blue-100 text-blue-700',
  quality: 'bg-emerald-100 text-emerald-700',
  process: 'bg-purple-100 text-purple-700',
  team: 'bg-amber-100 text-amber-700',
  innovation: 'bg-pink-100 text-pink-700',
  risk_control: 'bg-red-100 text-red-700',
};

export const LEVEL_COLORS: Record<string, string> = {
  '卓越 (S)': 'bg-amber-100 text-amber-800 border-amber-300',
  '优秀 (A)': 'bg-emerald-100 text-emerald-800 border-emerald-300',
  '良好 (B)': 'bg-blue-100 text-blue-800 border-blue-300',
  '合格 (C)': 'bg-gray-100 text-gray-700 border-gray-300',
  '待改进 (D)': 'bg-red-100 text-red-800 border-red-300',
};

export const STATUS_LABELS: Record<AssessmentStatus, string> = {
  draft: '草稿',
  in_progress: '进行中',
  completed: '已完成',
  cancelled: '已取消',
};

export const STATUS_COLORS: Record<AssessmentStatus, string> = {
  draft: 'bg-gray-100 text-gray-700',
  in_progress: 'bg-blue-100 text-blue-700',
  completed: 'bg-emerald-100 text-emerald-700',
  cancelled: 'bg-red-100 text-red-700',
};
