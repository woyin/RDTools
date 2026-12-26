/** E28: persisted metric anomalies, acknowledge/dismiss and per-project thresholds. */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, RefreshCw, Save } from 'lucide-react';
import { anomaliesApi, projectsApi } from '../api/client';
import { describeApiError } from '../lib/apiError';
import EmptyState from '../components/EmptyState';
import { redactedJson, redactedText } from '../features/observability/redact';

type Project = { id: string; name?: string; key?: string };

type Anomaly = {
  id: string;
  project_id?: string;
  type: string;
  severity: string;
  metric_value?: number | null;
  expected_range?: Record<string, unknown> | null;
  evidence?: Record<string, unknown> | null;
  ai_status?: string | null;
  ai_analysis?: string | null;
  dedupe_key?: string | null;
  detected_at?: string | null;
  acknowledged_at?: string | null;
  dismissed_at?: string | null;
};

type ThresholdDef = {
  value: string;
  label: string;
  field: string;
  fieldLabel: string;
  step: number;
  min: number;
  max: number;
  minInclusive: boolean;
  maxInclusive: boolean;
  integer?: boolean;
  hint: string;
};

/** Legal range text mirrored from the backend, e.g. "(0, 10]". */
function rangeText(def: ThresholdDef): string {
  return `${def.minInclusive ? '[' : '('}${def.min}, ${def.max}${def.maxInclusive ? ']' : ')'}`;
}

const ANOMALY_TYPES: ThresholdDef[] = [
  { value: 'cycle_time_spike', label: '周期时间突增', field: 'sigma', fieldLabel: '标准差倍数（sigma）', step: 0.1, min: 0, max: 10, minInclusive: false, maxInclusive: true, hint: '最新周期时间偏离均值超过该倍数标准差时告警，合法范围 (0, 10]。' },
  { value: 'throughput_drop', label: '吞吐量下降', field: 'pct', fieldLabel: '变化百分比（%）', step: 1, min: -100, max: 0, minInclusive: true, maxInclusive: false, hint: '默认 -30 表示吞吐量较上期下降 30% 时告警，合法范围 [-100, 0)。' },
  { value: 'wip_overload', label: 'WIP 超限', field: 'over_limit_count', fieldLabel: '超限状态数量', step: 1, min: 1, max: 100, minInclusive: true, maxInclusive: true, integer: true, hint: '同时超限的状态数量达到该值时告警，合法范围 [1, 100] 的整数。' },
  { value: 'bottleneck_buildup', label: '瓶颈堆积', field: 'max_stuck', fieldLabel: '最大停滞事项数', step: 1, min: 0, max: 1000, minInclusive: true, maxInclusive: true, integer: true, hint: '单个状态停滞事项超过该值时告警，合法范围 [0, 1000] 的整数。' },
  { value: 'defect_spike', label: '缺陷激增', field: 'pct', fieldLabel: '增长百分比（%）', step: 1, min: 0, max: 1000, minInclusive: true, maxInclusive: true, hint: '默认 50 表示缺陷数较上期增长 50% 时告警，合法范围 [0, 1000]。' },
];

const SEVERITY_META: Record<string, { label: string; tone: string }> = {
  high: { label: '高', tone: 'bg-red-50 text-red-700' },
  medium: { label: '中', tone: 'bg-amber-50 text-amber-700' },
  low: { label: '低', tone: 'bg-blue-50 text-blue-700' },
  info: { label: '提示', tone: 'bg-gray-100 text-gray-600' },
};

const AI_STATUS_META: Record<string, { label: string; tone: string }> = {
  unavailable: { label: 'AI 分析不可用', tone: 'bg-gray-100 text-gray-500' },
  ok: { label: 'AI 分析完成', tone: 'bg-emerald-50 text-emerald-700' },
  pending: { label: '等待 AI 分析', tone: 'bg-amber-50 text-amber-700' },
  error: { label: 'AI 分析失败', tone: 'bg-red-50 text-red-700' },
};

