/** 独立 AI 代码评审面板：用户手工贴入 diff，显式确认后才发送，结果仅供参考。 */
import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, FileDiff, Info, Loader2, ShieldAlert, ShieldCheck } from 'lucide-react';
import api from '../api/client';
import { describeApiError } from '../lib/apiError';

type CodingReviewCoverageItem = {
  requirement?: string;
  status?: string;
  evidence?: string;
  notes?: string;
};

type CodingReviewRisk = {
  severity?: string;
  title?: string;
  description?: string;
  file?: string;
  recommendation?: string;
};

type CodingReviewTestGap = {
  severity?: string;
  title?: string;
  description?: string;
  suggested_test?: string;
};

type CodingReviewResponse = {
  work_item_id?: string;
  project_id?: string;
  generated_at?: string;
  advisory_only?: boolean;
  dod_written?: boolean;
  diff_sha256?: string;
  redacted?: boolean;
  context_truncated?: boolean;
  context_redacted?: boolean;
  summary?: string;
  requirement_coverage?: CodingReviewCoverageItem[];
  code_risks?: CodingReviewRisk[];
  test_gaps?: CodingReviewTestGap[];
};

type Props = { workItemId: string };

const MAX_DIFF_CHARS = 32000;

const panel = 'rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-4';
const headingClass = 'text-sm font-semibold text-gray-800 dark:text-gray-100';
const mutedClass = 'text-xs text-gray-500 dark:text-gray-400';
const inputClass = 'w-full rounded-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-900 px-3 py-2 text-sm text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-indigo-500';

function severityLabel(severity?: string): string {
  switch ((severity || '').toLowerCase()) {
    case 'critical':
      return '严重';
    case 'high':
      return '高';
    case 'medium':
      return '中';
    case 'low':
      return '低';
    default:
      return severity || '未分级';
  }
}

function severityClass(severity?: string): string {
  switch ((severity || '').toLowerCase()) {
    case 'critical':
    case 'high':
      return 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300';
    case 'medium':
      return 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300';
    case 'low':
      return 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300';
    default:
      return 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200';
  }
}

function coverageLabel(status?: string): string {
  switch ((status || '').toLowerCase()) {
    case 'covered':
      return '已覆盖';
    case 'partial':
      return '部分覆盖';
    case 'missing':
      return '未覆盖';
    case 'unclear':
      return '不明确';
    default:
      return status || '未知';
  }
}

function coverageClass(status?: string): string {
  switch ((status || '').toLowerCase()) {
    case 'covered':
      return 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300';
    case 'partial':
    case 'unclear':
      return 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300';
    case 'missing':
      return 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300';
    default:
      return 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200';
  }
}

function formatTime(value?: string): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN');
}

function EmptyLine({ children }: { children: React.ReactNode }) {
  return <p className="text-xs text-gray-400 dark:text-gray-500">{children}</p>;
}

function CoverageList({ items }: { items: CodingReviewCoverageItem[] }) {
  if (!items.length) return <EmptyLine>模型未返回需求覆盖条目</EmptyLine>;
  return (
    <ul className="space-y-2">
      {items.map((item, index) => (
        <li key={index} className="rounded border border-gray-100 dark:border-gray-700 p-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`rounded px-2 py-0.5 text-xs ${coverageClass(item.status)}`}>{coverageLabel(item.status)}</span>
            <span className="text-sm font-medium text-gray-800 dark:text-gray-100">{item.requirement || '未命名需求'}</span>
          </div>
          {item.evidence && <p className="mt-1 text-xs whitespace-pre-wrap text-gray-600 dark:text-gray-300">证据：{item.evidence}</p>}
          {item.notes && <p className="mt-1 text-xs whitespace-pre-wrap text-gray-600 dark:text-gray-300">说明：{item.notes}</p>}
        </li>
      ))}
    </ul>
  );
}

function RiskList({ items }: { items: CodingReviewRisk[] }) {
  if (!items.length) return <EmptyLine>模型未发现代码风险</EmptyLine>;
  return (
    <ul className="space-y-2">
      {items.map((item, index) => (
        <li key={index} className="rounded border border-gray-100 dark:border-gray-700 p-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`rounded px-2 py-0.5 text-xs ${severityClass(item.severity)}`}>{severityLabel(item.severity)}</span>
            <span className="text-sm font-medium text-gray-800 dark:text-gray-100">{item.title || '未命名风险'}</span>
            {item.file && <span className="font-mono text-xs text-gray-500 dark:text-gray-400">{item.file}</span>}
          </div>
          {item.description && <p className="mt-1 text-xs whitespace-pre-wrap text-gray-600 dark:text-gray-300">{item.description}</p>}
          {item.recommendation && <p className="mt-1 text-xs whitespace-pre-wrap text-gray-600 dark:text-gray-300">建议：{item.recommendation}</p>}
        </li>
      ))}
    </ul>
  );
}

