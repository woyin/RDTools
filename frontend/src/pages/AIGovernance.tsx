import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ClipboardList,
  Download,
  Edit2,
  FileCheck2,
  Gauge,
  GitCompare,
  Library,
  Link2,
  Loader2,
  Plus,
  RefreshCw,
  Save,
  ShieldCheck,
  Trash2,
  X,
  XCircle,
  type LucideIcon,
} from 'lucide-react';
import api, { aiApi, aiFinopsApi, projectsApi } from '../api/client';

const ImpactDiagnosis = lazy(() => import('../components/ImpactDiagnosis'));
const TeamBaseline = lazy(() => import('../components/TeamBaseline'));
const InterventionPanel = lazy(() => import('../components/InterventionPanel'));
const ManagementAssistant = lazy(() => import('../components/ManagementAssistant'));

interface Project {
  id: string;
  name: string;
}

interface GovernanceMetrics {
  project_id: string;
  window_days: number;
  review_lead_time_median_hours: number;
  review_lead_time_p90_hours: number;
  merged_pr_count: number;
  pending_review_backlog: number;
  rework_rate_14d_pct: number;
  total_lines_changed: number;
  total_rework_lines_14d: number;
  dod_blocked_count: number;
  dod_waived_count: number;
  dod_violation_count: number;
  spec_gate_blocked_count: number;
  governance_action_occurred: boolean;
  alert_level: string;
  alert_reasons: string[] | null;
}

interface PRMetric {
  id?: string;
  work_item_id?: string | null;
  repository_name: string;
  pr_number: number;
  pr_url: string;
  author_id?: string | null;
  reviewer_id?: string | null;
  ai_assisted: boolean;
  state: string;
  opened_at: string;
  merged_at?: string | null;
  lines_changed: number;
  rework_lines_14d: number;
}

interface PilotReport {
  generated_at: string;
  project_id: string;
  window_days: number;
  metrics: GovernanceMetrics;
  recent_gate_events: Record<string, unknown>[];
  recommendation: string;
}

interface DoDClause {
  key: string;
  label: string;
  description: string;
  requires_independent: boolean;
  requires_seen_red: boolean;
}

interface DoDPolicy {
  project_id: string;
  enabled_clauses: string[];
  enforce_on_done: boolean;
  require_spec_gate_on_start: boolean;
  max_pending_reviews_warn: number;
  max_pending_reviews_crit: number;
  rework_rate_warn_pct: number;
  rework_rate_crit_pct: number;
  updated_at?: string;
}

interface GateEvent {
  id: string;
  work_item_id: string;
  gate_type: string;
  outcome: string;
  missing_clauses: string[] | null;
  target_status: string;
  reason: string;
  created_at: string;
}

export interface SpecGate {
  work_item_id: string;
  project_id: string;
  problem_statement: string;
  acceptance_criteria: string;
  non_goals: string;
  success_metrics: string;
  context_links: string[] | null;
  ai_involvement: string;
  ai_tool_used: string;
  human_reviewed_by?: string | null;
  human_reviewed_at?: string | null;
  confirmed_by?: string | null;
  confirmed_at?: string | null;
  revision: number;
  missing_fields: string[] | null;
  ready: boolean;
}

interface SharedContext {
  id: string;
  project_id?: string | null;
  title: string;
  category: string;
  content: string;
  source_url: string;
  version: number;
  is_active: boolean;
  updated_at?: string;
}

interface PRMetricForm {
  repository_name: string;
  pr_number: string;
  pr_url: string;
  state: string;
  ai_assisted: boolean;
  lines_changed: string;
  rework_lines_14d: string;
  opened_at: string;
  merged_at: string;
  author_id: string;
  reviewer_id: string;
  work_item_id: string;
}

interface SpecForm {
  problem_statement: string;
  acceptance_criteria: string;
  non_goals: string;
  success_metrics: string;
  context_links_text: string;
  ai_involvement: string;
  ai_tool_used: string;
}

interface ContextForm {
  title: string;
  category: string;
  content: string;
  source_url: string;
}

type TabKey = 'metrics' | 'dod' | 'spec' | 'contexts' | 'impact' | 'baseline' | 'interventions' | 'assistant';

const tabs: { key: TabKey; label: string; icon: LucideIcon }[] = [
  { key: 'metrics', label: '试点观测基线', icon: Gauge },
  { key: 'dod', label: '下游 DoD 门禁', icon: ShieldCheck },
  { key: 'spec', label: '上游规格确认', icon: FileCheck2 },
  { key: 'contexts', label: '共享上下文库', icon: Library },
  { key: 'impact', label: 'AI 影响与流程诊断', icon: GitCompare },
  { key: 'baseline', label: '团队基线', icon: Gauge },
  { key: 'interventions', label: '风险干预', icon: AlertTriangle },
  { key: 'assistant', label: '管理助手', icon: Bot },
];

const tabGroups: { label: string; keys: TabKey[] }[] = [
  { label: '观测与门禁', keys: ['metrics', 'dod', 'spec'] },
  { label: '知识与诊断', keys: ['contexts', 'impact', 'baseline'] },
  { label: '干预与助手', keys: ['interventions', 'assistant'] },
];

const tabAliases: Record<string, TabKey> = {
  '试点观测基线': 'metrics',
  '下游 DoD 门禁': 'dod',
  '上游规格确认': 'spec',
  '共享上下文库': 'contexts',
  'AI 影响与流程诊断': 'impact',
  '团队基线': 'baseline',
  '风险干预': 'interventions',
  '管理助手': 'assistant',
  'team-baseline': 'baseline',
  'impact-diagnosis': 'impact',
  'management-assistant': 'assistant',
  'shared-contexts': 'contexts',
  'spec-gate': 'spec',
  'dod-gate': 'dod',
  'pr-metrics': 'metrics',
};

function resolveTabParam(value: string | null): TabKey | null {
  if (!value) return null;
  const raw = value.trim();
  const lower = raw.toLowerCase();
  if (tabs.some((item) => item.key === raw || item.key === lower)) {
    return tabs.find((item) => item.key === raw || item.key === lower)?.key ?? null;
  }
  return tabAliases[raw] ?? tabAliases[lower] ?? null;
}

const specReadinessFields: { key: string; label: string }[] = [
  { key: 'problem_statement', label: '问题陈述' },
  { key: 'acceptance_criteria', label: '可测验收标准' },
  { key: 'non_goals', label: '明确不做项' },
  { key: 'success_metrics', label: '成功指标与埋点' },
  { key: 'context_links', label: '上下文链接' },
];

const categoryLabels: Record<string, string> = {
  domain_rule: '领域规则',
  api_contract: '接口契约',
  architecture: '架构约定',
  constraint: '约束',
  glossary: '术语表',
};

const emptyPRForm: PRMetricForm = {
  repository_name: '',
  pr_number: '',
  pr_url: '',
  state: 'merged',
  ai_assisted: true,
  lines_changed: '0',
  rework_lines_14d: '0',
  opened_at: '',
  merged_at: '',
  author_id: '',
  reviewer_id: '',
  work_item_id: '',
};

function asArray<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[];
  if (data && typeof data === 'object') {
    const record = data as Record<string, unknown>;
    if (Array.isArray(record.items)) return record.items as T[];
    if (Array.isArray(record.data)) return record.data as T[];
  }
  return [];
}

function errorDetail(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: unknown; error?: unknown } } })?.response?.data;
  if (typeof detail?.detail === 'string') return detail.detail;
  if (typeof detail?.error === 'string') return detail.error;
  return fallback;
}

function num(value: number | undefined | null, digits = 2): string {
  if (typeof value !== 'number' || Number.isNaN(value)) return '0';
  return Number.isInteger(value) ? String(value) : value.toFixed(digits);
}

