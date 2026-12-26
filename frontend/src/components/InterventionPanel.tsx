import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileText,
  Loader2,
  Play,
  RefreshCw,
  Save,
  ShieldAlert,
  X,
} from 'lucide-react';
import api from '../api/client';

export interface InterventionPanelProps {
  projectId: string;
}

interface AutoScanConfig {
  enabled: boolean;
  interval_minutes: number;
  last_scan_at?: string;
  updated_at?: string;
  updated_by?: string;
}

interface RiskIntervention {
  id: string;
  risk_id: string;
  project_id: string;
  fingerprint: string;
  kind: string;
  kind_label: string;
  work_item_id: string;
  work_item_title: string;
  severity: string;
  state: string;
  status: string;
  reasons: string[];
  waiting_days?: number;
  transition_count?: number;
  rework_count?: number;
  owner_id?: string;
  reporter_id?: string;
  detected_at: string;
  last_seen_at: string;
  recovered_at?: string;
  outcome?: string;
  notified_recipients: string[];
  escalated_recipients: string[];
  retrospective_work_item_id?: string;
  retrospective_created_at?: string;
  scan_count: number;
}

interface ScanResult {
  project_id: string;
  dry_run: boolean;
  generated_at: string;
  created: number;
  updated: number;
  recovered: number;
  notifications: number;
  escalations: number;
  findings: RiskIntervention[];
  recovered_items: RiskIntervention[];
  auto_scan: AutoScanConfig;
}

interface RetrospectiveResult {
  risk_id: string;
  work_item_id: string;
  created: boolean;
  intervention: RiskIntervention;
}

function errorDetail(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: unknown; error?: unknown } } })?.response?.data;
  if (typeof detail?.detail === 'string' && detail.detail.trim()) return detail.detail;
  if (typeof detail?.error === 'string' && detail.error.trim()) return detail.error;
  return fallback;
}

function asArray<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[];
  if (data && typeof data === 'object') {
    const record = data as Record<string, unknown>;
    if (Array.isArray(record.items)) return record.items as T[];
    if (Array.isArray(record.data)) return record.data as T[];
  }
  return [];
}

function formatTime(value?: string): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('zh-CN', { hour12: false });
}

function stateLabel(state: string): string {
  switch (state) {
    case 'open':
      return '待处理';
    case 'reminded':
      return '已提醒';
    case 'escalated':
      return '已升级';
    case 'recovered':
      return '已恢复';
    default:
      return state || '未知';
  }
}

function stateClass(state: string): string {
  switch (state) {
    case 'escalated':
      return 'bg-red-950 text-red-300 border-red-700';
    case 'reminded':
      return 'bg-amber-950 text-amber-300 border-amber-700';
    case 'recovered':
      return 'bg-emerald-950 text-emerald-300 border-emerald-700';
    default:
      return 'bg-slate-800 text-slate-300 border-slate-600';
  }
}

function severityLabel(severity: string): string {
  if (severity === 'critical') return '严重';
  if (severity === 'high') return '高';
  if (severity === 'warning') return '关注';
  return severity || '一般';
}

function severityClass(severity: string): string {
  if (severity === 'critical') return 'bg-red-950 text-red-300 border-red-700';
  if (severity === 'high') return 'bg-orange-950 text-orange-300 border-orange-700';
  if (severity === 'warning') return 'bg-amber-950 text-amber-300 border-amber-700';
  return 'bg-slate-800 text-slate-300 border-slate-600';
}

function outcomeLabel(outcome?: string): string {
  if (outcome === 'recovered_after_retrospective') return '复盘后恢复';
  if (outcome === 'recovered_without_retrospective') return '未复盘恢复';
  return outcome || '';
}