function TestGapList({ items }: { items: CodingReviewTestGap[] }) {
  if (!items.length) return <EmptyLine>模型未发现测试缺口</EmptyLine>;
  return (
    <ul className="space-y-2">
      {items.map((item, index) => (
        <li key={index} className="rounded border border-gray-100 dark:border-gray-700 p-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`rounded px-2 py-0.5 text-xs ${severityClass(item.severity)}`}>{severityLabel(item.severity)}</span>
            <span className="text-sm font-medium text-gray-800 dark:text-gray-100">{item.title || '未命名测试缺口'}</span>
          </div>
          {item.description && <p className="mt-1 text-xs whitespace-pre-wrap text-gray-600 dark:text-gray-300">{item.description}</p>}
          {item.suggested_test && <p className="mt-1 text-xs whitespace-pre-wrap text-gray-600 dark:text-gray-300">建议测试：{item.suggested_test}</p>}
        </li>
      ))}
    </ul>
  );
}

function ReviewResult({ result, workItemId }: { result: CodingReviewResponse; workItemId: string }) {
  const coverage = result.requirement_coverage ?? [];
  const risks = result.code_risks ?? [];
  const gaps = result.test_gaps ?? [];
  const dodWritten = result.dod_written === true;
  return (
    <div className="space-y-3" data-testid="coding-review-result">
      <div
        role="note"
        data-testid="coding-review-advisory"
        className="flex items-start gap-2 rounded border border-indigo-200 dark:border-indigo-800 bg-indigo-50 dark:bg-indigo-950/40 p-2 text-xs text-indigo-800 dark:text-indigo-200"
      >
        <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <span>
          AI 评审结果仅供参考，不能替代人工评审；本面板不会写入 DoD、门禁或审批状态。
          {dodWritten ? ' 服务端标记异常：请人工核实 DoD 状态。' : ''}
        </span>
      </div>
      <dl className="grid gap-1 text-xs text-gray-600 dark:text-gray-300 sm:grid-cols-2">
        <div className="flex gap-1">
          <dt className="font-medium">脱敏状态：</dt>
          <dd data-testid="coding-review-redaction">
            {result.redacted ? '提交的 diff 已脱敏后发送给模型' : '提交的 diff 未检测到需脱敏内容'}
            {result.context_redacted ? '；事项上下文已脱敏' : ''}
            {result.context_truncated ? '；事项上下文已截断' : ''}
          </dd>
        </div>
        <div className="flex gap-1">
          <dt className="font-medium">生成时间：</dt>
          <dd>{formatTime(result.generated_at)}</dd>
        </div>
        {result.diff_sha256 && (
          <div className="flex gap-1 sm:col-span-2">
            <dt className="font-medium">diff 摘要：</dt>
            <dd className="font-mono break-all">{result.diff_sha256}</dd>
          </div>
        )}
      </dl>
      {result.work_item_id && result.work_item_id !== workItemId && (
        <p role="alert" className="text-xs text-amber-700 dark:text-amber-300">返回结果的事项标识与当前事项不一致，请刷新后重试。</p>
      )}
      <section aria-labelledby="coding-review-summary-heading">
        <h4 id="coding-review-summary-heading" className={headingClass}>评审摘要</h4>
        <p className="mt-1 text-sm whitespace-pre-wrap text-gray-800 dark:text-gray-100" data-testid="coding-review-summary">
          {result.summary || '无摘要'}
        </p>
      </section>
      <section aria-labelledby="coding-review-coverage-heading" data-testid="coding-review-coverage">
        <h4 id="coding-review-coverage-heading" className={headingClass}>需求覆盖（{coverage.length}）</h4>
        <div className="mt-1"><CoverageList items={coverage} /></div>
      </section>
      <section aria-labelledby="coding-review-risks-heading" data-testid="coding-review-risks">
        <h4 id="coding-review-risks-heading" className={headingClass}>代码风险（{risks.length}）</h4>
        <div className="mt-1"><RiskList items={risks} /></div>
      </section>
      <section aria-labelledby="coding-review-gaps-heading" data-testid="coding-review-gaps">
        <h4 id="coding-review-gaps-heading" className={headingClass}>测试缺口（{gaps.length}）</h4>
        <div className="mt-1"><TestGapList items={gaps} /></div>
      </section>
    </div>
  );
}

