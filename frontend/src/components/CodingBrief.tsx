/** 编码简报：按需加载可追溯上下文与编码证据，供 AI 编码使用。 */
import { useCallback, useEffect, useRef, useState } from 'react';
import api from '../api/client';
import DeliveryProofPanel, { type DeliveryProof } from './DeliveryProofPanel';
import { describeApiError } from '../lib/apiError';

type CodingContextSource = {
  type?: string;
  id?: string;
  title?: string;
  url?: string;
};

type CodingContextWorkItem = {
  id?: string;
  title?: string;
  description?: string;
  type?: string;
  status?: string;
  priority?: string;
  source?: string;
  truncated?: boolean;
  redacted?: boolean;
};

type CodingContextSpec = {
  source?: string;
  problem_statement?: string;
  acceptance_criteria?: string;
  non_goals?: string;
  success_metrics?: string;
  context_links?: string[];
  ai_involvement?: string;
  ai_tool_used?: string;
  missing_fields?: string[];
  ready?: boolean;
  truncated?: boolean;
  redacted?: boolean;
};

type CodingContextEvidence = {
  id?: string;
  kind?: string;
  title?: string;
  url?: string | null;
  sha?: string | null;
  test_name?: string;
  test_status?: string;
  verdict?: string;
  note?: string;
  source?: string;
  created_at?: string;
  truncated?: boolean;
  redacted?: boolean;
};

type CodingContextAcceptance = {
  source?: string;
  work_item_criteria?: string;
  spec_criteria?: string;
  acceptance_items?: unknown;
  evidence?: CodingContextEvidence[];
  evidence_truncated?: boolean;
  truncated?: boolean;
  redacted?: boolean;
};

type CodingContextWikiItem = {
  id?: string;
  title?: string;
  content?: string;
  url?: string;
  source?: string;
  truncated?: boolean;
  redacted?: boolean;
};

type CodingContextWiki = {
  source?: string;
  items?: CodingContextWikiItem[];
  links?: string[];
  truncated?: boolean;
};

type CodingContextShared = {
  id?: string;
  title?: string;
  category?: string;
  content?: string;
  source_url?: string;
  scope?: string;
  version?: number;
  source?: string;
  truncated?: boolean;
  redacted?: boolean;
};

type CodingContextDefect = {
  id?: string;
  number?: number | null;
  title?: string;
  type?: string;
  status?: string;
  priority?: string;
  link_type?: string;
  source?: string;
  truncated?: boolean;
  redacted?: boolean;
};

type CodingContextPayload = {
  work_item_id?: string;
  project_id?: string | null;
  revision?: number;
  generated_at?: string;
  work_item?: CodingContextWorkItem;
  spec?: CodingContextSpec;
  acceptance?: CodingContextAcceptance;
  wiki?: CodingContextWiki;
  shared_contexts?: CodingContextShared[];
  decisions?: CodingContextShared[];
  defects?: CodingContextDefect[];
  sources?: CodingContextSource[];
  limits?: { max_items?: number; max_chars?: number };
  truncated?: boolean;
  redacted?: boolean;
};

type CodingEvidenceLink = {
  id?: string;
  link_type?: string;
  external_id?: string;
  title?: string;
  url?: string | null;
  branch?: string | null;
  author?: string | null;
  integration_name?: string;
  provider?: string;
  created_at?: string;
};

type CodingEvidencePRMetric = {
  id?: string;
  repository_name?: string;
  pr_number?: number;
  pr_url?: string;
  state?: string;
  ai_assisted?: boolean;
  opened_at?: string;
  merged_at?: string | null;
  lines_changed?: number;
  rework_lines_14d?: number;
  updated_at?: string;
};

type CodingEvidenceCI = {
  id?: string;
  source?: string;
  integration_name?: string;
  provider?: string;
  repository_name?: string | null;
  pull_request_number?: number | null;
  commit_sha?: string;
  branch?: string | null;
  check_name?: string;
  status?: string;
  conclusion?: string | null;
  details_url?: string | null;
  completed_at?: string | null;
  updated_at?: string;
};

type CodingEvidenceTestRun = {
  id?: string;
  name?: string;
  status?: string;
  summary?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  updated_at?: string;
};

type CodingEvidenceTestResult = {
  id?: string;
  run_id?: string;
  status?: string;
  actual_result?: string | null;
  failure_analysis?: string | null;
  executed_at?: string | null;
  updated_at?: string;
};

type CodingEvidenceAcceptance = {
  id?: string;
  kind?: string;
  url?: string | null;
  title?: string | null;
  sha?: string | null;
  test_name?: string | null;
  test_status?: string | null;
  verdict?: string | null;
  note?: string | null;
  created_by?: string;
  created_at?: string;
};

