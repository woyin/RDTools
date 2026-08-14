import { describe, it, expect, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import useApi from '../../hooks/useApi';

describe('useApi', () => {
  it('returns initial state', () => {
    const { result } = renderHook(() => useApi(vi.fn()));
    expect(result.current.loading).toBe(false);
    expect(result.current.data).toBeNull();
    expect(result.current.error).toBeNull();
  });

  it('fetches data on execute', async () => {
    const apiFunc = vi.fn().mockResolvedValue({ data: { id: 1 } });
    const { result } = renderHook(() => useApi(apiFunc));

    await act(async () => {
      const data = await result.current.execute('arg');
      expect(data).toEqual({ id: 1 });
    });

    expect(apiFunc).toHaveBeenCalledWith('arg');
    expect(result.current.loading).toBe(false);
    expect(result.current.data).toEqual({ id: 1 });
    expect(result.current.error).toBeNull();
  });

  it('sets loading during fetch', async () => {
    let resolveFn;
    const apiFunc = vi.fn().mockImplementation(() => new Promise((resolve) => {
      resolveFn = resolve;
    }));
    const { result } = renderHook(() => useApi(apiFunc));

    let promise;
    act(() => {
      promise = result.current.execute();
    });
    expect(result.current.loading).toBe(true);

    await act(async () => {
      resolveFn({ data: 'ok' });
      await promise;
    });
    expect(result.current.loading).toBe(false);
  });

  it('captures errors', async () => {
    const apiFunc = vi.fn().mockRejectedValue(new Error('boom'));
    const { result } = renderHook(() => useApi(apiFunc));

    await act(async () => {
      await expect(result.current.execute()).rejects.toThrow('boom');
    });

    expect(result.current.error).toBeInstanceOf(Error);
    expect(result.current.loading).toBe(false);
  });

  it('keeps the newest response when requests resolve out of order', async () => {
    const resolvers = [];
    const apiFunc = vi.fn().mockImplementation(() => new Promise((resolve) => {
      resolvers.push(resolve);
    }));
    const { result } = renderHook(() => useApi(apiFunc));

    let first;
    let second;
    act(() => {
      first = result.current.execute('first');
      second = result.current.execute('second');
    });

    await act(async () => {
      resolvers[1]({ data: 'newest' });
      await second;
    });
    await act(async () => {
      resolvers[0]({ data: 'stale' });
      await first;
    });

    expect(result.current.data).toBe('newest');
    expect(result.current.loading).toBe(false);
  });

  it('auto-fetches when immediate is true', async () => {
    const apiFunc = vi.fn().mockResolvedValue({ data: 'auto' });
    const { result } = renderHook(() => useApi(apiFunc, true));

    await waitFor(() => {
      expect(apiFunc).toHaveBeenCalled();
      expect(result.current.data).toBe('auto');
    });
  });
});
