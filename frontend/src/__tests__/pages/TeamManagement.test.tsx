import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import TeamManagement from '../../pages/TeamManagement';
import { projectsApi, teamsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  projectsApi: { list: vi.fn() },
  teamsApi: {
    listMembers: vi.fn(),
    listCandidateUsers: vi.fn(),
    addMember: vi.fn(),
    updateMember: vi.fn(),
    removeMember: vi.fn(),
  },
}));

const mockedProjects = vi.mocked(projectsApi);
const mockedTeams = vi.mocked(teamsApi);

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
