import { useState, useEffect, useCallback, useRef } from 'react';

type ApiFunc<T = unknown> = (...args: unknown[]) => Promise<{ data: T }>;

/**
 * useApi — generic data-fetching hook for API calls.
 *
 * Wraps an async API function and exposes its loading/error/data state plus a
 * memoized `execute` function. Components can either call `execute(...)` on
 * demand or set `immediate` to fetch automatically on mount.
 */
export default function useApi<T = unknown>(apiFunc: ApiFunc<T>, immediate = false) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const requestId = useRef(0);

  // Memoized so the effect below only re-runs when the API function identity
  // changes (e.g. a new callback was created by the parent).
  const execute = useCallback(async (...args: unknown[]): Promise<T | null> => {
    const currentRequest = ++requestId.current;
    setLoading(true);
    setError(null);
    try {
      const res = await apiFunc(...args);
      // A fast second request must win even if the first response arrives
      // later; otherwise stale data can overwrite a newer user action.
      if (currentRequest === requestId.current) setData(res.data);
      return res.data;
    } catch (err) {
      if (currentRequest === requestId.current) setError(err);
      // Re-throw so callers can handle errors with try/catch if they want.
      throw err;
    } finally {
      if (currentRequest === requestId.current) setLoading(false);
    }
  }, [apiFunc]);

  // Auto-fetch on mount when requested.
  useEffect(() => { if (immediate) void execute(); }, [immediate, execute]);

  return { data, loading, error, execute, setData };
}
