import { TrendingUp, Minus, TrendingDown, CheckCircle2, Zap, AlertTriangle, type LucideIcon } from 'lucide-react';

export interface DeliveryStats {
  backlog_count: number;
  in_progress_count: number;
  done_count: number;
  validation_pending_count: number;
  validation_failure_count: number;
  release_risk_count: number;
}

export type Direction = 'improving' | 'declining' | 'stable';
export type RiskTrend = 'worsening' | 'stable' | 'improving';
export type RiskTimeSensitivity = 'immediate' | 'this_sprint' | 'next_sprint' | 'monitoring';
export type Magnitude = 'significant' | 'moderate' | 'slight';
export type HealthStatus = 'healthy' | 'warning' | 'critical';

export interface HealthDimension {
  name: string;
  score: number;
  status: HealthStatus;
  factors?: string[];
}

export interface HealthScoreResult {
  overall_score?: number | null;
  recommendation?: string;
  dimensions?: HealthDimension[];
  top_concerns?: string[];
  top_strengths?: string[];
}

export interface RiskItemData {
  title: string;
  severity: 'critical' | 'high' | 'medium' | 'low';
  trend: RiskTrend;
  time_sensitivity: RiskTimeSensitivity;
  description: string;
  evidence?: string[];
  suggested_action?: string;
}

export interface RiskScanResult {
  overall_risk_level: 'high' | 'medium' | 'low';
  risk_count?: number;
  critical_count: number;
  risks?: RiskItemData[];
}

export interface InsightItemData {
  severity: 'high' | 'medium' | 'low';
  category: string;
  title: string;
  description: string;
  correlation?: string;
  recommended_action?: string;
}

export interface CrossDomainInsightResult {
  summary?: string;
  insights?: InsightItemData[];
}

export interface TrendItemData {
  metric: string;
  direction: Direction;
  magnitude: Magnitude;
  data_points?: string;
  root_cause_hypothesis?: string;
  recommendation?: string;
}

export interface TrendAnalysisResult {
  summary?: string;
  overall_momentum: Direction;
  trends?: TrendItemData[];
}

export const defaultStats: DeliveryStats = {
  backlog_count: 0,
  in_progress_count: 0,
  done_count: 0,
  validation_pending_count: 0,
  validation_failure_count: 0,
  release_risk_count: 0,
};

export const severityColors: Record<string, string> = {
  critical: 'text-red-700 bg-red-50 border-red-200',
  high: 'text-orange-700 bg-orange-50 border-orange-200',
  medium: 'text-amber-700 bg-amber-50 border-amber-200',
  low: 'text-blue-700 bg-blue-50 border-blue-200',
};

export const statusBadge: Record<HealthStatus, string> = {
  healthy: 'text-emerald-700 bg-emerald-50',
  warning: 'text-amber-700 bg-amber-50',
  critical: 'text-red-700 bg-red-50',
};

export const trendIcon: Record<Direction, LucideIcon> = {
  improving: TrendingUp,
  stable: Minus,
  declining: TrendingDown,
};

export const STATUS_LABELS: Record<HealthStatus, string> = { healthy: '健康', warning: '警告', critical: '危险' };
export const STATUS_ICONS: Record<HealthStatus, LucideIcon> = { healthy: CheckCircle2, warning: Zap, critical: AlertTriangle };
export const RISK_LEVEL_STYLE: Record<string, string> = {
  high: 'bg-red-100 text-red-700',
  medium: 'bg-amber-100 text-amber-700',
  low: 'bg-emerald-100 text-emerald-700',
};
export const RISK_LEVEL_LABELS: Record<string, string> = { high: '高风险', medium: '中风险', low: '低风险' };
export const TREND_STYLE: Record<RiskTrend, string> = {
  worsening: 'bg-red-100 text-red-700',
  improving: 'bg-emerald-100 text-emerald-700',
  stable: 'bg-gray-100 text-gray-600',
};
export const TREND_LABELS: Record<RiskTrend, string> = { worsening: '恶化中', improving: '改善中', stable: '稳定' };
export const TIME_LABELS: Record<RiskTimeSensitivity, string> = { immediate: '需立即处理', this_sprint: '本Sprint内', next_sprint: '下Sprint', monitoring: '持续观察' };
export const SEVERITY_LABELS: Record<string, string> = { high: '高', medium: '中', low: '低' };
export const DIRECTION_BADGE_STYLE: Record<Direction, string> = {
  improving: 'bg-emerald-50 text-emerald-700',
  declining: 'bg-red-50 text-red-700',
  stable: 'bg-gray-50 text-gray-600',
};
export const DIRECTION_LABELS: Record<Direction, string> = { improving: '改善', declining: '恶化', stable: '稳定' };
export const DIRECTION_ICON_COLOR: Record<Direction, string> = { improving: 'text-emerald-600', declining: 'text-red-600', stable: 'text-gray-400' };
export const MOMENTUM_ICON_COLOR: Record<Direction, string> = { improving: 'text-emerald-600', declining: 'text-red-600', stable: 'text-gray-500' };
export const MAGNITUDE_LABELS: Record<string, string> = { significant: '显著', moderate: '中等' };
