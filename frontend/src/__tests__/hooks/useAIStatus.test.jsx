import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, waitFor, act } from '@testing-library/react';
import useAIStatus, { AI_UNCONFIGURED_REASON } from '../../hooks/useAIStatus';
import { aiApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  aiApi: {
    status: vi.fn(),
  },
}));

describe('useAIStatus', () => {
  beforeEach(() => {
    vi.mocked(aiApi.status).mockReset();
  });

  it('loads the status payload on mount', async () => {
    vi.mocked(aiApi.status).mockResolvedValueOnce({
      data: {
        configured: true,
        provider: 'openai',
        model: 'gpt-test',
        api_host: 'example.test',
        embedding: { available: true, mode: 'semantic', model: 'text-embedding-3-small' },
        stub_responses: false,
      },
    });

    const { result } = renderHook(() => useAIStatus());

    expect(result.current.loading).toBe(true);
    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });
    expect(aiApi.status).toHaveBeenCalledTimes(1);
    expect(result.current.status).toMatchObject({ configured: true, provider: 'openai' });
    expect(result.current.error).toBeNull();
  });

  it('reports an unconfigured provider without crashing', async () => {
    vi.mocked(aiApi.status).mockResolvedValueOnce({
      data: {
        configured: false,
        provider: 'openai',
        model: '',
        api_host: '',
        embedding: { available: false, mode: 'keyword', model: '' },
        stub_responses: false,
      },
    });

    const { result } = renderHook(() => useAIStatus());

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });
    expect(result.current.status).toMatchObject({ configured: false });
    expect(AI_UNCONFIGURED_REASON).toContain('AI 服务未配置');
  });

  it('stores fetch errors and allows refresh', async () => {
    vi.mocked(aiApi.status).mockRejectedValueOnce(new Error('boom'));

    const { result } = renderHook(() => useAIStatus());

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });
    expect(result.current.error).toBeInstanceOf(Error);
    expect(result.current.status).toBeNull();

    vi.mocked(aiApi.status).mockResolvedValueOnce({
      data: { configured: true, provider: 'openai', model: 'm', api_host: '', embedding: { available: false, mode: 'keyword', model: '' }, stub_responses: false },
    });
    await act(async () => {
      await result.current.refresh();
    });
    expect(result.current.status).toMatchObject({ configured: true });
    expect(result.current.error).toBeNull();
  });
});