const DAY_OPTIONS = [7, 30, 90, 180];

type ThresholdFormState = Record<string, Record<string, string>>;

function typeLabel(kind: string): string {
  return ANOMALY_TYPES.find((def) => def.value === kind)?.label || kind;
}

function formatTime(value?: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN');
}

function formatNumber(value?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  return Number.isInteger(value) ? String(value) : value.toFixed(2);
}

function toFormState(thresholds: Record<string, Record<string, unknown>> | undefined): ThresholdFormState {
  const out: ThresholdFormState = {};
  for (const def of ANOMALY_TYPES) {
    const raw = thresholds?.[def.value]?.[def.field];
    out[def.value] = { [def.field]: raw === null || raw === undefined ? '' : String(raw) };
  }
  return out;
}

/** Validates the threshold inputs and returns the PUT payload or an error string. */
function buildThresholdPayload(form: ThresholdFormState): { thresholds: Record<string, Record<string, number>> } | string {
  const thresholds: Record<string, Record<string, number>> = {};
  for (const def of ANOMALY_TYPES) {
    const raw = (form[def.value]?.[def.field] ?? '').trim();
    const value = Number(raw);
    if (raw === '' || !Number.isFinite(value)) {
      return `${def.label}：${def.fieldLabel} 必须为有效数字`;
    }
    if (def.integer && !Number.isInteger(value)) {
      return `${def.label}：${def.fieldLabel} 必须为整数`;
    }
    const belowMin = value < def.min || (!def.minInclusive && value === def.min);
    const aboveMax = value > def.max || (!def.maxInclusive && value === def.max);
    if (belowMin || aboveMax) {
      return `${def.label}：${def.fieldLabel} 超出合法范围 ${rangeText(def)}`;
    }
    thresholds[def.value] = { [def.field]: value };
  }
  return { thresholds };
}

function AnomalyCard({ item, busy, onAcknowledge, onDismiss }: {
  item: Anomaly;
  busy: boolean;
  onAcknowledge: (item: Anomaly) => void;
  onDismiss: (item: Anomaly) => void;
}) {
  const severity = SEVERITY_META[item.severity] || { label: item.severity || '未知', tone: 'bg-gray-100 text-gray-600' };
  const aiStatus = AI_STATUS_META[item.ai_status || 'unavailable'] || {
    label: item.ai_status || '未知', tone: 'bg-gray-100 text-gray-600',
  };
  const acknowledged = Boolean(item.acknowledged_at);
  const dismissed = Boolean(item.dismissed_at);
  return (
    <article data-testid="anomaly-card" className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center gap-2">
        <AlertTriangle className="h-4 w-4 text-amber-500" />
        <h3 className="font-semibold text-gray-800">{typeLabel(item.type)}</h3>
        <span className={`rounded-full px-2 py-0.5 text-xs ${severity.tone}`}>严重度：{severity.label}</span>
        <span className={`rounded-full px-2 py-0.5 text-xs ${aiStatus.tone}`}>{aiStatus.label}</span>
        <span className="ml-auto text-xs text-gray-400">检测于 {formatTime(item.detected_at)}</span>
      </div>

      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <div className="rounded-lg bg-gray-50 p-3 text-xs">
          <div className="text-gray-500">指标值</div>
          <div className="mt-1 text-lg font-semibold text-gray-800">{formatNumber(item.metric_value)}</div>
        </div>
        <div className="rounded-lg bg-gray-50 p-3 text-xs">
          <div className="text-gray-500">预期区间</div>
          <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-words font-mono text-[11px] text-gray-600">
            {redactedJson(item.expected_range)}
          </pre>
        </div>
      </div>

      <div className="mt-3 text-xs">
        <div className="text-gray-500">AI 分析</div>
        {item.ai_analysis && item.ai_analysis.trim() ? (
          <p className="mt-1 whitespace-pre-wrap break-words text-gray-700">{redactedText(item.ai_analysis)}</p>
        ) : (
          <p data-testid="anomaly-ai-empty" className="mt-1 text-gray-400">暂无 AI 分析结果（当前仅记录规则检测数值）。</p>
        )}
      </div>

      <details className="mt-3 text-xs">
        <summary className="cursor-pointer text-gray-500">证据明细</summary>
        <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-words rounded bg-gray-50 p-2 font-mono text-[11px] text-gray-600">
          {redactedJson(item.evidence)}
        </pre>
      </details>

      <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-gray-400">
        <span>去重键：{item.dedupe_key || '—'}</span>
        {acknowledged && <span>已确认于 {formatTime(item.acknowledged_at)}</span>}
        {dismissed && <span>已忽略于 {formatTime(item.dismissed_at)}</span>}
      </div>

      <div className="mt-3 flex items-center gap-2">
        <button
          type="button"
          disabled={busy || acknowledged}
          onClick={() => onAcknowledge(item)}
          className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-700 hover:bg-emerald-100 disabled:opacity-50"
        >
          {acknowledged ? '已确认' : '确认'}
        </button>
        <button
          type="button"
          disabled={busy || dismissed}
          onClick={() => onDismiss(item)}
          className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50 disabled:opacity-50"
        >
          {dismissed ? '已忽略' : '忽略'}
        </button>
      </div>
    </article>
  );
}

