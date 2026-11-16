import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AdminUsers from '../../pages/AdminUsers';
import { adminUsersApi } from '../../api/client';
import useAuth from '../../hooks/useAuth';

vi.mock('../../api/client', () => ({
  adminUsersApi: { list: vi.fn(), create: vi.fn(), update: vi.fn(), resetPassword: vi.fn() },
}));

vi.mock('../../hooks/useAuth', () => ({ default: vi.fn() }));

const mockedApi = vi.mocked(adminUsersApi);
const mockedUseAuth = vi.mocked(useAuth);

const USERS = [
  { id: 'u-1', username: 'alice', email: 'alice@example.com', full_name: 'Alice', role: 'developer', is_active: true, must_change_password: true, created_at: '2026-01-01T00:00:00' },
];

function authAs(role: string) {
  mockedUseAuth.mockReturnValue({
    user: { id: 'admin-1', role },
    loading: false,
    login: vi.fn(),
    logout: vi.fn(),
    refreshUser: vi.fn(),
    roleLabel: '',
    isAuthenticated: true,
  });
}

async function fillCreateForm(password: string) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText('用户名'), 'bob');
  await user.type(screen.getByLabelText('邮箱'), 'bob@example.com');
  await user.type(screen.getByLabelText('初始密码'), password);
  return user;
}

describe('AdminUsers', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    authAs('admin');
    mockedApi.list.mockResolvedValue({ data: USERS } as never);
    mockedApi.create.mockResolvedValue({ data: USERS[0] } as never);
  });

  it('lists accounts returned by the admin endpoint', async () => {
    render(<AdminUsers />);

    expect(await screen.findByTestId('admin-user-row')).toHaveTextContent('Alice');
    expect(mockedApi.list).toHaveBeenCalledWith({
      include_inactive: true,
      limit: 20,
      offset: 0,
      q: undefined,
    });
    expect(screen.getByText('待改密')).toBeInTheDocument();
  });

  it('creates an account that must change its password by default', async () => {
    render(<AdminUsers />);
    await screen.findByTestId('admin-user-row');

    const user = await fillCreateForm('Str0ng-Pass!');
    await user.click(screen.getByRole('button', { name: '创建账号' }));

    await waitFor(() => expect(mockedApi.create).toHaveBeenCalledWith({
      username: 'bob',
      email: 'bob@example.com',
      full_name: null,
      role: 'developer',
      password: 'Str0ng-Pass!',
      must_change_password: true,
    }));
    expect(await screen.findByRole('status')).toHaveTextContent('账号 bob 已创建');
  });

  it('sends must_change_password false when the administrator clears the checkbox', async () => {
    render(<AdminUsers />);
    await screen.findByTestId('admin-user-row');

    const user = await fillCreateForm('Str0ng-Pass!');
    await user.click(screen.getByRole('checkbox', { name: /要求首次登录后修改密码/ }));
    await user.click(screen.getByRole('button', { name: '创建账号' }));

    await waitFor(() => expect(mockedApi.create).toHaveBeenCalledWith(
      expect.objectContaining({ must_change_password: false }),
    ));
  });

  it('shows the backend error and keeps the form on a duplicate account', async () => {
    mockedApi.create.mockRejectedValue({ response: { status: 409, data: { detail: '用户名或邮箱已存在' } } });

    render(<AdminUsers />);
    await screen.findByTestId('admin-user-row');

    const user = await fillCreateForm('Str0ng-Pass!');
    await user.click(screen.getByRole('button', { name: '创建账号' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('用户名或邮箱已存在');
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.getByLabelText('用户名')).toHaveValue('bob');
  });

  it('surfaces a list failure instead of an empty table', async () => {
    mockedApi.list.mockRejectedValue({ response: { status: 403, data: { detail: '仅系统管理员可管理用户' } } });

    render(<AdminUsers />);

    expect(await screen.findByRole('alert')).toHaveTextContent('用户列表加载失败：仅系统管理员可管理用户');
  });

  it('refuses to render the admin form for a non-admin account', async () => {
    authAs('developer');

    render(<AdminUsers />);

    expect(screen.getByRole('alert')).toHaveTextContent('仅系统管理员可管理用户');
    expect(mockedApi.list).not.toHaveBeenCalled();
  });
});
