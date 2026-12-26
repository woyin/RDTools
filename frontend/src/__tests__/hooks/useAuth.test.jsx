import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';

const { loginMock, meMock } = vi.hoisted(() => ({
  loginMock: vi.fn(),
  meMock: vi.fn(),
}));

vi.mock('../../api/client', () => ({
  authApi: {
    login: loginMock,
    me: meMock,
  },
}));

import useAuth, { AuthProvider } from '../../hooks/useAuth';

function renderAuth() {
  return renderHook(() => useAuth(), { wrapper: AuthProvider });
}

describe('useAuth', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.clearAllMocks();
    meMock.mockResolvedValue({ data: { id: '1', role: 'admin' } });
  });

  it('returns unauthenticated when no token', async () => {
    const { result } = renderAuth();
    expect(result.current.isAuthenticated).toBe(false);
  });

  it('fetches user when token exists', async () => {
    localStorage.setItem('token', 'abc');
    const { result } = renderAuth();
    await waitFor(() => {
      expect(meMock).toHaveBeenCalled();
    });
    await waitFor(() => {
      expect(result.current.isAuthenticated).toBe(true);
    });
    expect(result.current.user).toEqual({ id: '1', role: 'admin' });
  });

  // P07-BROWSER-HANDOFF regressions.
  it('skips /auth/me and drops the revoked token when landing on /login with a pending handoff', async () => {
    const originalLocation = window.location;
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...originalLocation, pathname: '/login', hash: '#oidc_handoff=one-time-code', search: '' },
    });
    try {
      localStorage.setItem('token', 'revoked-pre-rebind-token');
      localStorage.setItem('user', JSON.stringify({ id: 'old' }));
      const { result } = renderAuth();
      await waitFor(() => expect(result.current.loading).toBe(false));
      expect(meMock).not.toHaveBeenCalled();
      expect(localStorage.getItem('token')).toBeNull();
      expect(localStorage.getItem('user')).toBeNull();
      expect(result.current.isAuthenticated).toBe(false);
    } finally {
      Object.defineProperty(window, 'location', { configurable: true, value: originalLocation });
    }
  });

  it('does not let a superseded token response wipe the new handoff session', async () => {
    localStorage.setItem('token', 'revoked-pre-rebind-token');
    let rejectMe;
    meMock.mockImplementation(() => new Promise((_, reject) => { rejectMe = reject; }));
    const { result } = renderAuth();
    await waitFor(() => expect(meMock).toHaveBeenCalledTimes(1));
    localStorage.setItem('token', 'fresh-handoff-token');
    await act(async () => {
      rejectMe({ response: { status: 401 } });
    });
    expect(localStorage.getItem('token')).toBe('fresh-handoff-token');
    expect(result.current.isAuthenticated).toBe(false);
  });

  it('logs in and stores token', async () => {
    loginMock.mockResolvedValue({ data: { access_token: 'tok123' } });
    const { result } = renderAuth();
    await act(async () => {
      await result.current.login({ username: 'u', password: 'p' });
    });
    expect(localStorage.getItem('token')).toBe('tok123');
    expect(meMock).toHaveBeenCalled();
  });

  it('logs out and clears storage', async () => {
    localStorage.setItem('token', 'abc');
    localStorage.setItem('user', JSON.stringify({ id: '1' }));
    const { result } = renderAuth();
    await waitFor(() => {
      expect(result.current.isAuthenticated).toBe(true);
    });
    delete window.location;
    window.location = { href: '' };
    act(() => {
      result.current.logout();
    });
    expect(localStorage.getItem('token')).toBeNull();
    expect(result.current.isAuthenticated).toBe(false);
    expect(window.location.href).toBe('/login');
  });
});
