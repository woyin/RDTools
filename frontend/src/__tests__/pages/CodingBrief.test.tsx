import React from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import CodingBrief from '../../components/CodingBrief';

const { apiGet } = vi.hoisted(() => ({ apiGet: vi.fn() }));

vi.mock('../../api/client', () => ({
  default: { get: apiGet },
}));

const CONTEXT = {
  work_item_id: 'item-1',
  project_id: 'p-1',
  revision: 4,
  generated_at: '2026-01-01T00:00:00Z',
  work_item: {
    id: 'item-1',
    title: '实现登录审计',
    description: '记录登录事件',
    type: 'story',
    status: 'in_progress',
    priority: 'high',
    source: 'work_item',
    truncated: false,
    redacted: false,
  },
  spec: {
    source: 'spec',
    problem_statement: '登录需要可追溯',
    acceptance_criteria: '审计日志可查询',
    non_goals: '不改注册流程',
    success_metrics: '覆盖率达到 90%',
    context_links: ['https://docs.example.com/spec', 'javascript:alert(1)'],
    ai_involvement: 'assisted',
    ai_tool_used: 'coding-agent',
    missing_fields: ['non_goals'],
    ready: true,
    revision: 2,
    truncated: false,
    redacted: true,
  },
  acceptance: {
    source: 'acceptance',
    work_item_criteria: '人工验收标准',
    spec_criteria: '规格验收标准',
    acceptance_items: [{ id: 'a1', text: '日志可查询' }, { id: 'a2', text: '敏感字段脱敏' }],
    evidence: [
      { id: 'e1', kind: 'commit', title: '提交 1', url: 'https://git.example.com/c/1', sha: 'abc123', test_name: '', test_status: '', verdict: 'pass', note: '', source: 'git', created_at: '2026-01-01T00:00:00Z', truncated: false, redacted: false },
    ],
    evidence_truncated: false,
    truncated: false,
    redacted: false,
  },
  wiki: {
    source: 'wiki',
    items: [{ id: 'w1', title: '登录设计', content: '设计文档内容', url: 'https://wiki.example.com/1', source: 'wiki', truncated: false, redacted: false }],
    links: ['https://wiki.example.com/2', 'ftp://bad.example.com/file'],
    truncated: false,
  },
  shared_contexts: [
    { id: 's1', title: '共享规范', category: 'convention', content: '统一日志格式', source_url: 'https://shared.example.com/1', scope: 'project', project_id: 'p-1', version: 2, source: 'shared', truncated: false, redacted: false },
  ],
  decisions: [
    { id: 'd1', title: '采用审计表', category: 'decision', content: '新增审计表', source_url: 'data:text/html,bad', scope: 'project', project_id: 'p-1', version: 1, source: 'decision', truncated: false, redacted: false },
  ],
  defects: [
    { id: 'bug-1', number: 12, title: '日志丢失', type: 'bug', status: 'open', priority: 'high', link_type: 'relates_to', source: 'link', truncated: false, redacted: false },
  ],
  sources: [
    { type: 'work_item', id: 'item-1', title: '事项', url: 'https://ok.example.com/item-1' },
    { type: 'unsafe', id: 'x', title: '危险链接', url: 'javascript:alert(1)' },
  ],
  limits: { max_items: 8, max_chars: 1500 },
  truncated: false,
  redacted: false,
};

