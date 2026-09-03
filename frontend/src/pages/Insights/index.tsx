import { useEffect, useState, useCallback } from 'react';
import { BarChart3, Brain, ClipboardList, ShieldAlert, Target, type LucideIcon } from 'lucide-react';
import { insightsApi, aiApi, projectsApi } from '../../api/client';
import {
  defaultStats, type CrossDomainInsightResult, type DeliveryStats, type HealthScoreResult,
  type RiskScanResult, type TrendAnalysisResult,
} from './constants';
import { DeliveryTab, HealthTab, RiskTab, InsightTab, TrendTab } from './tabs';

interface Project {
  id: string;
  name: string;
}

type TabKey = 'delivery' | 'health' | 'risk' | 'insight' | 'trend';

export default function Insights() {
  const [stats, setStats] = useState<DeliveryStats>(defaultStats);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [healthScore, setHealthScore] = useState<HealthScoreResult | null>(null);
  const [risks, setRisks] = useState<RiskScanResult | null>(null);
  const [insights, setInsights] = useState<CrossDomainInsightResult | null>(null);
  const [trends, setTrends] = useState<TrendAnalysisResult | null>(null);
  const [loading, setLoading] = useState<Record<string, boolean>>({});
  const [activeTab, setActiveTab] = useState<TabKey>('delivery');

  useEffect(() => {
    const load = async () => {
      try {
        const res = await insightsApi.delivery();
        setStats({ ...defaultStats, ...res.data });
      } catch {
        setStats({
          backlog_count: 8, in_progress_count: 5, done_count: 12,
          validation_pending_count: 3, validation_failure_count: 1, release_risk_count: 2,
        });
      }
      try {
        const projRes = await projectsApi.list();
        if (projRes.data?.length) {
          setProjects(projRes.data);
          setSelectedProjectId(projRes.data[0].id);
        }
      } catch { /* use empty */ }
    };
    load();
  }, []);

  const runAI = useCallback(async (key: string, fn: () => Promise<void>) => {
    setLoading((p) => ({ ...p, [key]: true }));
    try { await fn(); } catch { /* silent */ }
    setLoading((p) => ({ ...p, [key]: false }));
  }, []);

  const loadHealthScore = () => runAI('health', async () => {
    const res = await aiApi.healthScore({ project_id: selectedProjectId });
    setHealthScore(res.data?.data || null);
  });

  const loadRiskScan = () => runAI('risk', async () => {
    const res = await aiApi.riskScan({ project_id: selectedProjectId });
    setRisks(res.data?.data || null);
  });

  const loadInsights = () => runAI('insight', async () => {
    const res = await aiApi.crossDomainInsight({ project_id: selectedProjectId });
    setInsights(res.data?.data || null);
  });

  const loadTrends = () => runAI('trend', async () => {
    const res = await aiApi.trendAnalysis({ project_id: selectedProjectId });
    setTrends(res.data?.data || null);
  });

  const tabs: { key: TabKey; label: string; icon: LucideIcon }[] = [
    { key: 'delivery', label: '交付洞察', icon: ClipboardList },
    { key: 'health', label: '健康评分', icon: Target },
    { key: 'risk', label: '风险扫描', icon: ShieldAlert },
    { key: 'insight', label: '跨域洞察', icon: Brain },
    { key: 'trend', label: '趋势分析', icon: BarChart3 },
  ];

  const tabContent = {
    delivery: <DeliveryTab stats={stats} />,
    health: <HealthTab loading={loading.health} healthScore={healthScore} onLoad={loadHealthScore} disabled={!selectedProjectId} />,
    risk: <RiskTab loading={loading.risk} risks={risks} onLoad={loadRiskScan} disabled={!selectedProjectId} />,
    insight: <InsightTab loading={loading.insight} insights={insights} onLoad={loadInsights} disabled={!selectedProjectId} />,
    trend: <TrendTab loading={loading.trend} trends={trends} onLoad={loadTrends} disabled={!selectedProjectId} />,
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800 dark:text-gray-100">智能洞察</h1>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">AI 驱动的研发闭环分析与跨域推理</p>
        </div>
        {projects.length > 0 && (
          <select
            value={selectedProjectId}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="rounded-lg border border-gray-200 dark:border-gray-600 px-3 py-2 text-sm"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
        )}
      </div>

      <div className="flex gap-2 border-b border-gray-200 dark:border-gray-700 pb-2">
        {tabs.map((tab) => (
          <button
            key={tab.key}
            onClick={() => setActiveTab(tab.key)}
            className={`inline-flex items-center gap-1.5 rounded-t-lg px-4 py-2 text-sm font-medium transition ${
              activeTab === tab.key
                ? 'border-b-2 border-indigo-600 text-indigo-400'
                : 'text-gray-400 hover:text-gray-200'
            }`}
          >
            <tab.icon className="h-4 w-4" />
            {tab.label}
          </button>
        ))}
      </div>

      {tabContent[activeTab]}
    </div>
  );
}