type WorkItemDoDCheck = {
  id?: string;
  clause_key?: string;
  status?: string;
  evidence_url?: string;
  note?: string;
  verified_at?: string | null;
};

type CodingEvidenceDoDClause = {
  key?: string;
  label?: string;
  description?: string;
  status?: string;
  check?: WorkItemDoDCheck | null;
};

type CodingEvidencePayload = {
  delivery_proof?: DeliveryProof;
  work_item_id?: string;
  project_id?: string;
  generated_at?: string;
  branches?: CodingEvidenceLink[];
  commits?: CodingEvidenceLink[];
  pull_requests?: CodingEvidenceLink[];
  pr_metrics?: CodingEvidencePRMetric[];
  ci_checks?: CodingEvidenceCI[];
  test_runs?: CodingEvidenceTestRun[];
  test_results?: CodingEvidenceTestResult[];
  acceptance_evidence?: CodingEvidenceAcceptance[];
  dod_checks?: WorkItemDoDCheck[];
  dod_clauses?: CodingEvidenceDoDClause[];
  missing?: string[];
  summary?: {
    branches?: number;
    commits?: number;
    pull_requests?: number;
    pr_metrics?: number;
    ci_checks?: number;
    test_runs?: number;
    test_results?: number;
    acceptance_evidence?: number;
    dod_checks?: number;
    dod_passed?: number;
    dod_missing?: number;
    missing?: number;
  };
};

type Props = {
  workItemId: string;
};

const panel = 'rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-4';
const groupClass = 'border-t border-gray-100 dark:border-gray-700 pt-3 first:border-t-0 first:pt-0';
const headingClass = 'text-xs font-semibold text-gray-600 dark:text-gray-300 mb-1';
const mutedClass = 'text-xs text-gray-500 dark:text-gray-400';
const listClass = 'space-y-2 text-sm';

function text(value: unknown): string {
  if (typeof value === 'string') return value.trim();
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return '';
}

function safeHttpUrl(value: unknown): string | null {
  const raw = text(value);
  if (!raw) return null;
  try {
    const parsed = new URL(raw);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') return raw;
  } catch {
    return null;
  }
  return null;
}

function formatTime(value: unknown): string {
  const raw = text(value);
  if (!raw) return '—';
  const date = new Date(raw);
  return Number.isNaN(date.getTime()) ? raw : date.toLocaleString('zh-CN');
}

function acceptanceTexts(value: unknown): string[] {
  if (typeof value === 'string') return text(value) ? [text(value)] : [];
  if (Array.isArray(value)) {
    return value.flatMap((entry) => {
      if (entry && typeof entry === 'object') {
        const item = entry as Record<string, unknown>;
        const label = text(item.text) || text(item.title) || text(item.label) || text(item.description) || text(item.name);
        return label ? [label] : [];
      }
      const label = text(entry);
      return label ? [label] : [];
    });
  }
  if (value && typeof value === 'object') {
    const item = value as Record<string, unknown>;
    const label = text(item.text) || text(item.title) || text(item.label) || text(item.description) || text(item.name);
    return label ? [label] : [];
  }
  return text(value) ? [text(value)] : [];
}

function ExternalLink({ url, children, className }: { url: unknown; children?: React.ReactNode; className?: string }) {
  const href = safeHttpUrl(url);
  const label = children ?? text(url);
  if (!href) return <span className="break-all">{label}</span>;
  return (
    <a href={href} target="_blank" rel="noreferrer" className={className || 'text-blue-600 dark:text-blue-400 hover:underline break-all'}>
      {label}
    </a>
  );
}

function Flags({ truncated, redacted }: { truncated?: boolean; redacted?: boolean }) {
  if (!truncated && !redacted) return null;
  return (
    <span className={mutedClass}>
      {truncated ? '（内容已截断）' : ''}{redacted ? '（敏感内容已脱敏）' : ''}
    </span>
  );
}

function EmptyLine({ children }: { children: string }) {
  return <p className="text-xs text-gray-400 dark:text-gray-500">{children}</p>;
}

function TextBlock({ label, value }: { label: string; value?: string }) {
  if (!text(value)) return null;
  return (
    <div className="mb-2">
      <div className={headingClass}>{label}</div>
      <p className="text-sm whitespace-pre-wrap text-gray-800 dark:text-gray-100">{text(value)}</p>
    </div>
  );
}

