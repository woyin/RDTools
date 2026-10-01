export interface ReportLinePoint {
  date: string;
  points: number;
  item_count?: number;
  unknown_story_points_count?: number;
}

export interface ScopeChangePoint {
  date: string;
  added_items: number;
  added_points: number;
  added_unknown_story_points_count: number;
  removed_items: number;
  removed_points: number;
  removed_unknown_story_points_count: number;
  estimate_adjustment_points: number;
  unknown_estimate_adjustment_count: number;
  net_scope_points: number;
}

export interface BurndownReport {
  ideal_line: ReportLinePoint[];
  actual_line: ReportLinePoint[];
  scope_change_line: ScopeChangePoint[];
  history_warning: string | null;
}

export interface BurnupReport {
  scope_line: ReportLinePoint[];
  completed_line: ReportLinePoint[];
  scope_change_line: ScopeChangePoint[];
  history_warning: string | null;
}

export interface VelocitySprint {
  sprint_id: string;
  sprint_name: string;
  planned_points: number | null;
  completed_points: number | null;
  unknown_story_points_count: number;
  history_available: boolean;
  history_warning: string | null;
}

export interface VelocityReport {
  sprints: VelocitySprint[];
  average_velocity: number | null;
  history_warning: string | null;
}

export interface CumulativeFlowPoint {
  date: string;
  todo: number;
  in_progress: number;
  done: number;
  todo_points: number;
  in_progress_points: number;
  done_points: number;
  item_count: number;
  unknown_story_points_count: number;
}

export interface CumulativeFlowReport {
  data_points: CumulativeFlowPoint[];
  history_warning: string | null;
}

export interface ChartLinePoint {
  date: string;
  ideal: number | null;
  actual: number | null;
}

export interface ChartAreaPoint {
  date: string;
  total: number | null;
  completed: number | null;
}

function mergeLines(first: ReportLinePoint[], second: ReportLinePoint[]) {
  const pointsByDate = new Map<string, { date: string; first: number | null; second: number | null }>();
  for (const point of first) {
    pointsByDate.set(point.date, { date: point.date, first: point.points, second: null });
  }
  for (const point of second) {
    const row = pointsByDate.get(point.date) ?? { date: point.date, first: null, second: null };
    row.second = point.points;
    pointsByDate.set(point.date, row);
  }
  return [...pointsByDate.values()]
    .sort((a, b) => a.date.localeCompare(b.date));
}

export function toBurndownChartData(report: BurndownReport): ChartLinePoint[] {
  return mergeLines(report.ideal_line, report.actual_line).map(({ date, first, second }) => ({
    date,
    ideal: first,
    actual: second,
  }));
}

export function toBurnupChartData(report: BurnupReport): ChartAreaPoint[] {
  return mergeLines(report.scope_line, report.completed_line).map(({ date, first, second }) => ({
    date,
    total: first,
    completed: second,
  }));
}