function downloadJSON(filename: string, payload: unknown): void {
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function alertTheme(level: string): { label: string; bar: string; badge: string } {
  if (level === 'red') {
    return { label: '红色预警（严重）', bar: 'bg-red-50 dark:bg-red-950/40 border-red-200 dark:border-red-800 text-red-800 dark:text-red-200', badge: 'bg-red-100 dark:bg-red-900/50 text-red-700 dark:text-red-300' };
  }
  if (level === 'yellow') {
    return { label: '黄色预警（关注）', bar: 'bg-amber-50 dark:bg-amber-950/40 border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-200', badge: 'bg-amber-100 dark:bg-amber-900/50 text-amber-800 dark:text-amber-200' };
  }
  return { label: '蓝色（正常）', bar: 'bg-blue-50 dark:bg-blue-950/40 border-blue-200 dark:border-blue-800 text-blue-800 dark:text-blue-200', badge: 'bg-blue-100 dark:bg-blue-900/50 text-blue-700 dark:text-blue-300' };
}

function outcomeBadge(outcome: string): string {
  if (outcome === 'blocked') return 'bg-red-100 dark:bg-red-900/50 text-red-700 dark:text-red-300';
  if (outcome === 'waived') return 'bg-amber-100 dark:bg-amber-900/50 text-amber-800 dark:text-amber-200';
  return 'bg-emerald-100 dark:bg-emerald-900/50 text-emerald-700 dark:text-emerald-300';
}

function outcomeLabel(outcome: string): string {
  if (outcome === 'blocked') return '已阻断';
  if (outcome === 'waived') return '已豁免';
  return '已通过';
}

function errorText(err: unknown, fallback: string): string {
  return errorDetail(err, fallback);
}

function SectionCard({ title, icon: Icon, action, children }: {
  title: string;
  icon: LucideIcon;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="rounded-xl border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold text-gray-900 dark:text-gray-100">
          <Icon className="h-4 w-4 text-indigo-500" /> {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

function RetryButton({ onRetry }: { onRetry: () => void }) {
  return (
    <button
      type="button"
      onClick={onRetry}
      className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-current/20 bg-white/70 px-3 py-1.5 text-xs font-medium hover:bg-white dark:bg-gray-800/70 dark:hover:bg-gray-700"
    >
      <RefreshCw className="h-3.5 w-3.5" /> 重试
    </button>
  );
}

function ErrorState({ message, onRetry, testId }: { message: string; onRetry?: () => void; testId?: string }) {
  return (
    <div
      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-200 dark:border-red-800 bg-red-50 dark:bg-red-950/40 px-4 py-3 text-sm text-red-700 dark:text-red-300"
      role="alert"
      data-testid={testId}
    >
      <span className="inline-flex items-center gap-2">
        <AlertTriangle className="h-4 w-4 shrink-0" /> {message}
      </span>
      {onRetry && <RetryButton onRetry={onRetry} />}
    </div>
  );
}

function EmptyState({ message, action }: { message: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 p-8 text-center text-sm text-gray-400 dark:text-gray-500">
      <span>{message}</span>
      {action}
    </div>
  );
}

function LoadingState({ message }: { message: string }) {
  return (
    <div className="flex items-center gap-2 rounded-xl border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-8 text-sm text-gray-400 dark:text-gray-500 shadow-sm">
      <Loader2 className="h-4 w-4 animate-spin" /> {message}
    </div>
  );
}

function Feedback({ error, success, onRetry }: { error: string; success: string; onRetry?: () => void }) {
  if (!error && !success) return null;
  return (
    <div className="space-y-2">
      {error && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-red-50 dark:bg-red-950/40 px-3 py-2 text-sm text-red-700 dark:text-red-300" role="alert">
          <span>{error}</span>
          {onRetry && <RetryButton onRetry={onRetry} />}
        </div>
      )}
      {success && <div className="rounded-lg bg-emerald-50 dark:bg-emerald-950/40 px-3 py-2 text-sm text-emerald-800 dark:text-emerald-200">{success}</div>}
    </div>
  );
}

function KpiCard({ title, value, subtitle, icon: Icon, tone }: {
  title: string;
  value: string;
  subtitle: string;
  icon: LucideIcon;
  tone: string;
}) {
  return (
    <div className="rounded-xl border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 shadow-sm">
      <div className="flex items-center justify-between">
        <span className="text-xs text-gray-500 dark:text-gray-400">{title}</span>
        <span className={`rounded-lg p-2 ${tone}`}>
          <Icon className="h-4 w-4" />
        </span>
      </div>
      <div className="mt-2 text-2xl font-bold text-gray-900 dark:text-gray-100">{value}</div>
      <div className="mt-1 text-xs text-gray-500 dark:text-gray-400">{subtitle}</div>
    </div>
  );
}

function AlertBanner({ metrics }: { metrics: GovernanceMetrics }) {
  const theme = alertTheme(metrics.alert_level);
  const reasons = metrics.alert_reasons ?? [];
  return (
    <div className={`rounded-xl border p-4 ${theme.bar}`} data-testid="alert-banner">
      <div className="flex flex-wrap items-center gap-2">
        <AlertTriangle className="h-4 w-4" />
        <span className="font-semibold">红黄蓝预警：{theme.label}</span>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${theme.badge}`}>
          {metrics.alert_level || 'green'}
        </span>
      </div>
      {reasons.length === 0 ? (
        <p className="mt-1 text-xs opacity-80">当前无触发阈值，待评审存量与返工率均在安全范围内。</p>
      ) : (
        <ul className="mt-1 list-disc pl-5 text-xs">
          {reasons.map((reason) => <li key={reason}>{reason}</li>)}
        </ul>
      )}
    </div>
  );
}

function PilotVerdictCard({ metrics, recommendation }: { metrics: GovernanceMetrics; recommendation: string }) {
  const occurred = metrics.governance_action_occurred;
  return (
    <div className="rounded-xl border border-indigo-100 dark:border-indigo-900 bg-indigo-50/50 dark:bg-indigo-950/30 p-5">
      <div className="flex items-center gap-2 font-semibold text-indigo-900 dark:text-indigo-200">
        <ClipboardList className="h-4 w-4" /> 30 天试点判定
      </div>
      <div className="mt-3 flex items-start gap-3">
        {occurred ? (
          <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600 dark:text-emerald-400" />
        ) : (
          <XCircle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600 dark:text-amber-400" />
        )}
        <div>
          <div className="text-sm font-medium text-gray-900 dark:text-gray-100">
            治理动作是否真实发生：{occurred ? '是（已产生真实拦截）' : '否（尚未产生拦截动作）'}
          </div>
          <p className="mt-1 text-xs text-gray-600 dark:text-gray-300">
            DoD 拦截 {metrics.dod_blocked_count} 次 · 规格闸门拦截 {metrics.spec_gate_blocked_count} 次 ·
            豁免 {metrics.dod_waived_count} 次 · 窗口 {metrics.window_days} 天
          </p>
          {recommendation && <p className="mt-2 text-xs text-indigo-800 dark:text-indigo-200">复盘建议：{recommendation}</p>}
        </div>
      </div>
    </div>
  );
}

function PRMetricFormPanel({ projectId, onSaved, onCancel }: {
  projectId: string;
  onSaved: () => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState<PRMetricForm>(emptyPRForm);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const update = <K extends keyof PRMetricForm>(key: K, value: PRMetricForm[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const handleSubmit = async () => {
    setError('');
    if (!form.repository_name.trim() || !form.pr_number.trim()) {
      setError('请填写仓库名称与 PR 编号');
      return;
    }
    setSaving(true);
    try {
      const payload: Record<string, unknown> = {
        repository_name: form.repository_name.trim(),
        pr_number: Number(form.pr_number),
        pr_url: form.pr_url.trim(),
        state: form.state,
        ai_assisted: form.ai_assisted,
        lines_changed: Number(form.lines_changed || 0),
        rework_lines_14d: Number(form.rework_lines_14d || 0),
      };
      if (form.opened_at) payload.opened_at = new Date(form.opened_at).toISOString();
      if (form.merged_at) payload.merged_at = new Date(form.merged_at).toISOString();
      if (form.author_id.trim()) payload.author_id = form.author_id.trim();
      if (form.reviewer_id.trim()) payload.reviewer_id = form.reviewer_id.trim();
      if (form.work_item_id.trim()) payload.work_item_id = form.work_item_id.trim();
      await api.post(`/ai-governance/projects/${projectId}/pr-metrics`, payload);
      onSaved();
    } catch (err) {
      setError(errorText(err, '录入 PR 指标失败'));
    } finally {
      setSaving(false);
    }
  };

  const inputClass = 'w-full rounded-lg border border-gray-300 dark:border-gray-600 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500';
  return (
    <div className="rounded-xl border border-indigo-100 dark:border-indigo-900 bg-indigo-50/40 dark:bg-indigo-950/30 p-4" data-testid="pr-metric-form">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="flex items-center gap-2 text-sm font-semibold text-gray-900 dark:text-gray-100">
          <Plus className="h-4 w-4 text-indigo-500" /> 录入 / 同步 PR 指标
        </h3>
        <button onClick={onCancel} className="rounded p-1 text-gray-400 dark:text-gray-500 hover:bg-white dark:hover:bg-gray-700 hover:text-gray-600 dark:hover:text-gray-200" aria-label="关闭录入表单">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        <label className="text-xs text-gray-600 dark:text-gray-300">
          仓库名称 *
          <input className={inputClass} value={form.repository_name} onChange={(e) => update('repository_name', e.target.value)} placeholder="rdtools/backend" />
        </label>
        <label className="text-xs text-gray-600 dark:text-gray-300">
          PR 编号 *
          <input className={inputClass} type="number" min={1} value={form.pr_number} onChange={(e) => update('pr_number', e.target.value)} placeholder="123" />
        </label>
        <label className="text-xs text-gray-600 dark:text-gray-300">
          PR 链接
          <input className={inputClass} value={form.pr_url} onChange={(e) => update('pr_url', e.target.value)} placeholder="https://..." />
        </label>
        <label className="text-xs text-gray-600 dark:text-gray-300">
          状态
          <select className={inputClass} value={form.state} onChange={(e) => update('state', e.target.value)}>
            <option value="merged">已合并 merged</option>
            <option value="open">待评审 open</option>
            <option value="closed">已关闭 closed</option>
          </select>
        </label>
        <label className="text-xs text-gray-600 dark:text-gray-300">
          变更行数
          <input className={inputClass} type="number" min={0} value={form.lines_changed} onChange={(e) => update('lines_changed', e.target.value)} />
        </label>
        <label className="text-xs text-gray-600 dark:text-gray-300">
          14 天返工行数
          <input className={inputClass} type="number" min={0} value={form.rework_lines_14d} onChange={(e) => update('rework_lines_14d', e.target.value)} />
        </label>
        <label className="text-xs text-gray-600 dark:text-gray-300">
          开启时间
          <input className={inputClass} type="datetime-local" value={form.opened_at} onChange={(e) => update('opened_at', e.target.value)} />
        </label>
        <label className="text-xs text-gray-600 dark:text-gray-300">
          合并时间
          <input className={inputClass} type="datetime-local" value={form.merged_at} onChange={(e) => update('merged_at', e.target.value)} />
        </label>
        <label className="flex items-center gap-2 pt-5 text-xs text-gray-600 dark:text-gray-300">
          <input type="checkbox" checked={form.ai_assisted} onChange={(e) => update('ai_assisted', e.target.checked)} className="h-4 w-4 rounded border-gray-300 dark:border-gray-600" />
          AI 辅助生成
        </label>
        <label className="text-xs text-gray-600 dark:text-gray-300">
          作者 ID
          <input className={inputClass} value={form.author_id} onChange={(e) => update('author_id', e.target.value)} />
        </label>
        <label className="text-xs text-gray-600 dark:text-gray-300">
          评审人 ID
          <input className={inputClass} value={form.reviewer_id} onChange={(e) => update('reviewer_id', e.target.value)} />
        </label>
        <label className="text-xs text-gray-600 dark:text-gray-300">
          关联工作项 ID
          <input className={inputClass} value={form.work_item_id} onChange={(e) => update('work_item_id', e.target.value)} />
        </label>
      </div>
      <Feedback error={error} success="" />
      <div className="mt-3 flex gap-2">
        <button
          onClick={handleSubmit}
          disabled={saving}
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 dark:bg-indigo-500 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
          保存 PR 指标
        </button>
        <button onClick={onCancel} className="rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 px-4 py-2 text-sm text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700/60">
          取消
        </button>
      </div>
    </div>
  );
}

function PRMetricTable({ items }: { items: PRMetric[] }) {
  if (items.length === 0) {
    return <EmptyState message="暂无 PR 指标记录" />;
  }
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-left text-sm">
        <thead className="border-b border-gray-100 dark:border-gray-700 text-xs text-gray-400 dark:text-gray-500">
          <tr>
            <th className="py-2 pr-4">PR</th>
            <th className="py-2 pr-4">状态</th>
            <th className="py-2 pr-4">AI 辅助</th>
            <th className="py-2 pr-4">变更行数</th>
            <th className="py-2 pr-4">14 天返工行</th>
            <th className="py-2">开启时间</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={`${item.repository_name}-${item.pr_number}`} className="border-b border-gray-50 dark:border-gray-700/60 last:border-0">
              <td className="py-2 pr-4">
                <div className="font-medium text-gray-900 dark:text-gray-100">{item.repository_name} #{item.pr_number}</div>
                {item.pr_url && (
                  <a href={item.pr_url} target="_blank" rel="noreferrer" className="text-xs text-indigo-600 dark:text-indigo-400 hover:underline">{item.pr_url}</a>
                )}
              </td>
              <td className="py-2 pr-4 text-xs text-gray-600 dark:text-gray-300">{item.state}</td>
              <td className="py-2 pr-4 text-xs text-gray-600 dark:text-gray-300">{item.ai_assisted ? '是' : '否'}</td>
              <td className="py-2 pr-4 text-xs text-gray-600 dark:text-gray-300">{item.lines_changed}</td>
              <td className="py-2 pr-4 text-xs text-gray-600 dark:text-gray-300">{item.rework_lines_14d}</td>
              <td className="py-2 text-xs text-gray-500 dark:text-gray-400">{item.opened_at ? item.opened_at.slice(0, 10) : '-'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface AIFinOpsReport {
  project_id: string;
  window_days: number;
  total_ai_tokens: number;
  estimated_cost_usd: number | null;
  cost_status: 'known' | 'unknown' | 'no_data' | string;
  drafts_generated: number;
  drafts_adopted: number;
  adoption_rate_pct: number | null;
  completed_work_items: number;
  cost_per_completed_item_usd: number | null;
  rework_rate_14d_pct: number;
  dod_blocked_count: number;
  labor_hours: number;
  labor_cost_usd: number | null;
  rework_hours: number;
  rework_cost_usd: number | null;
  saved_hours: number | null;
  net_benefit_usd: number | null;
  roi_pct: number | null;
  benefit_hourly_rate_usd: number | null;
  effort_input_count: number;
}

interface AIEffortInput {
  id: string;
  project_id: string;
  work_item_id?: string | null;
  sprint_id?: string | null;
  user_id?: string | null;
  hours: number;
  source: string;
  occurred_on: string;
  note: string;
  created_at?: string;
  updated_at?: string;
}

const costStatusLabels: Record<string, string> = {
  known: '已计量',
  unknown: '部分未知',
  no_data: '无数据',
};

const costStatusStyles: Record<string, string> = {
  known: 'bg-green-50 text-green-700 border-green-200 dark:bg-green-950/40 dark:text-green-300 dark:border-green-800',
  unknown: 'bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-950/40 dark:text-amber-200 dark:border-amber-800',
  no_data: 'bg-gray-100 text-gray-600 border-gray-200 dark:bg-gray-800 dark:text-gray-300 dark:border-gray-600',
};

/** 未知(null) 与真实的 0 必须区分显示。 */
function moneyOrUnknown(value: number | null | undefined): string {
  return value === null || value === undefined ? '未知' : `$${value.toFixed(2)}`;
}

function pctOrUnknown(value: number | null | undefined): string {
  return value === null || value === undefined ? '未知' : `${num(value, 1)}%`;
}

function hoursOrUnknown(value: number | null | undefined): string {
  return value === null || value === undefined ? '未知' : `${num(value, 2)} h`;
}

function statusOf(err: unknown): number | undefined {
  return (err as { response?: { status?: number } })?.response?.status;
}

function localToday(offsetDays = 0): string {
  const date = new Date();
  date.setDate(date.getDate() + offsetDays);
  const tz = date.getTimezoneOffset() * 60_000;
  return new Date(date.getTime() - tz).toISOString().slice(0, 10);
}

function FinOpsRatePanel({ projectId, report, onSaved }: { projectId: string; report: AIFinOpsReport; onSaved: () => Promise<void> | void }) {
  const [rateInput, setRateInput] = useState('');
  const [rateSaving, setRateSaving] = useState(false);
  const [rateError, setRateError] = useState('');
  const [rateSuccess, setRateSuccess] = useState('');
  const justSavedRate = useRef<number | null | undefined>(undefined);

  useEffect(() => {
    const rate = report.benefit_hourly_rate_usd;
    setRateInput(rate === null || rate === undefined ? '' : String(rate));
    setRateError('');
    // Keep the success notice visible when the reload merely reflects the
    // value just saved; clear it only when the report changes externally.
    if (justSavedRate.current !== undefined && rate === justSavedRate.current) {
      justSavedRate.current = undefined;
      return;
    }
    justSavedRate.current = undefined;
    setRateSuccess('');
  }, [report.benefit_hourly_rate_usd]);

  const saveRate = async () => {
    if (rateSaving) return;
    setRateError('');
    setRateSuccess('');
    const trimmed = rateInput.trim();
    let value: number | null = null;
    if (trimmed !== '') {
      const parsed = Number(trimmed);
      if (!Number.isFinite(parsed) || parsed < 0) {
        setRateError('费率必须为非负数字，或留空表示未知');
        return;
      }
      value = parsed;
    }
    setRateSaving(true);
    try {
      await aiFinopsApi.setRate(projectId, { benefit_hourly_rate_usd: value });
      justSavedRate.current = value;
      setRateSuccess(value === null ? '已清除费率（收益相关指标显示为未知）' : `费率已保存为 $${value.toFixed(2)}/小时`);
      await onSaved();
    } catch (err) {
      if (statusOf(err) === 403) setRateError('缺少 ai_finops 编辑授权，无法设置费率');
      else if (statusOf(err) === 422) setRateError('费率不合法（必须为非负数字或 null）');
      else setRateError(errorText(err, '保存费率失败'));
    } finally {
      setRateSaving(false);
    }
  };

  return (
    <div className="rounded-xl border border-gray-100 dark:border-gray-700 bg-gray-50/60 dark:bg-gray-900/30 p-3">
      <h3 className="text-xs font-semibold text-gray-700 dark:text-gray-200">收益费率设置</h3>
      <p className="mt-1 text-[11px] text-gray-500 dark:text-gray-400">
        费率为空表示未知，此时人工成本、节省工时、净收益与 ROI 均显示为“未知”而不是 0。需要 ai_finops 编辑授权。
      </p>
      <div className="mt-2 flex flex-wrap items-end gap-2">
        <label className="grid gap-1 text-xs text-gray-500 dark:text-gray-400">
          小时费率（USD/h）
          <input
            aria-label="小时费率"
            type="number"
            min="0"
            step="0.01"
            value={rateInput}
            onChange={(event) => {
              setRateInput(event.target.value);
              setRateSuccess('');
            }}
            placeholder="留空表示未知"
            className="w-40 rounded-md border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm text-gray-800 dark:text-gray-100"
          />
        </label>
        <button
          type="button"
          onClick={() => void saveRate()}
          disabled={rateSaving}
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 dark:bg-indigo-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {rateSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />} 保存费率
        </button>
        <button
          type="button"
          onClick={() => {
            setRateInput('');
            setRateSuccess('');
          }}
          className="rounded-lg border border-gray-200 dark:border-gray-600 px-3 py-1.5 text-xs text-gray-600 dark:text-gray-300"
        >
          清空为未知
        </button>
      </div>
      {rateError && <p role="alert" className="mt-2 rounded-md bg-red-50 px-2 py-1 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300">{rateError}</p>}
      {rateSuccess && <p role="status" className="mt-2 rounded-md bg-green-50 px-2 py-1 text-xs text-green-700 dark:bg-green-950/40 dark:text-green-300">{rateSuccess}</p>}
    </div>
  );
}

function EffortInputsPanel({ projectId, efforts, effortsError, effortsForbidden, onReload, onChanged, onNotice }: {
  projectId: string;
  efforts: AIEffortInput[];
  effortsError: string;
  effortsForbidden: boolean;
  onReload: () => Promise<void> | void;
  onChanged: () => Promise<void>;
  onNotice: (message: string) => void;
}) {
  const [editingId, setEditingId] = useState('');
  const [hoursInput, setHoursInput] = useState('');
  const [occurredOn, setOccurredOn] = useState(localToday());
  const [source, setSource] = useState('manual');
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [actionError, setActionError] = useState('');
  const [deletingId, setDeletingId] = useState('');

  const resetForm = () => {
    setEditingId('');
    setHoursInput('');
    setOccurredOn(localToday());
    setSource('manual');
    setNote('');
    setActionError('');
  };

  const submit = async () => {
    if (saving) return;
    setActionError('');
    const hours = Number(hoursInput);
    if (!hoursInput.trim() || !Number.isFinite(hours) || hours <= 0 || hours > 1000) {
      setActionError('工时必须为大于 0 且不超过 1000 的数字');
      return;
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(occurredOn)) {
      setActionError('发生日期格式必须为 YYYY-MM-DD');
      return;
    }
    const body = { hours, occurred_on: occurredOn, source, note: note.trim() };
    setSaving(true);
    try {
      if (editingId) await aiFinopsApi.updateEffortInput(editingId, body);
      else await aiFinopsApi.createEffortInput(projectId, body);
      onNotice(editingId ? '人工投入记录已更新' : '人工投入记录已添加');
      resetForm();
      await onChanged();
    } catch (err) {
      if (statusOf(err) === 403) setActionError('缺少 ai_finops 写入授权，无法保存人工投入');
      else if (statusOf(err) === 422) setActionError(errorText(err, '人工投入字段不合法，请检查工时与日期'));
      else setActionError(errorText(err, '保存人工投入失败'));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (inputId: string) => {
    if (deletingId) return;
    setActionError('');
    setDeletingId(inputId);
    try {
      await aiFinopsApi.deleteEffortInput(inputId);
      onNotice('人工投入记录已删除');
      if (editingId === inputId) resetForm();
      await onChanged();
    } catch (err) {
      if (statusOf(err) === 403) setActionError('缺少 ai_finops 删除授权，无法删除人工投入');
      else setActionError(errorText(err, '删除人工投入失败'));
    } finally {
      setDeletingId('');
    }
  };

  const startEdit = (item: AIEffortInput) => {
    setEditingId(item.id);
    setHoursInput(String(item.hours));
    setOccurredOn(item.occurred_on);
    setSource(item.source || 'manual');
    setNote(item.note || '');
    setActionError('');
  };

  return (
    <div className="rounded-xl border border-gray-100 dark:border-gray-700 p-3">
      <h3 className="text-xs font-semibold text-gray-700 dark:text-gray-200">人工投入记录（{efforts.length}）</h3>
      {effortsForbidden && <ErrorState message={effortsError} testId="efforts-forbidden" />}
      {!effortsForbidden && effortsError && <ErrorState message={effortsError} onRetry={() => void onReload()} testId="efforts-error" />}
      {!effortsForbidden && !effortsError && efforts.length === 0 && (
        <p className="mt-2 text-xs text-gray-400 dark:text-gray-500">当前项目暂无人工投入记录</p>
      )}
      {efforts.length > 0 && (
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-xs text-gray-600 dark:text-gray-300">
            <thead>
              <tr className="text-left text-gray-500 dark:text-gray-400">
                <th className="py-1 pr-3 font-medium">日期</th>
                <th className="py-1 pr-3 font-medium">工时</th>
                <th className="py-1 pr-3 font-medium">来源</th>
                <th className="py-1 pr-3 font-medium">备注</th>
                <th className="py-1 font-medium">操作</th>
              </tr>
            </thead>
            <tbody>
              {efforts.map((item) => (
                <tr key={item.id} className="border-t border-gray-100 dark:border-gray-700">
                  <td className="py-1 pr-3">{item.occurred_on}</td>
                  <td className="py-1 pr-3">{num(item.hours, 2)} h</td>
                  <td className="py-1 pr-3">{item.source === 'rework' ? '返工' : '手动'}</td>
                  <td className="py-1 pr-3">{item.note || '—'}</td>
                  <td className="py-1">
                    <div className="flex gap-1">
                      <button
                        type="button"
                        aria-label={`编辑 ${item.occurred_on} 的记录`}
                        onClick={() => startEdit(item)}
                        className="rounded border border-gray-200 dark:border-gray-600 px-2 py-0.5 text-[11px] text-gray-600 dark:text-gray-300"
                      >
                        <Edit2 className="inline h-3 w-3" /> 编辑
                      </button>
                      <button
                        type="button"
                        aria-label={`删除 ${item.occurred_on} 的记录`}
                        disabled={deletingId === item.id}
                        onClick={() => void remove(item.id)}
                        className="rounded border border-red-200 dark:border-red-800 px-2 py-0.5 text-[11px] text-red-600 dark:text-red-300 disabled:opacity-50"
                      >
                        {deletingId === item.id ? <Loader2 className="inline h-3 w-3 animate-spin" /> : <Trash2 className="inline h-3 w-3" />} 删除
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {!effortsForbidden && (
        <div className="mt-3 flex flex-wrap items-end gap-2 border-t border-gray-100 dark:border-gray-700 pt-3">
          <label className="grid gap-1 text-xs text-gray-500 dark:text-gray-400">
            工时
            <input
              aria-label="人工投入工时"
              type="number"
              min="0"
              max="1000"
              step="0.25"
              value={hoursInput}
              onChange={(event) => setHoursInput(event.target.value)}
              className="w-28 rounded-md border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm text-gray-800 dark:text-gray-100"
            />
          </label>
          <label className="grid gap-1 text-xs text-gray-500 dark:text-gray-400">
            发生日期
            <input
              aria-label="人工投入日期"
              type="date"
              value={occurredOn}
              onChange={(event) => setOccurredOn(event.target.value)}
              className="rounded-md border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm text-gray-800 dark:text-gray-100"
            />
          </label>
          <label className="grid gap-1 text-xs text-gray-500 dark:text-gray-400">
            来源
            <select
              aria-label="人工投入来源"
              value={source}
              onChange={(event) => setSource(event.target.value)}
              className="rounded-md border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm text-gray-800 dark:text-gray-100"
            >
              <option value="manual">手动</option>
              <option value="rework">返工</option>
            </select>
          </label>
          <label className="grid gap-1 text-xs text-gray-500 dark:text-gray-400">
            备注
            <input
              aria-label="人工投入备注"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              className="w-48 rounded-md border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm text-gray-800 dark:text-gray-100"
            />
          </label>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 dark:bg-indigo-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : editingId ? <Save className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
            {editingId ? '保存修改' : '添加人工投入'}
          </button>
          {editingId && (
            <button
              type="button"
              onClick={resetForm}
              className="inline-flex items-center gap-1 rounded-lg border border-gray-200 dark:border-gray-600 px-3 py-1.5 text-xs text-gray-600 dark:text-gray-300"
            >
              <X className="h-3.5 w-3.5" /> 取消编辑
            </button>
          )}
        </div>
      )}
      {actionError && <p role="alert" className="mt-2 rounded-md bg-red-50 px-2 py-1 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300">{actionError}</p>}
    </div>
  );
}

function FinOpsCard({ projectId }: { projectId: string }) {
  const [report, setReport] = useState<AIFinOpsReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [forbidden, setForbidden] = useState(false);
  const [success, setSuccess] = useState('');
  const [efforts, setEfforts] = useState<AIEffortInput[]>([]);
  const [effortsError, setEffortsError] = useState('');
  const [effortsForbidden, setEffortsForbidden] = useState(false);
  const [pilotSubmitting, setPilotSubmitting] = useState(false);
  const [pilotError, setPilotError] = useState('');
  const [pilotNotice, setPilotNotice] = useState('');

  const loadReport = useCallback(async () => {
    setLoading(true);
    setError('');
    setForbidden(false);
    try {
      const res = await aiFinopsApi.report(projectId, { days: 30 });
      setReport(res.data as AIFinOpsReport);
    } catch (err) {
      setReport(null);
      if (statusOf(err) === 403) {
        setForbidden(true);
        setError('当前账号未获得 ai_finops 查看授权（该资源为显式授权，项目所有者也不能自动查看）');
      } else {
        setError(errorText(err, '加载成本与收益数据失败'));
      }
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  const loadEfforts = useCallback(async () => {
    setEffortsError('');
    setEffortsForbidden(false);
    try {
      const res = await aiFinopsApi.listEffortInputs(projectId, { limit: 100 });
      setEfforts(asArray<AIEffortInput>(res.data));
    } catch (err) {
      setEfforts([]);
      if (statusOf(err) === 403) {
        setEffortsForbidden(true);
        setEffortsError('当前账号未获得 ai_finops 查看授权，无法读取人工投入记录');
      } else {
        setEffortsError(errorText(err, '加载人工投入记录失败'));
      }
    }
  }, [projectId]);

  const reloadAll = useCallback(async () => {
    await Promise.all([loadReport(), loadEfforts()]);
  }, [loadReport, loadEfforts]);

  useEffect(() => {
    setReport(null);
    setSuccess('');
    setPilotError('');
    setPilotNotice('');
    void reloadAll();
  }, [reloadAll]);

  const createPilotDraft = async () => {
    if (pilotSubmitting) return;
    setPilotError('');
    setPilotNotice('');
    setPilotSubmitting(true);
    try {
      const res = await aiApi.createProjectReportDraft({
        project_id: projectId,
        report_type: 'pilot',
        date_from: localToday(-29),
        date_to: localToday(),
      });
      const taskId = (res.data as { task_id?: string })?.task_id;
      setPilotNotice(taskId ? `已提交试点报告草稿生成任务（${taskId}），请到项目报告草稿中查看并审核发布` : '已提交试点报告草稿生成任务，请到项目报告草稿中查看');
    } catch (err) {
      if (statusOf(err) === 403) setPilotError('缺少报告生成权限，无法创建试点报告草稿');
      else setPilotError(errorText(err, '创建试点报告草稿失败'));
    } finally {
      setPilotSubmitting(false);
    }
  };

  const statusKey = report?.cost_status ?? 'no_data';
  const statusLabel = costStatusLabels[statusKey] ?? report?.cost_status ?? '无数据';
  const statusStyle = costStatusStyles[statusKey] ?? costStatusStyles.no_data;

  return (
    <SectionCard
      title="成本与收益（FinOps）"
      icon={ClipboardList}
      action={
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => void reloadAll()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700 disabled:opacity-50"
          >
            {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />} 刷新
          </button>
          <button
            type="button"
            onClick={() => void createPilotDraft()}
            disabled={pilotSubmitting}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 dark:border-indigo-800 bg-indigo-50 dark:bg-indigo-950/40 px-3 py-1.5 text-xs font-medium text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100 disabled:opacity-50"
          >
            {pilotSubmitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileCheck2 className="h-3.5 w-3.5" />} 生成试点报告草稿
          </button>
        </div>
      }
    >
      <div data-testid="finops-card" className="space-y-4">
        {pilotError && <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300">{pilotError}</p>}
        {pilotNotice && <p role="status" className="rounded-md bg-green-50 px-3 py-2 text-xs text-green-700 dark:bg-green-950/40 dark:text-green-300">{pilotNotice}</p>}
        {success && <p role="status" className="rounded-md bg-green-50 px-3 py-2 text-xs text-green-700 dark:bg-green-950/40 dark:text-green-300">{success}</p>}

        {loading && !report && !forbidden && <LoadingState message="加载成本与收益数据中..." />}
        {forbidden && <ErrorState message={error} testId="finops-forbidden" />}
        {!forbidden && error && <ErrorState message={error} onRetry={() => void loadReport()} testId="finops-error" />}

        {report && (
          <>
            <div className="flex flex-wrap items-center gap-2 text-xs text-gray-600 dark:text-gray-300">
              <span>统计窗口：最近 {report.window_days} 天</span>
              <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${statusStyle}`} data-testid="finops-cost-status">
                成本状态：{statusLabel}
              </span>
              <span>AI Token：{report.total_ai_tokens}</span>
              <span>草稿 {report.drafts_generated} 份 / 采纳 {report.drafts_adopted} 份</span>
              <span>人工投入记录 {report.effort_input_count} 条</span>
            </div>

            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
              <KpiCard
                title="AI 成本估算"
                value={moneyOrUnknown(report.estimated_cost_usd)}
                subtitle={`已完成事项 ${report.completed_work_items} 个 · 单位成本 ${moneyOrUnknown(report.cost_per_completed_item_usd)}`}
                icon={Gauge}
                tone="bg-indigo-50 dark:bg-indigo-950/40 text-indigo-600 dark:text-indigo-400"
              />
              <KpiCard
                title="人工成本"
                value={moneyOrUnknown(report.labor_cost_usd)}
                subtitle={`工时 ${hoursOrUnknown(report.labor_hours)} · 费率 ${moneyOrUnknown(report.benefit_hourly_rate_usd)}/h`}
                icon={ClipboardList}
                tone="bg-blue-50 dark:bg-blue-950/40 text-blue-600"
              />
              <KpiCard
                title="返工成本"
                value={moneyOrUnknown(report.rework_cost_usd)}
                subtitle={`返工工时 ${hoursOrUnknown(report.rework_hours)} · 14 天返工率 ${num(report.rework_rate_14d_pct)}%`}
                icon={AlertTriangle}
                tone="bg-amber-50 dark:bg-amber-950/40 text-amber-600 dark:text-amber-400"
              />
              <KpiCard
                title="净收益 / ROI"
                value={moneyOrUnknown(report.net_benefit_usd)}
                subtitle={`ROI ${pctOrUnknown(report.roi_pct)} · 节省工时 ${hoursOrUnknown(report.saved_hours)} · 采纳率 ${pctOrUnknown(report.adoption_rate_pct)}`}
                icon={CheckCircle2}
                tone="bg-green-50 dark:bg-green-950/40 text-green-600 dark:text-green-400"
              />
            </div>

            <FinOpsRatePanel projectId={projectId} report={report} onSaved={loadReport} />
          </>
        )}

        <EffortInputsPanel
          projectId={projectId}
          efforts={efforts}
          effortsError={effortsError}
          effortsForbidden={effortsForbidden}
          onReload={loadEfforts}
          onChanged={async () => { await Promise.all([loadEfforts(), loadReport()]); }}
          onNotice={setSuccess}
        />
      </div>
    </SectionCard>
  );
}


