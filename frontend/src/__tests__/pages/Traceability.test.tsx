import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Traceability from '../../pages/Traceability';
import api, { agentRunsApi, projectsApi, traceabilityApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  projectsApi: { list: vi.fn() },
  traceabilityApi: { matrix: vi.fn(), requirements: vi.fn(), aiGapAnalysis: vi.fn() },
  agentRunsApi: { list: vi.fn(), trace: vi.fn() },
}));

const mockedGet = vi.mocked(api.get);
const mockedProjects = vi.mocked(projectsApi.list);
const mockedMatrix = vi.mocked(traceabilityApi.matrix);
const mockedGap = vi.mocked(traceabilityApi.aiGapAnalysis);
const mockedRuns = vi.mocked(agentRunsApi.list);
const mockedTrace = vi.mocked(agentRunsApi.trace);

function response<T>(data: T) {
  return { data } as never;
}

const PROJECTS = [{ id: 'proj-1', name: '项目一' }];
const WORK_ITEM = '11111111-1111-1111-1111-111111111111';
const PR_URL = 'https://github.com/acme/repo/pull/42';

const MATRIX = {
  project_id: 'proj-1',
  requirements: [
    {
      requirement_id: 'req-1',
      work_item_id: WORK_ITEM,
      title: '需求甲',
      type: 'functional',
      status: 'in_progress',
      priority: 'high',
      test_case_count: 1,
      issue_count: 1,
      test_result_count: 2,
      failed_or_blocked_results: 1,
      coverage_status: 'at_risk',
    },
  ],
  acceptance_criteria: [
    { id: 'req-1:0', requirement_id: 'req-1', work_item_id: WORK_ITEM, index: 0, text: '验收条款一' },
  ],
  changes: [
    {
      id: 'chg-1',
      requirement_id: 'req-1',
      work_item_id: WORK_ITEM,
      kind: 'pull_request',
      external_id: '#42',
      title: '实现需求甲',
      url: PR_URL,
      branch: 'feat/req-1',
      author: 'dev',
      provider: 'github',
      created_at: '2026-12-01T00:00:00Z',
    },
  ],
  test_cases: [
    {
      id: 'tc-1',
      requirement_id: 'req-1',
      work_item_id: WORK_ITEM,
      title: '用例一',
      priority: 'high',
      status: 'verified',
      type: 'functional',
      result_count: 2,
      failed_or_blocked_results: 1,
      bug_ids: ['bug-1'],
    },
  ],
  defects: [
    {
      id: 'bug-1',
      requirement_id: 'req-1',
      work_item_id: 'bug-wi-1',
      title: '缺陷一',
      status: 'open',
      priority: 'high',
      link_type: 'relates_to',
      source: 'work_item_links',
      test_case_ids: ['tc-1'],
    },
  ],
  links: [
    { from_kind: 'requirement', from_id: 'req-1', to_kind: 'acceptance_criterion', to_id: 'req-1:0', source: 'work_item_acceptance_criteria' },
    { from_kind: 'requirement', from_id: 'req-1', to_kind: 'change', to_id: 'chg-1', source: 'git_work_item_link' },
    { from_kind: 'requirement', from_id: 'req-1', to_kind: 'test_case', to_id: 'tc-1', source: 'test_case_work_item' },
    { from_kind: 'requirement', from_id: 'req-1', to_kind: 'defect', to_id: 'bug-1', source: 'work_item_links' },
    { from_kind: 'test_case', from_id: 'tc-1', to_kind: 'defect', to_id: 'bug-1', source: 'test_run_result' },
  ],
};

const EMPTY_MATRIX = {
  project_id: 'proj-1',
  requirements: [],
  acceptance_criteria: [],
  changes: [],
  test_cases: [],
  defects: [],
  links: [],
};

const EVIDENCE = {
  pull_requests: [
    { id: 'pr-link-1', link_type: 'pull_request', external_id: '#42', title: 'PR 回链标题', url: PR_URL, branch: 'feat/req-1', provider: 'github' },
  ],
  commits: [],
  branches: [],
  pr_metrics: [
    { id: 'metric-1', pr_url: PR_URL, state: 'merged', repository_name: 'acme/repo', pr_number: 42, merged_at: '2026-12-02T00:00:00Z' },
  ],
  ci_checks: [{ id: 'ci-1', check_name: 'build', status: 'completed', conclusion: 'success' }],
};

const RUN_TRACE = {
  run: { id: 'run-1', status: 'completed', agent_name: 'codex', error: null, changed_files: ['src/a.ts'] },
  steps: [],
  attempts: [{ id: 'att-1', status: 'succeeded' }],
  approvals: [{ id: 'apr-1', title: '发布审批', status: 'approved', entity_type: 'coding_run' }],
  artifacts: [{ id: 'art-1', kind: 'patch', sha256: 'abcdef1234567890', pr_url: PR_URL }],
  summary: { duration_ms: 1200, step_count: 0, failed_step_count: 0, retry_count: 0, total_tokens: null, cost_usd: null },
};

