import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, RefreshCw, Users, LayoutGrid } from 'lucide-react';
import api from '../api/client';
import { describeApiError } from '../lib/apiError';
import EmptyState from './EmptyState';

type PortfolioProjectSummary = {
  project_id: string;
  name: string;
  key: string;
  portfolio_id: string | null;
  wip_total: number;
  wip_in_progress: number;
  wip_over_limit_count: number;
  active_risk_count: number;
  high_risk_count: number;
  gate_blocked_count: number;
  merged_pr_count: number;
  pending_review_backlog: number;
};

type PortfolioTeamSummary = {
  team_id: string;
  name: string;
  key: string;
  portfolio_id: string | null;
  project_ids: string[];
  wip_total: number;
  wip_over_limit_count: number;
  active_risk_count: number;
  gate_blocked_count: number;
};

type PortfolioWIPBottleneck = {
  scope: string;
  project_id: string | null;
  project_name: string | null;
  team_id: string | null;
  team_name: string | null;
  status: string;
  count: number;
  wip_limit: number | null;
  over_limit: boolean;
  over_by: number;
  limit_source: string;
};

type PortfolioRiskItem = {
  id: string;
  project_id: string;
  project_name: string;
  risk_type: string;
  severity: string;
  title: string;
  status: string;
  suggested_action: string;
  created_at: string;
};

type PortfolioGateBlock = {
  id: string;
  project_id: string;
  project_name: string;
  work_item_id: string;
  gate_type: string;
  outcome: string;
  target_status: string;
  missing_clauses: unknown;
  reason: string;
  created_at: string;
};

type PortfolioPilotBenefit = {
  project_id: string;
  project_name: string;
  merged_pr_count: number;
  ai_assisted_pr_count: number;
  ai_assisted_merged_pr_count: number;
  pending_review_backlog: number;
  total_lines_changed: number;
  total_rework_lines_14d: number;
  rework_rate_14d_pct: number;
  review_lead_time_median_hours: number;
  review_lead_time_p90_hours: number;
  ai_assisted_adoption_pct: number;
};

type PortfolioRisksSummary = {
  visible_project_count: number;
  visible_team_count: number;
  wip_total: number;
  wip_over_limit_count: number;
  wip_bottleneck_count: number;
  active_risk_count: number;
  critical_risk_count: number;
  high_risk_count: number;
  gate_blocked_count: number;
  dod_blocked_count: number;
  spec_gate_blocked_count: number;
  gate_waived_count: number;
  merged_pr_count: number;
  ai_assisted_pr_count: number;
  ai_assisted_merged_pr_count: number;
  pending_review_backlog: number;
  total_lines_changed: number;
  total_rework_lines_14d: number;
  rework_rate_14d_pct: number;
  review_lead_time_median_hours: number;
  review_lead_time_p90_hours: number;
};

type PortfolioRisksReport = {
  generated_at: string;
  window_days: number;
  projects: PortfolioProjectSummary[];
  teams: PortfolioTeamSummary[];
  wip_bottlenecks: PortfolioWIPBottleneck[];
  risks: PortfolioRiskItem[];
  gate_blocks: PortfolioGateBlock[];
  pilot_benefits: PortfolioPilotBenefit[];
  summary: PortfolioRisksSummary;
};

const EMPTY_SUMMARY: PortfolioRisksSummary = {
  visible_project_count: 0,
  visible_team_count: 0,
  wip_total: 0,
  wip_over_limit_count: 0,
  wip_bottleneck_count: 0,
  active_risk_count: 0,
  critical_risk_count: 0,
  high_risk_count: 0,
  gate_blocked_count: 0,
  dod_blocked_count: 0,
  spec_gate_blocked_count: 0,
  gate_waived_count: 0,
  merged_pr_count: 0,
  ai_assisted_pr_count: 0,
  ai_assisted_merged_pr_count: 0,
  pending_review_backlog: 0,
  total_lines_changed: 0,
  total_rework_lines_14d: 0,
  rework_rate_14d_pct: 0,
  review_lead_time_median_hours: 0,
  review_lead_time_p90_hours: 0,
};