function MetricsTab({ projectId }: { projectId: string }) {
  const [metrics, setMetrics] = useState<GovernanceMetrics | null>(null);
  const [prMetrics, setPrMetrics] = useState<PRMetric[]>([]);
  const [recommendation, setRecommendation] = useState('');
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [mRes, prRes] = await Promise.all([
        api.get(`/ai-governance/projects/${projectId}/metrics`, { params: { days: 30 } }),
        api.get(`/ai-governance/projects/${projectId}/pr-metrics`),
      ]);
      setMetrics(mRes.data as GovernanceMetrics);
      setPrMetrics(asArray<PRMetric>(prRes.data));
    } catch (err) {
      setError(errorText(err, '加载试点观测基线失败'));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSync = async () => {
    setSyncing(true);
    setError('');
    setSuccess('');
    try {
      const res = await api.post(`/ai-governance/projects/${projectId}/sync-alerts`, { days: 30 }, { params: { days: 30 } });
      const alerts = asArray<Record<string, unknown>>(res.data);
      setSuccess(alerts.length > 0 ? `已触发同步，产生/更新 ${alerts.length} 条预警` : '预警同步完成，当前无需新增预警');
      await load();
    } catch (err) {
      setError(errorText(err, '触发红黄蓝预警同步失败'));
    } finally {
      setSyncing(false);
    }
  };

  const handleExport = async () => {
    setExporting(true);
    setError('');
    setSuccess('');
    try {
      const res = await api.get(`/ai-governance/projects/${projectId}/pilot-report`, { params: { days: 30 } });
      const report = res.data as PilotReport;
      setRecommendation(report.recommendation || '');
      downloadJSON(`ai-governance-pilot-report-${projectId}-${new Date().toISOString().slice(0, 10)}.json`, report);
      setSuccess('30 天试点复盘报告已导出');
    } catch (err) {
      setError(errorText(err, '导出试点复盘报告失败'));
    } finally {
      setExporting(false);
    }
  };

  const handlePrSaved = async () => {
    setShowForm(false);
    setSuccess('PR 指标已录入并同步');
    await load();
  };

  if (loading && !metrics) {
    return <LoadingState message="加载试点观测基线中..." />;
  }

  if (!metrics) {
    return (
      <SectionCard title="试点观测基线" icon={Gauge}>
        {error ? <ErrorState message={error} onRetry={() => void load()} /> : <EmptyState message="暂无观测数据" />}
      </SectionCard>
    );
  }

  return (
    <div className="space-y-4">
      <Feedback error={error} success={success} onRetry={() => void load()} />
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          title="评审前置时间"
          value={`${num(metrics.review_lead_time_median_hours)} h`}
          subtitle={`中位 P50 · P90 ${num(metrics.review_lead_time_p90_hours)} h · 已合并 ${metrics.merged_pr_count} 个 PR`}
          icon={RefreshCw}
          tone="bg-indigo-50 dark:bg-indigo-950/40 text-indigo-600 dark:text-indigo-400"
        />
        <KpiCard
          title="待评审存量"
          value={`${metrics.pending_review_backlog} 个`}
          subtitle="当前状态为 open 的 PR 数量"
          icon={ClipboardList}
          tone="bg-blue-50 dark:bg-blue-950/40 text-blue-600"
        />
        <KpiCard
          title="14 天返工率"
          value={`${num(metrics.rework_rate_14d_pct)}%`}
          subtitle={`返工 ${metrics.total_rework_lines_14d} / 变更 ${metrics.total_lines_changed} 行`}
          icon={AlertTriangle}
          tone="bg-amber-50 dark:bg-amber-950/40 text-amber-600 dark:text-amber-400"
        />
        <KpiCard
          title="DoD 拦截 / 违规次数"
          value={`${metrics.dod_violation_count} 次`}
          subtitle={`阻断 ${metrics.dod_blocked_count} · 豁免 ${metrics.dod_waived_count} · 规格拦截 ${metrics.spec_gate_blocked_count}`}
          icon={ShieldCheck}
          tone="bg-red-50 dark:bg-red-950/40 text-red-600 dark:text-red-400"
        />
      </div>

      <AlertBanner metrics={metrics} />

      <PilotVerdictCard metrics={metrics} recommendation={recommendation} />

      <FinOpsCard projectId={projectId} />

      <SectionCard
        title="试点动作"
        icon={RefreshCw}
        action={
          <div className="flex flex-wrap gap-2">
            <button
              onClick={handleSync}
              disabled={syncing}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 px-3 py-1.5 text-xs font-medium text-amber-800 dark:text-amber-200 hover:bg-amber-100 dark:hover:bg-amber-900/60 disabled:opacity-50"
            >
              {syncing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
              触发红黄蓝预警同步
            </button>
            <button
              onClick={handleExport}
              disabled={exporting}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 dark:border-indigo-800 bg-indigo-50 dark:bg-indigo-950/40 px-3 py-1.5 text-xs font-medium text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100 dark:hover:bg-indigo-900/60 disabled:opacity-50"
            >
              {exporting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
              导出 30 天试点复盘报告
            </button>
            <button
              onClick={() => setShowForm((prev) => !prev)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 dark:bg-indigo-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
            >
              <Plus className="h-3.5 w-3.5" /> 录入 / 同步 PR 指标
            </button>
          </div>
        }
      >
        <p className="text-xs text-gray-500 dark:text-gray-400">
          观测窗口 30 天。可先录入或同步 PR 指标，再触发预警同步生成风险预警，最后导出复盘报告。
        </p>
      </SectionCard>

      {showForm && (
        <PRMetricFormPanel projectId={projectId} onSaved={handlePrSaved} onCancel={() => setShowForm(false)} />
      )}

      <SectionCard title={`PR 指标明细 (${prMetrics.length})`} icon={ClipboardList}>
        <PRMetricTable items={prMetrics} />
      </SectionCard>
    </div>
  );
}

function clauseBadges(clause: DoDClause): string[] {
  const badges: string[] = [];
  if (clause.requires_independent) badges.push('独立评审');
  if (clause.requires_seen_red) badges.push('曾真实失败');
  return badges;
}

function DoDClauseList({ clauses, selected, onToggle }: {
  clauses: DoDClause[];
  selected: Set<string>;
  onToggle: (key: string) => void;
}) {
  return (
    <div className="grid gap-3 md:grid-cols-2">
      {clauses.map((clause) => {
        const checked = selected.has(clause.key);
        const badges = clauseBadges(clause);
        return (
          <label
            key={clause.key}
            className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 transition ${checked ? 'border-indigo-200 dark:border-indigo-800 bg-indigo-50/50 dark:bg-indigo-950/30' : 'border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700/60'}`}
          >
            <input
              type="checkbox"
              checked={checked}
              onChange={() => onToggle(clause.key)}
              className="mt-0.5 h-4 w-4 rounded border-gray-300 dark:border-gray-600"
            />
            <div className="flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium text-gray-900 dark:text-gray-100">{clause.label}</span>
                {badges.map((badge) => (
                  <span key={badge} className="rounded-full bg-amber-100 dark:bg-amber-900/50 px-2 py-0.5 text-[10px] font-medium text-amber-800 dark:text-amber-200">{badge}</span>
                ))}
              </div>
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{clause.description}</p>
              <div className="mt-1 text-[10px] text-gray-400 dark:text-gray-500">{clause.key}</div>
            </div>
          </label>
        );
      })}
    </div>
  );
}

function GateEventTable({ events, clauses }: { events: GateEvent[]; clauses: DoDClause[] }) {
  const labelOf = (key: string) => clauses.find((clause) => clause.key === key)?.label ?? key;
  if (events.length === 0) {
    return <EmptyState message="暂无门禁事件记录" />;
  }
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-left text-sm">
        <thead className="border-b border-gray-100 dark:border-gray-700 text-xs text-gray-400 dark:text-gray-500">
          <tr>
            <th className="py-2 pr-4">时间</th>
            <th className="py-2 pr-4">工作项</th>
            <th className="py-2 pr-4">闸门类型</th>
            <th className="py-2 pr-4">结果</th>
            <th className="py-2 pr-4">缺失条款</th>
            <th className="py-2 pr-4">目标状态</th>
            <th className="py-2">原因</th>
          </tr>
        </thead>
        <tbody>
          {events.map((event) => (
            <tr key={event.id} className="border-b border-gray-50 dark:border-gray-700/60 last:border-0">
              <td className="py-2 pr-4 text-xs text-gray-500 dark:text-gray-400">{event.created_at ? event.created_at.replace('T', ' ').slice(0, 19) : '-'}</td>
              <td className="py-2 pr-4 text-xs text-gray-700 dark:text-gray-200">{event.work_item_id}</td>
              <td className="py-2 pr-4 text-xs text-gray-600 dark:text-gray-300">{event.gate_type === 'spec_gate' ? '上游规格闸门' : '下游 DoD 闸门'}</td>
              <td className="py-2 pr-4">
                <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${outcomeBadge(event.outcome)}`}>{outcomeLabel(event.outcome)}</span>
              </td>
              <td className="py-2 pr-4 text-xs text-gray-600 dark:text-gray-300">
                {(event.missing_clauses ?? []).length > 0 ? (event.missing_clauses ?? []).map(labelOf).join('、') : '-'}
              </td>
              <td className="py-2 pr-4 text-xs text-gray-600 dark:text-gray-300">{event.target_status || '-'}</td>
              <td className="py-2 text-xs text-gray-500 dark:text-gray-400">{event.reason || '-'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function NumberField({ label, value, onChange, step }: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  step?: number;
}) {
  return (
    <label className="text-xs text-gray-600 dark:text-gray-300">
      {label}
      <input
        type="number"
        step={step ?? 1}
        min={0}
        value={Number.isFinite(value) ? value : 0}
        onChange={(e) => onChange(Number(e.target.value))}
        className="mt-1 w-full rounded-lg border border-gray-300 dark:border-gray-600 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
      />
    </label>
  );
}

function ToggleRow({ label, description, checked, onChange }: {
  label: string;
  description: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-gray-100 dark:border-gray-700 p-3">
      <div>
        <div className="text-sm font-medium text-gray-900 dark:text-gray-100">{label}</div>
        <div className="text-xs text-gray-500 dark:text-gray-400">{description}</div>
      </div>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="h-4 w-4 rounded border-gray-300 dark:border-gray-600" />
    </label>
  );
}

function DoDTab({ projectId }: { projectId: string }) {
  const [clauses, setClauses] = useState<DoDClause[]>([]);
  const [enabled, setEnabled] = useState<Set<string>>(new Set());
  const [enforceOnDone, setEnforceOnDone] = useState(true);
  const [requireSpecOnStart, setRequireSpecOnStart] = useState(true);
  const [maxWarn, setMaxWarn] = useState(5);
  const [maxCrit, setMaxCrit] = useState(10);
  const [reworkWarn, setReworkWarn] = useState(15);
  const [reworkCrit, setReworkCrit] = useState(25);
  const [events, setEvents] = useState<GateEvent[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [clausesRes, policyRes, eventsRes] = await Promise.all([
        api.get('/ai-governance/dod-clauses'),
        api.get(`/ai-governance/projects/${projectId}/policy`),
        api.get(`/ai-governance/projects/${projectId}/gate-events`),
      ]);
      setClauses(asArray<DoDClause>(clausesRes.data));
      const policy = (policyRes.data ?? {}) as Partial<DoDPolicy>;
      setEnabled(new Set(policy.enabled_clauses ?? []));
      setEnforceOnDone(policy.enforce_on_done ?? true);
      setRequireSpecOnStart(policy.require_spec_gate_on_start ?? true);
      setMaxWarn(policy.max_pending_reviews_warn ?? 5);
      setMaxCrit(policy.max_pending_reviews_crit ?? 10);
      setReworkWarn(policy.rework_rate_warn_pct ?? 15);
      setReworkCrit(policy.rework_rate_crit_pct ?? 25);
      setEvents(asArray<GateEvent>(eventsRes.data));
    } catch (err) {
      setError(errorText(err, '加载 DoD 门禁策略失败'));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const toggleClause = (key: string) => {
    setEnabled((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const handleSave = async () => {
    setSaving(true);
    setError('');
    setSuccess('');
    try {
      const payload = {
        enabled_clauses: Array.from(enabled),
        enforce_on_done: enforceOnDone,
        require_spec_gate_on_start: requireSpecOnStart,
        max_pending_reviews_warn: maxWarn,
        max_pending_reviews_crit: maxCrit,
        rework_rate_warn_pct: reworkWarn,
        rework_rate_crit_pct: reworkCrit,
      };
      await api.put(`/ai-governance/projects/${projectId}/policy`, payload);
      setSuccess('DoD 门禁策略已保存');
    } catch (err) {
      setError(errorText(err, '保存 DoD 门禁策略失败'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      <Feedback error={error} success={success} onRetry={() => void load()} />
      <SectionCard
        title="标准 DoD 条款"
        icon={ShieldCheck}
        action={<span className="text-xs text-gray-400 dark:text-gray-500">已启用 {enabled.size} / {clauses.length}</span>}
      >
        {loading && clauses.length === 0 ? (
          <div className="flex items-center gap-2 text-sm text-gray-400 dark:text-gray-500">
            <Loader2 className="h-4 w-4 animate-spin" /> 加载条款中...
          </div>
        ) : clauses.length === 0 ? (
          <EmptyState message="暂无 DoD 条款数据" />
        ) : (
          <DoDClauseList clauses={clauses} selected={enabled} onToggle={toggleClause} />
        )}
      </SectionCard>

      <SectionCard title="项目门禁策略" icon={FileCheck2}>
        <div className="grid gap-3 md:grid-cols-2">
          <ToggleRow
            label="完成即强制（enforce_on_done）"
            description="工作项流转到完成状态时强制校验 DoD 条款"
            checked={enforceOnDone}
            onChange={setEnforceOnDone}
          />
          <ToggleRow
            label="开始即校验规格（require_spec_gate_on_start）"
            description="工作项进入开发前必须完成上游规格确认"
            checked={requireSpecOnStart}
            onChange={setRequireSpecOnStart}
          />
        </div>
        <div className="mt-4 grid gap-3 md:grid-cols-4">
          <NumberField label="待评审存量黄线（个）" value={maxWarn} onChange={setMaxWarn} />
          <NumberField label="待评审存量红线（个）" value={maxCrit} onChange={setMaxCrit} />
          <NumberField label="返工率黄线（%）" value={reworkWarn} onChange={setReworkWarn} step={0.1} />
          <NumberField label="返工率红线（%）" value={reworkCrit} onChange={setReworkCrit} step={0.1} />
        </div>
        <div className="mt-4 flex justify-end">
          <button
            onClick={handleSave}
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 dark:bg-indigo-500 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            保存策略
          </button>
        </div>
      </SectionCard>

      <SectionCard title={`最近 DoD 门禁事件 (${events.length})`} icon={ClipboardList}>
        <GateEventTable events={events} clauses={clauses} />
      </SectionCard>
    </div>
  );
}

function readinessState(gate: SpecGate, key: string): boolean {
  const missing = gate.missing_fields ?? [];
  if (missing.includes(key)) return false;
  if (key === 'context_links') return (gate.context_links ?? []).length > 0;
  const value = gate[key as keyof SpecGate];
  return typeof value === 'string' && value.trim().length > 0;
}

function SpecGateCard({ gate, onEdit }: { gate: SpecGate; onEdit: (gate: SpecGate) => void }) {
  const readyCount = specReadinessFields.filter((field) => readinessState(gate, field.key)).length;
  return (
    <div className="rounded-xl border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 shadow-sm" data-testid={`spec-gate-${gate.work_item_id}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <span className="font-semibold text-gray-900 dark:text-gray-100">工作项 {gate.work_item_id}</span>
            <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${gate.ready ? 'bg-emerald-100 dark:bg-emerald-900/50 text-emerald-700 dark:text-emerald-300' : 'bg-amber-100 dark:bg-amber-900/50 text-amber-800 dark:text-amber-200'}`}>
              {gate.ready ? '已就绪' : `待补齐 ${5 - readyCount} 项`}
            </span>
            <span className="rounded-full bg-gray-100 dark:bg-gray-700 px-2 py-0.5 text-[10px] text-gray-500 dark:text-gray-400">v{gate.revision ?? 1}</span>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-gray-500 dark:text-gray-400">
            <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 dark:bg-indigo-950/40 px-2 py-0.5 text-indigo-700 dark:text-indigo-300">
              <Bot className="h-3 w-3" /> AI 参与：{gate.ai_involvement || 'unknown'}
            </span>
            {gate.ai_tool_used && <span>工具：{gate.ai_tool_used}</span>}
            {gate.confirmed_at && <span className="text-emerald-600 dark:text-emerald-400">已确认：{gate.confirmed_at.slice(0, 10)}</span>}
          </div>
        </div>
        <button
          onClick={() => onEdit(gate)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700/60"
        >
          <Edit2 className="h-3.5 w-3.5" /> 编辑与确认
        </button>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {specReadinessFields.map((field) => {
          const ok = readinessState(gate, field.key);
          return (
            <span
              key={field.key}
              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] ${ok ? 'border-emerald-200 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300' : 'border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-900/40 text-gray-400 dark:text-gray-500'}`}
            >
              {ok ? <CheckCircle2 className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}
              {field.label}
            </span>
          );
        })}
      </div>
      <div className="mt-3 grid gap-1 text-xs text-gray-600 dark:text-gray-300">
        <div><span className="text-gray-400 dark:text-gray-500">问题陈述：</span>{gate.problem_statement || '-'}</div>
        <div><span className="text-gray-400 dark:text-gray-500">验收标准：</span>{gate.acceptance_criteria || '-'}</div>
        <div><span className="text-gray-400 dark:text-gray-500">不做项：</span>{gate.non_goals || '-'}</div>
        <div><span className="text-gray-400 dark:text-gray-500">成功指标：</span>{gate.success_metrics || '-'}</div>
      </div>
    </div>
  );
}

export function SpecEditorDrawer({ gate, onSaved, onClose }: {
  gate: SpecGate;
  onSaved: () => void;
  onClose: () => void;
}) {
  const [form, setForm] = useState<SpecForm>({
    problem_statement: gate.problem_statement ?? '',
    acceptance_criteria: gate.acceptance_criteria ?? '',
    non_goals: gate.non_goals ?? '',
    success_metrics: gate.success_metrics ?? '',
    context_links_text: (gate.context_links ?? []).join('\n'),
    ai_involvement: gate.ai_involvement || 'unknown',
    ai_tool_used: gate.ai_tool_used ?? '',
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const update = <K extends keyof SpecForm>(key: K, value: SpecForm[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const save = async (confirm: boolean) => {
    setSaving(true);
    setError('');
    try {
      const links = form.context_links_text.split('\n').map((line) => line.trim()).filter(Boolean);
      const payload = {
        problem_statement: form.problem_statement.trim(),
        acceptance_criteria: form.acceptance_criteria.trim(),
        non_goals: form.non_goals.trim(),
        success_metrics: form.success_metrics.trim(),
        context_links: links,
        ai_involvement: form.ai_involvement,
        ai_tool_used: form.ai_tool_used.trim(),
        confirm,
        mark_reviewed: true,
      };
      await api.put(`/ai-governance/work-items/${gate.work_item_id}/spec-gate`, payload);
      onSaved();
    } catch (err) {
      setError(errorText(err, '保存规格闸门失败'));
    } finally {
      setSaving(false);
    }
  };

  const areaClass = 'w-full rounded-lg border border-gray-300 dark:border-gray-600 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500';
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/30 dark:bg-black/60" role="dialog" aria-modal="true">
      <div className="flex h-full w-full max-w-xl flex-col overflow-y-auto bg-white dark:bg-gray-800 p-5 shadow-xl">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-base font-semibold text-gray-900 dark:text-gray-100">编辑上游规格 · {gate.work_item_id}</h2>
          <button onClick={onClose} className="rounded p-1 text-gray-400 dark:text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 hover:text-gray-600 dark:hover:text-gray-200" aria-label="关闭编辑抽屉">
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="space-y-3">
          <label className="block text-xs text-gray-600 dark:text-gray-300">
            问题陈述
            <textarea rows={2} className={areaClass} value={form.problem_statement} onChange={(e) => update('problem_statement', e.target.value)} />
          </label>
          <label className="block text-xs text-gray-600 dark:text-gray-300">
            可测验收标准
            <textarea rows={3} className={areaClass} value={form.acceptance_criteria} onChange={(e) => update('acceptance_criteria', e.target.value)} />
          </label>
          <label className="block text-xs text-gray-600 dark:text-gray-300">
            明确不做项
            <textarea rows={2} className={areaClass} value={form.non_goals} onChange={(e) => update('non_goals', e.target.value)} />
          </label>
          <label className="block text-xs text-gray-600 dark:text-gray-300">
            成功指标与埋点
            <textarea rows={2} className={areaClass} value={form.success_metrics} onChange={(e) => update('success_metrics', e.target.value)} />
          </label>
          <label className="block text-xs text-gray-600 dark:text-gray-300">
            上下文链接（每行一条）
            <textarea rows={3} className={areaClass} value={form.context_links_text} onChange={(e) => update('context_links_text', e.target.value)} placeholder="https://..." />
          </label>
          <div className="grid gap-3 md:grid-cols-2">
            <label className="text-xs text-gray-600 dark:text-gray-300">
              AI 参与方式
              <select className={areaClass} value={form.ai_involvement} onChange={(e) => update('ai_involvement', e.target.value)}>
                <option value="unknown">未知 unknown</option>
                <option value="none">无 AI 参与 none</option>
                <option value="assisted">AI 辅助 assisted</option>
                <option value="generated">AI 生成 generated</option>
              </select>
            </label>
            <label className="text-xs text-gray-600 dark:text-gray-300">
              AI 工具
              <input className={areaClass} value={form.ai_tool_used} onChange={(e) => update('ai_tool_used', e.target.value)} placeholder="如 Cursor / Claude Code" />
            </label>
          </div>
        </div>
        <Feedback error={error} success="" />
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            onClick={() => save(false)}
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 px-4 py-2 text-sm font-medium text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700/60 disabled:opacity-50"
          >
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            保存草稿
          </button>
          <button
            onClick={() => save(true)}
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 dark:bg-emerald-500 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 dark:hover:bg-emerald-600 disabled:opacity-50"
          >
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}
            保存并确认规格
          </button>
          <button onClick={onClose} className="rounded-lg px-4 py-2 text-sm text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700">取消</button>
        </div>
      </div>
    </div>
  );
}

function SpecTab({ projectId }: { projectId: string }) {
  const [gates, setGates] = useState<SpecGate[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [editing, setEditing] = useState<SpecGate | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await api.get(`/ai-governance/projects/${projectId}/spec-gates`);
      setGates(asArray<SpecGate>(res.data));
    } catch (err) {
      setError(errorText(err, '加载上游规格闸门失败'));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const readyCount = useMemo(() => gates.filter((gate) => gate.ready).length, [gates]);

  const handleSaved = async () => {
    setEditing(null);
    setSuccess('规格闸门已保存');
    await load();
  };

  return (
    <div className="space-y-4">
      {error && gates.length === 0 && !loading ? <ErrorState message={error} onRetry={() => void load()} /> : <Feedback error={error} success={success} onRetry={() => void load()} />}
      <SectionCard
        title={`上游规格确认（${gates.length} 个工作项，已就绪 ${readyCount}）`}
        icon={FileCheck2}
        action={
          <button onClick={() => void load()} className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 px-3 py-1.5 text-xs text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700/60">
            <RefreshCw className="h-3.5 w-3.5" /> 刷新
          </button>
        }
      >
        <p className="text-xs text-gray-500 dark:text-gray-400">
          上游规格闸门要求开始开发前完成 5 项就绪检查：问题陈述、可测验收标准、明确不做项、成功指标与埋点、上下文链接。
        </p>
      </SectionCard>

      {loading && gates.length === 0 ? (
        <LoadingState message="加载规格闸门中..." />
      ) : gates.length === 0 ? (
        !error && <EmptyState message="当前项目暂无规格闸门记录" />
      ) : (
        <div className="grid gap-3 xl:grid-cols-2">
          {gates.map((gate) => (
            <SpecGateCard key={gate.work_item_id} gate={gate} onEdit={setEditing} />
          ))}
        </div>
      )}

      {editing && <SpecEditorDrawer gate={editing} onSaved={handleSaved} onClose={() => setEditing(null)} />}
    </div>
  );
}

function ContextFormPanel({ initial, onSave, onCancel, saving, error }: {
  initial: SharedContext | null;
  onSave: (form: ContextForm) => void;
  onCancel: () => void;
  saving: boolean;
  error: string;
}) {
  const [form, setForm] = useState<ContextForm>(() => ({
    title: initial?.title ?? '',
    category: initial?.category ?? 'domain_rule',
    content: initial?.content ?? '',
    source_url: initial?.source_url ?? '',
  }));
  const update = <K extends keyof ContextForm>(key: K, value: ContextForm[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };
  const inputClass = 'w-full rounded-lg border border-gray-300 dark:border-gray-600 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500';
  return (
    <div className="rounded-xl border border-indigo-100 dark:border-indigo-900 bg-indigo-50/40 dark:bg-indigo-950/30 p-4" data-testid="context-form">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">{initial ? '编辑共享上下文' : '新增共享上下文'}</h3>
        <button onClick={onCancel} className="rounded p-1 text-gray-400 dark:text-gray-500 hover:bg-white dark:hover:bg-gray-700 hover:text-gray-600 dark:hover:text-gray-200" aria-label="关闭上下文表单">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="text-xs text-gray-600 dark:text-gray-300">
          标题 *
          <input className={inputClass} value={form.title} onChange={(e) => update('title', e.target.value)} placeholder="如：统一错误响应结构" />
        </label>
        <label className="text-xs text-gray-600 dark:text-gray-300">
          分类
          <select className={inputClass} value={form.category} onChange={(e) => update('category', e.target.value)}>
            {Object.entries(categoryLabels).map(([key, label]) => (
              <option key={key} value={key}>{label}（{key}）</option>
            ))}
          </select>
        </label>
      </div>
      <label className="mt-3 block text-xs text-gray-600 dark:text-gray-300">
        内容
        <textarea rows={4} className={inputClass} value={form.content} onChange={(e) => update('content', e.target.value)} placeholder="沉淀可复用的领域规则、接口契约或架构约定" />
      </label>
      <label className="mt-3 block text-xs text-gray-600 dark:text-gray-300">
        来源链接
        <input className={inputClass} value={form.source_url} onChange={(e) => update('source_url', e.target.value)} placeholder="https://..." />
      </label>
      <Feedback error={error} success="" />
      <div className="mt-3 flex gap-2">
        <button
          onClick={() => onSave(form)}
          disabled={saving}
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 dark:bg-indigo-500 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
          {initial ? '保存修改' : '创建条目'}
        </button>
        <button onClick={onCancel} className="rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 px-4 py-2 text-sm text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700/60">取消</button>
      </div>
    </div>
  );
}

function ContextCard({ item, onEdit, onDelete }: {
  item: SharedContext;
  onEdit: (item: SharedContext) => void;
  onDelete: (item: SharedContext) => void;
}) {
  return (
    <div className="rounded-xl border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 shadow-sm" data-testid={`shared-context-${item.id}`}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold text-gray-900 dark:text-gray-100">{item.title}</span>
            <span className="rounded-full bg-blue-50 dark:bg-blue-950/40 px-2 py-0.5 text-[11px] font-medium text-blue-700 dark:text-blue-300">
              {categoryLabels[item.category] ?? item.category}
            </span>
            <span className="rounded-full bg-gray-100 dark:bg-gray-700 px-2 py-0.5 text-[10px] text-gray-500 dark:text-gray-400">v{item.version ?? 1}</span>
          </div>
          <p className="mt-2 whitespace-pre-wrap text-sm text-gray-600 dark:text-gray-300">{item.content}</p>
          {item.source_url && (
            <a href={item.source_url} target="_blank" rel="noreferrer" className="mt-2 inline-flex items-center gap-1 text-xs text-indigo-600 dark:text-indigo-400 hover:underline">
              <Link2 className="h-3.5 w-3.5" /> {item.source_url}
            </a>
          )}
        </div>
        <div className="flex shrink-0 gap-1">
          <button onClick={() => onEdit(item)} className="rounded-lg p-1.5 text-gray-400 dark:text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 hover:text-indigo-600 dark:hover:text-indigo-400" aria-label="编辑上下文">
            <Edit2 className="h-4 w-4" />
          </button>
          <button onClick={() => onDelete(item)} className="rounded-lg p-1.5 text-gray-400 dark:text-gray-500 hover:bg-red-50 dark:hover:bg-red-950/40 hover:text-red-600" aria-label="删除上下文">
            <Trash2 className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );
}

function ContextsTab({ projectId }: { projectId: string }) {
  const [items, setItems] = useState<SharedContext[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState('');
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [editing, setEditing] = useState<SharedContext | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await api.get('/ai-governance/shared-contexts', { params: { project_id: projectId } });
      setItems(asArray<SharedContext>(res.data));
    } catch (err) {
      setError(errorText(err, '加载共享上下文库失败'));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const openCreate = () => {
    setEditing(null);
    setFormError('');
    setShowForm(true);
  };

  const openEdit = (item: SharedContext) => {
    setEditing(item);
    setFormError('');
    setShowForm(true);
  };

  const closeForm = () => {
    setShowForm(false);
    setEditing(null);
    setFormError('');
  };

  const handleSave = async (form: ContextForm) => {
    if (!form.title.trim() || !form.content.trim()) {
      setFormError('请填写标题与内容');
      return;
    }
    setSaving(true);
    setFormError('');
    setError('');
    setSuccess('');
    try {
      const payload = {
        project_id: projectId,
        title: form.title.trim(),
        category: form.category,
        content: form.content.trim(),
        source_url: form.source_url.trim(),
      };
      if (editing) {
        await api.put(`/ai-governance/shared-contexts/${editing.id}`, payload);
        setSuccess('共享上下文已更新');
      } else {
        await api.post('/ai-governance/shared-contexts', payload);
        setSuccess('共享上下文已创建');
      }
      closeForm();
      await load();
    } catch (err) {
      setFormError(errorText(err, editing ? '更新共享上下文失败' : '创建共享上下文失败'));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (item: SharedContext) => {
    if (!window.confirm(`确认删除共享上下文「${item.title}」吗？`)) return;
    setError('');
    setSuccess('');
    try {
      await api.delete(`/ai-governance/shared-contexts/${item.id}`);
      setSuccess('共享上下文已删除');
      await load();
    } catch (err) {
      setError(errorText(err, '删除共享上下文失败'));
    }
  };

  return (
    <div className="space-y-4">
      {error && items.length === 0 && !loading ? <ErrorState message={error} onRetry={() => void load()} /> : <Feedback error={error} success={success} onRetry={() => void load()} />}
      <SectionCard
        title={`五同原则「同一上下文」库（${items.length} 条）`}
        icon={Library}
        action={
          <button
            onClick={openCreate}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 dark:bg-indigo-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
          >
            <Plus className="h-3.5 w-3.5" /> 新增上下文
          </button>
        }
      >
        <p className="text-xs text-gray-500 dark:text-gray-400">
          以同一份领域规则、接口契约、架构约定、约束与术语表作为人机共享上下文，减少 AI 幻觉与口径漂移。
        </p>
      </SectionCard>

      {showForm && (
        <ContextFormPanel
          key={editing?.id ?? 'new'}
          initial={editing}
          onSave={(form) => void handleSave(form)}
          onCancel={closeForm}
          saving={saving}
          error={formError}
        />
      )}

      {loading && items.length === 0 ? (
        <LoadingState message="加载共享上下文中..." />
      ) : items.length === 0 ? (
        !error && <EmptyState message="当前项目暂无共享上下文条目" />
      ) : (
        <div className="grid gap-3 xl:grid-cols-2">
          {items.map((item) => (
            <ContextCard key={item.id} item={item} onEdit={openEdit} onDelete={(target) => void handleDelete(target)} />
          ))}
        </div>
      )}
    </div>
  );
}

function GovernanceTabs({ tab, onSelect, onKeyDown, registerTab }: {
  tab: TabKey;
  onSelect: (key: TabKey) => void;
  onKeyDown: (event: KeyboardEvent<HTMLButtonElement>, index: number) => void;
  registerTab: (key: TabKey, element: HTMLButtonElement | null) => void;
}) {
  return (
    <div className="rounded-2xl border border-gray-100 dark:border-gray-700 bg-white/80 dark:bg-gray-800/60 p-3 shadow-sm">
      <div role="tablist" aria-label="AI 治理功能" className="flex flex-col gap-3 lg:flex-row lg:gap-4">
        {tabGroups.map((group) => (
          <div
            key={group.label}
            role="group"
            aria-label={group.label}
            className="min-w-0 flex-1 rounded-xl border border-gray-100 dark:border-gray-700 bg-gray-50/60 dark:bg-gray-900/30 p-2"
          >
            <div className="mb-1.5 px-1 text-[11px] font-semibold tracking-wide text-gray-400 dark:text-gray-500">
              {group.label}
            </div>
            <div className="flex flex-wrap gap-1.5">
              {group.keys.map((key) => {
                const item = tabs.find((entry) => entry.key === key);
                if (!item) return null;
                const Icon = item.icon;
                const active = tab === item.key;
                const index = tabs.findIndex((entry) => entry.key === item.key);
                return (
                  <button
                    key={item.key}
                    id={`tab-${item.key}`}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    aria-controls={`panel-${item.key}`}
                    tabIndex={active ? 0 : -1}
                    ref={(element) => registerTab(item.key, element)}
                    onClick={() => onSelect(item.key)}
                    onKeyDown={(event) => onKeyDown(event, index)}
                    className={`inline-flex min-h-10 items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-gray-900 ${
                      active
                        ? 'bg-indigo-600 dark:bg-indigo-500 text-white shadow-sm'
                        : 'bg-white dark:bg-gray-800 text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700/60'
                    }`}
                  >
                    <Icon className="h-4 w-4 shrink-0" /> {item.label}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function GovernanceTabContent({ tab, projectId }: { tab: TabKey; projectId: string }) {
  if (!projectId) {
    return (
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} tabIndex={0} className="focus-visible:outline-none">
        <EmptyState message="请选择项目后查看 AI4Coding 双闸门治理数据" />
      </div>
    );
  }
  return (
    <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} tabIndex={0} className="focus-visible:outline-none">
      {tab === 'metrics' && <MetricsTab projectId={projectId} />}
      {tab === 'dod' && <DoDTab projectId={projectId} />}
      {tab === 'spec' && <SpecTab projectId={projectId} />}
      {tab === 'contexts' && <ContextsTab projectId={projectId} />}
      <Suspense fallback={<LoadingState message="正在加载项目数据…" />}>
        {tab === 'baseline' && <TeamBaseline key={projectId} projectId={projectId} />}
        {tab === 'interventions' && <InterventionPanel key={projectId} projectId={projectId} />}
        {tab === 'assistant' && <ManagementAssistant key={projectId} projectId={projectId} />}
        {tab === 'impact' && <ImpactDiagnosis key={projectId} projectId={projectId} />}
      </Suspense>
    </div>
  );
}

export default function AIGovernance() {
  const [searchParams, setSearchParams] = useSearchParams();
  const projectParam = searchParams.get('project_id') ?? '';
  const tabParam = searchParams.get('tab');
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectsLoading, setProjectsLoading] = useState(true);
  const [projectId, setProjectId] = useState('');
  const [tab, setTab] = useState<TabKey>(() => resolveTabParam(tabParam) ?? 'metrics');
  const [projectError, setProjectError] = useState('');
  const [reloadToken, setReloadToken] = useState(0);
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  useEffect(() => {
    let cancelled = false;
    setProjectsLoading(true);
    projectsApi
      .list()
      .then((res) => {
        if (cancelled) return;
        setProjects(asArray<Project>(res.data));
        setProjectError('');
      })
      .catch(() => {
        if (!cancelled) setProjectError('加载项目列表失败');
      })
      .finally(() => {
        if (!cancelled) setProjectsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadToken]);

  useEffect(() => {
    if (projectsLoading) return;
    if (projects.length === 0) {
      setProjectId('');
      return;
    }
    const visible = projects.some((project) => project.id === projectParam);
    if (projectParam && !visible) {
      setProjectError(`无权访问所选项目「${projectParam}」或项目不存在，已切换到当前用户可见项目`);
      setProjectId((current) => (projects.some((project) => project.id === current) ? current : projects[0].id));
      return;
    }
    if (visible) {
      setProjectError((current) => (current.startsWith('无权访问') ? '' : current));
      setProjectId(projectParam);
      return;
    }
    setProjectId((current) => (projects.some((project) => project.id === current) ? current : projects[0].id));
  }, [projects, projectsLoading, projectParam]);

  useEffect(() => {
    const next = resolveTabParam(tabParam) ?? 'metrics';
    if (next !== tab) setTab(next);
  }, [tabParam, tab]);

  const updateParams = useCallback((changes: { project_id?: string; tab?: TabKey }) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (changes.project_id !== undefined) {
        if (changes.project_id) next.set('project_id', changes.project_id);
        else next.delete('project_id');
      }
      if (changes.tab !== undefined) next.set('tab', changes.tab);
      return next;
    });
  }, [setSearchParams]);

  const selectTab = useCallback((nextTab: TabKey) => {
    setTab(nextTab);
    updateParams({ tab: nextTab, ...(projectId ? { project_id: projectId } : {}) });
  }, [projectId, updateParams]);

  const handleTabKeyDown = useCallback((event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    let nextIndex: number | null = null;
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') nextIndex = (index + 1) % tabs.length;
    else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') nextIndex = (index - 1 + tabs.length) % tabs.length;
    else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = tabs.length - 1;
    if (nextIndex === null) return;
    event.preventDefault();
    const nextTab = tabs[nextIndex];
    selectTab(nextTab.key);
    tabRefs.current[nextTab.key]?.focus();
  }, [selectTab]);

  const handleProjectChange = useCallback((value: string) => {
    if (!projects.some((project) => project.id === value)) return;
    setProjectError('');
    setProjectId(value);
    updateParams({ project_id: value, tab });
  }, [projects, tab, updateParams]);

  const retryProjects = useCallback(() => {
    setProjectError('');
    setReloadToken((value) => value + 1);
  }, []);

  return (
    <div className="space-y-6 text-gray-900 dark:text-gray-100" data-testid="ai-governance-page">
      <div className="rounded-2xl border border-indigo-100 dark:border-indigo-900 bg-gradient-to-br from-indigo-50 via-white to-cyan-50 dark:from-gray-800 dark:via-gray-900 dark:to-gray-800 p-4 shadow-sm sm:p-6">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <div className="mb-2 inline-flex items-center gap-2 rounded-full bg-white/80 dark:bg-gray-800/80 px-3 py-1 text-xs font-medium text-indigo-700 dark:text-indigo-300 ring-1 ring-indigo-100 dark:ring-indigo-900">
              <ShieldCheck className="h-3.5 w-3.5" /> AI4Coding 双闸门治理与试点
            </div>
            <h1 className="text-xl font-bold text-gray-900 dark:text-gray-100 sm:text-2xl">上游规格确认 · 下游 DoD 门禁 · 试点观测</h1>
            <p className="mt-2 max-w-3xl text-sm text-gray-600 dark:text-gray-300">
              以 4 项核心指标观测 AI4Coding 试点效果，用上游规格闸门与下游完成定义（DoD）门禁保证交付质量，并沉淀五同原则「同一上下文」共享库。
            </p>
          </div>
          <div className="w-full max-w-xs">
            <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-200">项目</label>
            {projectsLoading ? (
              <div className="flex items-center gap-2 py-2 text-sm text-gray-400 dark:text-gray-500">
                <Loader2 className="h-4 w-4 animate-spin" /> 加载项目中...
              </div>
            ) : projects.length === 0 ? (
              <div className="rounded-lg border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 p-2.5 text-xs text-amber-800 dark:text-amber-200">暂无可用的项目，请先创建项目</div>
            ) : (
              <select
                value={projectId}
                onChange={(event) => handleProjectChange(event.target.value)}
                className="w-full rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
                aria-label="选择项目"
              >
                {projects.map((project) => (
                  <option key={project.id} value={project.id}>{project.name}</option>
                ))}
              </select>
            )}
          </div>
        </div>
      </div>

      {projectError && (
        <ErrorState
          message={projectError}
          onRetry={projectError === '加载项目列表失败' ? retryProjects : undefined}
        />
      )}

      <GovernanceTabs
        tab={tab}
        onSelect={selectTab}
        onKeyDown={handleTabKeyDown}
        registerTab={(key, element) => { tabRefs.current[key] = element; }}
      />

      <GovernanceTabContent tab={tab} projectId={projectId} />
    </div>
  );
}
