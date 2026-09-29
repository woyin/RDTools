import { useCallback, useEffect, useState } from 'react';
import { featuresApi } from '../api/client';

/**
 * JR-B01: fetch module feature flags from GET /api/v1/features.
 *
 * `features` is null until the request resolves (and on failure), so callers
 * can treat null as "not yet known" and keep everything visible rather than
 * hiding the whole navigation on a transient error.
 */
export default function useFeatures() {
  const [features, setFeatures] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const { data } = await featuresApi.list();
      setFeatures(data);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return { features, loading, error, refresh };
}
