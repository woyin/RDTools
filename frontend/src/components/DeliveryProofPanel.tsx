import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { AlertTriangle, CheckCircle2, Clock3, FileArchive, GitCommitHorizontal, RefreshCw, ShieldAlert } from 'lucide-react';
import api from '../api/client';
import { describeApiError } from '../lib/apiError';

export interface DeliveryProofCheck {
  id: string;
  source: string;
  integration_id: string;
  repository_id: string | null;
  pull_request_number: number | null;
  commit_sha: string;
  check_name: string;
  status: string;
  conclusion: string | null;
  details_url: string | null;
  provider_run_id: string | null;
  attempt_number: number | null;
  completed_at: string | null;
  updated_at: string;
  state: string;
  stale: boolean;
}

export interface DeliveryProofCI {
  status: string;
  target_commit: string | null;
  checks: DeliveryProofCheck[];
}

export interface DeliveryProofTestRun {
  id: string;
  name: string;
  status: string;
  started_at: string | null;
  completed_at: string | null;
  updated_at: string;
}

export interface DeliveryProofTestResult {
  id: string;
  run_id: string;
  work_item_id: string | null;
  status: string;
  executed_at: string | null;
  updated_at: string;
}

export interface DeliveryProofTests {
  status: string;
  runs: DeliveryProofTestRun[];
  results: DeliveryProofTestResult[];
}

export interface DeliveryProofCoverage {
  status: string;
  total: number;
  covered: number;
  missing_ids: string[];
  test_case_ids: string[];
}

export interface DeliveryProofReleaseRecord {
  id: string;
  name: string;
  version: string;
  status: string;
  release_item_id: string;
  release_item_status: string;
  released_at: string | null;
  target_date: string | null;
  updated_at: string;
}

export interface DeliveryProofRelease {
  status: string;
  records: DeliveryProofReleaseRecord[];
}

export interface DeliveryProofPublication {
  id: string;
  artifact_id: string;
  repository_id: string;
  status: string;
  provider: string;
  target_branch: string;
  provider_pr_url: string | null;
  error_code: string | null;
  created_at: string;
  updated_at: string;
}

export interface DeliveryProofArtifact {
  id: string;
  kind: string;
  sha256: string;
  size_bytes: number;
  trust_source: string;
  repository_id: string | null;
  run_id: string | null;
  work_item_id: string | null;
  base_revision: string | null;
  head_revision: string | null;
  target_tree: string | null;
  created_at: string;
  updated_at: string;
  state: string;
  publications: DeliveryProofPublication[];
}

export interface DeliveryProofArtifacts {
  status: string;
  items: DeliveryProofArtifact[];
}

export interface DeliveryProof {
  work_item_id: string;
  project_id: string;
  generated_at: string;
  status: string;
  target_commit: string | null;
  ci: DeliveryProofCI;
  tests: DeliveryProofTests;
  coverage: DeliveryProofCoverage;
  release: DeliveryProofRelease;
  artifacts: DeliveryProofArtifacts;
  missing: string[];
}

interface DeliveryProofPanelProps {
  proof?: DeliveryProof | null;
}

interface StatusMeta {
  label: string;
  className: string;
}