function normalizeReport(raw: unknown): PortfolioRisksReport {
  const data = (raw ?? {}) as Partial<PortfolioRisksReport>;
  return {
    generated_at: typeof data.generated_at === 'string' ? data.generated_at : '',
    window_days: typeof data.window_days === 'number' ? data.window_days : 30,
    projects: Array.isArray(data.projects) ? data.projects : [],
    teams: Array.isArray(data.teams) ? data.teams : [],
    wip_bottlenecks: Array.isArray(data.wip_bottlenecks) ? data.wip_bottlenecks : [],
    risks: Array.isArray(data.risks) ? data.risks : [],
    gate_blocks: Array.isArray(data.gate_blocks) ? data.gate_blocks : [],
    pilot_benefits: Array.isArray(data.pilot_benefits) ? data.pilot_benefits : [],
    summary: { ...EMPTY_SUMMARY, ...(data.summary ?? {}) },
  };
}

const STATUS_LABELS: Record<string, string> = {
  needs_triage: '待分诊',
  needs_review: '待评审',
  ready_for_planning: '待规划',
  in_progress: '进行中',
  needs_validation: '待验证',
  todo: '待办',
  review: '评审中',
  testing: '测试中',
  blocked: '已阻塞',
};

const SEVERITY_LABELS: Record<string, string> = {
  critical: '严重',
  high: '高',
  medium: '中',
  low: '低',
};

const LIMIT_SOURCE_LABELS: Record<string, string> = {
  kanban: '看板列限制',
  default: '默认阈值',
  none: '未设限',
};

const GATE_TYPE_LABELS: Record<string, string> = {
  dod_gate: 'DoD 门禁',
  spec_gate: '规格门禁',
};

function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status ?? '未知';
}

function severityLabel(severity: string): string {
  return SEVERITY_LABELS[severity] ?? severity ?? '未知';
}

function severityClass(severity: string): string {
  switch (severity) {
    case 'critical':
      return 'bg-red-100 text-red-700 border-red-200';
    case 'high':
      return 'bg-orange-100 text-orange-700 border-orange-200';
    case 'medium':
      return 'bg-amber-100 text-amber-700 border-amber-200';
    default:
      return 'bg-gray-100 text-gray-600 border-gray-200';
  }
}

function formatHours(value: number): string {
  if (!Number.isFinite(value) || value < 0) return '—';
  const rounded = Math.round(value * 10) / 10;
  return `${rounded} 小时`;
}

function formatPercent(value: number, denominator: number): string {
  if (!Number.isFinite(value) || denominator <= 0) return '—';
  const rounded = Math.round(value * 10) / 10;
  return `${rounded}%`;
}

function formatDateTime(value: string): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

function parseMissingClauses(raw: unknown): string[] {
  if (Array.isArray(raw)) {
    return raw.map((item) => (typeof item === 'string' ? item : JSON.stringify(item))).filter(Boolean);
  }
  if (typeof raw === 'string' && raw.trim() !== '') {
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        return parsed.map((item) => (typeof item === 'string' ? item : JSON.stringify(item))).filter(Boolean);
      }
    } catch {
      return [raw];
    }
  }
  return [];
}

function isCanceledError(error: unknown): boolean {
  const value = error as { code?: string; name?: string } | null;
  return value?.code === 'ERR_CANCELED' || value?.name === 'CanceledError' || value?.name === 'AbortError';
}

const WINDOW_OPTIONS = [
  { value: 7, label: '近 7 天' },
  { value: 30, label: '近 30 天' },
  { value: 90, label: '近 90 天' },
];

