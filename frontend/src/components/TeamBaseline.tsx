import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';
import api from '../api/client';
import { describeApiError } from '../lib/apiError';

interface TeamBaselineWindow {
  start: string;
  end: string;
  complete: boolean;
}

interface TeamBaselineWindows {
  baseline: TeamBaselineWindow;
  pilot: TeamBaselineWindow;
}

interface TeamBaselineDistribution {
  median: number | null;
  p90: number | null;
  sample_size: number;
}

interface TeamBaselineMetrics {
  pr_sample_size: number;
  merged_pr_sample_size: number;
  linked_work_item_count: number;
  cycle_time_hours: TeamBaselineDistribution | null;
  rework_rate_pct: number | null;
  rework_numerator: number;
  rework_denominator: number;
  rework_mature_sample_size: number;
  immature_rework_sample_size: number;
  quality_clean_pr_rate_pct: number | null;
  quality_clean_pr_count: number;
  quality_denominator: number;
  ai_adoption_rate_pct: number | null;
  ai_assisted_pr_count: number;
  ai_adoption_sample_size: number;
}

interface TeamBaselineComparison {
  cycle_time_median_hours_delta: number | null;
  cycle_time_p90_hours_delta: number | null;
  rework_rate_pct_delta: number | null;
  quality_clean_pr_rate_pct_delta: number | null;
  ai_adoption_rate_pct_delta: number | null;
  pr_sample_size_delta: number;
  interpretation: string;
}

interface TeamBaselineStratum {
  complexity: string;
  estimated: boolean;
  baseline: TeamBaselineMetrics;
  pilot: TeamBaselineMetrics;
  comparison: TeamBaselineComparison;
  warnings: string[];
}

interface TeamBaselineTeam {
  team_id: string | null;
  team_key: string;
  team_name: string;
  unassigned: boolean;
  strata: TeamBaselineStratum[];
}

interface TeamBaselineMethodology {
  windows: string;
  sample_scope: string;
  complexity_bands: Record<string, string>;
  denominators: Record<string, string>;
  rework_maturity: string;
  small_sample: string;
  missing_data: string;
  visibility: string;
  caveat: string;
}

interface TeamBaselineReport {
  project_id: string;
  pilot_date: string;
  days: number;
  generated_at: string;
  evidence_type: string;
  causal_claim_allowed: boolean;
  windows: TeamBaselineWindows;
  window_complete: boolean;
  incomplete_windows: string[];
  visibility_complete: boolean;
  small_sample_threshold: number;
  warnings: string[];
  methodology: TeamBaselineMethodology;
  teams: TeamBaselineTeam[];
}

interface TeamBaselineProps {
  projectId: string;
}

const COMPLEXITY_LABELS: Record<string, string> = {
  small: '小（≤2 点）',
  medium: '中（3–5 点）',
  large: '大（>5 点）',
  unestimated: '未估算',
};

const WINDOW_LABELS: Record<string, string> = {
  baseline: '基线窗口',
  pilot: '试点窗口',
};

const panelClass = 'rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-gray-700 dark:bg-gray-800';
const inputClass = 'w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100';
const mutedClass = 'text-gray-600 dark:text-gray-300';

function todayUtc(): string {
  return new Date().toISOString().slice(0, 10);
}

function formatDateTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toISOString().slice(0, 16).replace('T', ' ') + ' UTC';
}

function formatValue(value: number | null | undefined, suffix = ''): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '缺值';
  return value + suffix;
}

function formatDelta(value: number | null | undefined, suffix = ''): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '缺值';
  const prefix = value > 0 ? '+' : '';
  return prefix + value + suffix;
}

function formatCount(value: number): string {
  return String(value);
}