function SourceList({ sources }: { sources?: CodingContextSource[] }) {
  const rows = sources ?? [];
  return (
    <div className={groupClass} data-testid="coding-sources">
      <h4 className={headingClass}>来源（{rows.length}）</h4>
      {rows.length ? (
        <ul className={listClass}>
          {rows.map((source, index) => (
            <li key={`${source.type || 'source'}-${source.id || index}`} className="flex flex-wrap items-center gap-2">
              <span className="rounded bg-gray-100 dark:bg-gray-700 px-2 py-0.5 text-xs">{source.type || '来源'}</span>
              {source.title && <span>{source.title}</span>}
              {source.id && <span className="font-mono text-xs text-gray-500">{source.id}</span>}
              {source.url && <ExternalLink url={source.url} />}
            </li>
          ))}
        </ul>
      ) : <EmptyLine>暂无可追溯来源</EmptyLine>}
    </div>
  );
}

// eslint-disable-next-line complexity
function ContextOverview({ context }: { context: CodingContextPayload }) {
  const item = context.work_item ?? {};
  const spec = context.spec ?? {};
  const acceptance = context.acceptance ?? {};
  const wiki = context.wiki ?? {};
  const acceptanceItems = acceptanceTexts(acceptance.acceptance_items);
  const evidence = acceptance.evidence ?? [];
  const shared = context.shared_contexts ?? [];
  const decisions = context.decisions ?? [];
  const defects = context.defects ?? [];
  const wikiItems = wiki.items ?? [];
  const wikiLinks = wiki.links ?? [];
  return (
    <div className="space-y-3">
      <div className={groupClass} data-testid="coding-context-work-item">
        <h4 className={headingClass}>事项上下文</h4>
        <div className="text-sm font-medium text-gray-800 dark:text-gray-100">{item.title || '—'}</div>
        <div className={mutedClass}>
          {[item.type, item.status, item.priority].filter(Boolean).join(' · ') || '—'}
          {typeof context.revision === 'number' ? ` · 版本 r${context.revision}` : ''}
        </div>
        <Flags truncated={item.truncated} redacted={item.redacted} />
        {item.description && <p className="mt-1 text-sm whitespace-pre-wrap text-gray-700 dark:text-gray-200">{item.description}</p>}
      </div>

      <div className={groupClass} data-testid="coding-context-spec">
        <h4 className={headingClass}>规格与目标</h4>
        <TextBlock label="问题陈述" value={spec.problem_statement} />
        <TextBlock label="验收标准" value={spec.acceptance_criteria} />
        <TextBlock label="非目标" value={spec.non_goals} />
        <TextBlock label="成功指标" value={spec.success_metrics} />
        {spec.ai_involvement && <p className={mutedClass}>AI 参与方式：{spec.ai_involvement}{spec.ai_tool_used ? `（${spec.ai_tool_used}）` : ''}</p>}
        {spec.context_links?.length ? (
          <div className="mt-2">
            <div className={headingClass}>上下文链接</div>
            <ul className="space-y-1 text-sm">
              {spec.context_links.map((link, index) => (
                <li key={`${link}-${index}`}><ExternalLink url={link} /></li>
              ))}
            </ul>
          </div>
        ) : null}
        {spec.missing_fields?.length ? <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">缺少字段：{spec.missing_fields.join('、')}</p> : null}
        <p className={mutedClass}>规格就绪：{spec.ready ? '是' : '否'}</p>
        <Flags truncated={spec.truncated} redacted={spec.redacted} />
      </div>

      <div className={groupClass} data-testid="coding-context-acceptance">
        <h4 className={headingClass}>验收上下文</h4>
        <TextBlock label="事项验收标准" value={acceptance.work_item_criteria} />
        <TextBlock label="规格验收标准" value={acceptance.spec_criteria} />
        {acceptanceItems.length ? (
          <ul className="mb-2 list-disc pl-5 text-sm text-gray-800 dark:text-gray-100">
            {acceptanceItems.map((entry, index) => <li key={`${entry}-${index}`}>{entry}</li>)}
          </ul>
        ) : <EmptyLine>暂无验收条目</EmptyLine>}
        {evidence.length ? (
          <ul className={listClass}>
            {evidence.map((entry, index) => (
              <li key={entry.id || index}>
                <span className="rounded bg-gray-100 dark:bg-gray-700 px-2 py-0.5 text-xs">{entry.kind || '证据'}</span>{' '}
                <span>{entry.title || entry.test_name || entry.sha || entry.note || '—'}</span>
                {entry.test_status && <span className={mutedClass}>（{entry.test_status}）</span>}
                {entry.verdict && <span className={mutedClass}>（{entry.verdict}）</span>}
                {entry.url && <> <ExternalLink url={entry.url} /></>}
              </li>
            ))}
          </ul>
        ) : <EmptyLine>暂无验收证据</EmptyLine>}
        <Flags truncated={acceptance.truncated || acceptance.evidence_truncated} redacted={acceptance.redacted} />
      </div>

      <div className={groupClass} data-testid="coding-context-wiki">
        <h4 className={headingClass}>知识库（{wikiItems.length}）</h4>
        {wikiItems.length ? (
          <ul className={listClass}>
            {wikiItems.map((entry, index) => (
              <li key={entry.id || index}>
                <div className="font-medium">{entry.url ? <ExternalLink url={entry.url}>{entry.title || entry.url}</ExternalLink> : (entry.title || '未命名文档')}</div>
                {entry.content && <p className="text-xs whitespace-pre-wrap text-gray-600 dark:text-gray-300">{entry.content}</p>}
                <Flags truncated={entry.truncated} redacted={entry.redacted} />
              </li>
            ))}
          </ul>
        ) : <EmptyLine>暂无知识库上下文</EmptyLine>}
        {wikiLinks.length ? (
          <ul className="mt-2 space-y-1 text-xs">
            {wikiLinks.map((link, index) => <li key={`${link}-${index}`}><ExternalLink url={link} /></li>)}
          </ul>
        ) : null}
        <Flags truncated={wiki.truncated} />
      </div>

      <div className={groupClass} data-testid="coding-context-shared">
        <h4 className={headingClass}>共享上下文与决策（{shared.length + decisions.length}）</h4>
        {shared.length + decisions.length ? (
          <ul className={listClass}>
            {[...shared.map((entry) => ({ ...entry, _kind: '共享' })), ...decisions.map((entry) => ({ ...entry, _kind: '决策' }))].map((entry, index) => (
              <li key={`${entry._kind}-${entry.id || index}`}>
                <span className="rounded bg-gray-100 dark:bg-gray-700 px-2 py-0.5 text-xs">{entry._kind}{entry.category ? ` · ${entry.category}` : ''}</span>{' '}
                <span className="font-medium">{entry.title || '—'}</span>
                {entry.scope && <span className={mutedClass}> · {entry.scope}</span>}
                {typeof entry.version === 'number' && <span className={mutedClass}> · v{entry.version}</span>}
                {entry.content && <p className="text-xs whitespace-pre-wrap text-gray-600 dark:text-gray-300">{entry.content}</p>}
                {entry.source_url && <ExternalLink url={entry.source_url} />}
                <Flags truncated={entry.truncated} redacted={entry.redacted} />
              </li>
            ))}
          </ul>
        ) : <EmptyLine>暂无共享上下文或决策</EmptyLine>}
      </div>

      <div className={groupClass} data-testid="coding-context-defects">
        <h4 className={headingClass}>关联缺陷（{defects.length}）</h4>
        {defects.length ? (
          <ul className={listClass}>
            {defects.map((defect, index) => (
              <li key={defect.id || index} className="flex flex-wrap items-center gap-2">
                {defect.number != null && <span className="font-mono text-xs text-gray-500">#{defect.number}</span>}
                <span>{defect.title || '—'}</span>
                <span className={mutedClass}>{[defect.type, defect.status, defect.priority, defect.link_type].filter(Boolean).join(' · ')}</span>
                <Flags truncated={defect.truncated} redacted={defect.redacted} />
              </li>
            ))}
          </ul>
        ) : <EmptyLine>暂无关联缺陷</EmptyLine>}
      </div>

      <SourceList sources={context.sources} />
      <div className="flex flex-wrap gap-3">
        <Flags truncated={context.truncated} redacted={context.redacted} />
        {context.limits && <span className={mutedClass}>限制：最多 {context.limits.max_items ?? '—'} 项 / {context.limits.max_chars ?? '—'} 字符</span>}
      </div>
    </div>
  );
}

function LinkRows({ rows, empty }: { rows?: CodingEvidenceLink[]; empty: string }) {
  const list = rows ?? [];
  if (!list.length) return <EmptyLine>{empty}</EmptyLine>;
  return (
    <ul className={listClass}>
      {list.map((row, index) => (
        <li key={row.id || index} className="flex flex-wrap items-center gap-2">
          <span className="rounded bg-gray-100 dark:bg-gray-700 px-2 py-0.5 text-xs">{row.link_type || row.provider || '关联'}</span>
          {row.url ? <ExternalLink url={row.url}>{row.title || row.external_id || row.url}</ExternalLink> : <span className="font-mono text-xs">{row.title || row.external_id || '—'}</span>}
          {row.branch && <span className="font-mono text-xs text-gray-500 dark:text-gray-400">{row.branch}</span>}
          <span className={mutedClass}>{[row.integration_name, row.provider, row.author].filter(Boolean).join(' · ')}</span>
          {row.created_at && <span className={mutedClass}>{formatTime(row.created_at)}</span>}
        </li>
      ))}
    </ul>
  );
}

// eslint-disable-next-line complexity
function EvidenceGroups({ evidence }: { evidence: CodingEvidencePayload }) {
  const branches = evidence.branches ?? [];
  const commits = evidence.commits ?? [];
  const prs = evidence.pull_requests ?? [];
  const metrics = evidence.pr_metrics ?? [];
  const ci = evidence.ci_checks ?? [];
  const runs = evidence.test_runs ?? [];
  const results = evidence.test_results ?? [];
  const acceptances = evidence.acceptance_evidence ?? [];
  const clauses = evidence.dod_clauses ?? [];
  const checks = evidence.dod_checks ?? [];
  const missing = evidence.missing ?? [];
  return (
    <div className="space-y-3">
      <div className={groupClass} data-testid="coding-branches">
        <h4 className={headingClass}>分支（{branches.length}）</h4>
        <LinkRows rows={branches} empty="暂无分支证据" />
      </div>
      <div className={groupClass} data-testid="coding-commits">
        <h4 className={headingClass}>提交（{commits.length}）</h4>
        <LinkRows rows={commits} empty="暂无提交证据" />
      </div>
      <div className={groupClass} data-testid="coding-pull-requests">
        <h4 className={headingClass}>PR（{prs.length}）</h4>
        <LinkRows rows={prs} empty="暂无 PR 证据" />
        {metrics.length ? (
          <ul className={`mt-2 ${listClass}`}>
            {metrics.map((metric, index) => (
              <li key={metric.id || index} className="flex flex-wrap items-center gap-2">
                <span className="rounded bg-gray-100 dark:bg-gray-700 px-2 py-0.5 text-xs">PR 指标</span>
                {metric.pr_url ? <ExternalLink url={metric.pr_url}>{metric.repository_name ? `${metric.repository_name} #${metric.pr_number ?? ''}` : `#${metric.pr_number ?? ''}`}</ExternalLink> : <span>{metric.repository_name} #{metric.pr_number}</span>}
                <span className={mutedClass}>{[metric.state, metric.ai_assisted ? 'AI 辅助' : '', `变更 ${metric.lines_changed ?? 0} 行`, `返工 ${metric.rework_lines_14d ?? 0} 行`].filter(Boolean).join(' · ')}</span>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
      <div className={groupClass} data-testid="coding-ci-checks">
        <h4 className={headingClass}>CI（{ci.length}）</h4>
        {ci.length ? (
          <ul className={listClass}>
            {ci.map((check, index) => (
              <li key={check.id || index} className="flex flex-wrap items-center gap-2">
                <span className="rounded bg-gray-100 dark:bg-gray-700 px-2 py-0.5 text-xs">{check.source || check.provider || 'CI'}</span>
                <span>{check.check_name || '未命名检查'}</span>
                <span className={mutedClass}>{[check.status, check.conclusion].filter(Boolean).join(' / ') || '状态未知'}</span>
                {check.commit_sha && <span className="font-mono text-xs text-gray-500">{check.commit_sha.slice(0, 12)}</span>}
                {check.branch && <span className="font-mono text-xs text-gray-500">{check.branch}</span>}
                {check.details_url && <ExternalLink url={check.details_url}>查看详情</ExternalLink>}
                <span className={mutedClass}>{[check.integration_name, check.repository_name].filter(Boolean).join(' · ')}</span>
              </li>
            ))}
          </ul>
        ) : <EmptyLine>暂无 CI 证据</EmptyLine>}
      </div>
      <div className={groupClass} data-testid="coding-tests">
        <h4 className={headingClass}>测试（{runs.length} 次运行 / {results.length} 条结果）</h4>
        {runs.length ? (
          <ul className={listClass}>
            {runs.map((run, index) => (
              <li key={run.id || index}>
                <span>{run.name || '未命名测试运行'}</span>
                <span className={mutedClass}> · {run.status || '状态未知'}</span>
                {run.summary && <p className="text-xs whitespace-pre-wrap text-gray-600 dark:text-gray-300">{run.summary}</p>}
                <span className={mutedClass}> · {formatTime(run.started_at || run.updated_at)}</span>
              </li>
            ))}
          </ul>
        ) : null}
        {results.length ? (
          <ul className={`${runs.length ? 'mt-2 ' : ''}${listClass}`}>
            {results.map((result, index) => (
              <li key={result.id || index}>
                <span>{result.status || '状态未知'}</span>
                {result.actual_result && <span> · {result.actual_result}</span>}
                {result.failure_analysis && <p className="text-xs text-red-700 dark:text-red-300">失败分析：{result.failure_analysis}</p>}
                <span className={mutedClass}> · {formatTime(result.executed_at || result.updated_at)}</span>
              </li>
            ))}
          </ul>
        ) : null}
        {!runs.length && !results.length && <EmptyLine>暂无测试证据</EmptyLine>}
        {acceptances.length ? (
          <div className="mt-2">
            <div className={headingClass}>人工验收证据（{acceptances.length}）</div>
            <ul className={listClass}>
              {acceptances.map((entry, index) => (
                <li key={entry.id || index} className="flex flex-wrap items-center gap-2">
                  <span className="rounded bg-gray-100 dark:bg-gray-700 px-2 py-0.5 text-xs">{entry.kind || '验收'}</span>
                  <span>{entry.title || entry.test_name || entry.sha || entry.note || '—'}</span>
                  {entry.test_status && <span className={mutedClass}>（{entry.test_status}）</span>}
                  {entry.verdict && <span className={mutedClass}>（{entry.verdict}）</span>}
                  {entry.url && <ExternalLink url={entry.url} />}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
      <div className={groupClass} data-testid="coding-dod">
        <h4 className={headingClass}>DoD（{clauses.length || checks.length}）</h4>
        {clauses.length ? (
          <ul className={listClass}>
            {clauses.map((clause, index) => (
              <li key={clause.key || index}>
                <div className="flex flex-wrap items-center gap-2">
                  <span>{clause.label || clause.key || 'DoD 条款'}</span>
                  <span className={mutedClass}>{clause.status || clause.check?.status || '未检查'}</span>
                </div>
                {clause.description && <p className="text-xs text-gray-600 dark:text-gray-300">{clause.description}</p>}
                {clause.check?.note && <p className="text-xs text-gray-600 dark:text-gray-300">{clause.check.note}</p>}
                {clause.check?.evidence_url && <ExternalLink url={clause.check.evidence_url}>证据</ExternalLink>}
              </li>
            ))}
          </ul>
        ) : checks.length ? (
          <ul className={listClass}>
            {checks.map((check, index) => (
              <li key={check.id || index}>
                <span>{check.clause_key || 'DoD 检查'}</span>
                <span className={mutedClass}> · {check.status || '未检查'}</span>
                {check.note && <p className="text-xs text-gray-600 dark:text-gray-300">{check.note}</p>}
                {check.evidence_url && <ExternalLink url={check.evidence_url}>证据</ExternalLink>}
              </li>
            ))}
          </ul>
        ) : <EmptyLine>暂无 DoD 检查</EmptyLine>}
      </div>
      <div className={groupClass} data-testid="coding-missing">
        <h4 className={headingClass}>缺项（{missing.length}）</h4>
        {missing.length ? (
          <ul className="list-disc pl-5 text-sm text-amber-700 dark:text-amber-300">
            {missing.map((entry, index) => <li key={`${entry}-${index}`}>{entry}</li>)}
          </ul>
        ) : <EmptyLine>暂无缺项</EmptyLine>}
        {evidence.summary && (
          <p className={mutedClass}>
            汇总：分支 {evidence.summary.branches ?? branches.length} · 提交 {evidence.summary.commits ?? commits.length} · PR {evidence.summary.pull_requests ?? prs.length} · CI {evidence.summary.ci_checks ?? ci.length} · 测试运行 {evidence.summary.test_runs ?? runs.length} · DoD 通过 {evidence.summary.dod_passed ?? 0} / 缺失 {evidence.summary.dod_missing ?? 0}
          </p>
        )}
      </div>
    </div>
  );
}

// eslint-disable-next-line complexity
function buildPrompt(context: CodingContextPayload | null, evidence: CodingEvidencePayload | null): string {
  const lines: string[] = ['# 编码简报'];
  if (context) {
    const item = context.work_item ?? {};
    const spec = context.spec ?? {};
    const acceptance = context.acceptance ?? {};
    lines.push('', '## 事项上下文');
    lines.push(`标题：${item.title || '—'}`);
    lines.push(`类型/状态/优先级：${[item.type, item.status, item.priority].filter(Boolean).join(' / ') || '—'}`);
    if (item.description) lines.push(`描述：${item.description}`);
    lines.push('', '## 规格与目标');
    if (spec.problem_statement) lines.push(`问题陈述：${spec.problem_statement}`);
    if (spec.acceptance_criteria) lines.push(`验收标准：${spec.acceptance_criteria}`);
    if (spec.non_goals) lines.push(`非目标：${spec.non_goals}`);
    if (spec.success_metrics) lines.push(`成功指标：${spec.success_metrics}`);
    if (spec.context_links?.length) lines.push(`上下文链接：${spec.context_links.join(' , ')}`);
    lines.push('', '## 验收上下文');
    if (acceptance.work_item_criteria) lines.push(`事项验收标准：${acceptance.work_item_criteria}`);
    if (acceptance.spec_criteria) lines.push(`规格验收标准：${acceptance.spec_criteria}`);
    const items = acceptanceTexts(acceptance.acceptance_items);
    if (items.length) lines.push(`验收条目：${items.join('；')}`);
    const evidenceItems = acceptance.evidence ?? [];
    if (evidenceItems.length) lines.push(`验收证据：${evidenceItems.map((entry) => [entry.kind, entry.title || entry.test_name || entry.sha || entry.note].filter(Boolean).join(' ')).filter(Boolean).join('；')}`);
    const wikiItems = context.wiki?.items ?? [];
    if (wikiItems.length) {
      lines.push('', '## 知识库');
      wikiItems.forEach((entry) => lines.push(`- ${entry.title || '未命名'}：${entry.content || ''}`));
    }
    const shared = context.shared_contexts ?? [];
    const decisions = context.decisions ?? [];
    if (shared.length || decisions.length) {
      lines.push('', '## 共享上下文与决策');
      [...shared, ...decisions].forEach((entry) => lines.push(`- [${entry.category || '上下文'}] ${entry.title || ''}：${entry.content || ''}`));
    }
    const defects = context.defects ?? [];
    if (defects.length) {
      lines.push('', '## 关联缺陷');
      defects.forEach((defect) => lines.push(`- ${defect.number != null ? `#${defect.number} ` : ''}${defect.title || ''}（${[defect.type, defect.status, defect.priority].filter(Boolean).join(' / ')}）`));
    }
    const sources = context.sources ?? [];
    if (sources.length) {
      lines.push('', '## 可追溯来源');
      sources.forEach((source) => lines.push(`- ${source.type || '来源'} ${source.title || source.id || ''}${source.url ? ` ${source.url}` : ''}`));
    }
  }
  if (evidence) {
    lines.push('', '## 编码证据');
    const linkSection = (label: string, rows?: CodingEvidenceLink[]) => {
      const list = rows ?? [];
      lines.push(`### ${label}（${list.length}）`);
      if (!list.length) lines.push('暂无');
      list.forEach((row) => lines.push(`- ${[row.title || row.external_id, row.branch, row.url, row.author, row.integration_name].filter(Boolean).join(' | ')}`));
    };
    linkSection('分支', evidence.branches);
    linkSection('提交', evidence.commits);
    linkSection('PR', evidence.pull_requests);
    const metrics = evidence.pr_metrics ?? [];
    if (metrics.length) {
      lines.push(`### PR 指标（${metrics.length}）`);
      metrics.forEach((metric) => lines.push(`- ${metric.repository_name || ''} #${metric.pr_number ?? ''} ${metric.state || ''} ${metric.pr_url || ''}`));
    }
    const ci = evidence.ci_checks ?? [];
    lines.push(`### CI（${ci.length}）`);
    if (!ci.length) lines.push('暂无');
    ci.forEach((check) => lines.push(`- ${check.check_name || '检查'}：${[check.status, check.conclusion].filter(Boolean).join(' / ')}${check.details_url ? ` ${check.details_url}` : ''}`));
    const runs = evidence.test_runs ?? [];
    const results = evidence.test_results ?? [];
    lines.push(`### 测试（${runs.length} 次运行 / ${results.length} 条结果）`);
    if (!runs.length && !results.length) lines.push('暂无');
    runs.forEach((run) => lines.push(`- 运行 ${run.name || ''}：${run.status || ''}${run.summary ? ` ${run.summary}` : ''}`));
    results.forEach((result) => lines.push(`- 结果：${result.status || ''}${result.actual_result ? ` ${result.actual_result}` : ''}${result.failure_analysis ? `；失败分析：${result.failure_analysis}` : ''}`));
    const clauses = evidence.dod_clauses ?? [];
    const checks = evidence.dod_checks ?? [];
    lines.push(`### DoD（${clauses.length || checks.length}）`);
    if (clauses.length) clauses.forEach((clause) => lines.push(`- ${clause.label || clause.key || 'DoD'}：${clause.status || clause.check?.status || '未检查'}`));
    else if (checks.length) checks.forEach((check) => lines.push(`- ${check.clause_key || 'DoD'}：${check.status || '未检查'}`));
    else lines.push('暂无');
    const missing = evidence.missing ?? [];
    lines.push(`### 缺项（${missing.length}）`);
    if (!missing.length) lines.push('暂无');
    missing.forEach((entry) => lines.push(`- ${entry}`));
  }
  return lines.join('\n');
}

/** 按需加载编码简报，独立处理上下文与证据的错误、空态和刷新。 */
// eslint-disable-next-line complexity
export default function CodingBrief({ workItemId }: Props) {
  const [expanded, setExpanded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [context, setContext] = useState<CodingContextPayload | null>(null);
  const [evidence, setEvidence] = useState<CodingEvidencePayload | null>(null);
  const [contextError, setContextError] = useState('');
  const [evidenceError, setEvidenceError] = useState('');
  const [copied, setCopied] = useState(false);
  const requestRef = useRef(0);

  useEffect(() => {
    requestRef.current += 1;
    setExpanded(false);
    setLoading(false);
    setContext(null);
    setEvidence(null);
    setContextError('');
    setEvidenceError('');
    setCopied(false);
    return () => { requestRef.current += 1; };
  }, [workItemId]);

  const load = useCallback(async () => {
    if (!workItemId) return;
    const token = ++requestRef.current;
    setLoading(true);
    setContextError('');
    setEvidenceError('');
    setCopied(false);
    const base = `/ai-governance/work-items/${encodeURIComponent(workItemId)}`;
    const [contextResult, evidenceResult] = await Promise.allSettled([
      api.get(`${base}/coding-context`),
      api.get(`${base}/coding-evidence`),
    ]);
    if (token !== requestRef.current) return;
    if (contextResult.status === 'fulfilled') {
      setContext(contextResult.value.data as CodingContextPayload);
    } else {
      setContext(null);
      setContextError(`可追溯上下文加载失败：${describeApiError(contextResult.reason)}`);
    }
    if (evidenceResult.status === 'fulfilled') {
      setEvidence(evidenceResult.value.data as CodingEvidencePayload);
    } else {
      setEvidence(null);
      setEvidenceError(`编码证据加载失败：${describeApiError(evidenceResult.reason)}`);
    }
    setLoading(false);
  }, [workItemId]);

  const open = useCallback(() => {
    setExpanded(true);
    void load();
  }, [load]);

  const copyPrompt = useCallback(async () => {
    if (!navigator.clipboard?.writeText) return;
    try {
      await navigator.clipboard.writeText(buildPrompt(context, evidence));
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }, [context, evidence]);

  return (
    <section className={panel} data-testid="coding-brief">
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">编码简报</h3>
        {!expanded ? (
          <button type="button" onClick={open} className="px-3 py-1 rounded bg-blue-600 text-white text-sm" data-testid="coding-brief-load">
            加载编码简报
          </button>
        ) : (
          <>
            <button type="button" onClick={() => void load()} disabled={loading} className="px-3 py-1 rounded border border-gray-300 dark:border-gray-600 text-sm disabled:opacity-50" data-testid="coding-brief-refresh">
              {loading ? '刷新中...' : '刷新'}
            </button>
            <button type="button" onClick={() => void copyPrompt()} disabled={loading || (!context && !evidence)} className="px-3 py-1 rounded bg-blue-600 text-white text-sm disabled:opacity-50" data-testid="coding-brief-copy">
              {copied ? '已复制' : '复制供 AI 使用'}
            </button>
          </>
        )}
      </div>

      {!expanded && <p className="text-xs text-gray-500 dark:text-gray-400">按需加载可追溯上下文、分支 / 提交 / PR / CI / 测试 / DoD 证据与缺项。</p>}
      {expanded && loading && !context && !evidence && <p className="text-sm text-gray-500 dark:text-gray-400" data-testid="coding-brief-loading">加载中...</p>}
      {expanded && contextError && <p role="alert" className="mb-2 text-sm text-red-700 dark:text-red-300" data-testid="coding-context-error">{contextError}</p>}
      {expanded && evidenceError && <p role="alert" className="mb-2 text-sm text-red-700 dark:text-red-300" data-testid="coding-evidence-error">{evidenceError}</p>}

      {expanded && !loading && !context && !contextError && <p className="text-sm text-gray-400" data-testid="coding-context-empty">暂无可追溯上下文</p>}
      {expanded && context && (
        <div className="mb-4" data-testid="coding-context">
          <h4 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-2">可追溯上下文</h4>
          <ContextOverview context={context} />
        </div>
      )}

      {expanded && !loading && !evidence && !evidenceError && <p className="text-sm text-gray-400" data-testid="coding-evidence-empty">暂无编码证据</p>}
      {expanded && evidence && (
        <div data-testid="coding-evidence">
          <h4 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-2">编码证据</h4>
          <DeliveryProofPanel proof={evidence.delivery_proof} />
          <EvidenceGroups evidence={evidence} />
        </div>
      )}
    </section>
  );
}