function SummaryCards({ summary, hasMergedPRs }: { summary: PortfolioRisksSummary; hasMergedPRs: boolean }) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4">
      <div className="p-4 bg-white dark:bg-gray-800 rounded-xl border" data-testid="summary-visible">
        <div className="text-xs text-gray-500">可见范围</div>
        <div className="text-2xl font-bold mt-1">{summary.visible_project_count} 项目 / {summary.visible_team_count} 团队</div>
        <div className="text-xs text-gray-500 mt-1">跨项目、跨团队汇总</div>
      </div>
      <div className="p-4 bg-white dark:bg-gray-800 rounded-xl border" data-testid="summary-wip">
        <div className="text-xs text-gray-500">在制 WIP 总量</div>
        <div className="text-2xl font-bold mt-1 text-blue-600">{summary.wip_total}</div>
        <div className="text-xs text-gray-500 mt-1">超限 {summary.wip_over_limit_count} 项 · 瓶颈 {summary.wip_bottleneck_count} 处</div>
      </div>
      <div className="p-4 bg-white dark:bg-gray-800 rounded-xl border" data-testid="summary-risks">
        <div className="text-xs text-gray-500">活跃风险</div>
        <div className="text-2xl font-bold mt-1 text-red-600">{summary.active_risk_count}</div>
        <div className="text-xs text-gray-500 mt-1">严重 {summary.critical_risk_count} · 高 {summary.high_risk_count}</div>
      </div>
      <div className="p-4 bg-white dark:bg-gray-800 rounded-xl border" data-testid="summary-gates">
        <div className="text-xs text-gray-500">门禁阻塞</div>
        <div className="text-2xl font-bold mt-1 text-amber-600">{summary.gate_blocked_count}</div>
        <div className="text-xs text-gray-500 mt-1">DoD {summary.dod_blocked_count} · 规格 {summary.spec_gate_blocked_count} · 豁免 {summary.gate_waived_count}</div>
      </div>
      <div className="p-4 bg-white dark:bg-gray-800 rounded-xl border" data-testid="summary-prs">
        <div className="text-xs text-gray-500">已合并 PR</div>
        <div className="text-2xl font-bold mt-1 text-emerald-600">{summary.merged_pr_count}</div>
        <div className="text-xs text-gray-500 mt-1">AI 辅助 PR {summary.ai_assisted_pr_count} · AI 辅助合并 {summary.ai_assisted_merged_pr_count}</div>
      </div>
      <div className="p-4 bg-white dark:bg-gray-800 rounded-xl border" data-testid="summary-pending">
        <div className="text-xs text-gray-500">待评审存量</div>
        <div className="text-2xl font-bold mt-1 text-amber-600">{summary.pending_review_backlog}</div>
        <div className="text-xs text-gray-500 mt-1">窗口内仍处于开启状态的 PR</div>
      </div>
      <div className="p-4 bg-white dark:bg-gray-800 rounded-xl border" data-testid="summary-rework">
        <div className="text-xs text-gray-500">返工率（14 天）</div>
        <div className="text-2xl font-bold mt-1">{formatPercent(summary.rework_rate_14d_pct, summary.total_lines_changed)}</div>
        <div className="text-xs text-gray-500 mt-1">返工 {summary.total_rework_lines_14d} / 变更 {summary.total_lines_changed} 行</div>
      </div>
      <div className="p-4 bg-white dark:bg-gray-800 rounded-xl border" data-testid="summary-lead">
        <div className="text-xs text-gray-500">评审前置时间（中位 / P90）</div>
        <div className="text-2xl font-bold mt-1">
          {hasMergedPRs
            ? `${formatHours(summary.review_lead_time_median_hours)} / ${formatHours(summary.review_lead_time_p90_hours)}`
            : '—'}
        </div>
        <div className="text-xs text-gray-500 mt-1">无合并 PR 样本时不展示时长</div>
      </div>
    </div>
  );
}

