import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import OAuthRebindPanel from '../../components/OAuthRebindPanel';
import { authApi, oauthRebindApi } from '../../api/client';
import useAuth from '../../hooks/useAuth';

vi.mock('../../api/client', () => ({
  authApi: { oidcLogin: vi.fn() },
  oauthRebindApi: { preview: vi.fn(), createConfirmation: vi.fn() },
}));

vi.mock('../../hooks/useAuth', () => ({
  default: vi.fn(),
}));

const mockedPreview = vi.mocked(oauthRebindApi.preview);
const mockedCreate = vi.mocked(oauthRebindApi.createConfirmation);
const mockedOidcLogin = vi.mocked(authApi.oidcLogin);
const mockedUseAuth = vi.mocked(useAuth);

const ACCOUNT_EMAIL = 'user@example.test';
const SUBJECT = 'https://idp.example.test|subject-1';

const eligiblePreview = {
  user_id: 'user-1',
  email: ACCOUNT_EMAIL,
  provider: 'oidc',
  subject: SUBJECT,
  current_external_id: 'oidc:legacy',
  new_external_id: 'oidc:' + SUBJECT,
  already_bound: false,
  eligible: true,
  reasons: [],
  confirmation_ttl_seconds: 600,
};

const confirmation = {
  provider: 'oidc',
  subject: SUBJECT,
  confirmation_code: 'one-time-confirmation-code',
  expires_at: new Date(Date.now() + 600_000).toISOString(),
  expires_in_seconds: 600,
  single_use: true,
  completion_endpoint: '/api/v1/auth/oauth/oidc/callback',
};

describe('OAuthRebindPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    window.history.replaceState(null, '', '/account');
    mockedUseAuth.mockReturnValue({
      user: { id: 'user-1', email: ACCOUNT_EMAIL },
      loading: false,
      login: vi.fn(),
      logout: vi.fn(),
      refreshUser: vi.fn(),
      roleLabel: '',
      isAuthenticated: true,
    });
  });

  it('previews, requires the account email to re-confirm, then shows the code once and starts the new-identity OIDC login', async () => {
    mockedPreview.mockResolvedValue({ data: eligiblePreview } as never);
    mockedCreate.mockResolvedValue({ data: confirmation } as never);
    mockedOidcLogin.mockResolvedValue({ data: { auth_url: 'https://idp.example.test/authorize?state=abc' } } as never);
    const user = userEvent.setup();

    render(<OAuthRebindPanel />);

    await user.type(screen.getByLabelText('新身份标识（issuer|sub）'), SUBJECT);
    await user.click(screen.getByRole('button', { name: '预演（只读）' }));

    expect(await screen.findByText('预演通过：可继续确认重绑')).toBeInTheDocument();
    expect(mockedPreview).toHaveBeenCalledWith({ provider: 'oidc', subject: SUBJECT });

    const confirmButton = screen.getByRole('button', { name: '确认并获取一次性确认码' });
    expect(confirmButton).toBeDisabled();

    await user.type(screen.getByLabelText(/为确认是本人操作/), ACCOUNT_EMAIL);
    await waitFor(() => expect(confirmButton).toBeEnabled());
    await user.click(confirmButton);

    const codeBlock = await screen.findByTestId('oauth-rebind-code');
    expect(codeBlock).toHaveTextContent('one-time-confirmation-code');
    expect(mockedCreate).toHaveBeenCalledWith({ provider: 'oidc', subject: SUBJECT });
    // The one-time code is never persisted or placed in the URL.
    expect(localStorage.getItem('one-time-confirmation-code')).toBeNull();
    expect(JSON.stringify(localStorage)).not.toContain('one-time-confirmation-code');
    expect(window.location.href).not.toContain('one-time-confirmation-code');

    await user.click(screen.getByRole('button', { name: '使用新身份登录并完成换绑' }));
    await waitFor(() => expect(mockedOidcLogin).toHaveBeenCalledTimes(1));
  });

  it('shows blocking reasons from an ineligible preview and offers no confirmation', async () => {
    mockedPreview.mockResolvedValue({
      data: {
        ...eligiblePreview,
        eligible: false,
        already_bound: true,
        reasons: ['该身份已绑定其他账户'],
        conflict_user_id: 'user-2',
      },
    } as never);
    const user = userEvent.setup();

    render(<OAuthRebindPanel />);
    await user.type(screen.getByLabelText('新身份标识（issuer|sub）'), SUBJECT);
    await user.click(screen.getByRole('button', { name: '预演（只读）' }));

    expect(await screen.findByText('该身份已绑定其他账户')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '确认并获取一次性确认码' })).not.toBeInTheDocument();
    expect(mockedCreate).not.toHaveBeenCalled();
  });

  it('surfaces a replayed or expired confirmation error and lets the user restart', async () => {
    mockedPreview.mockResolvedValue({ data: eligiblePreview } as never);
    mockedCreate.mockRejectedValue({
      response: { status: 401, data: { detail: '重绑确认码无效或已过期' } },
    });
    const user = userEvent.setup();

    render(<OAuthRebindPanel />);
    await user.type(screen.getByLabelText('新身份标识（issuer|sub）'), SUBJECT);
    await user.click(screen.getByRole('button', { name: '预演（只读）' }));
    await screen.findByText('预演通过：可继续确认重绑');
    await user.type(screen.getByLabelText(/为确认是本人操作/), ACCOUNT_EMAIL);
    await user.click(screen.getByRole('button', { name: '确认并获取一次性确认码' }));

    expect(await screen.findByText('重绑确认码无效或已过期')).toBeInTheDocument();
    expect(screen.queryByTestId('oauth-rebind-code')).not.toBeInTheDocument();
    // The preview stays visible so the user can retry without retyping.
    expect(screen.getByRole('button', { name: '确认并获取一次性确认码' })).toBeInTheDocument();
  });

  it('rejects a malformed subject locally without calling the API', async () => {
    const user = userEvent.setup();
    render(<OAuthRebindPanel />);
    await user.type(screen.getByLabelText('新身份标识（issuer|sub）'), 'not-a-pair');
    await user.click(screen.getByRole('button', { name: '预演（只读）' }));

    expect(await screen.findByText('身份标识必须为 issuer|sub（签发方与主体以竖线分隔）')).toBeInTheDocument();
    expect(mockedPreview).not.toHaveBeenCalled();
  });
});