const STATUS_META: Record<string, StatusMeta> = {
  passed: { label: '通过', className: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200' },
  failed: { label: '失败', className: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-200' },
  pending: { label: '待定', className: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200' },
  stale: { label: '过期', className: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200' },
  missing: { label: '缺失', className: 'bg-orange-100 text-orange-800 dark:bg-orange-900/40 dark:text-orange-200' },
  unknown: { label: '未知', className: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200' },
};

const STATUS_ALIASES: Record<string, string> = {
  success: 'passed',
  succeeded: 'passed',
  successful: 'passed',
  pass: 'passed',
  ok: 'passed',
  failure: 'failed',
  error: 'failed',
  timed_out: 'failed',
  timeout: 'failed',
  cancelled: 'failed',
  canceled: 'failed',
  blocked: 'failed',
  in_progress: 'pending',
  queued: 'pending',
  waiting: 'pending',
  requested: 'pending',
  running: 'pending',
  started: 'pending',
  planned: 'pending',
  not_started: 'pending',
  not_run: 'pending',
  skipped: 'pending',
};

const SECTION_LABELS: Record<string, string> = {
  ci: '持续集成',
  tests: '测试',
  coverage: '覆盖率',
  release: '发布',
  artifacts: '交付制品',
};

function normalizeStatus(value: unknown): string {
  const raw = typeof value === 'string' ? value.trim().toLowerCase() : '';
  if (!raw) return 'unknown';
  if (STATUS_META[raw]) return raw;
  return STATUS_ALIASES[raw] ?? 'unknown';
}

function statusMeta(value: unknown): StatusMeta {
  return STATUS_META[normalizeStatus(value)];
}

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

function asText(value: unknown, fallback = '—'): string {
  if (typeof value === 'string' && value.trim()) return value.trim();
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return fallback;
}

function formatTime(value: unknown): string {
  const raw = asText(value, '');
  if (!raw) return '—';
  const date = new Date(raw);
  return Number.isNaN(date.getTime()) ? raw : date.toLocaleString('zh-CN');
}

function formatBytes(value: unknown): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) return '—';
  if (value < 1024) return value + ' B';
  if (value < 1024 * 1024) return (value / 1024).toFixed(1) + ' KB';
  return (value / (1024 * 1024)).toFixed(1) + ' MB';
}

/** Only allow credential-free http(s) URLs and drop query/fragment data. */
function safeEvidenceUrl(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const raw = value.trim();
  if (!raw) return null;
  try {
    const parsed = new URL(raw);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
    if (!parsed.hostname || parsed.username || parsed.password) return null;
    parsed.username = '';
    parsed.password = '';
    parsed.search = '';
    parsed.hash = '';
    const safe = parsed.toString();
    return safe.length > 1000 ? safe.slice(0, 1000) : safe;
  } catch {
    return null;
  }
}

function StatusBadge({ status, label }: { status: unknown; label?: string }) {
  const meta = statusMeta(status);
  return (
    <span
      className={'inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ' + meta.className}
      data-status={normalizeStatus(status)}
    >
      {label ?? meta.label}
    </span>
  );
}

function ExternalLink({ url, children }: { url: unknown; children?: ReactNode }) {
  const safe = safeEvidenceUrl(url);
  const rawLabel = typeof url === 'string' && url.trim() ? url.trim() : '链接';
  if (!safe) {
    return (
      <span className="break-all text-xs text-gray-500 dark:text-gray-400" data-link-filtered="true">
        {children ?? rawLabel}
      </span>
    );
  }
  return (
    <a
      href={safe}
      target="_blank"
      rel="noopener noreferrer"
      className="break-all text-xs text-blue-600 hover:underline dark:text-blue-400"
    >
      {children ?? rawLabel}
    </a>
  );
}

function SectionCard({ title, status, testId, icon, children }: {
  title: string;
  status: unknown;
  testId: string;
  icon: ReactNode;
  children: ReactNode;
}) {
  return (
    <section
      className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-gray-700 dark:bg-gray-800"
      data-testid={testId}
      aria-label={title}
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-sm font-semibold text-gray-800 dark:text-gray-100">
          <span className="text-indigo-500 dark:text-indigo-300">{icon}</span>
          {title}
        </h3>
        <StatusBadge status={status} />
      </div>
      {children}
    </section>
  );
}

function EmptyLine({ children }: { children: ReactNode }) {
  return <p className="text-xs text-gray-500 dark:text-gray-400">{children}</p>;
}

function CommitBadge({ check, targetCommit }: { check: DeliveryProofCheck; targetCommit: string | null }) {
  if (check.stale) {
    return <span className="text-amber-700 dark:text-amber-300">过期证据（提交不匹配）</span>;
  }
  if (!targetCommit) {
    return <span className="text-gray-500 dark:text-gray-400">目标提交未知，无法确认对应</span>;
  }
  if (check.commit_sha && check.commit_sha.toLowerCase() === targetCommit.toLowerCase()) {
    return <span className="text-emerald-700 dark:text-emerald-300">与目标提交一致</span>;
  }
  return <span className="text-gray-500 dark:text-gray-400">提交对应未知</span>;
}

function CIList({ ci, targetCommit }: { ci: DeliveryProofCI; targetCommit: string | null }) {
  const checks = asArray<DeliveryProofCheck>(ci?.checks);
  if (!checks.length) return <EmptyLine>暂无 CI 证据</EmptyLine>;
  return (
    <ul className="space-y-2">
      {checks.map((check, index) => (
        <li
          key={check.id || check.check_name + '-' + check.commit_sha + '-' + index}
          className={'rounded-lg border p-3 ' + (check.stale
            ? 'border-amber-200 bg-amber-50/60 dark:border-amber-800 dark:bg-amber-900/20'
            : 'border-gray-100 bg-gray-50/60 dark:border-gray-700 dark:bg-gray-900/30')}
          data-testid={check.stale ? 'delivery-proof-stale' : 'delivery-proof-check'}
        >
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-gray-900 dark:text-gray-100">{asText(check.check_name, '未命名检查')}</span>
            <StatusBadge status={check.stale ? 'stale' : check.state} label={check.stale ? '过期证据' : undefined} />
            {check.conclusion && <span className="text-xs text-gray-600 dark:text-gray-300">结论：{asText(check.conclusion)}</span>}
          </div>
          <dl className="mt-2 grid gap-1 text-xs text-gray-600 dark:text-gray-300 sm:grid-cols-2">
            <div className="flex flex-wrap gap-1">
              <dt className="text-gray-500 dark:text-gray-400">提交：</dt>
              <dd className="font-mono break-all">{asText(check.commit_sha, '未关联')}</dd>
            </div>
            <div className="flex flex-wrap gap-1">
              <dt className="text-gray-500 dark:text-gray-400">对应：</dt>
              <dd><CommitBadge check={check} targetCommit={targetCommit} /></dd>
            </div>
            <div className="flex flex-wrap gap-1">
              <dt className="text-gray-500 dark:text-gray-400">来源：</dt>
              <dd>{asText(check.source)}</dd>
            </div>
            <div className="flex flex-wrap gap-1">
              <dt className="text-gray-500 dark:text-gray-400">完成时间：</dt>
              <dd>{formatTime(check.completed_at ?? check.updated_at)}</dd>
            </div>
            {check.details_url && (
              <div className="flex flex-wrap gap-1 sm:col-span-2">
                <dt className="text-gray-500 dark:text-gray-400">详情：</dt>
                <dd><ExternalLink url={check.details_url}>查看 CI 运行详情</ExternalLink></dd>
              </div>
            )}
          </dl>
        </li>
      ))}
    </ul>
  );
}

function TestsList({ tests }: { tests: DeliveryProofTests }) {
  const runs = asArray<DeliveryProofTestRun>(tests?.runs);
  const results = asArray<DeliveryProofTestResult>(tests?.results);
  if (!runs.length && !results.length) return <EmptyLine>暂无测试证据</EmptyLine>;
  return (
    <div className="space-y-3">
      {runs.length > 0 && (
        <div>
          <h4 className="mb-1 text-xs font-semibold text-gray-600 dark:text-gray-300">测试运行（{runs.length}）</h4>
          <ul className="space-y-1.5">
            {runs.map((run, index) => (
              <li key={run.id || 'run-' + index} className="flex flex-wrap items-center gap-2 text-xs text-gray-700 dark:text-gray-200">
                <span className="font-medium">{asText(run.name, '未命名运行')}</span>
                <StatusBadge status={run.status} />
                <span className="text-gray-500 dark:text-gray-400">开始：{formatTime(run.started_at)}</span>
                <span className="text-gray-500 dark:text-gray-400">完成：{formatTime(run.completed_at)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {results.length > 0 && (
        <div>
          <h4 className="mb-1 text-xs font-semibold text-gray-600 dark:text-gray-300">测试结果（{results.length}）</h4>
          <ul className="space-y-1.5">
            {results.map((result, index) => (
              <li key={result.id || 'result-' + index} className="flex flex-wrap items-center gap-2 text-xs text-gray-700 dark:text-gray-200">
                <span className="font-mono">{asText(result.id, '结果')}</span>
                <StatusBadge status={result.status} />
                <span className="text-gray-500 dark:text-gray-400">执行：{formatTime(result.executed_at ?? result.updated_at)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function CoverageSummary({ coverage }: { coverage: DeliveryProofCoverage }) {
  const total = typeof coverage?.total === 'number' && Number.isFinite(coverage.total) ? coverage.total : null;
  const covered = typeof coverage?.covered === 'number' && Number.isFinite(coverage.covered) ? coverage.covered : null;
  const missingIds = asArray<string>(coverage?.missing_ids);
  const caseIds = asArray<string>(coverage?.test_case_ids);
  const percent = total && total > 0 && covered !== null ? Math.round((covered / total) * 100) : null;
  return (
    <div className="space-y-2 text-xs text-gray-700 dark:text-gray-200">
      <p>
        验收项覆盖：<strong>{covered ?? '—'}</strong> / <strong>{total ?? '—'}</strong>
        {percent !== null ? '（' + percent + '%）' : '（无法计算比例）'}
      </p>
      <p className="text-gray-500 dark:text-gray-400">仅依据结构化验收项与测试用例关联，不从文本推断覆盖率。</p>
      {missingIds.length > 0 && (
        <div>
          <span className="font-medium text-orange-700 dark:text-orange-300">未覆盖验收项：</span>
          <span className="break-all">{missingIds.map((id) => asText(id)).join('、')}</span>
        </div>
      )}
      {caseIds.length > 0 && (
        <div>
          <span className="font-medium text-gray-600 dark:text-gray-300">关联测试用例：</span>
          <span className="break-all">{caseIds.map((id) => asText(id)).join('、')}</span>
        </div>
      )}
      {!missingIds.length && !caseIds.length && <EmptyLine>暂无验收项覆盖明细</EmptyLine>}
    </div>
  );
}

function ReleaseList({ release }: { release: DeliveryProofRelease }) {
  const records = asArray<DeliveryProofReleaseRecord>(release?.records);
  if (!records.length) return <EmptyLine>暂无发布记录</EmptyLine>;
  return (
    <ul className="space-y-2">
      {records.map((record, index) => (
        <li key={record.id || 'release-' + index} className="rounded-lg border border-gray-100 bg-gray-50/60 p-3 text-xs text-gray-700 dark:border-gray-700 dark:bg-gray-900/30 dark:text-gray-200">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-gray-900 dark:text-gray-100">{asText(record.name, '未命名发布')}</span>
            <span className="text-gray-500 dark:text-gray-400">版本 {asText(record.version)}</span>
            <StatusBadge status={record.status} />
            <span className="text-gray-500 dark:text-gray-400">发布项状态：{asText(record.release_item_status)}</span>
          </div>
          <p className="mt-1 text-gray-500 dark:text-gray-400">发布时间：{formatTime(record.released_at)} · 目标日期：{formatTime(record.target_date)}</p>
        </li>
      ))}
    </ul>
  );
}

function PublicationsList({ publications }: { publications: DeliveryProofPublication[] }) {
  if (!publications.length) return <span className="text-gray-500 dark:text-gray-400">暂无发布凭据</span>;
  return (
    <ul className="mt-1 space-y-1">
      {publications.map((pub, index) => (
        <li key={pub.id || 'pub-' + index} className="flex flex-wrap items-center gap-2 text-xs text-gray-700 dark:text-gray-200">
          <StatusBadge status={pub.status} />
          <span>{asText(pub.provider)} → {asText(pub.target_branch)}</span>
          {pub.error_code && <span className="text-red-700 dark:text-red-300">错误码：{asText(pub.error_code)}</span>}
          {pub.provider_pr_url && <ExternalLink url={pub.provider_pr_url}>查看发布 PR</ExternalLink>}
        </li>
      ))}
    </ul>
  );
}

function ArtifactsList({ artifacts }: { artifacts: DeliveryProofArtifacts }) {
  const items = asArray<DeliveryProofArtifact>(artifacts?.items);
  if (!items.length) return <EmptyLine>暂无交付制品</EmptyLine>;
  return (
    <ul className="space-y-2">
      {items.map((artifact, index) => (
        <li key={artifact.id || 'artifact-' + index} className="rounded-lg border border-gray-100 bg-gray-50/60 p-3 text-xs text-gray-700 dark:border-gray-700 dark:bg-gray-900/30 dark:text-gray-200">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-gray-900 dark:text-gray-100">{asText(artifact.kind, '制品')}</span>
            <StatusBadge status={artifact.state} />
            <span className="text-gray-500 dark:text-gray-400">信任来源：{asText(artifact.trust_source)}</span>
            <span className="text-gray-500 dark:text-gray-400">大小：{formatBytes(artifact.size_bytes)}</span>
          </div>
          <dl className="mt-2 grid gap-1 sm:grid-cols-2">
            <div className="flex flex-wrap gap-1">
              <dt className="text-gray-500 dark:text-gray-400">SHA256：</dt>
              <dd className="font-mono break-all">{asText(artifact.sha256)}</dd>
            </div>
            <div className="flex flex-wrap gap-1">
              <dt className="text-gray-500 dark:text-gray-400">提交：</dt>
              <dd className="font-mono break-all">{asText(artifact.head_revision ?? artifact.base_revision)}</dd>
            </div>
            <div className="flex flex-wrap gap-1">
              <dt className="text-gray-500 dark:text-gray-400">目标树：</dt>
              <dd className="font-mono break-all">{asText(artifact.target_tree)}</dd>
            </div>
            <div className="flex flex-wrap gap-1">
              <dt className="text-gray-500 dark:text-gray-400">创建时间：</dt>
              <dd>{formatTime(artifact.created_at)}</dd>
            </div>
          </dl>
          <div className="mt-2">
            <h4 className="text-xs font-semibold text-gray-600 dark:text-gray-300">发布凭据</h4>
            <PublicationsList publications={asArray<DeliveryProofPublication>(artifact.publications)} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function OverallIcon({ status }: { status: string }) {
  const key = normalizeStatus(status);
  if (key === 'passed') return <CheckCircle2 className="h-5 w-5 text-emerald-600 dark:text-emerald-300" aria-hidden="true" />;
  if (key === 'failed' || key === 'stale') return <AlertTriangle className="h-5 w-5 text-red-600 dark:text-red-300" aria-hidden="true" />;
  if (key === 'pending') return <Clock3 className="h-5 w-5 text-amber-600 dark:text-amber-300" aria-hidden="true" />;
  return <ShieldAlert className="h-5 w-5 text-gray-500 dark:text-gray-300" aria-hidden="true" />;
}

// eslint-disable-next-line complexity
export default function DeliveryProofPanel({ proof }: DeliveryProofPanelProps) {
  const workItemId = proof?.work_item_id ?? '';
  const [override, setOverride] = useState<{ key: string; proof: DeliveryProof } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const requestRef = useRef(0);

  useEffect(() => {
    requestRef.current += 1;
    setOverride(null);
    setLoading(false);
    setError('');
    return () => { requestRef.current += 1; };
  }, [workItemId]);

  const activeProof = override && override.key === workItemId ? override.proof : (proof ?? null);

  const refresh = useCallback(async () => {
    if (!workItemId) return;
    const token = ++requestRef.current;
    setLoading(true);
    setError('');
    try {
      const response = await api.get('/ai-governance/work-items/' + encodeURIComponent(workItemId) + '/coding-evidence');
      if (token !== requestRef.current) return;
      const next = (response?.data as { delivery_proof?: DeliveryProof } | undefined)?.delivery_proof;
      if (!next || typeof next !== 'object' || Array.isArray(next)) {
        setError('交付证明刷新失败：响应缺少有效的 delivery_proof');
        return;
      }
      if (next.work_item_id && next.work_item_id !== workItemId) {
        setError('交付证明刷新失败：响应事项不匹配');
        return;
      }
      setOverride({ key: workItemId, proof: next });
    } catch (err) {
      if (token !== requestRef.current) return;
      setError('交付证明刷新失败：' + describeApiError(err));
    } finally {
      if (token === requestRef.current) setLoading(false);
    }
  }, [workItemId]);

  if (!activeProof) {
    return (
      <section className="rounded-xl border border-gray-200 bg-white p-5 dark:border-gray-700 dark:bg-gray-800" aria-label="交付证明" data-testid="delivery-proof-panel">
        <h2 className="text-base font-semibold text-gray-900 dark:text-gray-100">交付证明</h2>
        <div className="py-8 text-center" data-testid="delivery-proof-empty">
          <p className="text-sm text-gray-600 dark:text-gray-300">暂无交付证明</p>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">当前事项尚未返回 CI、测试、覆盖率、发布或制品证据。</p>
        </div>
      </section>
    );
  }

  const ci = activeProof.ci ?? { status: 'unknown', target_commit: null, checks: [] };
  const tests = activeProof.tests ?? { status: 'unknown', runs: [], results: [] };
  const coverage = activeProof.coverage ?? { status: 'unknown', total: 0, covered: 0, missing_ids: [], test_case_ids: [] };
  const release = activeProof.release ?? { status: 'unknown', records: [] };
  const artifacts = activeProof.artifacts ?? { status: 'unknown', items: [] };
  const targetCommit = activeProof.target_commit ?? ci.target_commit ?? null;
  const missing = asArray<string>(activeProof.missing);
  const overall = normalizeStatus(activeProof.status);

  return (
    <section className="space-y-3 rounded-xl border border-gray-200 bg-white p-4 text-gray-900 shadow-sm dark:border-gray-700 dark:bg-gray-850 dark:text-gray-100" aria-label="交付证明" data-testid="delivery-proof-panel">
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-gray-100 pb-3 dark:border-gray-700">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold">
            <OverallIcon status={overall} />
            交付证明
            <StatusBadge status={overall} />
          </h2>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
            事项 {asText(activeProof.work_item_id)} · 生成于 {formatTime(activeProof.generated_at)}
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refresh()}
          disabled={loading || !workItemId}
          className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 px-3 py-1.5 text-xs font-medium text-gray-700 transition-colors hover:bg-gray-50 disabled:opacity-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
          aria-label="刷新交付证明"
        >
          <RefreshCw className={'h-3.5 w-3.5' + (loading ? ' animate-spin' : '')} aria-hidden="true" />
          {loading ? '刷新中...' : '刷新'}
        </button>
      </header>

      {error && (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 dark:border-red-800 dark:bg-red-900/30 dark:text-red-200" data-testid="delivery-proof-error">
          {error}
        </p>
      )}

      <div className="rounded-lg border border-gray-100 bg-gray-50/60 p-3 dark:border-gray-700 dark:bg-gray-900/30" data-testid="delivery-proof-commit">
        <h3 className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-gray-700 dark:text-gray-200">
          <GitCommitHorizontal className="h-4 w-4 text-indigo-500 dark:text-indigo-300" aria-hidden="true" />
          提交对应
        </h3>
        <p className="text-xs text-gray-600 dark:text-gray-300">
          目标提交：<span className="font-mono break-all">{asText(targetCommit, '未关联目标提交')}</span>
        </p>
        {!targetCommit && <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">目标提交未知时不会将 CI 证据视为通过。</p>}
        {missing.length > 0 && (
          <p className="mt-2 text-xs text-orange-700 dark:text-orange-300" data-testid="delivery-proof-missing">
            缺少有效证据：{missing.map((name) => SECTION_LABELS[name] ?? asText(name)).join('、')}
          </p>
        )}
      </div>

      {overall === 'unknown' && (
        <p className="text-xs text-gray-600 dark:text-gray-300" data-testid="delivery-proof-unknown-note">
          存在未知状态证据，未知不视为通过。
        </p>
      )}

      <div className="grid gap-3 lg:grid-cols-2">
        <SectionCard title="持续集成（CI）" status={ci.status} testId="delivery-proof-ci" icon={<ShieldAlert className="h-4 w-4" />}>
          <CIList ci={ci} targetCommit={targetCommit} />
        </SectionCard>
        <SectionCard title="测试" status={tests.status} testId="delivery-proof-tests" icon={<CheckCircle2 className="h-4 w-4" />}>
          <TestsList tests={tests} />
        </SectionCard>
        <SectionCard title="覆盖率" status={coverage.status} testId="delivery-proof-coverage" icon={<CheckCircle2 className="h-4 w-4" />}>
          <CoverageSummary coverage={coverage} />
        </SectionCard>
        <SectionCard title="发布" status={release.status} testId="delivery-proof-release" icon={<FileArchive className="h-4 w-4" />}>
          <ReleaseList release={release} />
        </SectionCard>
      </div>

      <SectionCard title="发布制品" status={artifacts.status} testId="delivery-proof-artifacts" icon={<FileArchive className="h-4 w-4" />}>
        <ArtifactsList artifacts={artifacts} />
      </SectionCard>
    </section>
  );
}
