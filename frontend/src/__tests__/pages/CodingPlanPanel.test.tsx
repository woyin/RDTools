import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import CodingPlanPanel from '../../components/CodingPlanPanel';

const { apiGet, apiPost } = vi.hoisted(() => ({ apiGet: vi.fn(), apiPost: vi.fn() }));

vi.mock('../../api/client', () => ({
  default: { get: apiGet, post: apiPost },
}));

const ITEM = 'item-1';
const PROJECT = 'project-1';
const REPO = 'repo-1';

function makePlan(overrides: Record<string, unknown> = {}) {
  return {
    work_item_id: ITEM,
    project_id: PROJECT,
    revision: 3,
    generated_at: '2026-01-01T00:00:00Z',
    status: 'ready_for_review',
    ready: true,
    requires_approval: true,
    auto_execute: false,
    spec: { source: 'work_item_spec_gate', ready: true, missing_fields: [], revision: 2, confirmed: true },
    dod: { policy_enforced: false, enabled_clauses: [], clauses: [], missing_clauses: [] },
    context: { sources: 1, shared_contexts: 0, decisions: 0, wiki_items: 0, defects: 0, evidence: 0, truncated: false, redacted: false },
    blockers: [],
    objective: '实现登录审计',
    constraints: ['仅生成计划，不自动执行编码任务', '执行前必须完成人工审批'],
    tests: ['单元测试覆盖登录审计'],
    acceptance: ['审计日志可查询'],
    tasks: [
      { id: 't1', title: '确认规格、约束与上下文', description: '核对目标', constraints: [], tests: [], acceptance: [], done_when: ['规格已核对'], requires_approval: false },
      { id: 't8', title: '提交人工审批与验收证据', description: '提交人工审批', constraints: [], tests: [], acceptance: [], done_when: ['人工审批已通过'], requires_approval: true },
    ],
    draft: {
      endpoint: `/api/v1/projects/${PROJECT}/coding-agent-runs`,
      method: 'POST',
      valid: true,
      requires_approval: true,
      executed: false,
      payload: {
        project_id: PROJECT,
        repository_id: REPO,
        work_item_id: ITEM,
        prompt: '审批要求：仅用于审阅。\n任务目标：实现登录审计',
        timeout_seconds: 1800,
      },
    },
    limits: { max_items: 8, max_chars: 1500 },
    truncated: false,
    redacted: false,
    ...overrides,
  };
}

function makeBlockedPlan() {
  return makePlan({
    status: 'blocked',
    ready: false,
    blockers: [{ code: 'repository_missing', message: '项目没有关联仓库，无法生成合法编码运行草稿' }],
    draft: {
      endpoint: `/api/v1/projects/${PROJECT}/coding-agent-runs`,
      method: 'POST',
      valid: false,
      requires_approval: true,
      executed: false,
      payload: {
        project_id: PROJECT,
        repository_id: null,
        work_item_id: ITEM,
        prompt: '审批要求：仅用于审阅。',
        timeout_seconds: 1800,
      },
    },
  });
}

function mockPlan(plan: Record<string, unknown>) {
  apiGet.mockImplementation((url: string) => {
    if (url.includes('/coding-plan')) return Promise.resolve({ data: plan });
    if (url === '/repos') return Promise.resolve({ data: [] });
    return Promise.reject(new Error(`unexpected url ${url}`));
  });
}

