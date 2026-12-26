import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import {
  AlertTriangle,
  Bot,
  Bug,
  CheckCircle2,
  FileText,
  GitBranch,
  GitPullRequest,
  Link2,
  ListChecks,
  Network,
  Play,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  type LucideIcon,
} from 'lucide-react';
import api, { agentRunsApi, projectsApi, traceabilityApi } from '../api/client';
import EmptyState from '../components/EmptyState';
import { describeApiError } from '../lib/apiError';

type Project = { id: string; name: string; key?: string };

type RequirementRow = {
  requirement_id: string;
  work_item_id?: string;
  title: string;
  type: string;
  status: string;
  priority: string;
  test_case_count: number;
  issue_count: number;
  test_result_count: number;
  failed_or_blocked_results: number;
  coverage_status: string;
};

type TraceCriterion = {
  id: string;
  requirement_id: string;
  work_item_id: string;
  index: number;
  text: string;
};

type TraceChange = {
  id: string;
  requirement_id: string;
  work_item_id: string;
  kind: string;
  external_id: string;
  title: string;
  url: string | null;
  branch: string | null;
  author: string | null;
  provider: string;
  created_at: string;
};

type TraceTestCase = {
  id: string;
  requirement_id: string;
  work_item_id: string | null;
  title: string;
  priority: string;
  status: string;
  type: string;
  result_count: number;
  failed_or_blocked_results: number;
  bug_ids: string[];
};

type TraceDefect = {
  id: string;
  requirement_id: string;
  work_item_id: string;
  title: string;
  status: string;
  priority: string;
  link_type: string;
  source: string;
  test_case_ids: string[];
};

type TraceLink = {
  from_kind: string;
  from_id: string;
  to_kind: string;
  to_id: string;
  source: string;
};

type MatrixData = {
  project_id?: string;
  requirements?: unknown;
  acceptance_criteria?: TraceCriterion[];
  changes?: TraceChange[];
  test_cases?: TraceTestCase[];
  defects?: TraceDefect[];
  links?: TraceLink[];
};

type NodeKind = 'requirement' | 'acceptance_criterion' | 'change' | 'test_case' | 'defect';
type SelectedNode = { kind: NodeKind; id: string };

type EvidenceLink = {
  id: string;
  link_type?: string;
  external_id?: string;
  title?: string;
  url?: string | null;
  branch?: string | null;
  author?: string | null;
  provider?: string;
  created_at?: string;
};

type EvidencePRMetric = {
  id: string;
  pr_url?: string;
  state?: string;
  repository_name?: string;
  pr_number?: number;
  merged_at?: string | null;
  lines_changed?: number;
};

type EvidenceCI = {
  id: string;
  check_name?: string;
  status?: string;
  conclusion?: string | null;
  details_url?: string | null;
  commit_sha?: string;
};

type CodingEvidence = {
  pull_requests?: EvidenceLink[];
  commits?: EvidenceLink[];
  branches?: EvidenceLink[];
  pr_metrics?: EvidencePRMetric[];
  ci_checks?: EvidenceCI[];
  summary?: Record<string, number>;
  missing?: string[];
};

type AgentRunItem = Record<string, unknown>;

type AgentRunTrace = {
  run?: Record<string, unknown>;
  steps?: unknown[];
  attempts?: Array<Record<string, unknown>>;
  approvals?: Array<Record<string, unknown>>;
  artifacts?: Array<Record<string, unknown>>;
  summary?: {
    duration_ms?: number | null;
    step_count?: number | null;
    failed_step_count?: number | null;
    retry_count?: number | null;
    total_tokens?: number | null;
    cost_usd?: number | null;
  };
};

const KIND_LABELS: Record<NodeKind, string> = {
  requirement: '需求',
  acceptance_criterion: '验收标准',
  change: '变更',
  test_case: '测试用例',
  defect: '缺陷',
};

const coverageMeta: Record<string, { label: string; icon: LucideIcon; className: string }> = {
  covered: { label: '已覆盖', icon: CheckCircle2, className: 'bg-green-100 text-green-700 border-green-200' },
  at_risk: { label: '有风险', icon: ShieldAlert, className: 'bg-red-100 text-red-700 border-red-200' },
  uncovered: { label: '未覆盖', icon: AlertTriangle, className: 'bg-amber-100 text-amber-700 border-amber-200' },
};

const labels: Record<string, string> = {
  functional: '功能',
  non_functional: '非功能',
  business: '业务',
  stakeholder: '干系人',
  constraint: '约束',
  draft: '草稿',
  approved: '已批准',
  in_progress: '进行中',
  verified: '已验证',
  critical: 'P0',
  high: 'P1',
  medium: 'P2',
  low: 'P3',
  branch: '分支',
  commit: '提交',
  pull_request: 'Pull Request',
  pending: '待处理',
  running: '执行中',
  completed: '已完成',
  succeeded: '成功',
  failed: '失败',
  cancelled: '已取消',
  queued: '排队中',
  merged: '已合并',
  open: '开放中',
  closed: '已关闭',
};

function labelOf(value: string | null | undefined, fallback = '—'): string {
  if (!value) return fallback;
  return labels[value] || value;
}

function safeHttpUrl(url?: string | null): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? url : null;
  } catch {
    return null;
  }
}

function textOf(value: unknown): string | null {
  if (typeof value === 'string' && value.trim() !== '') return value;
  if (typeof value === 'number') return String(value);
  return null;
}

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

function ErrorBanner({ message, onRetry, retryLabel = '重试' }: { message: string; onRetry: () => void; retryLabel?: string }) {
  return (
    <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
      <span>{message}</span>
      <button
        type="button"
        onClick={onRetry}
        className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-red-300 bg-white px-3 py-1.5 text-red-700 hover:bg-red-100"
      >
        <RefreshCw className="w-3.5 h-3.5" />
        {retryLabel}
      </button>
    </div>
  );
}

function ExternalLink({ url, emptyText }: { url?: string | null; emptyText: string }) {
  const safe = safeHttpUrl(url);
  if (!safe) return <span className="text-gray-400">{emptyText}</span>;
  return (
    <a href={safe} target="_blank" rel="noreferrer noopener" className="text-indigo-600 hover:underline break-all">
      {safe}
    </a>
  );
}

