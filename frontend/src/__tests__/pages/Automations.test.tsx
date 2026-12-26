import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Automations from '../../pages/Automations';
import { automationsApi, projectsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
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
  projectsApi: { list: vi.fn(), aiSettings: vi.fn() },
}));

vi.mock('../../components/GenericRules', () => ({
  default: () => <div data-testid="generic-rules" />,
}));

const mockedProjects = vi.mocked(projectsApi);
const mockedAutomations = vi.mocked(automationsApi);

const PROJECT = { id: 'proj-1', name: '项目一' };

function rule(overrides: Record<string, unknown> = {}) {
  return {
    id: 'rule-1',
    project_id: 'proj-1',
    name: '规则',
    trigger: 'status_changed',
    action: 'notify_owner',
    is_active: true,
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedProjects.list.mockResolvedValue({ data: [PROJECT] } as never);
  mockedProjects.aiSettings.mockResolvedValue({ data: { budget: { monthly_token_budget: null, monthly_budget_usd: null, warning_level: 'normal' } } } as never);
  mockedAutomations.list.mockResolvedValue({ data: [] } as never);
  mockedAutomations.listRuns.mockResolvedValue({ data: [] } as never);
  mockedAutomations.create.mockResolvedValue({ data: rule({ id: 'rule-new' }) } as never);
});

async function openCreateModal() {
  render(<Automations />);
  const openButton = await screen.findByRole('button', { name: /新建规则/ });
  await waitFor(() => expect(openButton).not.toBeDisabled());
  fireEvent.click(openButton);
  return screen.findByText('新建自动化规则');
}