function describeWarning(warning: string): string {
  if (warning.startsWith('small_sample:')) {
    const match = warning.match(/pr_sample_size=(\d+)<min=(\d+)/);
    const window = warning.split(':')[1] || '';
    const windowLabel = WINDOW_LABELS[window] || window;
    if (match) return '少样本：' + windowLabel + ' PR 样本 ' + match[1] + ' < 阈值 ' + match[2];
    return '少样本：' + warning;
  }
  if (warning.startsWith('incomplete_window:')) {
    const window = warning.split(':')[1] || '';
    return '窗口不完整：' + (WINDOW_LABELS[window] || window);
  }
  if (warning.startsWith('incomplete_visibility:')) {
    return '可见性不完整：部分工作项被隐藏并已排除';
  }
  return warning;
}

function valueTone(value: number | null | undefined): string {
  return value === null || value === undefined ? 'text-amber-700 dark:text-amber-300' : '';
}

function MetricRow({
  label,
  baseline,
  pilot,
  delta,
  baselineTone,
  pilotTone,
  deltaTone,
  detail,
}: {
  label: string;
  baseline: ReactNode;
  pilot: ReactNode;
  delta: ReactNode;
  baselineTone?: string;
  pilotTone?: string;
  deltaTone?: string;
  detail?: string;
}) {
  return (
    <tr>
      <th scope="row" className="px-3 py-2 text-left font-medium text-gray-700 dark:text-gray-200">
        {label}
        {detail && <span className="block text-xs font-normal text-gray-500 dark:text-gray-400">{detail}</span>}
      </th>
      <td className={'px-3 py-2 ' + (baselineTone || '')}>{baseline}</td>
      <td className={'px-3 py-2 ' + (pilotTone || '')}>{pilot}</td>
      <td className={'px-3 py-2 ' + (deltaTone || '')}>{delta}</td>
    </tr>
  );
}

function WindowSummary({ windows }: { windows: TeamBaselineWindows }) {
  const entries: Array<[string, TeamBaselineWindow]> = [
    ['baseline', windows.baseline],
    ['pilot', windows.pilot],
  ];
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {entries.map(([key, window]) => (
        <div key={key} className="rounded-lg border border-gray-100 bg-gray-50/70 p-3 text-sm dark:border-gray-700 dark:bg-gray-900/40" data-testid={'team-baseline-window-' + key}>
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium text-gray-800 dark:text-gray-100">{WINDOW_LABELS[key]}</span>
            <span className={
              window.complete
                ? 'rounded-full bg-emerald-100 px-2 py-0.5 text-xs text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200'
                : 'rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-800 dark:bg-amber-900/40 dark:text-amber-200'
            }>
              {window.complete ? '窗口完整' : '窗口不完整'}
            </span>
          </div>
          <p className={'mt-1 text-xs ' + mutedClass}>
            {formatDateTime(window.start)} → {formatDateTime(window.end)}
          </p>
        </div>
      ))}
    </div>
  );
}

function ReportBanners({ report }: { report: TeamBaselineReport }) {
  const extraWarnings = report.warnings.filter((warning) => (
    !warning.startsWith('small_sample:') &&
    !warning.startsWith('incomplete_window:') &&
    !warning.startsWith('incomplete_visibility:')
  ));
  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-indigo-200 bg-indigo-50 p-3 text-sm text-indigo-900 dark:border-indigo-800 dark:bg-indigo-950/40 dark:text-indigo-100" data-testid="team-baseline-caveat">
        <p className="font-medium">观察性局限：{report.evidence_type === 'observational' ? '本报告是试点前后观察性关联，不是随机或因果估计。' : '证据类型：' + report.evidence_type}</p>
        <p className="mt-1 text-xs">因果结论允许：{report.causal_claim_allowed ? '是' : '否'}。请勿将差异直接解释为 AI 采用或团队干预的因果效应。</p>
      </div>
      <WindowSummary windows={report.windows} />
      {!report.window_complete && (
        <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100" data-testid="team-baseline-incomplete-window">
          窗口不完整：{report.incomplete_windows.map((key) => WINDOW_LABELS[key] || key).join('、') || '存在未完整窗口'}。未完整窗口内数据仍在积累，请谨慎解读。
        </p>
      )}
      {!report.visibility_complete && (
        <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100" data-testid="team-baseline-visibility-warning">
          可见性不完整：当前账号无法看到部分项目工作项，相关 PR 已从统计中排除。
        </p>
      )}
      {extraWarnings.length > 0 && (
        <ul className="list-disc space-y-1 rounded-lg border border-amber-200 bg-amber-50 p-3 pl-6 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100">
          {extraWarnings.map((warning) => <li key={warning}>{describeWarning(warning)}</li>)}
        </ul>
      )}
      <p className={'text-xs ' + mutedClass}>
        小样本阈值：任一窗口 PR 样本量 &lt; {report.small_sample_threshold} 时标记为少样本；缺值显示为“缺值”，不按 0 处理。
      </p>
    </div>
  );
}