function PageHeader({
  projects,
  selectedProjectId,
  onSelectProject,
  selectDisabled,
  refreshDisabled,
  gapDisabled,
  loadingAnalysis,
  onRefresh,
  onGapAnalysis,
}: {
  projects: Project[];
  selectedProjectId: string | null;
  onSelectProject: (id: string) => void;
  selectDisabled: boolean;
  refreshDisabled: boolean;
  gapDisabled: boolean;
  loadingAnalysis: boolean;
  onRefresh: () => void;
  onGapAnalysis: () => void;
}) {
  return (
    <div className="flex items-center justify-between gap-3 flex-wrap">
      <div>
        <h1 className="text-xl font-bold text-gray-800">追踪矩阵</h1>
        <p className="text-sm text-gray-500 mt-1">需求、验收标准、变更（分支/提交/PR）、测试用例与缺陷的双向追溯</p>
      </div>
      <div className="flex items-center gap-3 flex-wrap">
        <label htmlFor="traceability-project" className="sr-only text-sm text-gray-600">选择项目</label>
        <select
          id="traceability-project"
          aria-label="选择项目"
          value={selectedProjectId || ''}
          onChange={(e) => onSelectProject(e.target.value)}
          disabled={selectDisabled}
          className="px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none focus:ring-2 focus:ring-indigo-500"
        >
          {projects.length === 0 && <option value="">暂无可访问项目</option>}
          {projects.map((project) => (
            <option key={project.id} value={project.id}>{project.name}</option>
          ))}
        </select>
        <button
          type="button"
          onClick={onRefresh}
          disabled={refreshDisabled}
          className="flex items-center gap-2 bg-white border border-gray-300 text-gray-700 px-3 py-2 rounded-lg hover:bg-gray-50 disabled:opacity-60 transition-colors text-sm font-medium"
        >
          <RefreshCw className="w-4 h-4" />
          刷新
        </button>
        <button
          type="button"
          onClick={onGapAnalysis}
          disabled={gapDisabled}
          className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 disabled:opacity-60 transition-colors text-sm font-medium"
        >
          <Bot className="w-4 h-4" />
          {loadingAnalysis ? '分析中...' : 'AI 缺口分析'}
        </button>
      </div>
    </div>
  );
}

function ProjectsFeedback({
  error,
  loading,
  count,
  onRetry,
}: {
  error: string;
  loading: boolean;
  count: number;
  onRetry: () => void;
}) {
  if (error) return <ErrorBanner message={error} onRetry={onRetry} />;
  if (loading && count === 0) return <div className="text-sm text-gray-500">正在加载项目列表...</div>;
  if (!loading && count === 0) {
    return (
      <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
        <EmptyState icon={Network} title="暂无可访问项目" description="请确认当前账号已登录且已加入至少一个项目。" />
      </div>
    );
  }
  return null;
}

function SummaryCards({
  rows,
  criteriaCount,
  changesCount,
  testCasesCount,
  defectsCount,
}: {
  rows: RequirementRow[];
  criteriaCount: number;
  changesCount: number;
  testCasesCount: number;
  defectsCount: number;
}) {
  const covered = rows.filter((row) => row.coverage_status === 'covered').length;
  const atRisk = rows.filter((row) => row.coverage_status === 'at_risk').length;
  const uncovered = rows.filter((row) => row.coverage_status === 'uncovered').length;
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
      <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm text-gray-500"><CheckCircle2 className="w-4 h-4 text-green-500" />已覆盖需求</div>
        <div className="mt-3 text-2xl font-bold text-gray-800">{covered}</div>
      </div>
      <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm text-gray-500"><ShieldAlert className="w-4 h-4 text-red-500" />风险需求</div>
        <div className="mt-3 text-2xl font-bold text-gray-800">{atRisk}</div>
      </div>
      <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm text-gray-500"><AlertTriangle className="w-4 h-4 text-amber-500" />未覆盖需求</div>
        <div className="mt-3 text-2xl font-bold text-gray-800">{uncovered}</div>
      </div>
      <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm text-gray-500"><Link2 className="w-4 h-4 text-indigo-500" />追溯节点</div>
        <div className="mt-3 text-2xl font-bold text-gray-800">{criteriaCount + changesCount + testCasesCount + defectsCount}</div>
        <div className="mt-1 text-xs text-gray-400">验收标准 {criteriaCount} · 变更 {changesCount} · 用例 {testCasesCount} · 缺陷 {defectsCount}</div>
      </div>
    </div>
  );
}

function CoverageBadge({ status }: { status: string }) {
  const meta = coverageMeta[status] || coverageMeta.uncovered;
  const Icon = meta.icon;
  return (
    <span className={`inline-flex items-center gap-1 text-xs px-2 py-1 rounded-full border ${meta.className}`}>
      <Icon className="w-3 h-3" />
      {meta.label}
    </span>
  );
}

