import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { afterEach } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import Login from '../../pages/Login';

const { loginMock, refreshUserMock, mfaVerifyMock, meMock, oidcLoginMock, oidcHandoffMock } = vi.hoisted(() => ({
  loginMock: vi.fn(),
  refreshUserMock: vi.fn(),
  mfaVerifyMock: vi.fn(),
  meMock: vi.fn(),
  oidcLoginMock: vi.fn(),
  oidcHandoffMock: vi.fn(),
}));

vi.mock('../../api/client', () => ({
  authApi: { mfaVerify: mfaVerifyMock, me: meMock, oidcLogin: oidcLoginMock, oidcHandoff: oidcHandoffMock },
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
  const assignMock = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    refreshUserMock.mockResolvedValue(undefined);
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...window.location, assign: assignMock, hash: '', pathname: '/login', search: '' },
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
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

  it('redirects to the OIDC auth_url returned by the API', async () => {
    oidcLoginMock.mockResolvedValue({ data: { auth_url: 'https://idp.example.com/authorize?state=abc' } });
    renderLogin();
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: '使用企业账号登录（SSO）' }));

    await waitFor(() => expect(oidcLoginMock).toHaveBeenCalledTimes(1));
    expect(assignMock).toHaveBeenCalledWith('https://idp.example.com/authorize?state=abc');
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows an unavailable notice and disables SSO when OIDC returns 501', async () => {
    oidcLoginMock.mockRejectedValue({ response: { status: 501, data: { detail: 'OIDC 未配置' } } });
    renderLogin();
    const user = userEvent.setup();
    const button = screen.getByRole('button', { name: '使用企业账号登录（SSO）' });
    await user.click(button);

    expect(await screen.findByRole('alert')).toHaveTextContent('企业单点登录未配置，请使用用户名密码登录');
    await waitFor(() => expect(button).toBeDisabled());
    expect(assignMock).not.toHaveBeenCalled();
  });

  it('surfaces a non-501 OIDC failure with the backend detail', async () => {
    oidcLoginMock.mockRejectedValue({ response: { status: 502, data: { detail: '身份提供方不可用' } } });
    renderLogin();
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: '使用企业账号登录（SSO）' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('企业单点登录失败：身份提供方不可用');
    expect(assignMock).not.toHaveBeenCalled();
  });

  it('exchanges a one-time OIDC handoff code for a session and clears the fragment', async () => {
    window.location.hash = '#oidc_handoff=one-time-code';
    const replaceState = vi.spyOn(window.history, 'replaceState').mockImplementation(() => undefined);
    oidcHandoffMock.mockResolvedValue({
      data: { access_token: 'handoff-session-token', token_type: 'bearer', user: { username: 'oidc-user' } },
    });
    renderLogin();

    expect(await screen.findByText('工作台')).toBeInTheDocument();
    expect(replaceState).toHaveBeenCalledWith(null, '', '/login');
    expect(oidcHandoffMock).toHaveBeenCalledTimes(1);
    expect(oidcHandoffMock).toHaveBeenCalledWith({ code: 'one-time-code' });
    expect(localStorage.getItem('token')).toBe('handoff-session-token');
    expect(refreshUserMock).toHaveBeenCalled();
  });

  it('drops a revoked token before exchanging the handoff and stores only the new session', async () => {
    localStorage.setItem('token', 'revoked-old-token');
    localStorage.setItem('user', JSON.stringify({ id: 'old' }));
    window.location.hash = '#oidc_handoff=one-time-code';
    vi.spyOn(window.history, 'replaceState').mockImplementation(() => undefined);
    let tokenAtExchange: string | null = 'not-called';
    oidcHandoffMock.mockImplementation(async () => {
      tokenAtExchange = localStorage.getItem('token');
      return { data: { access_token: 'new-session-token' } };
    });
    renderLogin();

    expect(await screen.findByText('工作台')).toBeInTheDocument();
    expect(tokenAtExchange).toBeNull();
    expect(localStorage.getItem('token')).toBe('new-session-token');
  });

  it('clears a revoked token when the handoff code is rejected', async () => {
    localStorage.setItem('token', 'revoked-old-token');
    localStorage.setItem('user', JSON.stringify({ id: 'old' }));
    window.location.hash = '#oidc_handoff=replayed-code';
    vi.spyOn(window.history, 'replaceState').mockImplementation(() => undefined);
    oidcHandoffMock.mockRejectedValue({ response: { status: 401, data: { detail: '登录交接码无效或已过期' } } });
    renderLogin();

    expect(await screen.findByRole('alert')).toHaveTextContent('企业单点登录失败：登录交接码无效或已过期');
    expect(localStorage.getItem('token')).toBeNull();
    expect(localStorage.getItem('user')).toBeNull();
    expect(refreshUserMock).not.toHaveBeenCalled();
  });

  it('shows an error and stores no session when the handoff code is rejected', async () => {
    window.location.hash = '#oidc_handoff=replayed-code';
    vi.spyOn(window.history, 'replaceState').mockImplementation(() => undefined);
    oidcHandoffMock.mockRejectedValue({
      response: { status: 401, data: { detail: '登录交接码无效或已过期' } },
    });
    renderLogin();

    expect(await screen.findByRole('alert')).toHaveTextContent('企业单点登录失败：登录交接码无效或已过期');
    expect(localStorage.getItem('token')).toBeNull();
    expect(refreshUserMock).not.toHaveBeenCalled();
    expect(screen.queryByText('工作台')).toBeNull();
  });
});