function mockDefaults() {
  mockedProjects.mockResolvedValue(response(PROJECTS));
  mockedMatrix.mockResolvedValue(response(MATRIX));
  mockedRuns.mockResolvedValue(response({ items: [{ id: 'run-1', status: 'completed', agent_name: 'codex', error: null }], total: 1 }));
  mockedTrace.mockResolvedValue(response(RUN_TRACE));
  mockedGet.mockImplementation((url: string) => {
    if (url.includes('/coding-evidence')) return Promise.resolve(response(EVIDENCE));
    return Promise.resolve(response({}));
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  mockDefaults();
});

describe('Traceability page', () => {
  it('loads the real matrix and four node kinds without mock fallback data', async () => {
    render(<Traceability />);

    expect(await screen.findByRole('button', { name: '需求甲' })).toBeInTheDocument();
    expect(screen.getByLabelText('选择项目')).toHaveValue('proj-1');
    expect(screen.getByText('验收条款一')).toBeInTheDocument();
    expect(screen.getAllByText('实现需求甲').length).toBeGreaterThan(0);
    expect(screen.getByText('用例一')).toBeInTheDocument();
    expect(screen.getByText('缺陷一')).toBeInTheDocument();
    expect(screen.queryByText('AI 辅助需求拆分')).not.toBeInTheDocument();
    expect(screen.queryByText('RDTools 平台')).not.toBeInTheDocument();
    expect(mockedMatrix).toHaveBeenCalledWith('proj-1');
  });

  it('supports bidirectional traceability navigation between nodes', async () => {
    const user = userEvent.setup();
    render(<Traceability />);
    await user.click(await screen.findByRole('button', { name: '需求甲' }));

    expect(screen.getByText('出向链接（4）')).toBeInTheDocument();
    expect(screen.getByText('入向链接（0）')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '跳转：实现需求甲' }));
    expect(screen.getAllByRole('link', { name: PR_URL })[0]).toHaveAttribute('href', PR_URL);
    expect(screen.getByText('出向链接（0）')).toBeInTheDocument();
    expect(screen.getByText('入向链接（1）')).toBeInTheDocument();

    const defectPanel = screen.getByRole('region', { name: '缺陷' });
    await user.click(within(defectPanel).getByRole('button', { name: /缺陷一/ }));
    expect(screen.getByText('入向链接（2）')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '跳转：用例一' }));
    expect(screen.getByText('出向链接（1）')).toBeInTheDocument();
    expect(screen.getByText('入向链接（1）')).toBeInTheDocument();
  });

  it('shows an error with retry instead of mock data when the matrix request fails', async () => {
    const user = userEvent.setup();
    mockedMatrix.mockRejectedValueOnce({ response: { status: 403, data: { detail: '无权限查看该项目' } } });
    render(<Traceability />);

    expect(await screen.findByRole('alert')).toHaveTextContent('无权限查看该项目');
    expect(screen.queryByRole('button', { name: '需求甲' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /重试/ }));
    expect(await screen.findByRole('button', { name: '需求甲' })).toBeInTheDocument();
    await waitFor(() => expect(mockedMatrix).toHaveBeenCalledTimes(2));
  });

  it('renders honest empty states for empty matrix and empty runs', async () => {
    mockedMatrix.mockResolvedValue(response(EMPTY_MATRIX));
    mockedRuns.mockResolvedValue(response({ items: [], total: 0 }));
    render(<Traceability />);

    expect(await screen.findByText('该项目暂无追溯数据')).toBeInTheDocument();
    expect(screen.queryByText('AI 辅助需求拆分')).not.toBeInTheDocument();
  });

  it('shows coding evidence PR backlinks and run approvals/artifact PR links', async () => {
    const user = userEvent.setup();
    render(<Traceability />);
    await user.click(await screen.findByRole('button', { name: '需求甲' }));

    expect(await screen.findByText('PR 回链标题')).toBeInTheDocument();
    expect(screen.getByText(/已合并/)).toBeInTheDocument();
    expect(screen.getByText(/build/)).toBeInTheDocument();
    expect(mockedGet).toHaveBeenCalledWith(`/ai-governance/work-items/${WORK_ITEM}/coding-evidence`);

    await user.click(screen.getByRole('button', { name: /codex/ }));
    expect(await screen.findByText('发布审批')).toBeInTheDocument();
    expect(screen.getByText('审批记录（1）')).toBeInTheDocument();
    expect(screen.getByText('制品与 PR 回链（1）')).toBeInTheDocument();
    expect(screen.getByText(/不可见（需 ai_finops 显式授权）/)).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: PR_URL }).length).toBeGreaterThan(0);
  });

  it('exposes evidence errors with retry and AI gap analysis errors without fake output', async () => {
    const user = userEvent.setup();
    mockedGet.mockRejectedValueOnce({ response: { status: 403, data: { detail: '无权查看编码证据' } } });
    mockedGap.mockRejectedValueOnce({ response: { status: 503, data: { detail: 'AI 服务暂不可用' } } });
    render(<Traceability />);
    await user.click(await screen.findByRole('button', { name: '需求甲' }));

    expect(await screen.findByText('无权查看编码证据')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '刷新证据' }));
    expect(await screen.findByText('PR 回链标题')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /AI 缺口分析/ }));
    expect(await screen.findByText('AI 服务暂不可用')).toBeInTheDocument();
    expect(screen.queryByText(/建议优先为 P0\/P1 未覆盖需求补充测试用例/)).not.toBeInTheDocument();
  });
});