describe('Automations 报告触发器配置', () => {
  it('提供周报、试点定时与迭代关闭触发器选项', async () => {
    await openCreateModal();
    const triggerSelect = screen.getByLabelText('触发器') as HTMLSelectElement;
    const values = Array.from(triggerSelect.options).map((option) => option.value);
    expect(values).toEqual(expect.arrayContaining(['weekly_schedule', 'pilot_schedule', 'sprint_closed']));
    expect(triggerSelect.textContent).toContain('每周一 09:00（UTC）');
    expect(triggerSelect.textContent).toContain('试点报告');
    expect(triggerSelect.textContent).toContain('迭代关闭');
  });

  it('选择试点定时后提交 pilot_schedule + kind=pilot_report 且默认停用', async () => {
    await openCreateModal();
    fireEvent.change(screen.getByLabelText('名称'), { target: { value: '试点报告定时' } });
    fireEvent.change(screen.getByLabelText('触发器'), { target: { value: 'pilot_schedule' } });
    const kindSelect = screen.getByLabelText('AI 草稿类型') as HTMLSelectElement;
    expect(kindSelect.value).toBe('pilot_report');
    expect(kindSelect.textContent).toContain('试点报告');
    expect(screen.getByText(/生成最近 30 天（截至昨天）的试点报告草稿/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '创建' }));
    await waitFor(() => expect(mockedAutomations.create).toHaveBeenCalledTimes(1));
    expect(mockedAutomations.create).toHaveBeenCalledWith(expect.objectContaining({
      project_id: 'proj-1',
      name: '试点报告定时',
      trigger: 'pilot_schedule',
      action: 'generate_ai_draft',
      action_config: JSON.stringify({ kind: 'pilot_report' }),
      is_active: false,
    }));
  });

  it('选择迭代关闭后提交 sprint_closed + kind=retrospective_report 且默认停用', async () => {
    await openCreateModal();
    fireEvent.change(screen.getByLabelText('名称'), { target: { value: '迭代复盘' } });
    fireEvent.change(screen.getByLabelText('触发器'), { target: { value: 'sprint_closed' } });
    const kindSelect = screen.getByLabelText('AI 草稿类型') as HTMLSelectElement;
    expect(kindSelect.value).toBe('retrospective_report');
    expect(kindSelect.textContent).toContain('迭代复盘');
    expect(screen.getByText(/迭代完成时生成该迭代的复盘报告草稿/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '创建' }));
    await waitFor(() => expect(mockedAutomations.create).toHaveBeenCalledTimes(1));
    expect(mockedAutomations.create).toHaveBeenCalledWith(expect.objectContaining({
      trigger: 'sprint_closed',
      action: 'generate_ai_draft',
      action_config: JSON.stringify({ kind: 'retrospective_report' }),
      is_active: false,
    }));
  });

  it('选择周报定时仍提交 weekly_schedule + kind=weekly_report', async () => {
    await openCreateModal();
    fireEvent.change(screen.getByLabelText('名称'), { target: { value: '项目周报' } });
    fireEvent.change(screen.getByLabelText('触发器'), { target: { value: 'weekly_schedule' } });
    expect((screen.getByLabelText('AI 草稿类型') as HTMLSelectElement).value).toBe('weekly_report');
    fireEvent.click(screen.getByRole('button', { name: '创建' }));
    await waitFor(() => expect(mockedAutomations.create).toHaveBeenCalledTimes(1));
    expect(mockedAutomations.create).toHaveBeenCalledWith(expect.objectContaining({
      trigger: 'weekly_schedule',
      action: 'generate_ai_draft',
      action_config: JSON.stringify({ kind: 'weekly_report' }),
      is_active: false,
    }));
  });

  it('AI 触发器切回普通触发器会退回 notify_owner 并清空 kind 配置', async () => {
    await openCreateModal();
    fireEvent.change(screen.getByLabelText('名称'), { target: { value: '普通规则' } });
    fireEvent.change(screen.getByLabelText('触发器'), { target: { value: 'sprint_closed' } });
    expect((screen.getByLabelText('动作') as HTMLSelectElement).value).toBe('generate_ai_draft');
    fireEvent.change(screen.getByLabelText('触发器'), { target: { value: 'status_changed' } });
    expect((screen.getByLabelText('动作') as HTMLSelectElement).value).toBe('notify_owner');
    fireEvent.click(screen.getByRole('button', { name: '创建' }));
    await waitFor(() => expect(mockedAutomations.create).toHaveBeenCalledTimes(1));
    expect(mockedAutomations.create).toHaveBeenCalledWith(expect.objectContaining({
      trigger: 'status_changed',
      action: 'notify_owner',
      action_config: '',
      is_active: true,
    }));
  });

  it('在规则详情中正确展示试点定时与迭代关闭的中文标签', async () => {
    mockedAutomations.list.mockResolvedValue({
      data: [
        rule({ id: 'rule-pilot', name: '试点定时', trigger: 'pilot_schedule', action: 'generate_ai_draft', action_config: '{"kind":"pilot_report"}', is_active: false }),
        rule({ id: 'rule-sprint', name: '迭代复盘', trigger: 'sprint_closed', action: 'generate_ai_draft', action_config: '{"kind":"retrospective_report"}', is_active: false }),
      ],
    } as never);
    render(<Automations />);
    await screen.findByRole('heading', { name: '试点定时' });
    expect(screen.getByText('每周一 09:00（UTC）· 试点报告')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /迭代复盘/ }));
    expect(await screen.findByText('迭代关闭')).toBeInTheDocument();
    expect(screen.getByText(/周报与试点报告每周一 09:00 UTC 生成/)).toBeInTheDocument();
  });

  it('创建失败时展示后端 detail', async () => {
    mockedAutomations.create.mockRejectedValue({ response: { data: { detail: 'AI 草稿仅支持事项变更、每周/试点定时触发或迭代关闭触发' } } } as never);
    await openCreateModal();
    fireEvent.change(screen.getByLabelText('名称'), { target: { value: '失败规则' } });
    fireEvent.click(screen.getByRole('button', { name: '创建' }));
    expect(await screen.findByText('AI 草稿仅支持事项变更、每周/试点定时触发或迭代关闭触发')).toBeInTheDocument();
  });
});