function ThresholdEditor({ projectId, reloadKey }: { projectId: string; reloadKey: number }) {
  const [form, setForm] = useState<ThresholdFormState>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [saving, setSaving] = useState(false);
  const [retryTick, setRetryTick] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    setNotice('');
    const load = async () => {
      try {
        const response = await anomaliesApi.getThresholds(projectId);
        if (!active) return;
        const thresholds = (response.data?.thresholds || {}) as Record<string, Record<string, unknown>>;
        setForm(toFormState(thresholds));
      } catch (reason) {
        if (active) setError(`阈值加载失败：${describeApiError(reason, '请求失败，请重试')}`);
      } finally {
        if (active) setLoading(false);
      }
    };
    void load();
    return () => { active = false; };
  }, [projectId, reloadKey, retryTick]);

  const handleSave = async () => {
    setError('');
    setNotice('');
    const payload = buildThresholdPayload(form);
    if (typeof payload === 'string') {
      setError(payload);
      return;
    }
    setSaving(true);
    try {
      const response = await anomaliesApi.putThresholds(projectId, payload);
      const thresholds = (response.data?.thresholds || {}) as Record<string, Record<string, unknown>>;
      setForm(toFormState(thresholds));
      setNotice('异常阈值已保存');
    } catch (reason) {
      setError(`阈值保存失败：${describeApiError(reason, '请稍后重试')}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm" data-testid="anomaly-thresholds">
      <div className="flex items-center gap-2">
        <Save className="h-4 w-4 text-indigo-600" />
        <h2 className="font-semibold text-gray-800">异常检测阈值</h2>
      </div>
      <p className="mt-1 text-xs text-gray-500">阈值按项目保存；保存需要 analytics 编辑权限。</p>

      {error && (
        <div role="alert" className="mt-3 flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
          <span>{error}</span>
          <button type="button" onClick={() => setRetryTick((tick) => tick + 1)} className="rounded border border-red-200 bg-white px-2 py-1 text-red-700 hover:bg-red-100">
            重试
          </button>
        </div>
      )}
      {notice && (
        <p role="status" className="mt-3 flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
          <CheckCircle2 className="h-4 w-4" />{notice}
        </p>
      )}

      {loading ? (
        <p className="mt-3 text-xs text-gray-400">加载阈值中…</p>
      ) : (
        <div className="mt-3 grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {ANOMALY_TYPES.map((def) => (
            <label key={def.value} className="flex flex-col gap-1 text-xs text-gray-600">
              <span className="font-medium text-gray-700">{def.label}</span>
              <span className="text-gray-400">{def.fieldLabel}</span>
              <input
                type="number"
                step={def.step}
                aria-label={`${def.label} ${def.fieldLabel}`}
                value={form[def.value]?.[def.field] ?? ''}
                onChange={(event) => setForm((current) => ({
                  ...current,
                  [def.value]: { [def.field]: event.target.value },
                }))}
                className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs text-gray-700 outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <span className="text-[11px] text-gray-400">{def.hint}</span>
            </label>
          ))}
        </div>
      )}

      <div className="mt-4">
        <button
          type="button"
          disabled={saving || loading}
          onClick={() => void handleSave()}
          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {saving ? '保存中…' : '保存阈值'}
        </button>
      </div>
    </section>
  );
}

/** E28 anomaly centre: list, acknowledge/dismiss and threshold editing per project. */
export default function Anomalies() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectLoading, setProjectLoading] = useState(true);
  const [projectError, setProjectError] = useState('');
  const [projectReload, setProjectReload] = useState(0);
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [anomalies, setAnomalies] = useState<Anomaly[]>([]);
  const [listLoading, setListLoading] = useState(false);
  const [listError, setListError] = useState('');
  const [listReload, setListReload] = useState(0);
  const [days, setDays] = useState(30);
  const [type, setType] = useState('');
  const [includeDismissed, setIncludeDismissed] = useState(false);
  const [busyId, setBusyId] = useState('');
  const [actionError, setActionError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let active = true;
    setProjectLoading(true);
    setProjectError('');
    const load = async () => {
      try {
        const response = await projectsApi.list();
        const rows = (response.data || []) as Project[];
        if (!active) return;
        setProjects(rows);
        const stored = localStorage.getItem('selectedProjectId');
        setSelectedProjectId((current) => {
          const preferred = current || stored || '';
          if (rows.some((project) => project.id === preferred)) return preferred;
          return rows[0]?.id || '';
        });
      } catch (reason) {
        if (active) {
          setProjects([]);
          setProjectError(`项目列表加载失败：${describeApiError(reason, '请求失败，请重试')}`);
        }
      } finally {
        if (active) setProjectLoading(false);
      }
    };
    void load();
    return () => { active = false; };
  }, [projectReload]);

  const loadAnomalies = useCallback(async (projectId: string) => {
    setListLoading(true);
    setListError('');
    try {
      const params: Record<string, string | number | boolean> = { days };
      if (type) params.type = type;
      if (includeDismissed) params.include_dismissed = true;
      const response = await anomaliesApi.list(projectId, params);
      const rows = Array.isArray(response.data) ? (response.data as Anomaly[]) : [];
      setAnomalies(rows);
    } catch (reason) {
      setAnomalies([]);
      setListError(`异常列表加载失败：${describeApiError(reason, '请求失败，请重试')}`);
    } finally {
      setListLoading(false);
    }
  }, [days, type, includeDismissed]);

  useEffect(() => {
    if (!selectedProjectId) {
      setAnomalies([]);
      return;
    }
    void loadAnomalies(selectedProjectId);
  }, [selectedProjectId, loadAnomalies, listReload]);

  const handleDecision = async (item: Anomaly, dismiss: boolean) => {
    if (!selectedProjectId) return;
    setActionError('');
    setNotice('');
    setBusyId(item.id);
    try {
      const response = dismiss
        ? await anomaliesApi.dismiss(selectedProjectId, item.id)
        : await anomaliesApi.acknowledge(selectedProjectId, item.id);
      const updated = (response.data || null) as Anomaly | null;
      setAnomalies((current) => current.map((row) => (row.id === item.id && updated ? updated : row)));
      setNotice(dismiss ? '异常已忽略' : '异常已确认');
    } catch (reason) {
      setActionError(`${dismiss ? '忽略' : '确认'}异常失败：${describeApiError(reason, '请稍后重试')}`);
    } finally {
      setBusyId('');
    }
  };

  const selectedProject = useMemo(
    () => projects.find((project) => project.id === selectedProjectId) || null,
    [projects, selectedProjectId],
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-gray-800">异常中心</h1>
        <p className="mt-1 text-sm text-gray-500">查看项目指标异常、确认或忽略异常，并调整异常检测阈值。</p>
      </div>

      {projectError && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <span>{projectError}</span>
          <button type="button" onClick={() => setProjectReload((tick) => tick + 1)} className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs text-red-700 hover:bg-red-100">
            <RefreshCw className="h-3.5 w-3.5" />重试
          </button>
        </div>
      )}

      {projectLoading ? (
        <p className="text-sm text-gray-400">加载项目中…</p>
      ) : projects.length === 0 ? (
        !projectError && (
          <EmptyState
            title="没有可查看的项目"
            description="请先在项目页面创建或加入项目后再查看异常中心。"
            action={{ label: '前往项目', href: '/projects' }}
          />
        )
      ) : (
        <>
          <div className="flex flex-wrap items-end gap-3 rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
            <label className="flex flex-col gap-1 text-xs text-gray-500">
              项目
              <select
                aria-label="选择项目"
                value={selectedProjectId}
                onChange={(event) => {
                  setSelectedProjectId(event.target.value);
                  setActionError('');
                  setNotice('');
                }}
                className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-700 outline-none focus:ring-2 focus:ring-indigo-500"
              >
                {projects.map((project) => (
                  <option key={project.id} value={project.id}>
                    {project.name || project.key || project.id}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-gray-500">
              统计窗口
              <select
                aria-label="统计窗口"
                value={days}
                onChange={(event) => setDays(Number(event.target.value))}
                className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-700 outline-none focus:ring-2 focus:ring-indigo-500"
              >
                {DAY_OPTIONS.map((option) => (
                  <option key={option} value={option}>最近 {option} 天</option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-gray-500">
              异常类型
              <select
                aria-label="异常类型"
                value={type}
                onChange={(event) => setType(event.target.value)}
                className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-700 outline-none focus:ring-2 focus:ring-indigo-500"
              >
                <option value="">全部类型</option>
                {ANOMALY_TYPES.map((def) => (
                  <option key={def.value} value={def.value}>{def.label}</option>
                ))}
              </select>
            </label>
            <label className="inline-flex items-center gap-2 pb-2 text-xs text-gray-600">
              <input
                type="checkbox"
                checked={includeDismissed}
                onChange={(event) => setIncludeDismissed(event.target.checked)}
              />
              包含已忽略
            </label>
            <button
              type="button"
              onClick={() => setListReload((tick) => tick + 1)}
              className="ml-auto inline-flex items-center gap-1 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-xs text-gray-600 hover:bg-gray-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />刷新
            </button>
          </div>

          {actionError && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{actionError}</p>}
          {notice && (
            <p role="status" className="flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
              <CheckCircle2 className="h-4 w-4" />{notice}
            </p>
          )}

          {listError && (
            <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
              <span>{listError}</span>
              <button type="button" onClick={() => setListReload((tick) => tick + 1)} className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs text-red-700 hover:bg-red-100">
                <RefreshCw className="h-3.5 w-3.5" />重试
              </button>
            </div>
          )}

          <section className="space-y-3" data-testid="anomaly-list">
            {listLoading ? (
              <p className="text-sm text-gray-400">加载异常列表中…</p>
            ) : !listError && anomalies.length === 0 ? (
              <EmptyState
                title="当前筛选条件下没有异常记录"
                description="可调整统计窗口、异常类型或勾选“包含已忽略”后再查看。"
              />
            ) : (
              <div className="space-y-3">
                {anomalies.map((item) => (
                  <AnomalyCard
                    key={item.id}
                    item={item}
                    busy={busyId === item.id}
                    onAcknowledge={(row) => void handleDecision(row, false)}
                    onDismiss={(row) => void handleDecision(row, true)}
                  />
                ))}
              </div>
            )}
          </section>

          {selectedProject && (
            <ThresholdEditor projectId={selectedProject.id} reloadKey={listReload} />
          )}
        </>
      )}
    </div>
  );
}
