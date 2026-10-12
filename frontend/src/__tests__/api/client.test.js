import { describe, it, expect, vi, beforeEach } from 'vitest';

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
  wikiApi,
} from '../../api/client';

// The client registers its interceptors at module load; capture the handlers
// once here (never cleared) so tests can invoke them directly.
const requestHandler = mockInstance.interceptors.request.use.mock.calls[0][0];
const responseErrorHandler = mockInstance.interceptors.response.use.mock.calls[0][1];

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
    expect(createMock).toHaveBeenCalledWith(
      expect.objectContaining({ baseURL: '/api/v1' }),
    );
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

  it('builds wiki search URLs with query params', () => {
    wikiApi.search('needle', 'p-1');
    expect(mockInstance.get).toHaveBeenCalledWith(
      '/wiki/search',
      { params: { q: 'needle', project_id: 'p-1' } },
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