/** 独立 AI 代码评审面板，按事项隔离状态并忽略过期响应。 */
export default function CodingReviewPanel({ workItemId }: Props) {
  const [diff, setDiff] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<CodingReviewResponse | null>(null);
  const requestSeq = useRef(0);

  useEffect(() => {
    requestSeq.current += 1;
    setDiff('');
    setConfirmed(false);
    setLoading(false);
    setError('');
    setResult(null);
  }, [workItemId]);

  const trimmed = diff.trim();
  const tooLong = diff.length > MAX_DIFF_CHARS;
  const canSubmit = trimmed.length > 0 && !tooLong && confirmed && !loading;

  const handleDiffChange = (value: string) => {
    setDiff(value);
    setConfirmed(false);
    setError('');
  };

  const submit = async () => {
    if (!canSubmit) return;
    const seq = ++requestSeq.current;
    const itemId = workItemId;
    setLoading(true);
    setError('');
    setResult(null);
    try {
      const res = await api.post(`/ai-governance/work-items/${encodeURIComponent(itemId)}/coding-review`, { diff });
      if (seq !== requestSeq.current) return;
      const data = res.data as CodingReviewResponse;
      if (data?.work_item_id && data.work_item_id !== itemId) {
        setError('返回结果的事项标识与当前事项不一致，请刷新后重试。');
        return;
      }
      setResult(data ?? {});
    } catch (err) {
      if (seq !== requestSeq.current) return;
      setError(describeApiError(err, '代码评审请求失败，请稍后重试'));
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  };

  return (
    <section className={`${panel} space-y-3`} aria-labelledby="coding-review-panel-heading" aria-busy={loading}>
      <div className="flex items-center gap-2">
        <FileDiff className="h-4 w-4 text-indigo-500" aria-hidden="true" />
        <h3 id="coding-review-panel-heading" className={headingClass}>独立 AI 代码评审</h3>
      </div>
      <div
        role="note"
        className="flex items-start gap-2 rounded border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 p-2 text-xs text-amber-800 dark:text-amber-200"
      >
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <span>
          确认后，系统会将 diff、事项描述、规格、关联 Wiki 和交付证据发送给项目配置的 AI 模型。请先加载编码简报核对内容，并移除密钥、令牌、密码和个人信息。服务端会尝试脱敏，但不能保证完全清除。
        </span>
      </div>
      <div>
        <label htmlFor="coding-review-diff" className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-200">
          粘贴 diff
        </label>
        <textarea
          id="coding-review-diff"
          data-testid="coding-review-diff"
          className={`${inputClass} min-h-[160px] font-mono`}
          value={diff}
          onChange={(event) => handleDiffChange(event.target.value)}
          placeholder="在此粘贴 git diff 内容"
          aria-describedby="coding-review-diff-hint"
          spellCheck={false}
        />
        <div id="coding-review-diff-hint" className={`mt-1 flex flex-wrap justify-between gap-2 ${mutedClass}`}>
          <span>仅在你点击“确认并发送评审”后才会请求模型。</span>
          <span className={tooLong ? 'text-red-600 dark:text-red-400' : ''}>
            {diff.length} / {MAX_DIFF_CHARS}
          </span>
        </div>
      </div>
      <div className="flex items-start gap-2">
        <input
          id="coding-review-confirm"
          data-testid="coding-review-confirm"
          type="checkbox"
          className="mt-0.5 h-4 w-4 rounded border-gray-300 text-indigo-600 focus:ring-indigo-500"
          checked={confirmed}
          onChange={(event) => setConfirmed(event.target.checked)}
          aria-describedby="coding-review-confirm-hint"
        />
        <label htmlFor="coding-review-confirm" className="text-sm text-gray-700 dark:text-gray-200">
          我已核对数据范围，同意将 diff、事项上下文和交付证据发送给 AI 模型评审
        </label>
      </div>
      <p id="coding-review-confirm-hint" className={mutedClass}>
        评审结果仅供参考，不会自动写入 DoD、门禁或审批状态。
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          data-testid="coding-review-submit"
          className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
          disabled={!canSubmit}
          onClick={submit}
        >
          {loading ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <CheckCircle2 className="h-4 w-4" aria-hidden="true" />}
          {loading ? '评审中…' : '确认并发送评审'}
        </button>
        {tooLong && <span className="text-xs text-red-600 dark:text-red-400">diff 超过最大长度限制（{MAX_DIFF_CHARS} 字符）</span>}
        {!trimmed && <span className={mutedClass}>请先粘贴 diff</span>}
      </div>
      {error && (
        <div role="alert" data-testid="coding-review-error" className="flex items-start gap-2 rounded border border-red-200 dark:border-red-800 bg-red-50 dark:bg-red-950/40 p-2 text-sm text-red-700 dark:text-red-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}
      {loading && (
        <p data-testid="coding-review-loading" className={mutedClass}>
          正在请求 AI 模型评审，请稍候…
        </p>
      )}
      {result ? (
        <ReviewResult result={result} workItemId={workItemId} />
      ) : (
        !loading && (
          <div className="flex items-center gap-2 rounded border border-dashed border-gray-200 dark:border-gray-700 p-3">
            <ShieldCheck className="h-4 w-4 text-gray-400 dark:text-gray-500" aria-hidden="true" />
            <EmptyLine>尚未发起评审。粘贴 diff 并显式确认后，可查看需求覆盖、风险、测试缺口与脱敏信息。</EmptyLine>
          </div>
        )
      )}
    </section>
  );
}