describe('CodingPlanPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    apiPost.mockResolvedValue({ data: { id: 'run-123', status: 'pending', work_item_id: ITEM } });
  });

  it('loads the plan only after clicking and renders blockers, objective, tasks, constraints and acceptance', async () => {
    mockPlan(makePlan({
      blockers: [{ code: 'spec_unconfirmed', message: '项目要求启动前确认规格门禁' }],
      status: 'blocked',
      ready: false,
    }));
    const user = userEvent.setup();
    render(<CodingPlanPanel workItemId={ITEM} />);

    expect(apiGet).not.toHaveBeenCalled();
    await user.click(screen.getByTestId('coding-plan-load'));

    expect(await screen.findByTestId('coding-plan-objective')).toHaveTextContent('实现登录审计');
    expect(screen.getByTestId('coding-plan-blockers')).toHaveTextContent('项目要求启动前确认规格门禁');
    expect(screen.getByTestId('coding-plan-tasks')).toHaveTextContent('确认规格、约束与上下文');
    expect(screen.getByTestId('coding-plan-tasks')).toHaveTextContent('需人工审批');
    expect(screen.getByTestId('coding-plan-constraints')).toHaveTextContent('仅生成计划，不自动执行编码任务');
    expect(screen.getByTestId('coding-plan-acceptance')).toHaveTextContent('审计日志可查询');
    expect(screen.getByTestId('coding-plan-panel')).toHaveTextContent('不自动执行');
    expect(apiGet).toHaveBeenCalledWith('/ai-governance/work-items/item-1/coding-plan');
    expect(apiPost).not.toHaveBeenCalled();
  });

  it('allows editing the draft, requires explicit confirmation, posts valid parameters and shows the run id', async () => {
    mockPlan(makePlan());
    const user = userEvent.setup();
    render(<CodingPlanPanel workItemId={ITEM} />);
    await user.click(screen.getByTestId('coding-plan-load'));
    await screen.findByTestId('coding-plan-draft');

    const prompt = screen.getByTestId('coding-plan-prompt');
    await user.clear(prompt);
    await user.type(prompt, '只修改登录审计模块');
    const timeout = screen.getByTestId('coding-plan-timeout');
    await user.clear(timeout);
    await user.type(timeout, '900');

    await user.click(screen.getByTestId('coding-plan-submit'));
    expect(screen.getByTestId('coding-plan-confirm-dialog')).toBeInTheDocument();
    expect(apiPost).not.toHaveBeenCalled();

    await user.click(screen.getByTestId('coding-plan-cancel'));
    expect(screen.queryByTestId('coding-plan-confirm-dialog')).not.toBeInTheDocument();
    expect(apiPost).not.toHaveBeenCalled();

    await user.click(screen.getByTestId('coding-plan-submit'));
    await user.click(screen.getByTestId('coding-plan-confirm'));

    await waitFor(() => expect(apiPost).toHaveBeenCalledTimes(1));
    expect(apiPost).toHaveBeenCalledWith('/projects/project-1/coding-agent-runs', {
      project_id: PROJECT,
      repository_id: REPO,
      work_item_id: ITEM,
      prompt: '只修改登录审计模块',
      timeout_seconds: 900,
    });
    expect(await screen.findByTestId('coding-plan-run-id')).toHaveTextContent('run-123');
    expect(screen.getByTestId('coding-plan-submit')).toBeDisabled();
    await user.click(screen.getByTestId('coding-plan-submit'));
    expect(apiPost).toHaveBeenCalledTimes(1);
  });

  it('rejects invalid draft parameters before confirmation', async () => {
    mockPlan(makePlan());
    const user = userEvent.setup();
    render(<CodingPlanPanel workItemId={ITEM} />);
    await user.click(screen.getByTestId('coding-plan-load'));
    await screen.findByTestId('coding-plan-draft');

    const timeout = screen.getByTestId('coding-plan-timeout');
    await user.clear(timeout);
    await user.type(timeout, '30');
    expect(screen.getByTestId('coding-plan-draft-hint')).toHaveTextContent('60 到 14400');
    expect(screen.getByTestId('coding-plan-submit')).toBeDisabled();

    await user.clear(timeout);
    await user.type(timeout, '1800');
    const prompt = screen.getByTestId('coding-plan-prompt');
    await user.clear(prompt);
    expect(screen.getByTestId('coding-plan-draft-hint')).toHaveTextContent('请填写执行提示词');
    expect(screen.getByTestId('coding-plan-submit')).toBeDisabled();
    expect(apiPost).not.toHaveBeenCalled();
  });

  it('loads real project repositories when the repository is missing and submits the selected one', async () => {
    apiGet.mockImplementation((url: string) => {
      if (url.includes('/coding-plan')) return Promise.resolve({ data: makeBlockedPlan() });
      if (url === '/repos') {
        return Promise.resolve({ data: [
          { id: 'repo-a', name: '核心仓库', url: 'https://git.example.test/core.git', default_branch: 'main' },
          { id: 'repo-b', name: '文档仓库', url: 'https://git.example.test/docs.git', default_branch: 'main' },
        ] });
      }
      return Promise.reject(new Error(`unexpected url ${url}`));
    });
    const user = userEvent.setup();
    render(<CodingPlanPanel workItemId={ITEM} />);
    await user.click(screen.getByTestId('coding-plan-load'));

    const select = await screen.findByTestId('coding-plan-repository');
    expect(apiGet).toHaveBeenCalledWith('/repos', { params: { project_id: PROJECT } });
    expect(screen.getByTestId('coding-plan-submit')).toBeDisabled();
    await user.selectOptions(select, 'repo-b');
    expect(screen.getByTestId('coding-plan-submit')).toBeEnabled();

    await user.click(screen.getByTestId('coding-plan-submit'));
    await user.click(screen.getByTestId('coding-plan-confirm'));
    await waitFor(() => expect(apiPost).toHaveBeenCalledTimes(1));
    expect(apiPost).toHaveBeenCalledWith('/projects/project-1/coding-agent-runs', expect.objectContaining({
      repository_id: 'repo-b',
      work_item_id: ITEM,
      project_id: PROJECT,
      timeout_seconds: 1800,
    }));
  });

  it('shows an empty repository state when the project has no repositories', async () => {
    apiGet.mockImplementation((url: string) => {
      if (url.includes('/coding-plan')) return Promise.resolve({ data: makeBlockedPlan() });
      if (url === '/repos') return Promise.resolve({ data: [] });
      return Promise.reject(new Error('unexpected'));
    });
    const user = userEvent.setup();
    render(<CodingPlanPanel workItemId={ITEM} />);
    await user.click(screen.getByTestId('coding-plan-load'));
    expect(await screen.findByTestId('coding-plan-repos-empty')).toHaveTextContent('尚未关联仓库');
    expect(screen.getByTestId('coding-plan-submit')).toBeDisabled();
  });

  it('shows error and empty states', async () => {
    apiGet.mockRejectedValueOnce(new Error('计划服务不可用'));
    const user = userEvent.setup();
    const { rerender } = render(<CodingPlanPanel workItemId={ITEM} />);
    await user.click(screen.getByTestId('coding-plan-load'));
    expect(await screen.findByTestId('coding-plan-error')).toHaveTextContent('计划服务不可用');

    mockPlan(makePlan({
      objective: '',
      tasks: [],
      constraints: [],
      acceptance: [],
      tests: [],
      blockers: [],
    }));
    rerender(<CodingPlanPanel workItemId="item-2" />);
    await user.click(screen.getByTestId('coding-plan-load'));
    expect(await screen.findByTestId('coding-plan-objective')).toHaveTextContent('暂无目标');
    expect(screen.getByTestId('coding-plan-tasks')).toHaveTextContent('暂无任务');
    expect(screen.getByTestId('coding-plan-constraints')).toHaveTextContent('暂无约束');
    expect(screen.getByTestId('coding-plan-acceptance')).toHaveTextContent('暂无验收标准');
  });

  it('isolates state when switching items and ignores stale responses', async () => {
    let resolveOld: (value: unknown) => void = () => undefined;
    const oldPlan = new Promise((resolve) => { resolveOld = resolve; });
    const newPlan = makePlan({ work_item_id: 'item-2', objective: '新事项目标' });
    apiGet.mockImplementation((url: string) => {
      if (url.includes('/item-1/coding-plan')) return oldPlan;
      if (url.includes('/item-2/coding-plan')) return Promise.resolve({ data: newPlan });
      return Promise.reject(new Error('unexpected'));
    });
    const user = userEvent.setup();
    const { rerender } = render(<CodingPlanPanel workItemId="item-1" />);
    await user.click(screen.getByTestId('coding-plan-load'));
    expect(screen.getByTestId('coding-plan-loading')).toBeInTheDocument();

    rerender(<CodingPlanPanel workItemId="item-2" />);
    expect(screen.getByTestId('coding-plan-load')).toBeInTheDocument();
    expect(screen.queryByTestId('coding-plan-objective')).not.toBeInTheDocument();

    await act(async () => {
      resolveOld({ data: makePlan({ objective: '旧事项目标' }) });
      await Promise.resolve();
    });
    expect(screen.queryByText('旧事项目标')).not.toBeInTheDocument();

    await user.click(screen.getByTestId('coding-plan-load'));
    expect(await screen.findByTestId('coding-plan-objective')).toHaveTextContent('新事项目标');
  });

  it('keeps the dialog open and shows an error when submission fails, then retries once', async () => {
    mockPlan(makePlan());
    apiPost.mockRejectedValueOnce(new Error('无权限创建编码运行'));
    const user = userEvent.setup();
    render(<CodingPlanPanel workItemId={ITEM} />);
    await user.click(screen.getByTestId('coding-plan-load'));
    await screen.findByTestId('coding-plan-draft');
    await user.click(screen.getByTestId('coding-plan-submit'));
    await user.click(screen.getByTestId('coding-plan-confirm'));

    expect(await screen.findByTestId('coding-plan-submit-error')).toHaveTextContent('无权限创建编码运行');
    expect(within(screen.getByTestId('coding-plan-confirm-dialog')).getByText('无权限创建编码运行')).toBeInTheDocument();
    expect(apiPost).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('coding-plan-submit')).not.toBeDisabled();
  });

  it('prevents duplicate submission while the request is pending', async () => {
    mockPlan(makePlan());
    let resolvePost: (value: unknown) => void = () => undefined;
    const pending = new Promise((resolve) => { resolvePost = resolve; });
    apiPost.mockReturnValue(pending);
    const user = userEvent.setup();
    render(<CodingPlanPanel workItemId={ITEM} />);
    await user.click(screen.getByTestId('coding-plan-load'));
    await screen.findByTestId('coding-plan-draft');
    await user.click(screen.getByTestId('coding-plan-submit'));
    const confirm = screen.getByTestId('coding-plan-confirm');
    await user.click(confirm);
    expect(screen.getByTestId('coding-plan-confirm')).toBeDisabled();
    expect(apiPost).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolvePost({ data: { id: 'run-pending', status: 'pending' } });
      await Promise.resolve();
    });
    expect(await screen.findByTestId('coding-plan-run-id')).toHaveTextContent('run-pending');
    expect(apiPost).toHaveBeenCalledTimes(1);
  });
});
