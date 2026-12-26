import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import api, { automationsApi, projectsApi } from '../../api/client';
import GenericRules from '../../components/GenericRules';
import Automations from '../../pages/Automations';

vi.mock('../../api/client', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
    delete: vi.fn(),
  },
  projectsApi: {
    list: vi.fn(),
    aiSettings: vi.fn(),
  },
  automationsApi: {
    list: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    delete: vi.fn(),
    listRuns: vi.fn(),
    cancelRun: vi.fn(),
    retryRun: vi.fn(),
    simulate: vi.fn(),
  },
}));

const mockGet = vi.mocked(api.get);
const mockPost = vi.mocked(api.post);
const mockDelete = vi.mocked(api.delete);
const mockedProjects = vi.mocked(projectsApi);
const mockedAutomations = vi.mocked(automationsApi);

function response<T>(data: T) {
  return { data } as never;
}

const ruleA = {
  id: 'rule-a1',
  project_id: 'project-a',
  name: '高优提醒',
  trigger_event: 'work_item.status_changed',
  rql_condition: 'priority = high',
  actions: [{ type: 'notify_owner', params: { message: '请核对最新状态' } }],
  is_active: true,
};

const ruleB = {
  id: 'rule-b1',
  project_id: 'project-b',
  name: '项目B规则',
  trigger_event: 'work_item.created',
  rql_condition: 'type = bug',
  actions: [{ type: 'notify_reporter', params: {} }],
  is_active: false,
};

const executionA = {
  id: 'exec-a1',
  rule_id: 'rule-a1',
  project_id: 'project-a',
  trigger_event: 'work_item.status_changed',
  matched_items: 2,
  actions_executed: 0,
  dry_run: true,
  status: 'succeeded',
  summary: 'RQL 干跑完成',
};