const EVIDENCE = {
  work_item_id: 'item-1',
  project_id: 'p-1',
  generated_at: '2026-01-01T00:00:00Z',
  branches: [
    { id: 'b1', link_type: 'branch', external_id: 'feat/login', title: 'feat/login', url: 'https://git.example.com/branch', branch: 'feat/login', author: 'alice', integration_name: 'GitHub', provider: 'github', created_at: '2026-01-01T00:00:00Z' },
  ],
  commits: [
    { id: 'c1', link_type: 'commit', external_id: 'abc123', title: 'abc123', url: 'https://git.example.com/commit/abc123', branch: 'feat/login', author: 'alice', integration_name: 'GitHub', provider: 'github', created_at: '2026-01-01T00:00:00Z' },
  ],
  pull_requests: [
    { id: 'pr1', link_type: 'pull_request', external_id: '42', title: '登录审计 PR', url: 'https://git.example.com/pr/42', branch: 'feat/login', author: 'alice', integration_name: 'GitHub', provider: 'github', created_at: '2026-01-01T00:00:00Z' },
  ],
  pr_metrics: [
    { id: 'm1', repository_name: 'web', pr_number: 42, pr_url: 'https://git.example.com/pr/42', state: 'merged', ai_assisted: true, opened_at: '2026-01-01T00:00:00Z', merged_at: '2026-01-02T00:00:00Z', lines_changed: 120, rework_lines_14d: 8, author_id: null, reviewer_id: null, updated_at: '2026-01-02T00:00:00Z' },
  ],
  ci_checks: [
    { id: 'ci1', source: 'github', integration_name: 'GitHub', provider: 'github', repository_id: null, repository_name: 'web', pull_request_number: 42, commit_sha: 'abc123456789', branch: 'feat/login', check_name: 'unit-tests', status: 'completed', conclusion: 'success', details_url: 'https://ci.example.com/1', provider_run_id: null, attempt_number: 1, completed_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z' },
  ],
  test_runs: [
    { id: 'r1', name: '单元测试', status: 'passed', summary: '120 passed', started_at: '2026-01-01T00:00:00Z', completed_at: '2026-01-01T00:01:00Z', updated_at: '2026-01-01T00:01:00Z' },
  ],
  test_results: [
    { id: 'tr1', run_id: 'r1', work_item_id: 'item-1', status: 'passed', actual_result: '全部通过', failure_analysis: null, executed_at: '2026-01-01T00:00:30Z', updated_at: '2026-01-01T00:00:30Z' },
  ],
  acceptance_evidence: [
    { id: 'ae1', kind: 'test_result', url: 'https://ci.example.com/1', title: '测试通过', sha: null, test_name: 'unit-tests', test_status: 'passed', verdict: 'pass', note: null, work_item_revision: 4, created_by: 'u1', created_at: '2026-01-01T00:00:00Z' },
  ],
  dod_checks: [],
  dod_clauses: [
    { key: 'tests', label: '测试通过', description: '相关测试必须通过', status: 'passed', check: { id: 'chk1', clause_key: 'tests', status: 'passed', evidence_url: 'https://ci.example.com/1', note: '已验证', verified_at: '2026-01-01T00:00:00Z' } },
  ],
  missing: ['缺少 PR 评审记录'],
  summary: { branches: 1, commits: 1, pull_requests: 1, pr_metrics: 1, ci_checks: 1, test_runs: 1, test_results: 1, acceptance_evidence: 1, dod_checks: 1, dod_passed: 1, dod_missing: 0, missing: 1 },
};

function mockLoaded(context = CONTEXT, evidence = EVIDENCE) {
  apiGet.mockImplementation((url: string) => {
    if (url.endsWith('/coding-context')) return Promise.resolve({ data: context });
    if (url.endsWith('/coding-evidence')) return Promise.resolve({ data: evidence });
    return Promise.reject(new Error(`unexpected url ${url}`));
  });
}

describe('CodingBrief', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
  });

  it('loads both endpoints only after the user asks for the brief', async () => {
    mockLoaded();
    const user = userEvent.setup();
    render(<CodingBrief workItemId="item-1" />);

    expect(apiGet).not.toHaveBeenCalled();
    await user.click(screen.getByTestId('coding-brief-load'));

    expect(await screen.findByTestId('coding-context')).toBeInTheDocument();
    expect(screen.getByTestId('coding-evidence')).toBeInTheDocument();
    expect(apiGet).toHaveBeenCalledWith('/ai-governance/work-items/item-1/coding-context');
    expect(apiGet).toHaveBeenCalledWith('/ai-governance/work-items/item-1/coding-evidence');
  });

  it('renders grouped context and evidence without raw JSON and only http(s) links', async () => {
    mockLoaded();
    const user = userEvent.setup();
    render(<CodingBrief workItemId="item-1" />);
    await user.click(screen.getByTestId('coding-brief-load'));

    expect(await screen.findByText('实现登录审计')).toBeInTheDocument();
    expect(screen.getByTestId('coding-context-spec')).toHaveTextContent('登录需要可追溯');
    expect(screen.getByTestId('coding-context-spec')).toHaveTextContent('不改注册流程');
    expect(screen.getByTestId('coding-context-acceptance')).toHaveTextContent('日志可查询');
    expect(screen.getByTestId('coding-context-wiki')).toHaveTextContent('设计文档内容');
    expect(screen.getByTestId('coding-context-shared')).toHaveTextContent('采用审计表');
    expect(screen.getByTestId('coding-context-defects')).toHaveTextContent('日志丢失');
    expect(screen.getByTestId('coding-sources')).toHaveTextContent('危险链接');

    expect(screen.getByTestId('coding-branches')).toHaveTextContent('feat/login');
    expect(screen.getByTestId('coding-commits')).toHaveTextContent('abc123');
    expect(screen.getByTestId('coding-pull-requests')).toHaveTextContent('登录审计 PR');
    expect(screen.getByTestId('coding-pull-requests')).toHaveTextContent('AI 辅助');
    expect(screen.getByTestId('coding-ci-checks')).toHaveTextContent('unit-tests');
    expect(screen.getByTestId('coding-ci-checks')).toHaveTextContent('success');
    expect(screen.getByTestId('coding-tests')).toHaveTextContent('120 passed');
    expect(screen.getByTestId('coding-tests')).toHaveTextContent('全部通过');
    expect(screen.getByTestId('coding-dod')).toHaveTextContent('测试通过');
    expect(screen.getByTestId('coding-missing')).toHaveTextContent('缺少 PR 评审记录');

    const links = screen.getAllByRole('link').map((link) => link.getAttribute('href'));
    expect(links).toContain('https://docs.example.com/spec');
    expect(links).toContain('https://wiki.example.com/1');
    expect(links.every((href) => href?.startsWith('http://') || href?.startsWith('https://'))).toBe(true);
    expect(links.some((href) => href?.startsWith('javascript:') || href?.startsWith('ftp:') || href?.startsWith('data:'))).toBe(false);
    expect(document.body.textContent).not.toContain('{"work_item_id"');
  });

  it('copies a readable AI prompt instead of raw JSON', async () => {
    mockLoaded();
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined);
    render(<CodingBrief workItemId="item-1" />);
    await user.click(screen.getByTestId('coding-brief-load'));
    await screen.findByTestId('coding-evidence');
    await user.click(screen.getByTestId('coding-brief-copy'));

    expect(await screen.findByText('已复制')).toBeInTheDocument();
    const copied = writeText.mock.calls[0][0] as string;
    expect(copied).toContain('实现登录审计');
    expect(copied).toContain('登录需要可追溯');
    expect(copied).toContain('unit-tests');
    expect(copied).toContain('缺少 PR 评审记录');
    expect(copied).not.toContain('{"');
  });

  it('shows independent error and empty states', async () => {
    apiGet.mockImplementation((url: string) => {
      if (url.endsWith('/coding-context')) return Promise.reject(new Error('上下文服务不可用'));
      return Promise.resolve({ data: { work_item_id: 'item-1', branches: [], commits: [], pull_requests: [], pr_metrics: [], ci_checks: [], test_runs: [], test_results: [], acceptance_evidence: [], dod_checks: [], dod_clauses: [], missing: [] } });
    });
    const user = userEvent.setup();
    render(<CodingBrief workItemId="item-1" />);
    await user.click(screen.getByTestId('coding-brief-load'));

    expect(await screen.findByTestId('coding-context-error')).toHaveTextContent('上下文服务不可用');
    expect(screen.getByTestId('coding-evidence')).toBeInTheDocument();
    expect(screen.getByText('暂无分支证据')).toBeInTheDocument();
    expect(screen.getByText('暂无 CI 证据')).toBeInTheDocument();
    expect(screen.getByText('暂无 DoD 检查')).toBeInTheDocument();
    expect(screen.getByText('暂无缺项')).toBeInTheDocument();
  });

  it('refreshes both sections from the server', async () => {
    mockLoaded();
    const user = userEvent.setup();
    render(<CodingBrief workItemId="item-1" />);
    await user.click(screen.getByTestId('coding-brief-load'));
    await screen.findByText('实现登录审计');

    mockLoaded({ ...CONTEXT, work_item: { ...CONTEXT.work_item, title: '刷新后的标题' } });
    await user.click(screen.getByTestId('coding-brief-refresh'));

    expect(await screen.findByText('刷新后的标题')).toBeInTheDocument();
    expect(screen.queryByText('实现登录审计')).not.toBeInTheDocument();
    expect(apiGet).toHaveBeenCalledTimes(4);
  });

  it('isolates state when switching items and ignores stale responses', async () => {
    let resolveOldContext: (value: unknown) => void = () => undefined;
    let resolveOldEvidence: (value: unknown) => void = () => undefined;
    const oldContext = new Promise((resolve) => { resolveOldContext = resolve; });
    const oldEvidence = new Promise((resolve) => { resolveOldEvidence = resolve; });
    const newContext = { ...CONTEXT, work_item: { ...CONTEXT.work_item, title: '新事项上下文' } };
    const newEvidence = { ...EVIDENCE, missing: ['新事项缺项'] };
    apiGet.mockImplementation((url: string) => {
      if (url.includes('/item-1/coding-context')) return oldContext;
      if (url.includes('/item-1/coding-evidence')) return oldEvidence;
      if (url.includes('/item-2/coding-context')) return Promise.resolve({ data: newContext });
      if (url.includes('/item-2/coding-evidence')) return Promise.resolve({ data: newEvidence });
      return Promise.reject(new Error('unexpected url'));
    });
    const user = userEvent.setup();
    const { rerender } = render(<CodingBrief workItemId="item-1" />);
    await user.click(screen.getByTestId('coding-brief-load'));
    expect(screen.getByTestId('coding-brief-loading')).toBeInTheDocument();

    rerender(<CodingBrief workItemId="item-2" />);
    expect(screen.getByTestId('coding-brief-load')).toBeInTheDocument();
    expect(screen.queryByTestId('coding-context')).not.toBeInTheDocument();

    await act(async () => {
      resolveOldContext({ data: CONTEXT });
      resolveOldEvidence({ data: EVIDENCE });
      await Promise.resolve();
    });
    expect(screen.queryByText('实现登录审计')).not.toBeInTheDocument();

    await user.click(screen.getByTestId('coding-brief-load'));
    expect(await screen.findByText('新事项上下文')).toBeInTheDocument();
    expect(screen.getByTestId('coding-missing')).toHaveTextContent('新事项缺项');
    await waitFor(() => expect(apiGet).toHaveBeenCalledWith('/ai-governance/work-items/item-2/coding-evidence'));
  });
});
