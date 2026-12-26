import { useState, useEffect } from 'react';
import { metricsApi } from '../../api/client';
import { Bot, Users, Clock, TrendingUp, AlertCircle, type LucideIcon } from 'lucide-react';

// F05 (R34): task-level AI cost attribution & ROI dashboard.
// All numbers come from the real `/metrics/projects/{id}/ai-efficiency` and
// `/metrics/projects/{id}/dora` endpoints — no mock data, ever (repo rule).

type RateMetric = {
  metric: string;
  value: number;
  numerator: number;
  denominator: number;
};

type BottleneckMetric = {
  metric: string;
  value: number;
  waiting_seconds: number;
  total_seconds: number;
  sample_size: number;
};

type EfficiencySummary = {
  autonomy_rate: RateMetric;
  first_pass_rate: RateMetric;
  human_bottleneck_ratio: BottleneckMetric;
};

type DoraData = {
  deployment_frequency?: { value?: number; display_value?: string };
  lead_time_for_changes?: { display_value?: string; value?: number };
};

function selectedProjectId(): string | null {
  return localStorage.getItem('selectedProjectId');
}

function pct(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

function hours(seconds: number): string {
  return `${(seconds / 3600).toFixed(1)}h`;
}

export default function AIEfficiencyDashboard() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [summary, setSummary] = useState<EfficiencySummary | null>(null);
  const [dora, setDora] = useState<DoraData | null>(null);
  const [days, setDays] = useState(90);

  useEffect(() => {
    loadSummary(days);
  }, [days]);

  async function loadSummary(windowDays: number) {
    const projectId = selectedProjectId();
    if (!projectId) {
      setLoading(false);
      setError('请先在项目页面选择一个项目后再查看 AI 效能指标。');
      return;
    }
    try {
      setLoading(true);
      setError('');
      const [efficiency, doraRes] = await Promise.all([
        metricsApi.aiEfficiency(projectId, windowDays),
        metricsApi.dora(projectId, windowDays).catch(() => ({ data: {} as DoraData })),
      ]);
      setSummary(efficiency.data);
      setDora(doraRes.data);
    } catch (err) {
      setError((err as { message?: string }).message || '加载 AI 效能指标失败');
    } finally {
      setLoading(false);
    }
  }

  if (loading) {
    return (
      <div className="p-6">
        <div className="animate-pulse space-y-4" data-testid="ai-efficiency-loading">
          <div className="h-8 bg-gray-200 rounded w-1/4" />
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-32 bg-gray-200 rounded" />
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="p-6" data-testid="ai-efficiency-error">
        <div className="bg-red-50 border border-red-200 rounded-lg p-4">
          <div className="flex items-center gap-2">
            <AlertCircle className="h-5 w-5 text-red-600" />
            <p className="text-red-800">{error}</p>
          </div>
          <button
            onClick={() => loadSummary(days)}
            className="mt-2 text-sm text-red-600 hover:text-red-800 underline"
          >
            重试
          </button>
        </div>
      </div>
    );
  }

  if (!summary) return null;

  const autonomy = summary.autonomy_rate;
  const firstPass = summary.first_pass_rate;
  const bottleneck = summary.human_bottleneck_ratio;

  const cards: { icon: LucideIcon; label: string; value: string; sub: string; testid: string }[] = [
    {
      icon: Bot,
      label: '自主交付率',
      value: pct(autonomy.value),
      sub: `${autonomy.numerator} / ${autonomy.denominator} 个交付由 Agent 全程完成`,
      testid: 'autonomy-rate',
    },
    {
      icon: TrendingUp,
      label: '首遍通过率',
      value: pct(firstPass.value),
      sub: `${firstPass.numerator} / ${firstPass.denominator} 次 Agent 运行一次通过`,
      testid: 'first-pass-rate',
    },
    {
      icon: Users,
      label: '人类瓶颈占比',
      value: pct(bottleneck.value),
      sub: `人工决策等待 ${hours(bottleneck.waiting_seconds)} / 全程 ${hours(bottleneck.total_seconds)}`,
      testid: 'bottleneck-ratio',
    },
  ];

  return (
    <div className="p-6 space-y-5" data-testid="ai-efficiency-dashboard">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold text-gray-900 dark:text-gray-100">
          AI 研发效能与投入产出
        </h1>
        <div className="flex items-center gap-2">
          <a
            href="/anomalies"
            className="rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-50"
          >
            异常中心
          </a>
          <Clock className="h-4 w-4 text-gray-500" />
          <select
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            aria-label="统计时间窗口"
            className="rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 text-sm px-2 py-1"
          >
            <option value={30}>最近 30 天</option>
            <option value={90}>最近 90 天</option>
            <option value={180}>最近 180 天</option>
          </select>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {cards.map((card) => (
          <div
            key={card.label}
            data-testid={card.testid}
            className="rounded-xl border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 shadow-sm"
          >
            <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-gray-400">
              <card.icon className="h-4 w-4 text-indigo-500" />
              {card.label}
            </div>
            <div className="mt-2 text-3xl font-semibold text-gray-900 dark:text-gray-100">
              {card.value}
            </div>
            <div className="mt-1 text-xs text-gray-500 dark:text-gray-400">{card.sub}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="rounded-xl border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm font-medium text-gray-700 dark:text-gray-200">
            <Bot className="h-4 w-4 text-indigo-500" />
            算力投入对照
          </div>
          <div className="mt-3 h-3 rounded-full bg-gray-100 dark:bg-gray-700 overflow-hidden">
            <div
              className="h-full rounded-full bg-indigo-500 transition-all"
              style={{ width: `${Math.min(autonomy.value, 1) * 100}%` }}
              aria-label="自主交付占比"
            />
          </div>
          <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">
            Agent 自主完成占比 {pct(autonomy.value)}；其余 {pct(1 - autonomy.value)} 需要人类参与编码或重写。
          </p>
        </div>

        <div className="rounded-xl border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm font-medium text-gray-700 dark:text-gray-200">
            <Clock className="h-4 w-4 text-amber-500" />
            流转瓶颈识别
          </div>
          <div className="mt-3 h-3 rounded-full bg-gray-100 dark:bg-gray-700 overflow-hidden">
            <div
              className="h-full rounded-full bg-amber-500 transition-all"
              style={{ width: `${Math.min(bottleneck.value, 1) * 100}%` }}
              aria-label="人工等待占比"
            />
          </div>
          <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">
            交付周期中 {pct(bottleneck.value)} 的时间在等待人工审阅决策
            {dora?.lead_time_for_changes?.display_value
              ? `；当前变更前置时间 ${dora.lead_time_for_changes.display_value}。`
              : '。'}
          </p>
        </div>
      </div>

      {bottleneck.sample_size === 0 && (
        <div className="rounded-lg border border-blue-100 bg-blue-50 p-3 text-sm text-blue-700">
          统计窗口内暂无已完成事项，指标将在有交付后自动累积。
        </div>
      )}
    </div>
  );
}
