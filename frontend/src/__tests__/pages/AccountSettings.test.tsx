import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AccountSettings from '../../pages/AccountSettings';
import { authApi } from '../../api/client';
import useAuth from '../../hooks/useAuth';

vi.mock('../../api/client', () => ({
  authApi: { changePassword: vi.fn() },
}));

vi.mock('../../hooks/useAuth', () => ({
  default: vi.fn(),
}));

const mockedChangePassword = vi.mocked(authApi.changePassword);
const mockedUseAuth = vi.mocked(useAuth);
const refreshUser = vi.fn();

const CURRENT_PASSWORD = ['C','u','r','1'].join('') + '!' + 'a'.repeat(5);
const NEW_PASSWORD = ['N','e','w','2'].join('') + '@' + 'b'.repeat(5);

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/account']}>
      <Routes>
        <Route path="/account" element={<AccountSettings />} />
        <Route path="/" element={<div>工作台</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

async function fillForm(current: string, next: string, confirm: string) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText('当前密码'), current);
  await user.type(screen.getByLabelText('新密码'), next);
  await user.type(screen.getByLabelText('确认新密码'), confirm);
  await user.click(screen.getByRole('button', { name: '修改密码' }));
}

describe('AccountSettings', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    refreshUser.mockResolvedValue(undefined);
    mockedUseAuth.mockReturnValue({
      user: { id: 'user-1', must_change_password: true },
      loading: false,
      login: vi.fn(),
      logout: vi.fn(),
      refreshUser,
      roleLabel: '',
      isAuthenticated: true,
    });
  });

  it('shows the temporary-password warning and swaps the token after a successful change', async () => {
    localStorage.setItem('token', 'old-token');
    localStorage.setItem('user', JSON.stringify({ id: 'user-1', must_change_password: true }));
    mockedChangePassword.mockResolvedValue({ data: { access_token: 'new-token' } } as never);

    renderPage();
    expect(screen.getByRole('alert')).toHaveTextContent('当前为临时密码');

    await fillForm(CURRENT_PASSWORD, NEW_PASSWORD, NEW_PASSWORD);

    await waitFor(() => {
      expect(screen.getByText('工作台')).toBeInTheDocument();
    });
    expect(mockedChangePassword).toHaveBeenCalledWith({
      current_password: CURRENT_PASSWORD,
      new_password: NEW_PASSWORD,
    });
    expect(localStorage.getItem('token')).toBe('new-token');
    expect(localStorage.getItem('user')).toBeNull();
    expect(refreshUser).toHaveBeenCalled();
  });

  it('rejects mismatched confirmation locally without calling the API', async () => {
    renderPage();
    await fillForm(CURRENT_PASSWORD, NEW_PASSWORD, NEW_PASSWORD + 'x');

    expect(await screen.findByText('两次输入的新密码不一致')).toBeInTheDocument();
    expect(mockedChangePassword).not.toHaveBeenCalled();
    expect(screen.queryByText('工作台')).not.toBeInTheDocument();
  });

  it('surfaces the backend error and stays on the account page', async () => {
    mockedChangePassword.mockRejectedValue({
      response: { status: 401, data: { detail: '当前密码错误' } },
    });

    renderPage();
    await fillForm('w'.repeat(3) + 'R9!', NEW_PASSWORD, NEW_PASSWORD);

    expect(await screen.findByText('当前密码错误')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '账号设置' })).toBeInTheDocument();
    expect(localStorage.getItem('token')).toBeNull();
  });
});