function RequirementTable({
  rows,
  selectedNode,
  onSelect,
}: {
  rows: RequirementRow[];
  selectedNode: SelectedNode | null;
  onSelect: (node: SelectedNode) => void;
}) {
  const [query, setQuery] = useState('');
  const filteredRows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return rows;
    return rows.filter((row) => row.title.toLowerCase().includes(needle));
  }, [query, rows]);

  const emptyText = rows.length === 0 ? '该项目暂无需求事项' : '没有匹配当前搜索词的需求';

  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
      <div className="flex items-center justify-between p-4 border-b border-gray-100 gap-3 flex-wrap">
        <div className="flex items-center gap-2">
          <Network className="w-4 h-4 text-indigo-500" />
          <h2 className="font-semibold text-gray-800">需求追踪</h2>
        </div>
        <div className="relative">
          <Search className="w-4 h-4 text-gray-400 absolute left-3 top-2.5" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="搜索需求"
            className="pl-9 pr-3 py-2 border border-gray-300 rounded-lg outline-none text-sm"
            placeholder="搜索需求"
          />
        </div>
      </div>
      <div className="overflow-auto">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr>
              <th className="text-left px-4 py-3 font-medium">需求</th>
              <th className="text-left px-4 py-3 font-medium">类型</th>
              <th className="text-left px-4 py-3 font-medium">状态</th>
              <th className="text-left px-4 py-3 font-medium">测试用例</th>
              <th className="text-left px-4 py-3 font-medium">Issue</th>
              <th className="text-left px-4 py-3 font-medium">失败/阻塞</th>
              <th className="text-left px-4 py-3 font-medium">覆盖状态</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {filteredRows.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-sm text-gray-500">{emptyText}</td>
              </tr>
            )}
            {filteredRows.map((row) => {
              const active = selectedNode?.kind === 'requirement' && selectedNode.id === row.requirement_id;
              return (
                <tr key={row.requirement_id} className={active ? 'bg-indigo-50' : 'hover:bg-gray-50'}>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <FileText className="w-4 h-4 text-gray-400" />
                      <div>
                        <button
                          type="button"
                          onClick={() => onSelect({ kind: 'requirement', id: row.requirement_id })}
                          className="font-medium text-gray-800 hover:text-indigo-600 hover:underline text-left"
                        >
                          {row.title}
                        </button>
                        <div className="text-xs text-gray-400">{labelOf(row.priority)}</div>
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3 text-gray-600">{labelOf(row.type)}</td>
                  <td className="px-4 py-3 text-gray-600">{labelOf(row.status)}</td>
                  <td className="px-4 py-3 text-gray-800">{row.test_case_count}</td>
                  <td className="px-4 py-3 text-gray-800">{row.issue_count}</td>
                  <td className="px-4 py-3 text-gray-800">{row.failed_or_blocked_results}</td>
                  <td className="px-4 py-3"><CoverageBadge status={row.coverage_status} /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function NodeButton({
  kind,
  id,
  active,
  onSelect,
  children,
}: {
  kind: NodeKind;
  id: string;
  active: boolean;
  onSelect: (node: SelectedNode) => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={() => onSelect({ kind, id })}
      className={`w-full text-left rounded-lg border px-3 py-2 transition-colors ${active ? 'border-indigo-300 bg-indigo-50' : 'border-gray-100 bg-white hover:bg-gray-50'}`}
    >
      {children}
    </button>
  );
}

function CriteriaPanel({
  items,
  selectedNode,
  onSelect,
  nodeTitle,
}: {
  items: TraceCriterion[];
  selectedNode: SelectedNode | null;
  onSelect: (node: SelectedNode) => void;
  nodeTitle: (kind: string, id: string) => string;
}) {
  return (
    <section aria-label="验收标准" className="rounded-lg border border-gray-100 p-3">
      <div className="flex items-center gap-2 text-sm font-medium text-gray-700">
        <ListChecks className="w-4 h-4 text-indigo-500" />
        验收标准 <span className="text-xs text-gray-400">({items.length})</span>
      </div>
      <div className="mt-2 space-y-2 max-h-72 overflow-auto">
        {items.length === 0 && <div className="text-sm text-gray-400">暂无验收标准</div>}
        {items.map((item) => (
          <NodeButton
            key={item.id}
            kind="acceptance_criterion"
            id={item.id}
            active={selectedNode?.kind === 'acceptance_criterion' && selectedNode.id === item.id}
            onSelect={onSelect}
          >
            <div className="text-sm text-gray-800">{item.text}</div>
            <div className="text-xs text-gray-400">需求：{nodeTitle('requirement', item.requirement_id)}</div>
          </NodeButton>
        ))}
      </div>
    </section>
  );
}

function ChangesPanel({
  items,
  selectedNode,
  onSelect,
  nodeTitle,
}: {
  items: TraceChange[];
  selectedNode: SelectedNode | null;
  onSelect: (node: SelectedNode) => void;
  nodeTitle: (kind: string, id: string) => string;
}) {
  return (
    <section aria-label="变更" className="rounded-lg border border-gray-100 p-3">
      <div className="flex items-center gap-2 text-sm font-medium text-gray-700">
        <GitBranch className="w-4 h-4 text-indigo-500" />
        变更（分支/提交/PR） <span className="text-xs text-gray-400">({items.length})</span>
      </div>
      <div className="mt-2 space-y-2 max-h-72 overflow-auto">
        {items.length === 0 && <div className="text-sm text-gray-400">暂无变更记录</div>}
        {items.map((item) => (
          <NodeButton
            key={item.id}
            kind="change"
            id={item.id}
            active={selectedNode?.kind === 'change' && selectedNode.id === item.id}
            onSelect={onSelect}
          >
            <div className="flex items-center gap-2 text-sm text-gray-800">
              {item.kind === 'pull_request'
                ? <GitPullRequest className="w-3.5 h-3.5 text-gray-500" />
                : <GitBranch className="w-3.5 h-3.5 text-gray-500" />}
              <span className="font-medium">{item.title || item.external_id}</span>
              <span className="text-xs text-gray-400">{labelOf(item.kind)}</span>
            </div>
            <div className="text-xs text-gray-400">
              {item.provider || '—'} · {item.external_id || '—'}{item.branch ? ` · ${item.branch}` : ''} · 需求：{nodeTitle('requirement', item.requirement_id)}
            </div>
          </NodeButton>
        ))}
      </div>
    </section>
  );
}

function TestCasesPanel({
  items,
  selectedNode,
  onSelect,
}: {
  items: TraceTestCase[];
  selectedNode: SelectedNode | null;
  onSelect: (node: SelectedNode) => void;
}) {
  return (
    <section aria-label="测试用例" className="rounded-lg border border-gray-100 p-3">
      <div className="flex items-center gap-2 text-sm font-medium text-gray-700">
        <CheckCircle2 className="w-4 h-4 text-indigo-500" />
        测试用例 <span className="text-xs text-gray-400">({items.length})</span>
      </div>
      <div className="mt-2 space-y-2 max-h-72 overflow-auto">
        {items.length === 0 && <div className="text-sm text-gray-400">暂无测试用例</div>}
        {items.map((item) => (
          <NodeButton
            key={item.id}
            kind="test_case"
            id={item.id}
            active={selectedNode?.kind === 'test_case' && selectedNode.id === item.id}
            onSelect={onSelect}
          >
            <div className="text-sm text-gray-800">{item.title}</div>
            <div className="text-xs text-gray-400">
              {labelOf(item.status)} · 结果 {item.result_count} · 失败/阻塞 {item.failed_or_blocked_results}
            </div>
          </NodeButton>
        ))}
      </div>
    </section>
  );
}

function DefectsPanel({
  items,
  selectedNode,
  onSelect,
}: {
  items: TraceDefect[];
  selectedNode: SelectedNode | null;
  onSelect: (node: SelectedNode) => void;
}) {
  return (
    <section aria-label="缺陷" className="rounded-lg border border-gray-100 p-3">
      <div className="flex items-center gap-2 text-sm font-medium text-gray-700">
        <Bug className="w-4 h-4 text-indigo-500" />
        缺陷 <span className="text-xs text-gray-400">({items.length})</span>
      </div>
      <div className="mt-2 space-y-2 max-h-72 overflow-auto">
        {items.length === 0 && <div className="text-sm text-gray-400">暂无缺陷</div>}
        {items.map((item) => (
          <NodeButton
            key={item.id}
            kind="defect"
            id={item.id}
            active={selectedNode?.kind === 'defect' && selectedNode.id === item.id}
            onSelect={onSelect}
          >
            <div className="text-sm text-gray-800">{item.title}</div>
            <div className="text-xs text-gray-400">
              {labelOf(item.status)} · {item.link_type || '—'} · {item.source || '—'}
            </div>
          </NodeButton>
        ))}
      </div>
    </section>
  );
}

function NodePanels({
  criteria,
  changes,
  testCases,
  defects,
  selectedNode,
  selectedRequirementId,
  onSelect,
  nodeTitle,
}: {
  criteria: TraceCriterion[];
  changes: TraceChange[];
  testCases: TraceTestCase[];
  defects: TraceDefect[];
  selectedNode: SelectedNode | null;
  selectedRequirementId: string | null;
  onSelect: (node: SelectedNode) => void;
  nodeTitle: (kind: string, id: string) => string;
}) {
  const [onlyCurrentRequirement, setOnlyCurrentRequirement] = useState(true);
  const scopeRequirementId = selectedRequirementId && onlyCurrentRequirement ? selectedRequirementId : null;
  const scopedCriteria = useMemo(
    () => (scopeRequirementId ? criteria.filter((item) => item.requirement_id === scopeRequirementId) : criteria),
    [criteria, scopeRequirementId],
  );
  const scopedChanges = useMemo(
    () => (scopeRequirementId ? changes.filter((item) => item.requirement_id === scopeRequirementId) : changes),
    [changes, scopeRequirementId],
  );
  const scopedTestCases = useMemo(
    () => (scopeRequirementId ? testCases.filter((item) => item.requirement_id === scopeRequirementId) : testCases),
    [testCases, scopeRequirementId],
  );
  const scopedDefects = useMemo(
    () => (scopeRequirementId ? defects.filter((item) => item.requirement_id === scopeRequirementId) : defects),
    [defects, scopeRequirementId],
  );
  const scopeHint = selectedRequirementId ? `：${nodeTitle('requirement', selectedRequirementId)}` : '（请先选择需求）';

  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm p-4">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <h2 className="font-semibold text-gray-800">四类节点下钻</h2>
        <label className="inline-flex items-center gap-2 text-sm text-gray-600">
          <input
            type="checkbox"
            checked={onlyCurrentRequirement}
            disabled={!selectedRequirementId}
            onChange={(e) => setOnlyCurrentRequirement(e.target.checked)}
          />
          仅看当前需求{scopeHint}
        </label>
      </div>
      <div className="mt-4 grid grid-cols-1 lg:grid-cols-2 gap-4">
        <CriteriaPanel items={scopedCriteria} selectedNode={selectedNode} onSelect={onSelect} nodeTitle={nodeTitle} />
        <ChangesPanel items={scopedChanges} selectedNode={selectedNode} onSelect={onSelect} nodeTitle={nodeTitle} />
        <TestCasesPanel items={scopedTestCases} selectedNode={selectedNode} onSelect={onSelect} />
        <DefectsPanel items={scopedDefects} selectedNode={selectedNode} onSelect={onSelect} />
      </div>
    </div>
  );
}

function RequirementDetail({ row, id }: { row?: RequirementRow; id: string }) {
  return (
    <div className="space-y-1 text-sm text-gray-700">
      <div className="font-medium text-gray-800">{row?.title || id}</div>
      <div>类型：{labelOf(row?.type)} 状态：{labelOf(row?.status)} 优先级：{labelOf(row?.priority)}</div>
      <div>测试用例 {row?.test_case_count ?? 0} Issue {row?.issue_count ?? 0} 失败/阻塞 {row?.failed_or_blocked_results ?? 0}</div>
    </div>
  );
}

function CriterionDetail({ node, id, nodeTitle }: { node?: TraceCriterion; id: string; nodeTitle: (kind: string, id: string) => string }) {
  return (
    <div className="space-y-1 text-sm text-gray-700">
      <div className="font-medium text-gray-800">{node?.text || id}</div>
      <div>所属需求：{node ? nodeTitle('requirement', node.requirement_id) : '—'}</div>
    </div>
  );
}

function ChangeDetail({ node, id }: { node?: TraceChange; id: string }) {
  return (
    <div className="space-y-1 text-sm text-gray-700">
      <div className="font-medium text-gray-800">{node?.title || node?.external_id || id}</div>
      <div>类型：{labelOf(node?.kind)} 外部编号：{node?.external_id || '—'} 提供方：{node?.provider || '—'}</div>
      <div>分支：{node?.branch || '—'} 作者：{node?.author || '—'}</div>
      <div>链接：<ExternalLink url={node?.url} emptyText="暂无链接" /></div>
    </div>
  );
}

function TestCaseDetail({ node, id }: { node?: TraceTestCase; id: string }) {
  return (
    <div className="space-y-1 text-sm text-gray-700">
      <div className="font-medium text-gray-800">{node?.title || id}</div>
      <div>优先级：{labelOf(node?.priority)} 状态：{labelOf(node?.status)} 类型：{node?.type || '—'}</div>
      <div>执行结果 {node?.result_count ?? 0} 失败/阻塞 {node?.failed_or_blocked_results ?? 0} 关联缺陷 {node?.bug_ids?.length ?? 0}</div>
    </div>
  );
}

function DefectDetail({ node, id }: { node?: TraceDefect; id: string }) {
  return (
    <div className="space-y-1 text-sm text-gray-700">
      <div className="font-medium text-gray-800">{node?.title || id}</div>
      <div>状态：{labelOf(node?.status)} 优先级：{labelOf(node?.priority)}</div>
      <div>链接类型：{node?.link_type || '—'} 来源：{node?.source || '—'}</div>
      <div>关联测试用例：{node?.test_case_ids?.length ?? 0}</div>
    </div>
  );
}

function NodeDetailBody({
  selectedNode,
  rows,
  criteria,
  changes,
  testCases,
  defects,
  nodeTitle,
}: {
  selectedNode: SelectedNode | null;
  rows: RequirementRow[];
  criteria: TraceCriterion[];
  changes: TraceChange[];
  testCases: TraceTestCase[];
  defects: TraceDefect[];
  nodeTitle: (kind: string, id: string) => string;
}) {
  if (!selectedNode) {
    return <p className="text-sm text-gray-500">点击上方需求或四类追溯节点，查看节点详情与双向链接。</p>;
  }
  if (selectedNode.kind === 'requirement') {
    return <RequirementDetail row={rows.find((item) => item.requirement_id === selectedNode.id)} id={selectedNode.id} />;
  }
  if (selectedNode.kind === 'acceptance_criterion') {
    return <CriterionDetail node={criteria.find((item) => item.id === selectedNode.id)} id={selectedNode.id} nodeTitle={nodeTitle} />;
  }
  if (selectedNode.kind === 'change') {
    return <ChangeDetail node={changes.find((item) => item.id === selectedNode.id)} id={selectedNode.id} />;
  }
  if (selectedNode.kind === 'test_case') {
    return <TestCaseDetail node={testCases.find((item) => item.id === selectedNode.id)} id={selectedNode.id} />;
  }
  return <DefectDetail node={defects.find((item) => item.id === selectedNode.id)} id={selectedNode.id} />;
}

function LinkGroup({
  title,
  links,
  side,
  nodeTitle,
  onJump,
}: {
  title: string;
  links: TraceLink[];
  side: 'from' | 'to';
  nodeTitle: (kind: string, id: string) => string;
  onJump: (node: SelectedNode) => void;
}) {
  const otherKindKey = side === 'to' ? 'to_kind' : 'from_kind';
  const otherIdKey = side === 'to' ? 'to_id' : 'from_id';
  const emptyText = side === 'from' ? '暂无出向链接' : '暂无入向链接';
  return (
    <div>
      <h3 className="text-sm font-medium text-gray-700">{title}（{links.length}）</h3>
      <div className="mt-2 space-y-2">
        {links.length === 0 && <div className="text-sm text-gray-400">{emptyText}</div>}
        {links.map((link) => {
          const kind = link[otherKindKey as keyof TraceLink] as string;
          const id = link[otherIdKey as keyof TraceLink] as string;
          const key = `${side}:${link.from_kind}:${link.from_id}:${link.to_kind}:${link.to_id}:${link.source}`;
          const titleText = nodeTitle(kind, id);
          return (
            <div key={key} className="flex items-center justify-between gap-2 rounded-lg border border-gray-100 px-3 py-2 text-sm">
              <div>
                <div className="text-gray-700">{KIND_LABELS[kind as NodeKind] || kind}：{titleText}</div>
                <div className="text-xs text-gray-400">来源：{link.source}</div>
              </div>
              <button
                type="button"
                onClick={() => onJump({ kind: kind as NodeKind, id })}
                className="shrink-0 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs text-indigo-700 hover:bg-indigo-100"
              >
                跳转：{titleText}
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function NodeDetail({
  selectedNode,
  rows,
  criteria,
  changes,
  testCases,
  defects,
  links,
  nodeTitle,
  onSelect,
}: {
  selectedNode: SelectedNode | null;
  rows: RequirementRow[];
  criteria: TraceCriterion[];
  changes: TraceChange[];
  testCases: TraceTestCase[];
  defects: TraceDefect[];
  links: TraceLink[];
  nodeTitle: (kind: string, id: string) => string;
  onSelect: (node: SelectedNode) => void;
}) {
  const outgoingLinks = useMemo(
    () => (selectedNode ? links.filter((link) => link.from_kind === selectedNode.kind && link.from_id === selectedNode.id) : []),
    [links, selectedNode],
  );
  const incomingLinks = useMemo(
    () => (selectedNode ? links.filter((link) => link.to_kind === selectedNode.kind && link.to_id === selectedNode.id) : []),
    [links, selectedNode],
  );
  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
      <div className="flex items-center gap-2 p-4 border-b border-gray-100">
        <Link2 className="w-4 h-4 text-indigo-500" />
        <h2 className="font-semibold text-gray-800">节点详情与双向链接</h2>
      </div>
      <div className="p-4 space-y-4">
        <NodeDetailBody
          selectedNode={selectedNode}
          rows={rows}
          criteria={criteria}
          changes={changes}
          testCases={testCases}
          defects={defects}
          nodeTitle={nodeTitle}
        />
        {selectedNode && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <LinkGroup title="出向链接" links={outgoingLinks} side="to" nodeTitle={nodeTitle} onJump={onSelect} />
            <LinkGroup title="入向链接" links={incomingLinks} side="from" nodeTitle={nodeTitle} onJump={onSelect} />
          </div>
        )}
      </div>
    </div>
  );
}

function EvidenceLinkList({ items }: { items: EvidenceLink[] }) {
  if (items.length === 0) {
    return <div className="mt-1 text-sm text-gray-400">该事项暂无已发布的 PR 回链</div>;
  }
  return (
    <ul className="mt-2 space-y-2">
      {items.map((pr) => (
        <li key={pr.id} className="rounded-lg border border-gray-100 px-3 py-2 text-sm">
          <div className="flex items-center gap-2 text-gray-800">
            <GitPullRequest className="w-3.5 h-3.5 text-gray-500" />
            <span className="font-medium">{pr.title || pr.external_id || pr.id}</span>
            <span className="text-xs text-gray-400">{pr.provider || '—'}</span>
          </div>
          <div className="text-xs text-gray-400">
            {pr.external_id || '—'}{pr.branch ? ` · ${pr.branch}` : ''}{pr.author ? ` · ${pr.author}` : ''}
          </div>
          <div className="mt-1 text-xs"><ExternalLink url={pr.url} emptyText="暂无 PR 链接" /></div>
        </li>
      ))}
    </ul>
  );
}

function EvidenceMetricsList({ items }: { items: EvidencePRMetric[] }) {
  return (
    <div>
      <h3 className="text-sm font-medium text-gray-700">PR 状态指标</h3>
      <ul className="mt-2 space-y-1">
        {items.map((metric) => (
          <li key={metric.id} className="flex items-center justify-between gap-2 rounded-lg border border-gray-100 px-3 py-2 text-sm">
            <span className="text-gray-700">
              {metric.repository_name || '—'} #{metric.pr_number ?? '—'} · {labelOf(metric.state, '未知状态')}
              {metric.merged_at ? ' · 已合并' : ''}
            </span>
            <span className="text-xs"><ExternalLink url={metric.pr_url} emptyText="无 PR 链接" /></span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function EvidenceCIList({ items }: { items: EvidenceCI[] }) {
  return (
    <div>
      <h3 className="text-sm font-medium text-gray-700">CI 检查</h3>
      <ul className="mt-2 space-y-1">
        {items.map((check) => (
          <li key={check.id} className="rounded-lg border border-gray-100 px-3 py-2 text-sm text-gray-700">
            {check.check_name || 'CI 检查'} · {labelOf(check.status)}{check.conclusion ? ` · ${check.conclusion}` : ''}
          </li>
        ))}
      </ul>
    </div>
  );
}

function EvidenceContent({ evidence, workItemId }: { evidence: CodingEvidence; workItemId: string }) {
  const pullRequests = evidence.pull_requests ?? [];
  const commits = evidence.commits ?? [];
  const branches = evidence.branches ?? [];
  const prMetrics = evidence.pr_metrics ?? [];
  const ciChecks = evidence.ci_checks ?? [];
  return (
    <>
      <div className="text-xs text-gray-500">
        事项：{workItemId} 分支 {branches.length} · 提交 {commits.length} · PR 链接 {pullRequests.length} · PR 指标 {prMetrics.length} · CI {ciChecks.length}
      </div>
      <div>
        <h3 className="text-sm font-medium text-gray-700">已发布 PR 回链</h3>
        <EvidenceLinkList items={pullRequests} />
      </div>
      {prMetrics.length > 0 && <EvidenceMetricsList items={prMetrics} />}
      {ciChecks.length > 0 && <EvidenceCIList items={ciChecks} />}
    </>
  );
}

function EvidenceSection({ workItemId }: { workItemId: string }) {
  const [evidence, setEvidence] = useState<CodingEvidence | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      setLoading(true);
      setError('');
      setEvidence(null);
      try {
        const res = await api.get(`/ai-governance/work-items/${workItemId}/coding-evidence`);
        if (!cancelled) setEvidence((res.data ?? {}) as CodingEvidence);
      } catch (err) {
        if (!cancelled) setError(describeApiError(err, '加载编码证据失败'));
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    load();
    return () => { cancelled = true; };
  }, [workItemId, reload]);

  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
      <div className="flex items-center justify-between gap-2 p-4 border-b border-gray-100">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-indigo-500" />
          <h2 className="font-semibold text-gray-800">事项编码证据与 PR 回链</h2>
        </div>
        <button
          type="button"
          onClick={() => setReload((value) => value + 1)}
          disabled={loading}
          className="inline-flex items-center gap-1 rounded-lg border border-gray-300 px-3 py-1.5 text-xs text-gray-700 hover:bg-gray-50 disabled:opacity-60"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          刷新证据
        </button>
      </div>
      <div className="p-4 space-y-3">
        {loading && <div className="text-sm text-gray-500">正在加载编码证据...</div>}
        {error && <ErrorBanner message={error} onRetry={() => setReload((value) => value + 1)} />}
        {!loading && !error && evidence && <EvidenceContent evidence={evidence} workItemId={workItemId} />}
        {!loading && !error && !evidence && <div className="text-sm text-gray-400">暂无编码证据</div>}
      </div>
    </div>
  );
}

function RunList({
  runs,
  selectedRunId,
  onSelect,
}: {
  runs: AgentRunItem[];
  selectedRunId: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <ul className="space-y-2 max-h-72 overflow-auto">
      {runs.map((run) => {
        const id = textOf(run.id) || '';
        if (!id) return null;
        const status = textOf(run.status) || '未知';
        const agentName = textOf(run.agent_name) || textOf(run.agent) || '未命名代理';
        const errorText = textOf(run.error) || textOf(run.error_code);
        const active = selectedRunId === id;
        return (
          <li key={id}>
            <button
              type="button"
              onClick={() => onSelect(id)}
              className={`w-full text-left rounded-lg border px-3 py-2 text-sm transition-colors ${active ? 'border-indigo-300 bg-indigo-50' : 'border-gray-100 bg-white hover:bg-gray-50'}`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-gray-800">{agentName}</span>
                <span className="text-xs text-gray-500">{labelOf(status)}</span>
              </div>
              <div className="text-xs text-gray-400 break-all">{id}</div>
              {errorText && <div className="text-xs text-red-600 break-all">{errorText}</div>}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function usageLabel(trace: AgentRunTrace): string {
  const tokens = trace.summary?.total_tokens;
  const cost = trace.summary?.cost_usd;
  if (tokens == null && cost == null) return '不可见（需 ai_finops 显式授权）';
  return `${tokens ?? 0} tokens / ${cost ?? 0} USD`;
}

function changedFileCount(trace: AgentRunTrace): number {
  return Array.isArray(trace.run?.changed_files) ? (trace.run?.changed_files as unknown[]).length : 0;
}

function RunSummary({ trace }: { trace: AgentRunTrace }) {
  const status = textOf(trace.run?.status);
  const agentName = textOf(trace.run?.agent_name);
  const errorText = textOf(trace.run?.error);
  const changedFiles = changedFileCount(trace);
  const usage = usageLabel(trace);
  return (
    <div>
      <h3 className="font-medium text-gray-700">运行与执行隔离</h3>
      <div className="mt-1 text-gray-700">状态：{labelOf(status)} 代理：{agentName || '—'}</div>
      <div className="text-xs text-gray-500 break-all">错误：{errorText || '无'} 变更文件数：{changedFiles}</div>
      <div className="mt-1 text-xs text-gray-500">
        尝试次数 {trace.attempts?.length ?? 0} · 步骤 {trace.summary?.step_count ?? trace.steps?.length ?? 0} · 失败步骤 {trace.summary?.failed_step_count ?? 0} · 重试 {trace.summary?.retry_count ?? 0}
      </div>
      <div className="mt-1 text-xs text-gray-500">用量/成本：{usage}</div>
    </div>
  );
}

function ApprovalsList({ approvals }: { approvals: Array<Record<string, unknown>> }) {
  return (
    <div>
      <h3 className="font-medium text-gray-700">审批记录（{approvals.length}）</h3>
      {approvals.length === 0 ? (
        <div className="text-xs text-gray-400">该运行暂无审批记录</div>
      ) : (
        <ul className="mt-1 space-y-1">
          {approvals.map((approval, index) => {
            const entityType = textOf(approval.entity_type);
            return (
              <li key={textOf(approval.id) || index} className="rounded-lg border border-gray-100 px-2.5 py-1.5 text-xs text-gray-700">
                <span className="font-medium">{textOf(approval.title) || textOf(approval.id) || '审批'}</span> · {labelOf(textOf(approval.status), '未知')}
                {entityType ? ` · ${entityType}` : ''}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function ArtifactsList({ artifacts }: { artifacts: Array<Record<string, unknown>> }) {
  return (
    <div>
      <h3 className="font-medium text-gray-700">制品与 PR 回链（{artifacts.length}）</h3>
      {artifacts.length === 0 ? (
        <div className="text-xs text-gray-400">该运行暂无制品</div>
      ) : (
        <ul className="mt-1 space-y-1">
          {artifacts.map((artifact, index) => {
            const sha = textOf(artifact.sha256);
            return (
              <li key={textOf(artifact.id) || index} className="rounded-lg border border-gray-100 px-2.5 py-1.5 text-xs text-gray-700">
                <div>{textOf(artifact.kind) || '制品'}{sha ? ` · ${sha.slice(0, 12)}` : ''}</div>
                <ExternalLink url={textOf(artifact.pr_url)} emptyText="尚未发布 PR" />
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function RunTracePanel({
  trace,
  loading,
  error,
  onRetry,
}: {
  trace: AgentRunTrace | null;
  loading: boolean;
  error: string;
  onRetry: () => void;
}) {
  if (loading) return <div className="text-sm text-gray-500">正在加载运行追踪...</div>;
  if (error) return <ErrorBanner message={error} onRetry={onRetry} />;
  if (!trace) return <div className="text-sm text-gray-400">选择一条运行查看审批与 PR 回链</div>;
  return (
    <div className="space-y-3 text-sm">
      <RunSummary trace={trace} />
      <ApprovalsList approvals={trace.approvals ?? []} />
      <ArtifactsList artifacts={trace.artifacts ?? []} />
    </div>
  );
}

function RunsSection({ projectId }: { projectId: string }) {
  const [runs, setRuns] = useState<AgentRunItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [trace, setTrace] = useState<AgentRunTrace | null>(null);
  const [traceLoading, setTraceLoading] = useState(false);
  const [traceError, setTraceError] = useState('');
  const [traceReload, setTraceReload] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      setLoading(true);
      setError('');
      setSelectedRunId(null);
      setTrace(null);
      setTraceError('');
      try {
        const res = await agentRunsApi.list({ project_id: projectId, limit: 10 });
        if (!cancelled) {
          const data = (res.data ?? {}) as { items?: unknown };
          setRuns(asArray<AgentRunItem>(data.items));
        }
      } catch (err) {
        if (!cancelled) setError(describeApiError(err, '加载编码执行记录失败'));
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    load();
    return () => { cancelled = true; };
  }, [projectId, reload]);

  useEffect(() => {
    if (!selectedRunId) {
      setTrace(null);
      setTraceError('');
      return;
    }
    let cancelled = false;
    const load = async () => {
      setTraceLoading(true);
      setTraceError('');
      setTrace(null);
      try {
        const res = await agentRunsApi.trace(selectedRunId);
        if (!cancelled) setTrace((res.data ?? {}) as AgentRunTrace);
      } catch (err) {
        if (!cancelled) setTraceError(describeApiError(err, '加载运行追踪失败'));
      } finally {
        if (!cancelled) setTraceLoading(false);
      }
    };
    load();
    return () => { cancelled = true; };
  }, [selectedRunId, traceReload]);

  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
      <div className="flex items-center justify-between gap-2 p-4 border-b border-gray-100">
        <div className="flex items-center gap-2">
          <Play className="w-4 h-4 text-indigo-500" />
          <h2 className="font-semibold text-gray-800">编码执行、审批与 PR 状态</h2>
        </div>
        <button
          type="button"
          onClick={() => setReload((value) => value + 1)}
          disabled={loading}
          className="inline-flex items-center gap-1 rounded-lg border border-gray-300 px-3 py-1.5 text-xs text-gray-700 hover:bg-gray-50 disabled:opacity-60"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          刷新运行
        </button>
      </div>
      <div className="p-4 space-y-3">
        <p className="text-xs text-gray-500">
          执行隔离由后端配置（独立 worktree 或 Docker 沙箱），trace 接口不返回宿主工作区路径；审批记录与制品 PR 回链来自真实运行追踪。
        </p>
        {error && <ErrorBanner message={error} onRetry={() => setReload((value) => value + 1)} />}
        {loading && <div className="text-sm text-gray-500">正在加载编码执行记录...</div>}
        {!loading && !error && runs.length === 0 && (
          <div className="text-sm text-gray-400">该项目暂无编码执行运行记录</div>
        )}
        {!loading && !error && runs.length > 0 && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <RunList runs={runs} selectedRunId={selectedRunId} onSelect={setSelectedRunId} />
            <div className="rounded-lg border border-gray-100 p-3">
              <RunTracePanel
                trace={trace}
                loading={traceLoading}
                error={traceError}
                onRetry={() => setTraceReload((value) => value + 1)}
              />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function GapAnalysisSection({ analysis, error }: { analysis: string; error: string }) {
  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
      <div className="flex items-center gap-2 p-4 border-b border-gray-100">
        <Bot className="w-4 h-4 text-indigo-500" />
        <h2 className="font-semibold text-gray-800">AI 缺口分析</h2>
      </div>
      <div className="p-4 space-y-3">
        {error && <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</div>}
        <pre className="whitespace-pre-wrap text-sm text-gray-700 leading-6 bg-gray-50 rounded-lg border border-gray-100 p-4">
          {analysis || '点击 AI 缺口分析生成未覆盖需求、风险需求和发布前建议。'}
        </pre>
      </div>
    </div>
  );
}

function MatrixArea({
  matrix,
  rows,
  loading,
  error,
  onRetry,
  selectedNode,
  onSelect,
  nodeTitle,
  effectiveWorkItemId,
  projectId,
  selectedRequirementId,
}: {
  matrix: MatrixData | null;
  rows: RequirementRow[];
  loading: boolean;
  error: string;
  onRetry: () => void;
  selectedNode: SelectedNode | null;
  onSelect: (node: SelectedNode) => void;
  nodeTitle: (kind: string, id: string) => string;
  effectiveWorkItemId: string | null;
  projectId: string;
  selectedRequirementId: string | null;
}) {
  if (error) return <ErrorBanner message={error} onRetry={onRetry} />;
  if (loading && !matrix) return <div className="text-sm text-gray-500">正在加载追溯矩阵...</div>;
  if (!matrix) return null;

  const criteria = matrix.acceptance_criteria ?? [];
  const changes = matrix.changes ?? [];
  const testCases = matrix.test_cases ?? [];
  const defects = matrix.defects ?? [];
  const links = matrix.links ?? [];
  const hasAnyNode = rows.length > 0 || criteria.length > 0 || changes.length > 0 || testCases.length > 0 || defects.length > 0;

  if (!hasAnyNode) {
    return (
      <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
        <EmptyState icon={Network} title="该项目暂无追溯数据" description="当前项目还没有需求、验收标准、变更、测试用例或缺陷记录。" />
      </div>
    );
  }

  return (
    <>
      <SummaryCards
        rows={rows}
        criteriaCount={criteria.length}
        changesCount={changes.length}
        testCasesCount={testCases.length}
        defectsCount={defects.length}
      />
      <RequirementTable rows={rows} selectedNode={selectedNode} onSelect={onSelect} />
      <NodePanels
        criteria={criteria}
        changes={changes}
        testCases={testCases}
        defects={defects}
        selectedNode={selectedNode}
        selectedRequirementId={selectedRequirementId}
        onSelect={onSelect}
        nodeTitle={nodeTitle}
      />
      <NodeDetail
        selectedNode={selectedNode}
        rows={rows}
        criteria={criteria}
        changes={changes}
        testCases={testCases}
        defects={defects}
        links={links}
        nodeTitle={nodeTitle}
        onSelect={onSelect}
      />
      {effectiveWorkItemId && <EvidenceSection workItemId={effectiveWorkItemId} />}
      <RunsSection projectId={projectId} />
    </>
  );
}

export default function Traceability() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectsLoading, setProjectsLoading] = useState(true);
  const [projectsError, setProjectsError] = useState('');
  const [projectsReload, setProjectsReload] = useState(0);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);

  const [matrix, setMatrix] = useState<MatrixData | null>(null);
  const [rows, setRows] = useState<RequirementRow[]>([]);
  const [matrixLoading, setMatrixLoading] = useState(false);
  const [matrixError, setMatrixError] = useState('');
  const [matrixReload, setMatrixReload] = useState(0);
  const [selectedNode, setSelectedNode] = useState<SelectedNode | null>(null);

  const [analysis, setAnalysis] = useState('');
  const [analysisError, setAnalysisError] = useState('');
  const [loadingAnalysis, setLoadingAnalysis] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const loadProjects = async () => {
      setProjectsLoading(true);
      setProjectsError('');
      try {
        const res = await projectsApi.list();
        if (cancelled) return;
        const list = asArray<Project>(res.data);
        setProjects(list);
        setSelectedProjectId((current) => {
          if (current && list.some((project) => project.id === current)) return current;
          return list.length > 0 ? list[0].id : null;
        });
      } catch (err) {
        if (cancelled) return;
        setProjects([]);
        setProjectsError(describeApiError(err, '加载项目列表失败'));
      } finally {
        if (!cancelled) setProjectsLoading(false);
      }
    };
    loadProjects();
    return () => { cancelled = true; };
  }, [projectsReload]);

  useEffect(() => {
    if (!selectedProjectId) {
      setMatrix(null);
      setRows([]);
      setMatrixError('');
      setSelectedNode(null);
      setAnalysis('');
      setAnalysisError('');
      return;
    }
    let cancelled = false;
    const loadMatrix = async () => {
      setMatrixLoading(true);
      setMatrixError('');
      setSelectedNode(null);
      setAnalysis('');
      setAnalysisError('');
      try {
        const res = await traceabilityApi.matrix(selectedProjectId);
        if (cancelled) return;
        const data = (res.data ?? {}) as MatrixData;
        const nextRows = asArray<RequirementRow>(data.requirements);
        setMatrix({
          ...data,
          requirements: nextRows,
          acceptance_criteria: asArray<TraceCriterion>(data.acceptance_criteria),
          changes: asArray<TraceChange>(data.changes),
          test_cases: asArray<TraceTestCase>(data.test_cases),
          defects: asArray<TraceDefect>(data.defects),
          links: asArray<TraceLink>(data.links),
        });
        setRows(nextRows);
      } catch (err) {
        if (cancelled) return;
        setMatrix(null);
        setRows([]);
        setMatrixError(describeApiError(err, '加载追溯矩阵失败'));
      } finally {
        if (!cancelled) setMatrixLoading(false);
      }
    };
    loadMatrix();
    return () => { cancelled = true; };
  }, [selectedProjectId, matrixReload]);

  const criteria = useMemo(() => matrix?.acceptance_criteria ?? [], [matrix]);
  const changes = useMemo(() => matrix?.changes ?? [], [matrix]);
  const testCases = useMemo(() => matrix?.test_cases ?? [], [matrix]);
  const defects = useMemo(() => matrix?.defects ?? [], [matrix]);

  const nodeTitle = useCallback((kind: string, id: string): string => {
    if (kind === 'requirement') return rows.find((row) => row.requirement_id === id)?.title || id;
    if (kind === 'acceptance_criterion') return criteria.find((item) => item.id === id)?.text || id;
    if (kind === 'change') {
      const change = changes.find((item) => item.id === id);
      return change ? change.title || change.external_id || id : id;
    }
    if (kind === 'test_case') return testCases.find((item) => item.id === id)?.title || id;
    if (kind === 'defect') return defects.find((item) => item.id === id)?.title || id;
    return id;
  }, [rows, criteria, changes, testCases, defects]);

  const effectiveWorkItemId = useMemo(() => {
    if (!selectedNode) return null;
    if (selectedNode.kind === 'requirement') {
      const row = rows.find((item) => item.requirement_id === selectedNode.id);
      return row?.work_item_id || selectedNode.id;
    }
    if (selectedNode.kind === 'acceptance_criterion') {
      const node = criteria.find((item) => item.id === selectedNode.id);
      return node ? node.work_item_id || node.requirement_id : null;
    }
    if (selectedNode.kind === 'change') {
      const node = changes.find((item) => item.id === selectedNode.id);
      return node ? node.work_item_id || node.requirement_id : null;
    }
    if (selectedNode.kind === 'test_case') {
      const node = testCases.find((item) => item.id === selectedNode.id);
      return node ? node.work_item_id || node.requirement_id : null;
    }
    const node = defects.find((item) => item.id === selectedNode.id);
    return node ? node.work_item_id || node.requirement_id : null;
  }, [selectedNode, rows, criteria, changes, testCases, defects]);

  const handleGapAnalysis = async () => {
    if (!selectedProjectId) return;
    setLoadingAnalysis(true);
    setAnalysisError('');
    try {
      const res = await traceabilityApi.aiGapAnalysis(selectedProjectId);
      const data = (res.data ?? {}) as { analysis?: unknown; requirements?: unknown };
      setAnalysis(typeof data.analysis === 'string' ? data.analysis : '');
      if (Array.isArray(data.requirements)) {
        const nextRows = data.requirements as RequirementRow[];
        setRows(nextRows);
        setMatrix((current) => (current ? { ...current, requirements: nextRows } : current));
      }
    } catch (err) {
      setAnalysis('');
      setAnalysisError(describeApiError(err, 'AI 缺口分析失败'));
    } finally {
      setLoadingAnalysis(false);
    }
  };

  const selectedRequirementId = selectedNode?.kind === 'requirement' ? selectedNode.id : null;
  const selectDisabled = projectsLoading || projects.length === 0;
  const refreshDisabled = !selectedProjectId || matrixLoading;
  const gapDisabled = !selectedProjectId || loadingAnalysis;

  return (
    <div className="space-y-6">
      <PageHeader
        projects={projects}
        selectedProjectId={selectedProjectId}
        onSelectProject={setSelectedProjectId}
        selectDisabled={selectDisabled}
        refreshDisabled={refreshDisabled}
        gapDisabled={gapDisabled}
        loadingAnalysis={loadingAnalysis}
        onRefresh={() => setMatrixReload((value) => value + 1)}
        onGapAnalysis={handleGapAnalysis}
      />
      <ProjectsFeedback
        error={projectsError}
        loading={projectsLoading}
        count={projects.length}
        onRetry={() => setProjectsReload((value) => value + 1)}
      />
      {selectedProjectId && (
        <>
          <MatrixArea
            matrix={matrix}
            rows={rows}
            loading={matrixLoading}
            error={matrixError}
            onRetry={() => setMatrixReload((value) => value + 1)}
            selectedNode={selectedNode}
            onSelect={setSelectedNode}
            nodeTitle={nodeTitle}
            effectiveWorkItemId={effectiveWorkItemId}
            projectId={selectedProjectId}
            selectedRequirementId={selectedRequirementId}
          />
          <GapAnalysisSection analysis={analysis} error={analysisError} />
        </>
      )}
    </div>
  );
}
