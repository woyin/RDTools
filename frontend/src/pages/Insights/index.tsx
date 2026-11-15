import { useEffect, useState } from 'react';
import { insightsApi } from '../../api/client';
import { defaultStats, type DeliveryStats } from './constants';
import { DeliveryTab } from './tabs';

function requestError(error: unknown): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response;
  if (typeof response?.data?.detail === 'string') return response.data.detail;
  if (response?.status) return `请求失败（HTTP ${response.status}）`;
  return error instanceof Error ? error.message : '网络请求失败';
}

export default function Insights() {
  const [stats, setStats] = useState<DeliveryStats>(defaultStats);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const res = await insightsApi.delivery();
        if (active) setStats({ ...defaultStats, ...res.data });
      } catch (reason) {
        if (active) setError(`交付统计加载失败：${requestError(reason)}`);
      }
    };
    load();
    return () => { active = false; };
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-gray-800 dark:text-gray-100">智能洞察</h1>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">研发交付闭环统计与健康度</p>
      </div>

      {error ? (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>
      ) : (
        <DeliveryTab stats={stats} />
      )}
    </div>
  );
}
