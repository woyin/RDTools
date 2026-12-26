import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import TeamManagement from '../../pages/TeamManagement';
import { portfoliosApi, projectsApi, teamNormsApi, teamsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  projectsApi: { list: vi.fn() },
  portfoliosApi: { list: vi.fn() },
  teamNormsApi: {
    get: vi.fn(),
    put: vi.fn(),
  },
  teamsApi: {
    list: vi.fn(),
    create: vi.fn(),
    listMembers: vi.fn(),
    listCandidateUsers: vi.fn(),
    addMember: vi.fn(),
    updateMember: vi.fn(),
    removeMember: vi.fn(),
  },
}));

const mockedProjects = vi.mocked(projectsApi);
const mockedTeams = vi.mocked(teamsApi);
const mockedPortfolios = vi.mocked(portfoliosApi);

function response<T>(data: T) {
  return { data } as never;
}

async function openAddModal() {
  const user = userEvent.setup();
  render(<TeamManagement />);
  await user.click(await screen.findByRole('button', { name: '添加成员' }));
  return user;
}

describe('TeamManagement add member', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedProjects.list.mockResolvedValue(response([{ id: 'p-1', name: '项目甲' }]));
    mockedTeams.listMembers.mockResolvedValue(response([
      { id: 1, user_id: 101, username: '张三', role: 'member' },
    ]));
    mockedTeams.list.mockResolvedValue(response([]));
    mockedPortfolios.list.mockResolvedValue(response([]));
    mockedTeams.listCandidateUsers.mockResolvedValue(response([
      { id: 2, username: '李四', email: 'lisi@example.com' },
    ]));
  });

  it('loads candidates from the available-users endpoint, not the member list', async () => {
    await openAddModal();

    await screen.findByRole('option', { name: '李四 (lisi@example.com)' });
    expect(mockedTeams.listCandidateUsers).toHaveBeenCalledWith('p-1', { q: undefined, limit: 200 });
    expect(mockedTeams.listUsers).toBeUndefined();
  });

  it('shows the API error and does not insert a fake member row', async () => {
    mockedTeams.addMember.mockRejectedValue({
      response: { status: 409, data: { detail: '该用户已是项目成员' } },
    });
    const user = await openAddModal();
    await screen.findByRole('option', { name: '李四 (lisi@example.com)' });

    const form = screen.getByRole('button', { name: '添加' }).closest('form') as HTMLFormElement;
    const [userSelect] = within(form).getAllByRole('combobox');
    await user.selectOptions(userSelect, '2');
    await user.click(within(form).getByRole('button', { name: '添加' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('该用户已是项目成员');
    expect(mockedTeams.addMember).toHaveBeenCalledWith('p-1', { user_id: 2, role: 'member' });
    // 409 refreshes both lists instead of inserting the row locally.
    await waitFor(() => expect(mockedTeams.listCandidateUsers).toHaveBeenCalledTimes(2));
    expect(within(screen.getByRole('table')).queryByText('李四')).not.toBeInTheDocument();
  });

  it('renders an empty table and no mock names for an empty project', async () => {
    mockedProjects.list.mockResolvedValue(response([]));
    mockedTeams.listMembers.mockResolvedValue(response([]));

    render(<TeamManagement />);

    expect(await screen.findByText('暂无可管理项目')).toBeInTheDocument();
    expect(screen.getByText('请先选择项目')).toBeInTheDocument();
    for (const fakeName of ['张三', '李四', '智能客服系统']) {
      expect(screen.queryByText(fakeName)).not.toBeInTheDocument();
    }
  });

  it('surfaces a failed candidate load instead of falling back to mock users', async () => {
    mockedTeams.listCandidateUsers.mockRejectedValue({
      response: { status: 403, data: { detail: '当前角色没有执行该操作的权限' } },
    });
    await openAddModal();

    expect(await screen.findByRole('alert')).toHaveTextContent('当前角色没有执行该操作的权限');
    expect(screen.queryByRole('option', { name: /周八|吴九|郑十/ })).not.toBeInTheDocument();
  });

  it('keeps the member role unchanged when the update fails', async () => {
    mockedTeams.updateMember.mockRejectedValue({
      response: { status: 403, data: { detail: '当前角色没有执行该操作的权限' } },
    });
    const user = userEvent.setup();
    render(<TeamManagement />);

    await user.click(await screen.findByRole('button', { name: '更改角色' }));
    await user.click(screen.getByRole('button', { name: '管理员' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('更改角色失败：当前角色没有执行该操作的权限');
    const row = within(screen.getByRole('table')).getByText('张三').closest('tr') as HTMLElement;
    expect(within(row).getByText('成员')).toBeInTheDocument();
  });
});

describe('TeamManagement team norms', () => {
  const mockedNorms = vi.mocked(teamNormsApi);

  beforeEach(() => {
    vi.clearAllMocks();
    mockedProjects.list.mockResolvedValue(response([{ id: 'p-1', name: '项目甲' }]));
    mockedTeams.listMembers.mockResolvedValue(response([]));
    mockedTeams.list.mockResolvedValue(response([{ id: 't-1', name: '平台团队' }]));
    mockedPortfolios.list.mockResolvedValue(response([{ id: 'pf-1', name: '核心组合' }]));
    mockedNorms.get.mockResolvedValue(response({
      id: null, team_id: 't-1', project_id: 'p-1', norms: {}, version: 0, inherited_from: 'project_dod',
    }));
  });

  it('loads the project-scoped norm and explains the inherited default', async () => {
    render(<TeamManagement />);

    expect(await screen.findByText(/继承自项目 DoD 策略/)).toBeInTheDocument();
    expect(mockedNorms.get).toHaveBeenCalledWith('t-1', 'p-1');
    expect(screen.getByText(/生效优先级/)).toBeInTheDocument();
  });

  it('saves only the set norm keys with the loaded version', async () => {
    mockedNorms.put.mockResolvedValue(response({
      id: 'n-1', team_id: 't-1', project_id: 'p-1', norms: { enforce_on_done: false }, version: 1, updated_at: '2026-12-24T00:00:00Z',
    }));
    render(<TeamManagement />);
    await screen.findByText(/继承自项目 DoD 策略/);

    await userEvent.selectOptions(screen.getByLabelText('完成时强制门禁'), 'false');
    await userEvent.click(screen.getByRole('button', { name: '保存团队规范' }));

    await waitFor(() => expect(mockedNorms.put).toHaveBeenCalledWith('t-1', {
      norms: { enforce_on_done: false }, version: 0, project_id: 'p-1',
    }));
    expect(await screen.findByRole('status')).toHaveTextContent('团队规范已保存（版本 1）');
  });

  it('surfaces a 409 version conflict and reloads on demand', async () => {
    mockedNorms.put.mockRejectedValue({ response: { status: 409, data: { detail: '版本冲突' } } });
    render(<TeamManagement />);
    await screen.findByText(/继承自项目 DoD 策略/);

    await userEvent.click(screen.getByRole('button', { name: '保存团队规范' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('版本冲突');
    await userEvent.click(screen.getByRole('button', { name: '重新加载' }));
    await waitFor(() => expect(mockedNorms.get).toHaveBeenCalledTimes(2));
  });

  it('shows the 403 message when the caller may not write team norms', async () => {
    mockedNorms.put.mockRejectedValue({ response: { status: 403, data: { detail: '只有团队所有者或管理员可以修改团队规范' } } });
    render(<TeamManagement />);
    await screen.findByText(/继承自项目 DoD 策略/);

    await userEvent.click(screen.getByRole('button', { name: '保存团队规范' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('只有团队所有者或管理员可以修改团队规范');
  });

  it('preserves unknown norm keys on save and explains they are kept verbatim', async () => {
    mockedNorms.get.mockResolvedValue(response({
      id: 'n-1', team_id: 't-1', project_id: 'p-1',
      norms: { enforce_on_done: true, custom_flag: 'keep-me', nested: { a: 1 }, max_pending_reviews_warn: 'legacy' },
      version: 2, inherited_from: null,
    }));
    mockedNorms.put.mockResolvedValue(response({
      id: 'n-1', team_id: 't-1', project_id: 'p-1',
      norms: { enforce_on_done: false, custom_flag: 'keep-me', nested: { a: 1 }, max_pending_reviews_warn: 'legacy' },
      version: 3, updated_at: '2026-12-24T00:00:00Z',
    }));
    render(<TeamManagement />);

    expect(await screen.findByTestId('norms-unknown-notice')).toHaveTextContent('custom_flag、nested');
    await userEvent.selectOptions(screen.getByLabelText('完成时强制门禁'), 'false');
    await userEvent.click(screen.getByRole('button', { name: '保存团队规范' }));

    await waitFor(() => expect(mockedNorms.put).toHaveBeenCalledWith('t-1', {
      norms: { enforce_on_done: false, custom_flag: 'keep-me', nested: { a: 1 }, max_pending_reviews_warn: 'legacy' },
      version: 2,
      project_id: 'p-1',
    }));
  });

  it('removes only the cleared known key while keeping unknown keys', async () => {
    mockedNorms.get.mockResolvedValue(response({
      id: 'n-1', team_id: 't-1', project_id: 'p-1',
      norms: { enforce_on_done: true, max_pending_reviews_warn: 4, custom_flag: 'x' },
      version: 1, inherited_from: null,
    }));
    mockedNorms.put.mockResolvedValue(response({
      id: 'n-1', team_id: 't-1', project_id: 'p-1',
      norms: { custom_flag: 'x' }, version: 2, updated_at: '2026-12-24T00:00:00Z',
    }));
    render(<TeamManagement />);
    await screen.findByText(/已保存团队规范，版本 1/);

    await userEvent.selectOptions(screen.getByLabelText('完成时强制门禁'), '');
    await userEvent.clear(screen.getByLabelText('待评审告警阈值'));
    await userEvent.click(screen.getByRole('button', { name: '保存团队规范' }));

    await waitFor(() => expect(mockedNorms.put).toHaveBeenCalledWith('t-1', {
      norms: { custom_flag: 'x' }, version: 1, project_id: 'p-1',
    }));
  });

  it('creates a team with an optional portfolio and selects it', async () => {
    mockedTeams.create.mockResolvedValue(response({ id: 't-2', name: '新团队', key: 'NEW', portfolio_id: 'pf-1' }));
    render(<TeamManagement />);
    await screen.findByText(/继承自项目 DoD 策略/);

    await userEvent.click(screen.getByRole('button', { name: '新建团队' }));
    await userEvent.type(screen.getByLabelText('团队名称'), '新团队');
    await userEvent.type(screen.getByLabelText('团队标识'), 'new');
    await userEvent.selectOptions(screen.getByLabelText('所属组合（可选）'), 'pf-1');
    await userEvent.click(screen.getByRole('button', { name: '创建团队' }));

    await waitFor(() => expect(mockedTeams.create).toHaveBeenCalledWith({ name: '新团队', key: 'NEW', portfolio_id: 'pf-1' }));
    expect(await screen.findByRole('status')).toHaveTextContent('团队「新团队」已创建');
    await waitFor(() => expect(mockedNorms.get).toHaveBeenCalledWith('t-2', 'p-1'));
  });

  it('shows the 403 detail when the caller may not create a team', async () => {
    mockedTeams.create.mockRejectedValue({ response: { status: 403, data: { detail: '仅管理员或经理可创建团队' } } });
    render(<TeamManagement />);
    await screen.findByText(/继承自项目 DoD 策略/);

    await userEvent.click(screen.getByRole('button', { name: '新建团队' }));
    await userEvent.type(screen.getByLabelText('团队名称'), '无权限团队');
    await userEvent.type(screen.getByLabelText('团队标识'), 'DENIED');
    await userEvent.click(screen.getByRole('button', { name: '创建团队' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('创建团队失败：仅管理员或经理可创建团队');
    expect(screen.getByLabelText('团队名称')).toHaveValue('无权限团队');
  });

  it('reports a team list failure with retry', async () => {
    mockedTeams.list
      .mockRejectedValueOnce({ response: { status: 500, data: { detail: '团队服务不可用' } } })
      .mockResolvedValue(response([{ id: 't-1', name: '平台团队' }]));
    render(<TeamManagement />);

    expect(await screen.findByText(/团队列表加载失败：团队服务不可用/)).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole('button', { name: '重试' })[0]);
    expect(await screen.findByRole('option', { name: '平台团队' })).toBeInTheDocument();
  });
});