function hasMissingMetric(stratum: TeamBaselineStratum): boolean {
  const values = [
    stratum.baseline.cycle_time_hours,
    stratum.pilot.cycle_time_hours,
    stratum.baseline.rework_rate_pct,
    stratum.pilot.rework_rate_pct,
    stratum.baseline.quality_clean_pr_rate_pct,
    stratum.pilot.quality_clean_pr_rate_pct,
    stratum.baseline.ai_adoption_rate_pct,
    stratum.pilot.ai_adoption_rate_pct,
  ];
  return values.some((value) => value === null || value === undefined);
}

function StratumBlock({ teamName, stratum, threshold }: { teamName: string; stratum: TeamBaselineStratum; threshold: number }) {
  const base = stratum.baseline;
  const pilot = stratum.pilot;
  const comparison = stratum.comparison;
  const smallSample = base.pr_sample_size < threshold || pilot.pr_sample_size < threshold || stratum.warnings.some((w) => w.startsWith('small_sample:'));
  const immature = base.immature_rework_sample_size > 0 || pilot.immature_rework_sample_size > 0;
  const missing = hasMissingMetric(stratum);
  const label = COMPLEXITY_LABELS[stratum.complexity] || stratum.complexity;
  return (
    <div className="rounded-lg border border-gray-100 bg-gray-50/60 p-3 dark:border-gray-700 dark:bg-gray-900/30" data-testid={'team-baseline-stratum-' + stratum.complexity}>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h4 className="text-sm font-semibold text-gray-800 dark:text-gray-100">{label}</h4>
        {!stratum.estimated && <span className="rounded-full bg-gray-200 px-2 py-0.5 text-xs text-gray-700 dark:bg-gray-700 dark:text-gray-200">未估算独立分层</span>}
        {smallSample && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-800 dark:bg-amber-900/40 dark:text-amber-200" data-testid="team-baseline-small-sample-badge">少样本</span>}
        {immature && <span className="rounded-full bg-sky-100 px-2 py-0.5 text-xs text-sky-800 dark:bg-sky-900/40 dark:text-sky-200" data-testid="team-baseline-immature-badge">含未成熟样本</span>}
        {missing && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-800 dark:bg-amber-900/40 dark:text-amber-200" data-testid="team-baseline-missing-badge">含缺值</span>}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-sm">
          <caption className="sr-only">{teamName} · {label} 试点前后分层对照</caption>
          <thead>
            <tr className="border-b border-gray-200 text-xs uppercase text-gray-500 dark:border-gray-700 dark:text-gray-400">
              <th scope="col" className="px-3 py-2">指标</th>
              <th scope="col" className="px-3 py-2">基线窗口</th>
              <th scope="col" className="px-3 py-2">试点窗口</th>
              <th scope="col" className="px-3 py-2">变化（试点-基线）</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            <MetricRow label="PR 样本量" baseline={formatCount(base.pr_sample_size)} pilot={formatCount(pilot.pr_sample_size)} delta={formatDelta(comparison.pr_sample_size_delta)} />
            <MetricRow label="已合并 PR 样本量" baseline={formatCount(base.merged_pr_sample_size)} pilot={formatCount(pilot.merged_pr_sample_size)} delta="—" />
            <MetricRow label="关联工作项数" baseline={formatCount(base.linked_work_item_count)} pilot={formatCount(pilot.linked_work_item_count)} delta="—" />
            <MetricRow
              label="周期时间中位数（小时）"
              baseline={formatValue(base.cycle_time_hours?.median)}
              pilot={formatValue(pilot.cycle_time_hours?.median)}
              delta={formatDelta(comparison.cycle_time_median_hours_delta)}
              baselineTone={valueTone(base.cycle_time_hours?.median)}
              pilotTone={valueTone(pilot.cycle_time_hours?.median)}
              deltaTone={valueTone(comparison.cycle_time_median_hours_delta)}
            />
            <MetricRow
              label="周期时间 P90（小时）"
              baseline={formatValue(base.cycle_time_hours?.p90)}
              pilot={formatValue(pilot.cycle_time_hours?.p90)}
              delta={formatDelta(comparison.cycle_time_p90_hours_delta)}
              baselineTone={valueTone(base.cycle_time_hours?.p90)}
              pilotTone={valueTone(pilot.cycle_time_hours?.p90)}
              deltaTone={valueTone(comparison.cycle_time_p90_hours_delta)}
            />
            <MetricRow
              label="返工率"
              detail={'基线 ' + base.rework_numerator + '/' + base.rework_denominator + '，试点 ' + pilot.rework_numerator + '/' + pilot.rework_denominator}
              baseline={formatValue(base.rework_rate_pct, '%')}
              pilot={formatValue(pilot.rework_rate_pct, '%')}
              delta={formatDelta(comparison.rework_rate_pct_delta, ' 个百分点')}
              baselineTone={valueTone(base.rework_rate_pct)}
              pilotTone={valueTone(pilot.rework_rate_pct)}
              deltaTone={valueTone(comparison.rework_rate_pct_delta)}
            />
            <MetricRow
              label="质量洁净 PR 率"
              detail={'基线 ' + base.quality_clean_pr_count + '/' + base.quality_denominator + '，试点 ' + pilot.quality_clean_pr_count + '/' + pilot.quality_denominator}
              baseline={formatValue(base.quality_clean_pr_rate_pct, '%')}
              pilot={formatValue(pilot.quality_clean_pr_rate_pct, '%')}
              delta={formatDelta(comparison.quality_clean_pr_rate_pct_delta, ' 个百分点')}
              baselineTone={valueTone(base.quality_clean_pr_rate_pct)}
              pilotTone={valueTone(pilot.quality_clean_pr_rate_pct)}
              deltaTone={valueTone(comparison.quality_clean_pr_rate_pct_delta)}
            />
            <MetricRow
              label="AI 采用率"
              detail={'基线 ' + base.ai_assisted_pr_count + '/' + base.ai_adoption_sample_size + '，试点 ' + pilot.ai_assisted_pr_count + '/' + pilot.ai_adoption_sample_size}
              baseline={formatValue(base.ai_adoption_rate_pct, '%')}
              pilot={formatValue(pilot.ai_adoption_rate_pct, '%')}
              delta={formatDelta(comparison.ai_adoption_rate_pct_delta, ' 个百分点')}
              baselineTone={valueTone(base.ai_adoption_rate_pct)}
              pilotTone={valueTone(pilot.ai_adoption_rate_pct)}
              deltaTone={valueTone(comparison.ai_adoption_rate_pct_delta)}
            />
            <MetricRow label="返工成熟样本量" baseline={formatCount(base.rework_mature_sample_size)} pilot={formatCount(pilot.rework_mature_sample_size)} delta="—" />
            <MetricRow label="未成熟返工样本量" baseline={formatCount(base.immature_rework_sample_size)} pilot={formatCount(pilot.immature_rework_sample_size)} delta="—" />
          </tbody>
        </table>
      </div>
      {immature && (
        <p className="mt-2 text-xs text-sky-800 dark:text-sky-200" data-testid="team-baseline-immature-note">
          含未成熟返工样本：合并 PR 尚未满 14 天观察期，已从返工率与质量洁净率分母中排除。
        </p>
      )}
      {stratum.warnings.length > 0 && (
        <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-amber-800 dark:text-amber-200" aria-label={label + ' 分层提示'}>
          {stratum.warnings.map((warning) => <li key={warning}>{describeWarning(warning)}</li>)}
        </ul>
      )}
    </div>
  );
}

function TeamSection({ team, threshold }: { team: TeamBaselineTeam; threshold: number }) {
  return (
    <section className="space-y-3 rounded-lg border border-gray-200 p-3 dark:border-gray-700" aria-label={'团队 ' + team.team_name} data-testid={'team-baseline-team-' + team.team_key}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">{team.team_name}</h3>
        <span className="text-xs text-gray-500 dark:text-gray-400">团队标识：{team.team_key}</span>
        {team.unassigned && <span className="rounded-full bg-gray-200 px-2 py-0.5 text-xs text-gray-700 dark:bg-gray-700 dark:text-gray-200">未分配团队</span>}
      </div>
      <div className="space-y-3">
        {team.strata.map((stratum) => (
          <StratumBlock key={stratum.complexity} teamName={team.team_name} stratum={stratum} threshold={threshold} />
        ))}
      </div>
    </section>
  );
}

function MethodologyDetails({ methodology }: { methodology: TeamBaselineMethodology }) {
  const bands = Object.entries(methodology.complexity_bands || {});
  const denominators = Object.entries(methodology.denominators || {});
  return (
    <details className="rounded-lg border border-gray-200 p-3 text-sm dark:border-gray-700">
      <summary className="cursor-pointer font-medium text-gray-800 dark:text-gray-100">口径与局限说明</summary>
      <dl className="mt-3 space-y-2 text-xs">
        <div><dt className="font-semibold text-gray-700 dark:text-gray-200">窗口口径</dt><dd className={mutedClass}>{methodology.windows}</dd></div>
        <div><dt className="font-semibold text-gray-700 dark:text-gray-200">样本范围</dt><dd className={mutedClass}>{methodology.sample_scope}</dd></div>
        <div>
          <dt className="font-semibold text-gray-700 dark:text-gray-200">复杂度分层</dt>
          <dd className={mutedClass}>
            {bands.map(([key, value]) => <span key={key} className="block">{COMPLEXITY_LABELS[key] || key}：{value}</span>)}
          </dd>
        </div>
        <div>
          <dt className="font-semibold text-gray-700 dark:text-gray-200">分母定义</dt>
          <dd className={mutedClass}>
            {denominators.map(([key, value]) => <span key={key} className="block">{key}：{value}</span>)}
          </dd>
        </div>
        <div><dt className="font-semibold text-gray-700 dark:text-gray-200">返工成熟度</dt><dd className={mutedClass}>{methodology.rework_maturity}</dd></div>
        <div><dt className="font-semibold text-gray-700 dark:text-gray-200">小样本规则</dt><dd className={mutedClass}>{methodology.small_sample}</dd></div>
        <div><dt className="font-semibold text-gray-700 dark:text-gray-200">缺值处理</dt><dd className={mutedClass}>{methodology.missing_data}</dd></div>
        <div><dt className="font-semibold text-gray-700 dark:text-gray-200">可见性</dt><dd className={mutedClass}>{methodology.visibility}</dd></div>
        <div><dt className="font-semibold text-gray-700 dark:text-gray-200">观察性局限</dt><dd className={mutedClass}>{methodology.caveat}</dd></div>
      </dl>
    </details>
  );
}

export default function TeamBaseline({ projectId }: TeamBaselineProps) {
  const [pilotDate, setPilotDate] = useState(todayUtc);
  const [daysInput, setDaysInput] = useState('30');
  const [applied, setApplied] = useState({ pilotDate: todayUtc(), days: 30 });
  const [report, setReport] = useState<TeamBaselineReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId) {
      setReport(null);
      setError('缺少项目 ID，无法加载团队基线');
      setLoading(false);
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setReport(null);
    api.get('/ai-governance/projects/' + encodeURIComponent(projectId) + '/team-baseline', {
      params: { pilot_date: applied.pilotDate, days: applied.days },
      signal: controller.signal,
    }).then((response) => {
      if (!cancelled) setReport(response.data as TeamBaselineReport);
    }).catch((caught: unknown) => {
      if (!cancelled) setError(describeApiError(caught, '团队基线加载失败，请重试'));
    }).finally(() => {
      if (!cancelled) setLoading(false);
    });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [projectId, applied]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const days = Number(daysInput);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(pilotDate)) {
      setFormError('请选择有效的试点日（YYYY-MM-DD）');
      return;
    }
    if (!Number.isInteger(days) || days < 1 || days > 365) {
      setFormError('窗口天数需为 1-365 的整数');
      return;
    }
    setFormError(null);
    setApplied({ pilotDate, days });
  };

  const retry = () => setApplied((current) => ({ ...current }));

  return (
    <section className={panelClass + ' space-y-4'} aria-label="试点前后团队基线对照" data-testid="team-baseline">
      <header>
        <h2 className="text-lg font-semibold text-gray-900 dark:text-gray-100">试点前后团队基线对照</h2>
        <p className={'mt-1 text-sm ' + mutedClass}>按试点日与等长窗口，对比团队 × 复杂度的基线期与试点期指标，并标注缺值、少样本、未成熟与窗口完整性。</p>
      </header>
      <form className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end" onSubmit={handleSubmit} noValidate>
        <div>
          <label htmlFor="team-baseline-pilot-date" className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-200">试点日</label>
          <input
            id="team-baseline-pilot-date"
            name="pilot_date"
            type="date"
            value={pilotDate}
            onChange={(event) => setPilotDate(event.target.value)}
            className={inputClass}
            required
          />
        </div>
        <div>
          <label htmlFor="team-baseline-days" className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-200">窗口天数（天）</label>
          <input
            id="team-baseline-days"
            name="days"
            type="number"
            min={1}
            max={365}
            step={1}
            value={daysInput}
            onChange={(event) => setDaysInput(event.target.value)}
            className={inputClass}
            required
          />
        </div>
        <button type="submit" className="inline-flex items-center justify-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-indigo-500/40">
          查询
        </button>
      </form>
      {formError && <p role="alert" className="text-sm text-red-700 dark:text-red-300" data-testid="team-baseline-form-error">{formError}</p>}

      {loading && (
        <div role="status" aria-live="polite" className={'rounded-lg border border-gray-200 p-4 text-sm dark:border-gray-700 ' + mutedClass} data-testid="team-baseline-loading">
          加载中…
        </div>
      )}

      {!loading && error && (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800 dark:border-red-800 dark:bg-red-950/40 dark:text-red-200" data-testid="team-baseline-error">
          <AlertTriangle className="h-4 w-4" aria-hidden="true" />
          <span>{error}</span>
          {projectId && (
            <button type="button" onClick={retry} className="inline-flex items-center gap-1 rounded-lg border border-red-300 px-3 py-1 text-xs font-medium hover:bg-red-100 dark:border-red-700 dark:hover:bg-red-900/40">
              <RefreshCw className="h-3 w-3" aria-hidden="true" />重试
            </button>
          )}
        </div>
      )}

      {!loading && !error && report && (
        <>
          <ReportBanners report={report} />
          {report.teams.length === 0 ? (
            <div className="rounded-lg border border-dashed border-gray-300 p-8 text-center text-sm text-gray-600 dark:border-gray-600 dark:text-gray-300" data-testid="team-baseline-empty">
              该试点日与窗口内暂无团队基线对照数据。
            </div>
          ) : (
            <div className="space-y-4">
              {report.teams.map((team) => (
                <TeamSection key={team.team_id || team.team_key} team={team} threshold={report.small_sample_threshold} />
              ))}
            </div>
          )}
          <MethodologyDetails methodology={report.methodology} />
        </>
      )}
    </section>
  );
}
