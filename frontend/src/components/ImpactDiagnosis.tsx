import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  GitCompare,
  Info,
  ListFilter,
  Loader2,
  RefreshCw,
  type LucideIcon,
} from 'lucide-react';
import api from '../api/client';

interface ImpactDistribution {
  median: number | null;
  p90: number | null;
  sample_size: number;
}

interface ImpactCohort {
  cohort: string;
  pr_sample_size: number;
  merged_pr_sample_size: number;
  cycle_time_hours: ImpactDistribution | null;
  rework_rate_pct: number | null;
  rework_numerator: number;
  rework_denominator: number;
  quality_clean_pr_rate_pct: number | null;
  quality_clean_pr_count: number;
  quality_denominator: number;
  work_item_sample_size: number;
  work_item_done_sample_size: number;
  work_item_cycle_time_hours: ImpactDistribution | null;
  ai_cost_usd: number | null;
  ai_cost_sample_count: number;
  ai_cost_missing_count: number;
}

interface ImpactMethodology {
  sample_classification: Record<string, string> | null;
  denominators: Record<string, string> | null;
  missing_data: string;
  caveat: string;
}

interface ImpactComparison {
  cycle_time_median_hours_delta: number | null;
  rework_rate_pct_delta: number | null;
  quality_clean_pr_rate_pct_delta: number | null;
  work_item_cycle_median_hours_delta: number | null;
  ai_cost_usd_delta: number | null;
  interpretation: string;
}

interface ImpactReport {
  project_id: string;
  window_days: number;
  generated_at: string;
  evidence_type: string;
  causal_claim_allowed: boolean;
  methodology: ImpactMethodology;
  cohorts: { ai_assisted: ImpactCohort; non_ai: ImpactCohort };
  comparison: ImpactComparison;
  unattributed_ai_cost_usd: number | null;
  unattributed_ai_cost_sample_count: number;
  unattributed_ai_cost_missing_count: number;
}

interface FlowDiagnosisTransition {
  from_status: string;
  to_status: string;
  occurred_at: string;
  kind?: string;
}

interface FlowDiagnosisItem {
  id: string;
  work_item_id: string;
  project_id: string;
  title: string;
  status: string;
  status_category: string;
  owner_id: string | null;
  reporter_id: string | null;
  waiting_days: number;
  transition_count: number;
  rework_count: number;
  last_status_changed_at?: string;
  created_at: string;
  updated_at: string;
  severity: string;
  reasons: string[];
  transitions?: FlowDiagnosisTransition[];
}

interface FlowDiagnosisCategory {
  kind: string;
  title: string;
  severity: string;
  count: number;
  threshold: Record<string, unknown> | null;
  items: FlowDiagnosisItem[];
  truncated: boolean;
  recommendation: string;
}

interface FlowDiagnosisSummary {
  active_work_items: number;
  waiting_items: number;
  backlog_items: number;
  repeated_transition_items: number;
  abnormal_rework_items: number;
  severity: string;
}

interface FlowDiagnosisResult {
  project_id: string;
  generated_at: string;
  limits: { max_work_items: number; max_history_events: number; max_items_per_diagnosis: number };
  thresholds: Record<string, number>;
  summary: FlowDiagnosisSummary;
  diagnoses: FlowDiagnosisCategory[];
  recommendations: string[];
}

function errorDetail(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: unknown; error?: unknown } } })?.response?.data;
  if (typeof detail?.detail === 'string') return detail.detail;
  if (typeof detail?.error === 'string') return detail.error;
  return fallback;
}

function fmtNum(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || Number.isNaN(value)) return '缺值';
  return Number.isInteger(value) ? String(value) : value.toFixed(digits);
}

function fmtDelta(value: number | null | undefined, digits = 2, suffix = ''): string {
  if (typeof value !== 'number' || Number.isNaN(value)) return '缺值（任一侧无数据）';
  const sign = value > 0 ? '+' : '';
  return `${sign}${Number.isInteger(value) ? String(value) : value.toFixed(digits)}${suffix}`;
}

function severityBadge(severity: string): string {
  if (severity === 'critical') return 'bg-red-100 text-red-700';
  if (severity === 'warning') return 'bg-amber-100 text-amber-800';
  return 'bg-emerald-100 text-emerald-700';
}