function RisksToolbar({
  days,
  onDaysChange,
  loading,
  onRefresh,
  generatedAt,
  windowDays,
}: {
  days: number;
  onDaysChange: (days: number) => void;
  loading: boolean;
  onRefresh: () => void;
  generatedAt?: string;
  windowDays?: number;
}) {
  return (
    <div className="bg-white dark:bg-gray-800 p-5 rounded-xl border">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <AlertTriangle className="w-5 h-5 text-amber-500" /> 跨项目组合风险总览
          </h2>
          <p className="text-sm text-gray-500 mt-1">
            仅汇总当前账号可见的项目与团队；窗口内无样本的比率显示为「—」，评审前置时间取各项目最大值作为保守信号。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-sm text-gray-600 dark:text-gray-300" htmlFor="portfolio-risks-window">统计窗口</label>
          <select
            id="portfolio-risks-window"
            value={days}
            onChange={(e) => onDaysChange(Number(e.target.value))}
            className="rounded-lg border px-3 py-2 text-sm bg-white dark:bg-gray-800"
          >
            {WINDOW_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border text-sm hover:bg-gray-50 disabled:opacity-60 dark:hover:bg-gray-700"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} /> {loading ? '刷新中…' : '刷新'}
          </button>
        </div>
      </div>
      {generatedAt && (
        <p className="text-xs text-gray-400 mt-3">
          数据生成时间：{formatDateTime(generatedAt)} · 统计窗口：{windowDays} 天
        </p>
      )}
    </div>
  );
}

export default function PortfolioRisks() {
  const [days, setDays] = useState(30);
  const [report, setReport] = useState<PortfolioRisksReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const requestRef = useRef(0);
  const controllerRef = useRef<AbortController | null>(null);

  const load = useCallback(async (windowDays: number, keepExisting = false) => {
    const requestId = ++requestRef.current;
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setLoading(true);
    setError(null);
    if (!keepExisting) setReport(null);
    try {
      const res = await api.get('/ai-governance/portfolio-risks', {
        params: { days: windowDays, limit: 100 },
        signal: controller.signal,
      });
      if (requestId !== requestRef.current) return;
      setReport(normalizeReport(res.data));
    } catch (err) {
      if (requestId !== requestRef.current || isCanceledError(err)) return;
      setReport(null);
      setError(describeApiError(err, '加载组合风险数据失败'));
    } finally {
      if (requestId === requestRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(days);
    return () => {
      requestRef.current += 1;
      controllerRef.current?.abort();
    };
  }, [days, load]);

  const projectNameById = useMemo(() => {
    const map = new Map<string, string>();
    report?.projects.forEach((project) => map.set(project.project_id, project.name));
    return map;
  }, [report]);

  const summary = report?.summary ?? EMPTY_SUMMARY;
  const isEmpty = report !== null && summary.visible_project_count === 0 && summary.visible_team_count === 0;
  const hasMergedPRs = summary.merged_pr_count > 0;

  return (
    <section className="space-y-5" data-testid="portfolio-risks">
      <RisksToolbar
        days={days}
        onDaysChange={setDays}
        loading={loading}
        onRefresh={() => load(days, true)}
        generatedAt={report?.generated_at}
        windowDays={report?.window_days}
      />

      {error && (
        <div role="alert" data-testid="portfolio-risks-error" className="p-4 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm flex flex-wrap items-center justify-between gap-3">
          <span>加载失败：{error}</span>
          <button type="button" onClick={() => load(days)} className="px-3 py-1.5 rounded-lg bg-red-600 text-white hover:bg-red-700">
            重试
          </button>
        </div>
      )}

      {loading && !report && (
        <div role="status" data-testid="portfolio-risks-loading" className="p-8 rounded-xl border bg-white dark:bg-gray-800 text-sm text-gray-500 text-center">
          正在加载跨项目组合风险数据…
        </div>
      )}

      {isEmpty && (
        <div className="rounded-xl border bg-white dark:bg-gray-800" data-testid="portfolio-risks-empty">
          <EmptyState
            icon={Users}
            title="暂无可查看的项目或团队"
            description="当前账号没有可见项目或团队，因此没有组合风险数据。请确认项目成员权限，或切换账号后重试。"
          />
        </div>
      )}

      {report && !isEmpty && (
        <>
          <SummaryCards summary={summary} hasMergedPRs={hasMergedPRs} />

          <div className="bg-white dark:bg-gray-800 p-5 rounded-xl border" data-testid="teams-section">
            <h3 className="text-sm font-semibold mb-3 flex items-center gap-2"><Users className="w-4 h-4" /> 跨项目团队汇总</h3>
            {report.teams.length === 0 ? (
              <p className="text-sm text-gray-500">当前账号暂无可见团队。</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-gray-500 border-b">
                      <th className="py-2 pr-4">团队</th>
                      <th className="py-2 pr-4">关联可见项目</th>
                      <th className="py-2 pr-4">在制 WIP</th>
                      <th className="py-2 pr-4">超限项</th>
                      <th className="py-2 pr-4">活跃风险</th>
                      <th className="py-2 pr-4">门禁阻塞</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.teams.map((team) => {
                      const projectNames = (team.project_ids ?? []).map((id) => projectNameById.get(id) ?? id);
                      return (
                        <tr key={team.team_id} className="border-b last:border-b-0" data-testid="team-row">
                          <td className="py-2 pr-4">
                            <div className="font-medium">{team.name}</div>
                            <div className="text-xs text-gray-500">{team.key}</div>
                          </td>
                          <td className="py-2 pr-4 text-gray-600 dark:text-gray-300">
                            {projectNames.length > 0 ? projectNames.join('、') : '未关联可见项目'}
                          </td>
                          <td className="py-2 pr-4">{team.wip_total}</td>
                          <td className="py-2 pr-4">{team.wip_over_limit_count}</td>
                          <td className="py-2 pr-4">{team.active_risk_count}</td>
                          <td className="py-2 pr-4">{team.gate_blocked_count}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="bg-white dark:bg-gray-800 p-5 rounded-xl border" data-testid="projects-section">
            <h3 className="text-sm font-semibold mb-3 flex items-center gap-2"><LayoutGrid className="w-4 h-4" /> 项目汇总</h3>
            {report.projects.length === 0 ? (
              <p className="text-sm text-gray-500">当前账号暂无可见项目。</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-gray-500 border-b">
                      <th className="py-2 pr-4">项目</th>
                      <th className="py-2 pr-4">在制 WIP</th>
                      <th className="py-2 pr-4">进行中</th>
                      <th className="py-2 pr-4">WIP 超限</th>
                      <th className="py-2 pr-4">活跃风险（高/严重）</th>
                      <th className="py-2 pr-4">门禁阻塞</th>
                      <th className="py-2 pr-4">已合并 PR</th>
                      <th className="py-2 pr-4">待评审</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.projects.map((project) => (
                      <tr key={project.project_id} className="border-b last:border-b-0" data-testid="project-row">
                        <td className="py-2 pr-4">
                          <div className="font-medium">{project.name}</div>
                          <div className="text-xs text-gray-500">{project.key}</div>
                        </td>
                        <td className="py-2 pr-4">{project.wip_total}</td>
                        <td className="py-2 pr-4">{project.wip_in_progress}</td>
                        <td className="py-2 pr-4">{project.wip_over_limit_count}</td>
                        <td className="py-2 pr-4">{project.active_risk_count}（{project.high_risk_count}）</td>
                        <td className="py-2 pr-4">{project.gate_blocked_count}</td>
                        <td className="py-2 pr-4">{project.merged_pr_count}</td>
                        <td className="py-2 pr-4">{project.pending_review_backlog}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="bg-white dark:bg-gray-800 p-5 rounded-xl border" data-testid="bottlenecks-section">
            <h3 className="text-sm font-semibold mb-3 flex items-center gap-2"><AlertTriangle className="w-4 h-4 text-amber-500" /> WIP 瓶颈</h3>
            {report.wip_bottlenecks.length === 0 ? (
              <p className="text-sm text-gray-500">当前窗口内没有在制事项。</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-gray-500 border-b">
                      <th className="py-2 pr-4">范围</th>
                      <th className="py-2 pr-4">项目 / 团队</th>
                      <th className="py-2 pr-4">状态</th>
                      <th className="py-2 pr-4">数量</th>
                      <th className="py-2 pr-4">上限</th>
                      <th className="py-2 pr-4">阈值来源</th>
                      <th className="py-2 pr-4">判定</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.wip_bottlenecks.map((item, index) => (
                      <tr key={`${item.scope}-${item.project_id ?? item.team_id ?? 'none'}-${item.status}-${index}`} className="border-b last:border-b-0" data-testid="bottleneck-row">
                        <td className="py-2 pr-4">{item.scope === 'team' ? '团队' : '项目'}</td>
                        <td className="py-2 pr-4">{item.scope === 'team' ? (item.team_name ?? item.team_id ?? '—') : (item.project_name ?? item.project_id ?? '—')}</td>
                        <td className="py-2 pr-4">{statusLabel(item.status)}</td>
                        <td className="py-2 pr-4">{item.count}</td>
                        <td className="py-2 pr-4">{item.wip_limit ?? '未设限'}</td>
                        <td className="py-2 pr-4">{LIMIT_SOURCE_LABELS[item.limit_source] ?? item.limit_source ?? '—'}</td>
                        <td className="py-2 pr-4">
                          {item.over_limit ? (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs bg-red-100 text-red-700">超限 +{item.over_by}</span>
                          ) : (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs bg-green-100 text-green-700"><CheckCircle2 className="w-3 h-3" /> 正常</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="bg-white dark:bg-gray-800 p-5 rounded-xl border" data-testid="risks-section">
            <h3 className="text-sm font-semibold mb-3">活跃风险</h3>
            {report.risks.length === 0 ? (
              <p className="text-sm text-gray-500">当前窗口内没有活跃风险。</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-gray-500 border-b">
                      <th className="py-2 pr-4">项目</th>
                      <th className="py-2 pr-4">级别</th>
                      <th className="py-2 pr-4">类型</th>
                      <th className="py-2 pr-4">标题</th>
                      <th className="py-2 pr-4">建议动作</th>
                      <th className="py-2 pr-4">创建时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.risks.map((risk) => (
                      <tr key={risk.id} className="border-b last:border-b-0" data-testid="risk-row">
                        <td className="py-2 pr-4">{risk.project_name}</td>
                        <td className="py-2 pr-4">
                          <span className={`inline-flex px-2 py-0.5 rounded-full text-xs border ${severityClass(risk.severity)}`}>
                            {severityLabel(risk.severity)}
                          </span>
                        </td>
                        <td className="py-2 pr-4">{risk.risk_type}</td>
                        <td className="py-2 pr-4 font-medium">{risk.title}</td>
                        <td className="py-2 pr-4 text-gray-600 dark:text-gray-300">{risk.suggested_action || '—'}</td>
                        <td className="py-2 pr-4 text-gray-500 whitespace-nowrap">{formatDateTime(risk.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="bg-white dark:bg-gray-800 p-5 rounded-xl border" data-testid="gates-section">
            <h3 className="text-sm font-semibold mb-3">门禁阻塞事件</h3>
            {report.gate_blocks.length === 0 ? (
              <p className="text-sm text-gray-500">当前窗口内没有门禁阻塞事件。</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-gray-500 border-b">
                      <th className="py-2 pr-4">项目</th>
                      <th className="py-2 pr-4">门禁类型</th>
                      <th className="py-2 pr-4">目标状态</th>
                      <th className="py-2 pr-4">缺失条款</th>
                      <th className="py-2 pr-4">原因</th>
                      <th className="py-2 pr-4">时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.gate_blocks.map((gate) => {
                      const clauses = parseMissingClauses(gate.missing_clauses);
                      return (
                        <tr key={gate.id} className="border-b last:border-b-0" data-testid="gate-row">
                          <td className="py-2 pr-4">{gate.project_name}</td>
                          <td className="py-2 pr-4">{GATE_TYPE_LABELS[gate.gate_type] ?? gate.gate_type}</td>
                          <td className="py-2 pr-4">{statusLabel(gate.target_status)}</td>
                          <td className="py-2 pr-4">{clauses.length > 0 ? clauses.join('、') : '无缺失条款'}</td>
                          <td className="py-2 pr-4 text-gray-600 dark:text-gray-300">{gate.reason || '—'}</td>
                          <td className="py-2 pr-4 text-gray-500 whitespace-nowrap">{formatDateTime(gate.created_at)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="bg-white dark:bg-gray-800 p-5 rounded-xl border" data-testid="pilot-section">
            <h3 className="text-sm font-semibold mb-3">试点收益指标</h3>
            {report.pilot_benefits.length === 0 ? (
              <p className="text-sm text-gray-500">当前窗口内没有试点 PR 指标。</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-gray-500 border-b">
                      <th className="py-2 pr-4">项目</th>
                      <th className="py-2 pr-4">合并 PR</th>
                      <th className="py-2 pr-4">AI 辅助 PR</th>
                      <th className="py-2 pr-4">AI 辅助合并</th>
                      <th className="py-2 pr-4">AI 辅助采纳率</th>
                      <th className="py-2 pr-4">待评审</th>
                      <th className="py-2 pr-4">变更行数</th>
                      <th className="py-2 pr-4">返工率</th>
                      <th className="py-2 pr-4">评审中位 / P90</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.pilot_benefits.map((benefit) => {
                      const totalPRs = benefit.merged_pr_count + benefit.pending_review_backlog;
                      return (
                        <tr key={benefit.project_id} className="border-b last:border-b-0" data-testid="pilot-row">
                          <td className="py-2 pr-4 font-medium">{benefit.project_name}</td>
                          <td className="py-2 pr-4">{benefit.merged_pr_count}</td>
                          <td className="py-2 pr-4">{benefit.ai_assisted_pr_count}</td>
                          <td className="py-2 pr-4">{benefit.ai_assisted_merged_pr_count}</td>
                          <td className="py-2 pr-4">{formatPercent(benefit.ai_assisted_adoption_pct, totalPRs)}</td>
                          <td className="py-2 pr-4">{benefit.pending_review_backlog}</td>
                          <td className="py-2 pr-4">{benefit.total_lines_changed}</td>
                          <td className="py-2 pr-4">{formatPercent(benefit.rework_rate_14d_pct, benefit.total_lines_changed)}</td>
                          <td className="py-2 pr-4 whitespace-nowrap">
                            {benefit.merged_pr_count > 0
                              ? `${formatHours(benefit.review_lead_time_median_hours)} / ${formatHours(benefit.review_lead_time_p90_hours)}`
                              : '—'}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
