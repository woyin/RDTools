import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import Login from '../../pages/Login';

const { loginMock, refreshUserMock, mfaVerifyMock, meMock } = vi.hoisted(() => ({
  loginMock: vi.fn(),
  refreshUserMock: vi.fn(),
  mfaVerifyMock: vi.fn(),
  meMock: vi.fn(),
}));

vi.mock('../../api/client', () => ({
  authApi: { mfaVerify: mfaVerifyMock, me: meMock },
}));

vi.mock('../../hooks/useAuth', () => ({
  default: () => ({ login: loginMock, refreshUser: refreshUserMock }),
}));

function renderLogin() {
  return render(
    <MemoryRouter initialEntries={['/login']}>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/account" element={<div>账号设置页</div>} />
        <Route path="/" element={<div>工作台</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

async function submitPasswordLogin() {
  const user = userEvent.setup();
  await user.type(screen.getByPlaceholderText('请输入用户名'), 'admin');
  await user.type(screen.getByPlaceholderText('请输入密码'), 'pw');
  await user.click(screen.getByRole('button', { name: '登录' }));
}

describe('Login landing route', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    refreshUserMock.mockResolvedValue(undefined);
  });

  it('lands on account settings when the temporary password must change', async () => {
    loginMock.mockResolvedValue({
      data: { access_token: 'access-1', must_change_password: true, mfa_required: false },
    });
    renderLogin();
    await submitPasswordLogin();
    expect(await screen.findByText('账号设置页')).toBeInTheDocument();
  });

  it('lands on the workspace for a normal login', async () => {
    loginMock.mockResolvedValue({ data: { access_token: 'access-1', must_change_password: false } });
    renderLogin();
    await submitPasswordLogin();
    expect(await screen.findByText('工作台')).toBeInTheDocument();
  });

  it('reads must_change_password from /auth/me after MFA verification', async () => {
    loginMock.mockResolvedValue({ data: { mfa_required: true, pending_token: 'pending-1' } });
    mfaVerifyMock.mockResolvedValue({ data: { access_token: 'access-2' } });
    meMock.mockResolvedValue({ data: { must_change_password: true } });
    renderLogin();
    await submitPasswordLogin();

    const codeInput = await screen.findByPlaceholderText('000000');
    const user = userEvent.setup();
    await user.type(codeInput, '123456');
    await user.click(screen.getByRole('button', { name: '验证' }));

    expect(await screen.findByText('账号设置页')).toBeInTheDocument();
    expect(refreshUserMock).toHaveBeenCalled();
  });
});
