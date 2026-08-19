export const defaultStats = {
  backlog_count: 0,
  in_progress_count: 0,
  done_count: 0,
  validation_pending_count: 0,
  validation_failure_count: 0,
  release_risk_count: 0,
};

export const severityColors = {
  critical: 'text-red-700 bg-red-50 border-red-200',
  high: 'text-orange-700 bg-orange-50 border-orange-200',
  medium: 'text-amber-700 bg-amber-50 border-amber-200',
  low: 'text-blue-700 bg-blue-50 border-blue-200',
};

export const statusBadge = {
  healthy: 'text-emerald-700 bg-emerald-50',
  warning: 'text-amber-700 bg-amber-50',
  critical: 'text-red-700 bg-red-50',
};

import { TrendingUp, Minus, TrendingDown, CheckCircle2, Zap, AlertTriangle } from 'lucide-react';

export const trendIcon = {
  improving: TrendingUp,
  stable: Minus,
  declining: TrendingDown,
};

export const STATUS_LABELS = { healthy: '健康', warning: '警告', critical: '危险' };
export const STATUS_ICONS = { healthy: CheckCircle2, warning: Zap, critical: AlertTriangle };
export const RISK_LEVEL_STYLE = {
  high: 'bg-red-100 text-red-700',
  medium: 'bg-amber-100 text-amber-700',
  low: 'bg-emerald-100 text-emerald-700',
};
export const RISK_LEVEL_LABELS = { high: '高风险', medium: '中风险', low: '低风险' };
export const TREND_STYLE = {
  worsening: 'bg-red-100 text-red-700',
  improving: 'bg-emerald-100 text-emerald-700',
  stable: 'bg-gray-100 text-gray-600',
};
export const TREND_LABELS = { worsening: '恶化中', improving: '改善中', stable: '稳定' };
export const TIME_LABELS = { immediate: '需立即处理', this_sprint: '本Sprint内', next_sprint: '下Sprint' };
export const SEVERITY_LABELS = { high: '高', medium: '中', low: '低' };
export const DIRECTION_BADGE_STYLE = {
  improving: 'bg-emerald-50 text-emerald-700',
  declining: 'bg-red-50 text-red-700',
  stable: 'bg-gray-50 text-gray-600',
};
export const DIRECTION_LABELS = { improving: '改善', declining: '恶化', stable: '稳定' };
export const DIRECTION_ICON_COLOR = { improving: 'text-emerald-600', declining: 'text-red-600', stable: 'text-gray-400' };
export const MOMENTUM_ICON_COLOR = { improving: 'text-emerald-600', declining: 'text-red-600', stable: 'text-gray-500' };
export const MAGNITUDE_LABELS = { significant: '显著', moderate: '中等' };
