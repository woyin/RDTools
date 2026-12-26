import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const { mockInstance, createMock } = vi.hoisted(() => {
  const mockInstance = {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
    interceptors: {
      request: { use: vi.fn() },
      response: { use: vi.fn() },
    },
  };
  const createMock = vi.fn(() => mockInstance);
  return { mockInstance, createMock };
});

vi.mock('axios', () => ({
  default: {
    create: createMock,
  },
}));

// Imported after the axios mock so `axios.create` returns mockInstance.
import api, {
  projectsApi,
  authApi,
  workItemsApi,
  intakeDraftsApi,
  auditLogsApi,
} from '../../api/client';

// The client registers its interceptors at module load; capture the handlers
// once here (never cleared) so tests can invoke them directly.
const requestHandler = mockInstance.interceptors.request.use.mock.calls[0][0];
const responseErrorHandler = mockInstance.interceptors.response.use.mock.calls[0][1];
// Vitest 5 clears mock call history before each test (clearMocks now defaults
// to true), so snapshot the module-load axios.create call here as well.
const createCalls = [...createMock.mock.calls];

describe('api client', () => {
  beforeEach(() => {
    localStorage.clear();
    mockInstance.get.mockClear();
    mockInstance.post.mockClear();
    mockInstance.put.mockClear();
    mockInstance.patch.mockClear();
    mockInstance.delete.mockClear();
  });

  it('creates an axios instance with the v1 base URL', () => {
    expect(createCalls).toContainEqual([
      expect.objectContaining({ baseURL: '/api/v1' }),
    ]);
    expect(api).toBe(mockInstance);
  });

  it('adds the bearer token to outgoing requests', () => {
    localStorage.setItem('token', 'secret-token');
    const config = requestHandler({ headers: {} });
    expect(config.headers.Authorization).toBe('Bearer secret-token');
  });

  it('leaves headers untouched when no token is stored', () => {
    const config = requestHandler({ headers: {} });
    expect(config.headers.Authorization).toBeUndefined();
  });

  it('clears the token and rejects on a 401 response', async () => {
    localStorage.setItem('token', 'stale-token');
    const error = { response: { status: 401 } };
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});

    try {
      await expect(responseErrorHandler(error)).rejects.toBe(error);
      expect(localStorage.getItem('token')).toBeNull();
    } finally {
      // jsdom intentionally does not implement full-page navigation.
      consoleError.mockRestore();
    }
  });

  it('passes through non-401 errors without clearing the token', async () => {
    localStorage.setItem('token', 'keep-me');
    const error = { response: { status: 500 } };

    await expect(responseErrorHandler(error)).rejects.toBe(error);
    expect(localStorage.getItem('token')).toBe('keep-me');
  });

  it('keeps the token on a 401 from the password change endpoint', async () => {
    localStorage.setItem('token', 'keep-me');
    const error = { config: { url: '/auth/password' }, response: { status: 401 } };

    await expect(responseErrorHandler(error)).rejects.toBe(error);
    expect(localStorage.getItem('token')).toBe('keep-me');
  });

  it('keeps the token on a 401 from the OIDC handoff exchange', async () => {
    localStorage.setItem('token', 'keep-me');
    const error = { config: { url: '/auth/oidc/handoff' }, response: { status: 401 } };

    await expect(responseErrorHandler(error)).rejects.toBe(error);
    expect(localStorage.getItem('token')).toBe('keep-me');
  });

  // P07-BROWSER-HANDOFF regression: the login page must keep its one-time
  // #oidc_handoff fragment, a revoked token must still sign the user out on
  // protected routes, and a superseded token must not wipe a newer session.
  describe('401 handling across session replacement', () => {
    const originalLocation = window.location;

    function setLocation(pathname, href) {
      Object.defineProperty(window, 'location', {
        configurable: true,
        value: { ...originalLocation, pathname, href, hash: '', search: '' },
      });
    }

    afterEach(() => {
      Object.defineProperty(window, 'location', { configurable: true, value: originalLocation });
    });

    it('clears the token but does not navigate away on /login so the handoff fragment survives', async () => {
      setLocation('/login', 'http://localhost/login#oidc_handoff=one-time-code');
      localStorage.setItem('token', 'revoked-pre-rebind-token');
      const error = { config: { url: '/auth/me', __rdAuthToken: 'revoked-pre-rebind-token' }, response: { status: 401 } };

      await expect(responseErrorHandler(error)).rejects.toBe(error);
      expect(localStorage.getItem('token')).toBeNull();
      expect(window.location.href).toBe('http://localhost/login#oidc_handoff=one-time-code');
    });

    it('still exits to /login when a genuinely expired token fails on a protected page', async () => {
      setLocation('/', 'http://localhost/');
      localStorage.setItem('token', 'expired-token');
      const error = { config: { url: '/auth/me', __rdAuthToken: 'expired-token' }, response: { status: 401 } };

      await expect(responseErrorHandler(error)).rejects.toBe(error);
      expect(localStorage.getItem('token')).toBeNull();
      expect(window.location.href).toBe('/login');
    });

    it('ignores a late 401 from a superseded token so the new session is not polluted', async () => {
      setLocation('/', 'http://localhost/');
      localStorage.setItem('token', 'fresh-handoff-token');
      const error = { config: { url: '/auth/me', __rdAuthToken: 'revoked-pre-rebind-token' }, response: { status: 401 } };

      await expect(responseErrorHandler(error)).rejects.toBe(error);
      expect(localStorage.getItem('token')).toBe('fresh-handoff-token');
      expect(window.location.href).toBe('http://localhost/');
    });
  });

  it('posts the OIDC handoff code to the handoff endpoint', () => {
    authApi.oidcHandoff({ code: 'one-time-code' });
    expect(mockInstance.post).toHaveBeenCalledWith('/auth/oidc/handoff', { code: 'one-time-code' });
  });

  it('builds resource URLs for the projects API', () => {
    projectsApi.list();
    expect(mockInstance.get).toHaveBeenCalledWith('/projects');

    projectsApi.get('p-1');
    expect(mockInstance.get).toHaveBeenCalledWith('/projects/p-1');

    projectsApi.create({ name: 'x' });
    expect(mockInstance.post).toHaveBeenCalledWith('/projects', { name: 'x' });

    projectsApi.update('p-1', { name: 'y' });
    expect(mockInstance.put).toHaveBeenCalledWith('/projects/p-1', { name: 'y' });

    projectsApi.delete('p-1');
    expect(mockInstance.delete).toHaveBeenCalledWith('/projects/p-1');
  });

  it('requests the trailing-slash audit log collection path', () => {
    auditLogsApi.list({ limit: 100, offset: 0 });
    expect(mockInstance.get).toHaveBeenCalledWith('/audit-logs/', { params: { limit: 100, offset: 0 } });

    auditLogsApi.get('log-1');
    expect(mockInstance.get).toHaveBeenCalledWith('/audit-logs/log-1');
  });

  it('builds the work item status update payload', () => {
    workItemsApi.updateStatus('wi-1', 'in_progress', 3);
    expect(mockInstance.patch).toHaveBeenCalledWith(
      '/work-items/wi-1/status',
      { status: 'in_progress', expected_revision: 3 },
    );
  });

  it('persists reviewed PO draft versions with a revision-guarded PUT', () => {
    intakeDraftsApi.review('draft-1', { expected_revision: 3, title: 'Reviewed title' });
    expect(mockInstance.put).toHaveBeenCalledWith(
      '/work-items/intake/drafts/draft-1',
      { expected_revision: 3, title: 'Reviewed title' },
    );
  });

  it('sends the password change request with query params', () => {
    authApi.changePassword({ old_password: 'a', new_password: 'b' });
    expect(mockInstance.put).toHaveBeenCalledWith(
      '/auth/password',
      null,
      { params: { old_password: 'a', new_password: 'b' } },
    );
  });
});