function defaultGet() {
  mockGet.mockImplementation((url: string) => {
    if (url === '/automations-v2/projects/project-a/rules') return Promise.resolve(response([ruleA]));
    if (url === '/automations-v2/projects/project-a/executions') return Promise.resolve(response([executionA]));
    if (url === '/automations-v2/projects/project-b/rules') return Promise.resolve(response([ruleB]));
    if (url === '/automations-v2/projects/project-b/executions') return Promise.resolve(response([]));
    return Promise.reject(new Error(`unexpected GET ${url}`));
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  defaultGet();
  mockPost.mockResolvedValue(response({}));
  mockDelete.mockResolvedValue(response(null));
});

describe('GenericRules', () => {
  it('lists project rules and creates a multi-action rule through automations-v2', async () => {
    const user = userEvent.setup();
    const created = {
      ...ruleA,
      id: 'rule-new',
      name: '新规则',
      trigger_event: 'work_item.updated',
      rql_condition: 'priority = high AND type = bug',
      is_active: false,
      actions: [
        { type: 'notify_owner', params: { message: '请核对' } },
        { type: 'notify_reporter', params: { message: '报告人跟进' } },
      ],
    };
    mockPost.mockResolvedValue(response(created));

    render(<GenericRules projectId="project-a" />);

    expect((await screen.findAllByText('高优提醒')).length).toBeGreaterThan(0);
    expect(screen.getByText('priority = high')).toBeInTheDocument();
    expect(screen.getByText(/通知负责人：请核对最新状态/)).toBeInTheDocument();

    await user.type(screen.getByLabelText('规则名称'), '新规则');
    await user.selectOptions(screen.getByLabelText('触发器'), 'work_item.updated');
    await user.type(screen.getByLabelText('RQL 条件'), 'priority = high AND type = bug');
    await user.type(screen.getByLabelText('动作 1 通知内容'), '请核对');
    await user.click(screen.getByRole('button', { name: '添加动作' }));
    await user.selectOptions(screen.getByLabelText('动作 2 类型'), 'notify_reporter');
    await user.type(screen.getByLabelText('动作 2 通知内容'), '报告人跟进');
    await user.click(screen.getByLabelText('创建后启用'));
    await user.click(screen.getByRole('button', { name: '创建规则' }));

    await waitFor(() => expect(mockPost).toHaveBeenCalledWith('/automations-v2/projects/project-a/rules', {
      name: '新规则',
      trigger_event: 'work_item.updated',
      rql_condition: 'priority = high AND type = bug',
      is_active: false,
      actions: [
        { type: 'notify_owner', params: { message: '请核对' } },
        { type: 'notify_reporter', params: { message: '报告人跟进' } },
      ],
    }));
    expect(await screen.findByText('新规则')).toBeInTheDocument();
  });

  it('dry-runs a rule, shows the result and refreshes execution records', async () => {
    const user = userEvent.setup();
    mockPost.mockResolvedValue(response({ ...executionA, id: 'exec-a2', summary: 'RQL 干跑完成 · 已刷新' }));
    let executionCalls = 0;
    mockGet.mockImplementation((url: string) => {
      if (url === '/automations-v2/projects/project-a/rules') return Promise.resolve(response([ruleA]));
      if (url === '/automations-v2/projects/project-a/executions') {
        executionCalls += 1;
        return Promise.resolve(response(executionCalls > 1 ? [{ ...executionA, id: 'exec-a2', summary: 'RQL 干跑完成 · 已刷新' }] : [executionA]));
      }
      return Promise.reject(new Error(`unexpected GET ${url}`));
    });

    render(<GenericRules projectId="project-a" />);
    await screen.findAllByText('高优提醒');

    await user.click(screen.getByRole('button', { name: '试运行' }));

    await waitFor(() => expect(mockPost).toHaveBeenCalledWith('/automations-v2/rules/rule-a1/dry-run'));
    const result = await screen.findByRole('region', { name: '试运行结果 高优提醒' });
    expect(result).toHaveTextContent('匹配事项：2');
    expect(result).toHaveTextContent('已执行动作：0（试运行不投递通知）');
    expect((await screen.findAllByText('RQL 干跑完成 · 已刷新')).length).toBeGreaterThan(0);
    expect(executionCalls).toBeGreaterThanOrEqual(2);
  });

  it('requires confirmation before deleting and removes the rule after confirming', async () => {
    const user = userEvent.setup();

    render(<GenericRules projectId="project-a" />);
    await screen.findAllByText('高优提醒');

    await user.click(screen.getByRole('button', { name: '删除' }));
    const dialog = screen.getByRole('alertdialog', { name: '确认删除规则' });
    expect(dialog).toHaveTextContent('高优提醒');
    await user.click(screen.getByRole('button', { name: '取消' }));
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
    expect(mockDelete).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: '删除' }));
    await user.click(screen.getByRole('button', { name: '确认删除' }));

    await waitFor(() => expect(mockDelete).toHaveBeenCalledWith('/automations-v2/rules/rule-a1'));
    await waitFor(() => expect(screen.queryByText('高优提醒')).not.toBeInTheDocument());
  });

  it('clears the previous project immediately when switching projects', async () => {
    mockGet.mockImplementation((url: string) => {
      if (url === '/automations-v2/projects/project-a/rules') return Promise.resolve(response([ruleA]));
      if (url === '/automations-v2/projects/project-a/executions') return Promise.resolve(response([executionA]));
      if (url === '/automations-v2/projects/project-b/rules') return new Promise(() => {});
      if (url === '/automations-v2/projects/project-b/executions') return new Promise(() => {});
      return Promise.reject(new Error(`unexpected GET ${url}`));
    });

    const { rerender } = render(<GenericRules projectId="project-a" />);
    expect(await screen.findByText('priority = high')).toBeInTheDocument();
    expect(screen.getByText('RQL 干跑完成')).toBeInTheDocument();

    rerender(<GenericRules projectId="project-b" />);

    expect(screen.queryByText('priority = high')).not.toBeInTheDocument();
    expect(screen.queryByText('RQL 干跑完成')).not.toBeInTheDocument();
    expect(screen.getByText('正在加载通用规则…')).toBeInTheDocument();
    expect(screen.getByText('正在加载执行记录…')).toBeInTheDocument();
  });

  it('ignores a stale response from the previous project after switching', async () => {
    let resolveA: (value: unknown) => void = () => {};
    mockGet.mockImplementation((url: string) => {
      if (url === '/automations-v2/projects/project-a/rules') return new Promise((resolve) => { resolveA = resolve; });
      if (url === '/automations-v2/projects/project-a/executions') return Promise.resolve(response([executionA]));
      if (url === '/automations-v2/projects/project-b/rules') return Promise.resolve(response([ruleB]));
      if (url === '/automations-v2/projects/project-b/executions') return Promise.resolve(response([]));
      return Promise.reject(new Error(`unexpected GET ${url}`));
    });

    const { rerender } = render(<GenericRules projectId="project-a" />);
    await screen.findByText('RQL 干跑完成');

    rerender(<GenericRules projectId="project-b" />);
    expect(await screen.findByText('项目B规则')).toBeInTheDocument();

    resolveA(response([ruleA]));
    await waitFor(() => expect(mockGet).toHaveBeenCalledWith('/automations-v2/projects/project-a/rules'));
    expect(screen.getByText('项目B规则')).toBeInTheDocument();
    expect(screen.queryByText('高优提醒')).not.toBeInTheDocument();
    expect(screen.queryByText('priority = high')).not.toBeInTheDocument();
  });

  it('shows server validation and permission errors instead of hiding them', async () => {
    const user = userEvent.setup();
    mockPost.mockRejectedValue({ response: { status: 422, data: { detail: 'RQL 条件语法错误: 未知字段 statuss' } } });

    render(<GenericRules projectId="project-a" />);
    await screen.findAllByText('高优提醒');

    await user.type(screen.getByLabelText('规则名称'), '坏规则');
    await user.click(screen.getByRole('button', { name: '创建规则' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('RQL 条件语法错误: 未知字段 statuss');

    mockPost.mockRejectedValue({ response: { status: 403 } });
    await user.click(screen.getByRole('button', { name: '试运行' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('没有权限执行此操作，需要项目编辑权限。');
  });

  it('shows execution loading errors and lets the user retry', async () => {
    const user = userEvent.setup();
    let executionCalls = 0;
    mockGet.mockImplementation((url: string) => {
      if (url === '/automations-v2/projects/project-a/rules') return Promise.resolve(response([ruleA]));
      if (url === '/automations-v2/projects/project-a/executions') {
        executionCalls += 1;
        if (executionCalls === 1) return Promise.reject({ response: { status: 403 } });
        return Promise.resolve(response([executionA]));
      }
      return Promise.reject(new Error(`unexpected GET ${url}`));
    });

    render(<GenericRules projectId="project-a" />);

    expect(await screen.findByRole('alert')).toHaveTextContent('没有权限执行此操作，需要项目编辑权限。');
    await user.click(screen.getByRole('button', { name: '重试加载执行记录' }));

    expect(await screen.findByText('RQL 干跑完成')).toBeInTheDocument();
  });

  it('keeps the original Automations capabilities while embedding generic rules', async () => {
    mockedProjects.list.mockResolvedValue(response([{ id: 'project-a', name: '项目 A' }]));
    mockedProjects.aiSettings.mockResolvedValue(response({
      budget: { monthly_token_budget: null, monthly_budget_usd: null, warning_level: 'normal' },
    }));
    mockedAutomations.list.mockResolvedValue(response([{
      id: 'legacy-1',
      project_id: 'project-a',
      name: '旧版自动化',
      description: '保留原能力',
      trigger: 'status_changed',
      action: 'notify_owner',
      condition: '',
      action_config: '',
      is_active: true,
    }]));
    mockedAutomations.listRuns.mockResolvedValue(response([]));

    render(<Automations />);

    expect((await screen.findAllByText('旧版自动化')).length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: /新建规则/ })).toBeInTheDocument();
    expect(screen.getByText('通用站内通知规则')).toBeInTheDocument();
    expect((await screen.findAllByText('高优提醒')).length).toBeGreaterThan(0);
    expect(screen.getAllByText('规则数').length).toBeGreaterThan(0);
  });
});
