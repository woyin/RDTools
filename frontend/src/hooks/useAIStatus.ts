import { useCallback, useEffect, useState } from 'react';
import { aiApi } from '../api/client';

export type AIEmbeddingStatus = {
  available: boolean;
  mode: string;
  model: string;
};

export type AIStatus = {
  configured: boolean;
  provider: string;
  model: string;
  api_host: string;
  embedding: AIEmbeddingStatus;
  stub_responses: boolean;
};

export const AI_UNCONFIGURED_REASON =
  'AI 服务未配置：请联系管理员在 .env 中设置 CPA_BASE_URL / CPA_API_KEY / CPA_MODELS（或对应 RDTOOLS_AI__PROVIDERS__OPENAI__* 配置）';

/**
 * useAIStatus — global AI availability state (JR-A02).
 *
 * Reads GET /api/v1/ai/status on mount and exposes whether AI features are
 * usable. Components disable AI buttons with the Chinese reason string while
 * `status` reports `configured: false`; admins render a top banner instead.
 */
export default function useAIStatus() {
  const [status, setStatus] = useState<AIStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const { data } = await aiApi.status();
      setStatus(data);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return { status, loading, error, refresh };
}