function severityLabel(severity: string): string {
  if (severity === 'critical') return '严重';
  if (severity === 'warning') return '关注';
  return '正常';
}

function SectionCard({ title, icon: Icon, action, children }: {
  title: string;
  icon: LucideIcon;
  action?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-xl border border-gray-100 bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold text-gray-900">
          <Icon className="h-4 w-4 text-indigo-500" /> {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

function CohortCell({ value, hint }: { value: string; hint: string }) {
  return (
    <td className="px-3 py-2 align-top text-gray-900">
      <div className="font-medium">{value}</div>
      <div className="mt-0.5 text-[11px] text-gray-500">{hint}</div>
    </td>
  );
}

interface ImpactRow {
  key: string;
  label: string;
  aiValue: string;
  aiHint: string;
  nonAiValue: string;
  nonAiHint: string;
  delta: string;
}

function buildImpactRows(report: ImpactReport): ImpactRow[] {
  const ai = report.cohorts.ai_assisted;
  const non = report.cohorts.non_ai;
  const cmp = report.comparison;
  const dist = (d: ImpactDistribution | null, pick: 'median' | 'p90') => {
    if (!d) return { value: '缺值', hint: '样本 n=0' };
    return { value: fmtNum(d[pick]), hint: `样本 n=${d.sample_size}` };
  };
  const aiCycle = dist(ai.cycle_time_hours, 'median');
  const nonCycle = dist(non.cycle_time_hours, 'median');
  const aiP90 = dist(ai.cycle_time_hours, 'p90');
  const nonP90 = dist(non.cycle_time_hours, 'p90');
  const aiWork = dist(ai.work_item_cycle_time_hours, 'median');
  const nonWork = dist(non.work_item_cycle_time_hours, 'median');
  const aiWorkP90 = dist(ai.work_item_cycle_time_hours, 'p90');
  const nonWorkP90 = dist(non.work_item_cycle_time_hours, 'p90');
  return [
    {
      key: 'pr_sample',
      label: 'PR 样本量',
      aiValue: `${ai.pr_sample_size} 个 PR`,
      aiHint: `已合并 ${ai.merged_pr_sample_size} 个`,
      nonAiValue: `${non.pr_sample_size} 个 PR`,
      nonAiHint: `已合并 ${non.merged_pr_sample_size} 个`,
      delta: '不适用',
    },
    {
      key: 'cycle_median',
      label: '评审周期中位数（小时）',
      aiValue: aiCycle.value,
      aiHint: aiCycle.hint,
      nonAiValue: nonCycle.value,
      nonAiHint: nonCycle.hint,
      delta: fmtDelta(cmp.cycle_time_median_hours_delta, 2, ' h'),
    },
    {
      key: 'cycle_p90',
      label: '评审周期 P90（小时）',
      aiValue: aiP90.value,
      aiHint: aiP90.hint,
      nonAiValue: nonP90.value,
      nonAiHint: nonP90.hint,
      delta: '—',
    },
    {
      key: 'rework',
      label: '14 天返工率（%）',
      aiValue: fmtNum(ai.rework_rate_pct),
      aiHint: `返工/变更 ${ai.rework_numerator} / ${ai.rework_denominator} 行`,
      nonAiValue: fmtNum(non.rework_rate_pct),
      nonAiHint: `返工/变更 ${non.rework_numerator} / ${non.rework_denominator} 行`,
      delta: fmtDelta(cmp.rework_rate_pct_delta, 2, ' 个百分点'),
    },
    {
      key: 'clean_pr',
      label: '质量清洁 PR 率（%）',
      aiValue: fmtNum(ai.quality_clean_pr_rate_pct),
      aiHint: `无返工 ${ai.quality_clean_pr_count} / ${ai.quality_denominator} 个已合并 PR`,
      nonAiValue: fmtNum(non.quality_clean_pr_rate_pct),
      nonAiHint: `无返工 ${non.quality_clean_pr_count} / ${non.quality_denominator} 个已合并 PR`,
      delta: fmtDelta(cmp.quality_clean_pr_rate_pct_delta, 2, ' 个百分点'),
    },
    {
      key: 'work_item_cycle_median',
      label: '工作项周期中位数（小时）',
      aiValue: aiWork.value,
      aiHint: `样本 n=${ai.work_item_cycle_time_hours?.sample_size ?? 0} · 已完成 ${ai.work_item_done_sample_size} / 总 ${ai.work_item_sample_size}`,
      nonAiValue: nonWork.value,
      nonAiHint: `样本 n=${non.work_item_cycle_time_hours?.sample_size ?? 0} · 已完成 ${non.work_item_done_sample_size} / 总 ${non.work_item_sample_size}`,
      delta: fmtDelta(cmp.work_item_cycle_median_hours_delta, 2, ' h'),
    },
    {
      key: 'work_item_cycle_p90',
      label: '工作项周期 P90（小时）',
      aiValue: aiWorkP90.value,
      aiHint: aiWorkP90.hint,
      nonAiValue: nonWorkP90.value,
      nonAiHint: nonWorkP90.hint,
      delta: '—',
    },
    {
      key: 'ai_cost',
      label: 'AI 成本（USD）',
      aiValue: fmtNum(ai.ai_cost_usd, 6),
      aiHint: `样本 ${ai.ai_cost_sample_count} 条 · 缺值 ${ai.ai_cost_missing_count} 条`,
      nonAiValue: fmtNum(non.ai_cost_usd, 6),
      nonAiHint: `样本 ${non.ai_cost_sample_count} 条 · 缺值 ${non.ai_cost_missing_count} 条`,
      delta: fmtDelta(cmp.ai_cost_usd_delta, 6, ' USD'),
    },
  ];
}

function ImpactSection({ report }: { report: ImpactReport }) {
  const rows = buildImpactRows(report);
  const methodology = report.methodology;
  const denominators = methodology.denominators ?? {};
  const classifications = methodology.sample_classification ?? {};
  return (
    <SectionCard
      title={`Coding Impact 对比（窗口 ${report.window_days} 天）`}
      icon={GitCompare}
    >
      <div className="space-y-4">
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-900" data-testid="impact-caveat">
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
              <div className="font-medium">
                观察性对比，不允许因果结论（evidence_type={report.evidence_type || 'observational'}，causal_claim_allowed={String(report.causal_claim_allowed)}）
              </div>
              <p className="mt-1">{methodology.caveat || '观察性关联，不代表 AI 采用的因果效应。'}</p>
            </div>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-left text-sm" data-testid="impact-table">
            <thead>
              <tr className="border-b border-gray-100 text-xs text-gray-500">
                <th className="px-3 py-2 font-medium">指标（含分母 / 样本）</th>
                <th className="px-3 py-2 font-medium">AI 辅助</th>
                <th className="px-3 py-2 font-medium">非 AI</th>
                <th className="px-3 py-2 font-medium">差值（AI − 非 AI）</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.key} className="border-b border-gray-50 last:border-0">
                  <td className="px-3 py-2 align-top font-medium text-gray-700">{row.label}</td>
                  <CohortCell value={row.aiValue} hint={row.aiHint} />
                  <CohortCell value={row.nonAiValue} hint={row.nonAiHint} />
                  <td className="px-3 py-2 align-top text-gray-900">{row.delta}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="rounded-lg border border-gray-100 bg-gray-50 p-3 text-xs text-gray-600">
          <div className="font-medium text-gray-700">未归属 AI 成本（无本项目工作项的记录，不计入队列成本）</div>
          <div className="mt-1">
            金额：{fmtNum(report.unattributed_ai_cost_usd, 6)} USD · 样本 {report.unattributed_ai_cost_sample_count} 条 · 缺值 {report.unattributed_ai_cost_missing_count} 条
          </div>
        </div>

        <details className="rounded-lg border border-gray-100 p-3 text-xs text-gray-600" open>
          <summary className="flex cursor-pointer items-center gap-1.5 font-medium text-gray-700">
            <Info className="h-3.5 w-3.5 text-indigo-500" /> 口径、分母与缺值说明
          </summary>
          <div className="mt-2 space-y-2">
            <p>{methodology.missing_data || '无分母或成本不完整的指标返回 null，不将缺值记为 0。'}</p>
            <div>
              <div className="font-medium text-gray-700">指标分母</div>
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {Object.entries(denominators).map(([key, text]) => (
                  <li key={key}><span className="font-mono text-[11px] text-gray-500">{key}</span>：{text}</li>
                ))}
                {Object.keys(denominators).length === 0 && <li>未提供分母说明</li>}
              </ul>
            </div>
            <div>
              <div className="font-medium text-gray-700">样本归类规则</div>
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {Object.entries(classifications).map(([key, text]) => (
                  <li key={key}><span className="font-mono text-[11px] text-gray-500">{key}</span>：{text}</li>
                ))}
                {Object.keys(classifications).length === 0 && <li>未提供归类说明</li>}
              </ul>
            </div>
            <div>对比口径：{report.comparison.interpretation || 'observational_association_not_causation'}；生成时间：{report.generated_at}</div>
          </div>
        </details>
      </div>
    </SectionCard>
  );
}

function FlowSection({ result }: { result: FlowDiagnosisResult }) {
  const summary = result.summary;
  const diagnoses = result.diagnoses ?? [];
  return (
    <div className="space-y-4">
      <SectionCard title="Flow Diagnosis 流程诊断" icon={ListFilter}>
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
            {[
              { label: '活跃工作项', value: summary.active_work_items },
              { label: '等待超阈值', value: summary.waiting_items },
              { label: '积压', value: summary.backlog_items },
              { label: '重复流转', value: summary.repeated_transition_items },
              { label: '异常返工', value: summary.abnormal_rework_items },
            ].map((card) => (
              <div key={card.label} className="rounded-lg border border-gray-100 bg-white p-3">
                <div className="text-xs text-gray-500">{card.label}</div>
                <div className="mt-1 text-xl font-bold text-gray-900">{card.value}</div>
              </div>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500">
            <span className={`rounded-full px-2 py-0.5 font-medium ${severityBadge(summary.severity)}`}>
              总体级别：{severityLabel(summary.severity)}（{summary.severity}）
            </span>
            <span>
              查询上限：工作项 {result.limits?.max_work_items} · 历史事件 {result.limits?.max_history_events} · 每类事项 {result.limits?.max_items_per_diagnosis}
            </span>
            <span>生成时间：{result.generated_at}</span>
          </div>
          {(result.recommendations ?? []).length > 0 && (
            <div className="rounded-lg border border-indigo-100 bg-indigo-50/50 p-3 text-xs text-indigo-900">
              <div className="font-medium">改进建议</div>
              <ul className="mt-1 list-disc pl-5">
                {result.recommendations.map((rec) => <li key={rec}>{rec}</li>)}
              </ul>
            </div>
          )}
        </div>
      </SectionCard>

      {diagnoses.length === 0 ? (
        <div className="rounded-xl border border-dashed border-gray-300 bg-white p-8 text-center text-sm text-gray-400">
          当前项目暂无流程诊断分类数据
        </div>
      ) : (
        diagnoses.map((category) => (
          <SectionCard
            key={category.kind}
            title={`${category.title || category.kind}（命中 ${category.count} 项）`}
            icon={Activity}
            action={
              <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${severityBadge(category.severity)}`}>
                {severityLabel(category.severity)}
              </span>
            }
          >
            <div className="space-y-3">
              {category.recommendation && (
                <p className="text-xs text-gray-600">建议：{category.recommendation}</p>
              )}
              {category.truncated && (
                <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
                  命中数超过每类上限，仅展示前 {category.items?.length ?? 0} 项。
                </p>
              )}
              {(!category.items || category.items.length === 0) ? (
                <div className="rounded-lg border border-dashed border-gray-200 p-4 text-center text-xs text-gray-400">
                  未发现可定位事项
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[760px] text-left text-sm">
                    <thead>
                      <tr className="border-b border-gray-100 text-xs text-gray-500">
                        <th className="px-3 py-2 font-medium">工作项</th>
                        <th className="px-3 py-2 font-medium">状态</th>
                        <th className="px-3 py-2 font-medium">等待天数</th>
                        <th className="px-3 py-2 font-medium">流转 / 返工</th>
                        <th className="px-3 py-2 font-medium">级别</th>
                        <th className="px-3 py-2 font-medium">原因</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(category.items ?? []).map((item) => (
                        <tr key={item.id || item.work_item_id} className="border-b border-gray-50 align-top last:border-0">
                          <td className="px-3 py-2">
                            <Link
                              to={`/work-items?focus=${encodeURIComponent(item.work_item_id)}`}
                              className="font-medium text-indigo-600 hover:underline"
                            >
                              {item.title || item.work_item_id}
                            </Link>
                            <div className="mt-0.5 font-mono text-[11px] text-gray-400">{item.work_item_id}</div>
                          </td>
                          <td className="px-3 py-2 text-gray-700">{item.status}</td>
                          <td className="px-3 py-2 text-gray-700">{fmtNum(item.waiting_days, 1)} 天</td>
                          <td className="px-3 py-2 text-gray-700">{item.transition_count} / {item.rework_count}</td>
                          <td className="px-3 py-2">
                            <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${severityBadge(item.severity)}`}>
                              {severityLabel(item.severity)}
                            </span>
                          </td>
                          <td className="px-3 py-2 text-xs text-gray-600">
                            {(item.reasons ?? []).length > 0 ? (item.reasons ?? []).join('；') : '—'}
                            {item.last_status_changed_at && (
                              <div className="mt-0.5 text-[11px] text-gray-400">最近流转：{item.last_status_changed_at}</div>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </SectionCard>
        ))
      )}
    </div>
  );
}

export default function ImpactDiagnosis({ projectId }: { projectId: string }) {
  const [impact, setImpact] = useState<ImpactReport | null>(null);
  const [flow, setFlow] = useState<FlowDiagnosisResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [impactError, setImpactError] = useState('');
  const [flowError, setFlowError] = useState('');
  const requestSeq = useRef(0);

  const load = useCallback(async () => {
    const seq = ++requestSeq.current;
    setLoading(true);
    setImpactError('');
    setFlowError('');
    const [impactRes, flowRes] = await Promise.allSettled([
      api.get(`/ai-governance/projects/${projectId}/coding-impact`, { params: { days: 30 } }),
      api.get(`/ai-governance/projects/${projectId}/flow-diagnosis`),
    ]);
    if (seq !== requestSeq.current) return;
    if (impactRes.status === 'fulfilled') {
      setImpact(impactRes.value.data as ImpactReport);
    } else {
      setImpact(null);
      setImpactError(errorDetail(impactRes.reason, '加载 Coding Impact 对比失败'));
    }
    if (flowRes.status === 'fulfilled') {
      setFlow(flowRes.value.data as FlowDiagnosisResult);
    } else {
      setFlow(null);
      setFlowError(errorDetail(flowRes.reason, '加载流程诊断失败'));
    }
    setLoading(false);
  }, [projectId]);

  useEffect(() => {
    setImpact(null);
    setFlow(null);
    void load();
    return () => {
      requestSeq.current += 1;
    };
  }, [load]);

  return (
    <div className="space-y-4" data-testid="impact-diagnosis">
      <SectionCard
        title="AI 影响对比与流程诊断"
        icon={GitCompare}
        action={
          <button
            onClick={() => void load()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
          >
            {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />} 刷新
          </button>
        }
      >
        <p className="text-xs text-gray-500">
          仅基于当前项目最近 30 天的观测数据，展示 AI 辅助与非 AI 队列的指标差异及可定位的流程诊断事项。缺值表示无分母或数据不完整，不会按 0 展示。
        </p>
      </SectionCard>

      {loading && !impact && !flow ? (
        <div className="flex items-center gap-2 rounded-xl border border-gray-100 bg-white p-8 text-sm text-gray-400 shadow-sm">
          <Loader2Placeholder /> 加载影响对比与流程诊断中...
        </div>
      ) : (
        <>
          {impactError && (
            <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">{impactError}</div>
          )}
          {impact ? (
            <ImpactSection report={impact} />
          ) : !impactError && !loading ? (
            <div className="rounded-xl border border-dashed border-gray-300 bg-white p-8 text-center text-sm text-gray-400">
              当前项目暂无 Coding Impact 对比数据
            </div>
          ) : null}

          {flowError && (
            <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">{flowError}</div>
          )}
          {flow ? (
            <FlowSection result={flow} />
          ) : !flowError && !loading ? (
            <div className="rounded-xl border border-dashed border-gray-300 bg-white p-8 text-center text-sm text-gray-400">
              当前项目暂无流程诊断数据
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}

function Loader2Placeholder() {
  return <Loader2 className="h-4 w-4 animate-spin" />;
}