function Badge({ children, className }: { children: React.ReactNode; className: string }) {
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium ${className}`}>
      {children}
    </span>
  );
}

function ConfirmDialog({
  title,
  description,
  confirmLabel,
  busy,
  onConfirm,
  onCancel,
}: {
  title: string;
  description: string;
  confirmLabel: string;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="presentation">
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="w-full max-w-md rounded-xl border border-slate-700 bg-slate-900 p-5 text-slate-100 shadow-xl"
      >
        <div className="mb-2 flex items-center justify-between gap-2">
          <h3 className="flex items-center gap-2 text-base font-semibold">
            <AlertTriangle className="h-5 w-5 text-amber-400" /> {title}
          </h3>
          <button
            type="button"
            onClick={onCancel}
            disabled={busy}
            aria-label="关闭确认框"
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100 disabled:opacity-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <p className="mb-5 text-sm leading-relaxed text-slate-300">{description}</p>
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={busy}
            className="rounded-lg border border-slate-600 px-3 py-2 text-sm text-slate-200 hover:bg-slate-800 disabled:opacity-50"
          >
            取消
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={busy}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {busy && <Loader2 className="h-4 w-4 animate-spin" />}
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

// eslint-disable-next-line complexity
function InterventionCard({
  item,
  creatingRetrospective,
  onCreateRetrospective,
}: {
  item: RiskIntervention;
  creatingRetrospective: boolean;
  onCreateRetrospective: (item: RiskIntervention) => void;
}) {
  const riskId = item.risk_id || item.id;
  const recovered = item.state === 'recovered' || item.status === 'resolved';
  const retrospectiveId = item.retrospective_work_item_id;
  return (
    <article
      data-testid={`intervention-${riskId}`}
      className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 text-slate-100"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge className={severityClass(item.severity)}>{severityLabel(item.severity)}</Badge>
            <Badge className={stateClass(item.state)}>{stateLabel(item.state)}</Badge>
            <span className="text-xs text-slate-400">{item.kind_label || item.kind}</span>
            {item.status === 'resolved' && (
              <Badge className="border-emerald-700 bg-emerald-950 text-emerald-300">已恢复记录</Badge>
            )}
          </div>
          <h3 className="mt-2 text-base font-semibold text-slate-100">
            <Link
              to={`/work-items?focus=${encodeURIComponent(item.work_item_id)}`}
              className="hover:text-indigo-300 hover:underline"
            >
              {item.work_item_title || item.work_item_id}
            </Link>
          </h3>
          <p className="mt-1 text-xs text-slate-400">
            来源事项：{item.work_item_id} · 指纹：{item.fingerprint || '—'} · 扫描次数：{item.scan_count ?? 0}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {retrospectiveId ? (
            <Link
              to={`/work-items?focus=${encodeURIComponent(retrospectiveId)}`}
              className="inline-flex items-center gap-1 rounded-lg border border-indigo-500 px-3 py-1.5 text-sm text-indigo-300 hover:bg-indigo-950"
            >
              <FileText className="h-4 w-4" /> 定位复盘事项
            </Link>
          ) : (
            <button
              type="button"
              onClick={() => onCreateRetrospective(item)}
              disabled={creatingRetrospective}
              aria-label={`为${item.work_item_title || item.work_item_id}创建复盘`}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-600 px-3 py-1.5 text-sm text-slate-200 hover:bg-slate-800 disabled:opacity-50"
            >
              {creatingRetrospective ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <FileText className="h-4 w-4" />
              )}
              创建复盘
            </button>
          )}
        </div>
      </div>

      {item.reasons && item.reasons.length > 0 && (
        <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-slate-300">
          {item.reasons.map((reason, index) => (
            <li key={`${riskId}-reason-${index}`}>{reason}</li>
          ))}
        </ul>
      )}

      <div className="mt-3 grid gap-2 text-xs text-slate-400 sm:grid-cols-2 lg:grid-cols-3">
        <div>等待：{item.waiting_days !== undefined ? `${item.waiting_days} 天` : '—'}</div>
        <div>流转次数：{item.transition_count ?? 0}</div>
        <div>返工次数：{item.rework_count ?? 0}</div>
        <div>发现时间：{formatTime(item.detected_at)}</div>
        <div>最近命中：{formatTime(item.last_seen_at)}</div>
        <div>负责人：{item.owner_id || '未分配'}</div>
      </div>

      <div className="mt-3 flex flex-wrap gap-2 text-xs">
        <span className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-300">
          已提醒：{item.notified_recipients?.length ? item.notified_recipients.join('、') : '无'}
        </span>
        <span
          className={`rounded border px-2 py-1 ${
            item.escalated_recipients?.length
              ? 'border-red-700 bg-red-950 text-red-300'
              : 'border-slate-700 bg-slate-950 text-slate-300'
          }`}
        >
          升级接收人：{item.escalated_recipients?.length ? item.escalated_recipients.join('、') : '无'}
        </span>
        {recovered && (
          <span className="rounded border border-emerald-700 bg-emerald-950 px-2 py-1 text-emerald-300">
            恢复时间：{formatTime(item.recovered_at)} · {outcomeLabel(item.outcome) || '已恢复'}
          </span>
        )}
        {item.retrospective_created_at && (
          <span className="rounded border border-indigo-700 bg-indigo-950 px-2 py-1 text-indigo-300">
            复盘创建时间：{formatTime(item.retrospective_created_at)}
          </span>
        )}
      </div>
    </article>
  );
}

function ScanResultView({ result }: { result: ScanResult }) {
  return (
    <section
      aria-label={result.dry_run ? '试运行结果' : '实际扫描结果'}
      className="rounded-xl border border-indigo-800 bg-indigo-950/40 p-4 text-slate-100"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 font-semibold">
          {result.dry_run ? <Play className="h-4 w-4 text-indigo-300" /> : <CheckCircle2 className="h-4 w-4 text-emerald-400" />}
          {result.dry_run ? '试运行结果（未写入任何数据）' : '实际扫描结果'}
        </h3>
        <span className="text-xs text-slate-400">生成时间：{formatTime(result.generated_at)}</span>
      </div>
      <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-5">
        <div className="rounded-lg bg-slate-900 p-2">新增：<strong>{result.created}</strong></div>
        <div className="rounded-lg bg-slate-900 p-2">更新：<strong>{result.updated}</strong></div>
        <div className="rounded-lg bg-slate-900 p-2">恢复：<strong>{result.recovered}</strong></div>
        <div className="rounded-lg bg-slate-900 p-2">通知：<strong>{result.notifications}</strong></div>
        <div className="rounded-lg bg-slate-900 p-2">升级：<strong>{result.escalations}</strong></div>
      </div>
      {result.findings && result.findings.length > 0 && (
        <div className="mt-3">
          <h4 className="mb-1 text-sm font-medium text-slate-200">命中风险</h4>
          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-300">
            {result.findings.map((finding) => (
              <li key={`finding-${finding.risk_id || finding.id}`}>
                {finding.work_item_title || finding.work_item_id} · {stateLabel(finding.state)} · {severityLabel(finding.severity)}
              </li>
            ))}
          </ul>
        </div>
      )}
      {result.recovered_items && result.recovered_items.length > 0 && (
        <div className="mt-3">
          <h4 className="mb-1 text-sm font-medium text-emerald-300">恢复追踪</h4>
          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-300">
            {result.recovered_items.map((item) => (
              <li key={`recovered-${item.risk_id || item.id}`}>
                {item.work_item_title || item.work_item_id} · {formatTime(item.recovered_at)} · {outcomeLabel(item.outcome) || '已恢复'}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

// eslint-disable-next-line complexity
export default function InterventionPanel({ projectId }: InterventionPanelProps) {
  const [items, setItems] = useState<RiskIntervention[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [config, setConfig] = useState<AutoScanConfig | null>(null);
  const [configLoading, setConfigLoading] = useState(true);
  const [configError, setConfigError] = useState<string | null>(null);
  const [configEnabled, setConfigEnabled] = useState(false);
  const [configInterval, setConfigInterval] = useState('60');
  const [configFormError, setConfigFormError] = useState<string | null>(null);
  const [configConfirmOpen, setConfigConfirmOpen] = useState(false);
  const [configSaving, setConfigSaving] = useState(false);
  const [configSavedMessage, setConfigSavedMessage] = useState<string | null>(null);

  const [scanning, setScanning] = useState(false);
  const [scanError, setScanError] = useState<string | null>(null);
  const [scanResult, setScanResult] = useState<ScanResult | null>(null);
  const [actualConfirmOpen, setActualConfirmOpen] = useState(false);

  const [creatingId, setCreatingId] = useState<string | null>(null);
  const [retroError, setRetroError] = useState<string | null>(null);
  const [retroNotice, setRetroNotice] = useState<{ workItemId: string; created: boolean } | null>(null);

  const activeProjectRef = useRef(projectId);
  activeProjectRef.current = projectId;

  const loadList = useCallback(async (targetProject: string, isActive: () => boolean) => {
    setLoading(true);
    setError(null);
    try {
      const response = await api.get(`/ai-governance/projects/${targetProject}/interventions`);
      if (!isActive()) return;
      setItems(asArray<RiskIntervention>(response.data));
    } catch (err) {
      if (!isActive()) return;
      setError(errorDetail(err, '加载风险干预列表失败'));
    } finally {
      if (isActive()) setLoading(false);
    }
  }, []);

  const loadConfig = useCallback(async (targetProject: string, isActive: () => boolean) => {
    setConfigLoading(true);
    setConfigError(null);
    try {
      const response = await api.get(`/ai-governance/projects/${targetProject}/interventions/config`);
      if (!isActive()) return;
      const cfg = (response.data ?? {}) as Partial<AutoScanConfig>;
      const next: AutoScanConfig = {
        enabled: Boolean(cfg.enabled),
        interval_minutes: typeof cfg.interval_minutes === 'number' && cfg.interval_minutes > 0 ? cfg.interval_minutes : 60,
        last_scan_at: cfg.last_scan_at,
        updated_at: cfg.updated_at,
        updated_by: cfg.updated_by,
      };
      setConfig(next);
      setConfigEnabled(next.enabled);
      setConfigInterval(String(next.interval_minutes));
    } catch (err) {
      if (!isActive()) return;
      setConfigError(errorDetail(err, '加载周期扫描配置失败'));
    } finally {
      if (isActive()) setConfigLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    const isActive = () => active && activeProjectRef.current === projectId;
    setItems([]);
    setConfig(null);
    setConfigEnabled(false);
    setConfigInterval('60');
    setScanResult(null);
    setScanError(null);
    setActualConfirmOpen(false);
    setConfigConfirmOpen(false);
    setConfigFormError(null);
    setConfigSavedMessage(null);
    setConfigError(null);
    setRetroError(null);
    setRetroNotice(null);
    setCreatingId(null);
    void loadList(projectId, isActive);
    void loadConfig(projectId, isActive);
    return () => {
      active = false;
    };
  }, [projectId, loadList, loadConfig]);

  const handleDryRun = async () => {
    const target = projectId;
    setScanning(true);
    setScanError(null);
    try {
      const response = await api.post(`/ai-governance/projects/${target}/interventions/scan`, { dry_run: true });
      if (activeProjectRef.current !== target) return;
      setScanResult(response.data as ScanResult);
    } catch (err) {
      if (activeProjectRef.current !== target) return;
      setScanError(errorDetail(err, '试运行扫描失败'));
    } finally {
      if (activeProjectRef.current === target) setScanning(false);
    }
  };

  const handleActualScan = async () => {
    const target = projectId;
    setActualConfirmOpen(false);
    setScanning(true);
    setScanError(null);
    try {
      const response = await api.post(`/ai-governance/projects/${target}/interventions/scan`, { dry_run: false });
      if (activeProjectRef.current !== target) return;
      setScanResult(response.data as ScanResult);
      const responseList = await api.get(`/ai-governance/projects/${target}/interventions`);
      if (activeProjectRef.current !== target) return;
      setItems(asArray<RiskIntervention>(responseList.data));
    } catch (err) {
      if (activeProjectRef.current !== target) return;
      setScanError(errorDetail(err, '实际扫描失败'));
    } finally {
      if (activeProjectRef.current === target) setScanning(false);
    }
  };

  const openConfigConfirm = () => {
    const parsed = Number(configInterval);
    if (!Number.isInteger(parsed) || parsed < 1 || parsed > 1440) {
      setConfigFormError('扫描间隔必须是 1 到 1440 之间的整数分钟');
      return;
    }
    setConfigFormError(null);
    setConfigConfirmOpen(true);
  };

  const handleSaveConfig = async () => {
    const target = projectId;
    const parsed = Number(configInterval);
    setConfigConfirmOpen(false);
    setConfigSaving(true);
    setConfigError(null);
    setConfigSavedMessage(null);
    try {
      const response = await api.put(`/ai-governance/projects/${target}/interventions/config`, {
        enabled: configEnabled,
        interval_minutes: parsed,
      });
      if (activeProjectRef.current !== target) return;
      const cfg = (response.data ?? {}) as Partial<AutoScanConfig>;
      const next: AutoScanConfig = {
        enabled: Boolean(cfg.enabled ?? configEnabled),
        interval_minutes: typeof cfg.interval_minutes === 'number' ? cfg.interval_minutes : parsed,
        last_scan_at: cfg.last_scan_at,
        updated_at: cfg.updated_at,
        updated_by: cfg.updated_by,
      };
      setConfig(next);
      setConfigEnabled(next.enabled);
      setConfigInterval(String(next.interval_minutes));
      setConfigSavedMessage('周期扫描配置已保存（未触发扫描）');
    } catch (err) {
      if (activeProjectRef.current !== target) return;
      setConfigError(errorDetail(err, '保存周期扫描配置失败'));
    } finally {
      if (activeProjectRef.current === target) setConfigSaving(false);
    }
  };

  const handleCreateRetrospective = async (item: RiskIntervention) => {
    const target = projectId;
    const riskId = item.risk_id || item.id;
    setCreatingId(riskId);
    setRetroError(null);
    setRetroNotice(null);
    try {
      const response = await api.post(
        `/ai-governance/projects/${target}/interventions/${encodeURIComponent(riskId)}/retrospective`,
        { title: '', description: '' },
      );
      if (activeProjectRef.current !== target) return;
      const result = response.data as RetrospectiveResult;
      setItems((prev) =>
        prev.map((row) => {
          if ((row.risk_id || row.id) !== riskId) return row;
          const updated = result.intervention ? { ...row, ...result.intervention } : row;
          return {
            ...updated,
            retrospective_work_item_id: result.work_item_id || updated.retrospective_work_item_id,
          };
        }),
      );
      setRetroNotice({ workItemId: result.work_item_id, created: Boolean(result.created) });
    } catch (err) {
      if (activeProjectRef.current !== target) return;
      setRetroError(errorDetail(err, '创建复盘事项失败'));
    } finally {
      if (activeProjectRef.current === target) setCreatingId(null);
    }
  };

  const activeCount = items.filter((item) => item.state !== 'recovered' && item.status !== 'resolved').length;
  const escalatedCount = items.filter((item) => item.state === 'escalated' || (item.escalated_recipients?.length ?? 0) > 0).length;
  const recoveredCount = items.filter((item) => item.state === 'recovered' || item.status === 'resolved').length;

  return (
    <section
      aria-label="站内风险干预"
      className="space-y-4 rounded-2xl bg-slate-950 p-4 text-slate-100 sm:p-6"
    >
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold">
            <ShieldAlert className="h-5 w-5 text-indigo-400" /> 站内风险干预
          </h2>
          <p className="mt-1 text-sm text-slate-400">
            基于流程诊断追踪风险干预、升级与恢复，并显式创建复盘事项。当前项目：{projectId}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => void handleDryRun()}
            disabled={scanning}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500 px-3 py-2 text-sm text-indigo-300 hover:bg-indigo-950 disabled:opacity-50"
          >
            {scanning ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            试运行扫描
          </button>
          <button
            type="button"
            onClick={() => setActualConfirmOpen(true)}
            disabled={scanning}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {scanning ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
            实际扫描
          </button>
        </div>
      </header>

      <div className="grid grid-cols-3 gap-2 text-sm">
        <div className="rounded-lg border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">活跃风险</div>
          <div className="text-xl font-semibold">{activeCount}</div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">已升级</div>
          <div className="text-xl font-semibold text-red-300">{escalatedCount}</div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">已恢复</div>
          <div className="text-xl font-semibold text-emerald-300">{recoveredCount}</div>
        </div>
      </div>

      <section aria-label="周期扫描配置" className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="flex items-center gap-2 font-semibold">
            <Clock className="h-4 w-4 text-indigo-400" /> 周期扫描配置
          </h3>
          {config?.last_scan_at && (
            <span className="text-xs text-slate-400">最近扫描：{formatTime(config.last_scan_at)}</span>
          )}
        </div>
        {configLoading ? (
          <p className="flex items-center gap-2 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" /> 正在加载配置…
          </p>
        ) : (
          <div className="space-y-3">
            {configError && (
              <div role="alert" className="rounded-lg border border-red-700 bg-red-950 px-3 py-2 text-sm text-red-200">
                {configError}
              </div>
            )}
            <div className="flex flex-wrap items-end gap-4">
              <label className="inline-flex items-center gap-2 text-sm text-slate-200">
                <input
                  type="checkbox"
                  checked={configEnabled}
                  onChange={(event) => setConfigEnabled(event.target.checked)}
                  className="h-4 w-4 rounded border-slate-600 bg-slate-800"
                />
                启用周期扫描
              </label>
              <label className="flex flex-col gap-1 text-sm text-slate-300">
                扫描间隔（分钟）
                <input
                  type="number"
                  min={1}
                  max={1440}
                  step={1}
                  value={configInterval}
                  onChange={(event) => setConfigInterval(event.target.value)}
                  className="w-32 rounded-lg border border-slate-600 bg-slate-800 px-3 py-1.5 text-slate-100 outline-none focus:border-indigo-400"
                />
              </label>
              <button
                type="button"
                onClick={openConfigConfirm}
                disabled={configSaving}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-600 px-3 py-2 text-sm text-slate-100 hover:bg-slate-800 disabled:opacity-50"
              >
                {configSaving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                保存周期扫描配置
              </button>
            </div>
            <p className="text-xs text-slate-400">
              保存配置只会更新周期扫描开关与间隔，不会触发扫描；间隔范围 1–1440 分钟。
            </p>
            {configFormError && (
              <div role="alert" className="rounded-lg border border-red-700 bg-red-950 px-3 py-2 text-sm text-red-200">
                {configFormError}
              </div>
            )}
            {configSavedMessage && (
              <div role="status" className="rounded-lg border border-emerald-700 bg-emerald-950 px-3 py-2 text-sm text-emerald-200">
                {configSavedMessage}
              </div>
            )}
          </div>
        )}
      </section>

      {scanError && (
        <div role="alert" className="rounded-lg border border-red-700 bg-red-950 px-3 py-2 text-sm text-red-200">
          {scanError}
        </div>
      )}
      {scanResult && <ScanResultView result={scanResult} />}

      {retroError && (
        <div role="alert" className="rounded-lg border border-red-700 bg-red-950 px-3 py-2 text-sm text-red-200">
          {retroError}
        </div>
      )}
      {retroNotice && retroNotice.workItemId && (
        <div role="status" className="flex flex-wrap items-center gap-2 rounded-lg border border-indigo-700 bg-indigo-950 px-3 py-2 text-sm text-indigo-200">
          <span>{retroNotice.created ? '复盘事项已创建。' : '该风险已绑定复盘事项。'}</span>
          <Link
            to={`/work-items?focus=${encodeURIComponent(retroNotice.workItemId)}`}
            className="font-medium text-indigo-300 underline hover:text-indigo-200"
          >
            定位复盘事项
          </Link>
        </div>
      )}

      <section aria-label="风险干预列表" className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="font-semibold">风险干预记录</h3>
          <button
            type="button"
            onClick={() => {
              const isActive = () => activeProjectRef.current === projectId;
              void loadList(projectId, isActive);
              void loadConfig(projectId, isActive);
            }}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-600 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} /> 刷新
          </button>
        </div>

        {loading && items.length === 0 && (
          <p className="flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-900 p-4 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" /> 正在加载风险干预记录…
          </p>
        )}
        {error && (
          <div role="alert" className="rounded-lg border border-red-700 bg-red-950 px-3 py-2 text-sm text-red-200">
            {error}
          </div>
        )}
        {!loading && !error && items.length === 0 && (
          <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900 p-6 text-center text-sm text-slate-400">
            当前项目暂无风险干预记录。可先执行试运行扫描查看潜在风险。
          </div>
        )}
        {items.map((item) => {
          const riskId = item.risk_id || item.id;
          return (
            <InterventionCard
              key={riskId}
              item={item}
              creatingRetrospective={creatingId === riskId}
              onCreateRetrospective={(target) => void handleCreateRetrospective(target)}
            />
          );
        })}
      </section>

      {actualConfirmOpen && (
        <ConfirmDialog
          title="确认执行实际扫描"
          description="实际扫描会写入风险干预记录，并可能发送站内提醒或向项目负责人升级。请确认后继续。"
          confirmLabel="确认执行扫描"
          busy={scanning}
          onConfirm={() => void handleActualScan()}
          onCancel={() => setActualConfirmOpen(false)}
        />
      )}
      {configConfirmOpen && (
        <ConfirmDialog
          title="确认保存周期扫描配置"
          description={`将保存为：${configEnabled ? '启用' : '停用'}周期扫描，间隔 ${configInterval} 分钟。此操作仅更新配置，不会触发扫描。`}
          confirmLabel="确认保存配置"
          busy={configSaving}
          onConfirm={() => void handleSaveConfig()}
          onCancel={() => setConfigConfirmOpen(false)}
        />
      )}
    </section>
  );
}
