import { useState, useEffect } from 'react';
import { metricsApi } from '../api/client';
import { TrendingUp, TrendingDown, AlertTriangle, Clock, Activity, BarChart3, Zap, AlertCircle, type LucideIcon } from 'lucide-react';

// Response shapes mirror the backend calculators (app/metrics/*.py), not the
// original page's assumed contract — the previous version called client
// methods that did not exist and crashed on mount.
type StatsSummary = { p50?: number; p75?: number; p90?: number; p95?: number; avg?: number; count: number };

type ThroughputData = {
  current_count?: number;
  previous_count?: number;
  trend_pct?: number;
  daily?: { date: string; count: number }[];
  by_type?: Record<string, number>;
};

type WipEntry = { count: number; wip_limit: number; over_limit: boolean };
type WipData = { statuses?: Record<string, WipEntry>; total?: number };

type Bottleneck = { status: string; count: number; avg_wait_days: number; oldest_item?: unknown };
type BottlenecksData = { bottlenecks?: Bottleneck[]; total_stuck?: number };

type LeadTimeData = { summary?: StatsSummary; breakdown_by_type?: Record<string, StatsSummary>; daily?: { date: string; avg: number }[] };

type QualityData = { defect_density?: number; defect_escape_rate?: number; test_coverage_trend?: unknown };

type MetricsData = {
  throughput: ThroughputData;
  wip: WipData;
  bottlenecks: BottlenecksData;
  leadTime: LeadTimeData;
  quality: QualityData;
};

function selectedProjectId(): string | null {
  return localStorage.getItem('selectedProjectId');
}

export default function MetricsDashboard() {
  const [loading, setLoading] = useState(true);
  const [metrics, setMetrics] = useState<MetricsData | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    loadMetrics();
  }, []);

  async function loadMetrics() {
    const projectId = selectedProjectId();
    if (!projectId) {
      setLoading(false);
      setError('请先在项目页面选择一个项目后再查看指标。');
      return;
    }
    try {
      setLoading(true);
      setError('');
      const [throughput, wip, bottlenecks, leadTime, quality] = await Promise.all([
        metricsApi.throughput(projectId, 30),
        metricsApi.wip(projectId),
        metricsApi.bottlenecks(projectId),
        metricsApi.leadTime(projectId, 30),
        metricsApi.qualityTrends(projectId, 90),
      ]);
      setMetrics({ throughput: throughput.data, wip: wip.data, bottlenecks: bottlenecks.data, leadTime: leadTime.data, quality: quality.data });
    } catch (err) {
      setError((err as { message?: string }).message || '加载指标失败');
    } finally {
      setLoading(false);
    }
  }

  if (loading) {
    return (
      <div className="p-6">
        <div className="animate-pulse space-y-4">
          <div className="h-8 bg-gray-200 rounded w-1/4"></div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {[1, 2, 3].map(i => (
              <div key={i} className="h-32 bg-gray-200 rounded"></div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="p-6">
        <div className="bg-red-50 border border-red-200 rounded-lg p-4">
          <div className="flex items-center gap-2">
            <AlertCircle className="h-5 w-5 text-red-600" />
            <p className="text-red-800">{error}</p>
          </div>
          <button
            onClick={loadMetrics}
            className="mt-2 text-sm text-red-600 hover:text-red-800 underline"
          >
            重试
          </button>
        </div>
      </div>
    );
  }

  if (!metrics) {
    return null;
  }

  const { throughput, wip, bottlenecks, leadTime, quality } = metrics;

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-gray-900">开发指标仪表盘</h1>
        <div className="flex items-center gap-2">
          <a
            href="/anomalies"
            className="px-4 py-2 rounded-lg border border-gray-200 bg-white text-sm text-gray-700 hover:bg-gray-50"
          >
            异常中心
          </a>
          <button
            onClick={loadMetrics}
            className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors"
          >
            刷新数据
          </button>
        </div>
      </div>

      <MetricCards throughput={throughput} leadTime={leadTime} wip={wip} />
      <ThroughputTrend daily={throughput?.daily} />
      <WipBreakdown wip={wip} />
      <LeadTimeBreakdown byType={leadTime?.breakdown_by_type} />
      <QualityTrends quality={quality} />
      <Bottlenecks bottlenecks={bottlenecks} />
    </div>
  );
}

function MetricCards({ throughput, leadTime, wip }: {
  throughput: ThroughputData;
  leadTime: LeadTimeData;
  wip: WipData;
}) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
      <MetricCard
        title="吞吐量"
        value={throughput?.current_count}
        unit="项/周期"
        trend={throughput?.trend_pct}
        icon={Zap}
        color="blue"
      />
      <MetricCard
        title="交付周期"
        value={leadTime?.summary?.avg != null ? `${Math.round(leadTime.summary.avg)}h` : '-'}
        unit="平均"
        icon={Clock}
        color="purple"
      />
      <MetricCard
        title="WIP 状态"
        value={wip?.total}
        unit="进行中"
        icon={Activity}
        color="green"
      />
    </div>
  );
}

function ThroughputTrend({ daily }: { daily?: { date: string; count: number }[] }) {
  if (!daily) return null;

  return (
    <div className="bg-white rounded-lg shadow p-6">
      <h2 className="text-lg font-semibold text-gray-900 mb-4 flex items-center gap-2">
        <BarChart3 className="h-5 w-5" />
        吞吐量趋势 (每日完成项数)
      </h2>
      <div className="h-64 flex items-end justify-between gap-1">
        {daily.map((day, idx) => {
          const maxCount = Math.max(...daily.map(d => d.count), 1);
          const height = (day.count / maxCount) * 100;
          return (
            <div key={idx} className="flex-1 flex flex-col items-center gap-1">
              <div className="text-xs text-gray-600">{day.count}</div>
              <div
                className="w-full bg-blue-500 rounded-t hover:bg-blue-600 transition-colors"
                style={{ height: `${height}%`, minHeight: height > 0 ? '4px' : '0' }}
                title={`${day.date}: ${day.count} 项`}
              ></div>
              <div className="text-xs text-gray-500 rotate-45 origin-left whitespace-nowrap">
                {new Date(day.date).toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' })}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function WipBreakdown({ wip }: { wip: WipData }) {
  if (!wip?.statuses) return null;
  const entries = Object.entries(wip.statuses);

  return (
    <div className="bg-white rounded-lg shadow p-6">
      <h2 className="text-lg font-semibold text-gray-900 mb-4">WIP 状态分布</h2>
      <div className="space-y-2">
        {entries.map(([status, entry]) => {
          const width = wip.total ? Math.min((entry.count / wip.total) * 100, 100) : 0;
          return (
            <div key={status} className="flex items-center gap-3">
              <div className="w-32 text-sm text-gray-700">{status}</div>
              <div className="flex-1 bg-gray-200 rounded-full h-6 relative">
                <div
                  className="bg-gradient-to-r from-blue-500 to-blue-600 h-6 rounded-full flex items-center justify-end pr-2 transition-all"
                  style={{ width: `${width}%`, minWidth: entry.count > 0 ? '2rem' : '0' }}
                >
                  <span className="text-xs text-white font-medium">{entry.count}</span>
                </div>
              </div>
              {entry.wip_limit > 0 && (
                <span className={`w-24 text-right text-xs ${entry.over_limit ? 'text-red-600 font-medium' : 'text-gray-400'}`}>
                  {entry.over_limit ? `超限 ${entry.wip_limit}` : `WIP ${entry.wip_limit}`}
                </span>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function LeadTimeBreakdown({ byType }: { byType?: Record<string, StatsSummary> }) {
  if (!byType) return null;
  const entries = Object.entries(byType);

  return (
    <div className="bg-white rounded-lg shadow p-6">
      <h2 className="text-lg font-semibold text-gray-900 mb-4">各类型平均耗时</h2>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {entries.map(([type, summary]) => (
          <div key={type} className="flex items-center justify-between p-3 bg-gray-50 rounded-lg">
            <span className="text-sm text-gray-700">{type}</span>
            <span className="text-lg font-semibold text-purple-600">
              {summary.avg != null ? `${Math.round(summary.avg)}h` : '-'}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function QualityTrends({ quality }: { quality: QualityData }) {
  if (quality?.defect_density == null) return null;

  return (
    <div className="bg-white rounded-lg shadow p-6">
      <h2 className="text-lg font-semibold text-gray-900 mb-4">质量指标</h2>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="p-4 bg-red-50 rounded-lg">
          <div className="text-sm text-red-700 mb-1">缺陷密度</div>
          <div className="text-2xl font-bold text-red-900">
            {quality.defect_density.toFixed(2)}
          </div>
          <div className="text-xs text-red-600">缺陷/千行代码</div>
        </div>
        <div className="p-4 bg-orange-50 rounded-lg">
          <div className="text-sm text-orange-700 mb-1">缺陷逃逸率</div>
          <div className="text-2xl font-bold text-orange-900">
            {quality.defect_escape_rate != null ? `${quality.defect_escape_rate.toFixed(1)}%` : '-'}
          </div>
          <div className="text-xs text-orange-600">发布后发现的缺陷占比</div>
        </div>
      </div>
    </div>
  );
}

function Bottlenecks({ bottlenecks }: { bottlenecks: BottlenecksData }) {
  const items = bottlenecks?.bottlenecks;

  if (items && items.length > 0) {
    return (
      <div className="bg-white rounded-lg shadow p-6 border-l-4 border-orange-500">
        <h2 className="text-lg font-semibold text-gray-900 mb-4 flex items-center gap-2">
          <AlertTriangle className="h-5 w-5 text-orange-600" />
          瓶颈警告 ({items.length})
        </h2>
        <div className="space-y-3">
          {items.map((bottleneck, idx) => (
            <div key={idx} className="p-4 bg-orange-50 rounded-lg">
              <div className="flex items-center justify-between mb-2">
                <span className="font-medium text-orange-900">
                  {bottleneck.status} 状态
                </span>
                <span className="text-sm text-orange-700">
                  {bottleneck.count} 个工作项
                </span>
              </div>
              <div className="text-sm text-orange-800">
                平均等待: {Math.round(bottleneck.avg_wait_days)}天
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (items && items.length === 0) {
    return (
      <div className="bg-green-50 border border-green-200 rounded-lg p-4">
        <div className="flex items-center gap-2 text-green-800">
          <div className="h-2 w-2 bg-green-500 rounded-full animate-pulse"></div>
          <p className="text-sm font-medium">当前没有检测到瓶颈</p>
        </div>
      </div>
    );
  }

  return null;
}

function getTrendInfo(trend: number) {
  if (trend > 0) {
    return { color: 'text-green-600', Icon: TrendingUp, sign: '+' };
  }
  if (trend < 0) {
    return { color: 'text-red-600', Icon: TrendingDown, sign: '' };
  }
  return { color: 'text-gray-600', Icon: null, sign: '' };
}

function MetricCard({ title, value, unit, trend, icon: Icon, color }: {
  title: string;
  value: number | string | undefined;
  unit?: string;
  trend?: number;
  icon: LucideIcon;
  color: 'blue' | 'purple' | 'green';
}) {
  const colorClasses: Record<string, string> = {
    blue: 'from-blue-500 to-blue-600',
    purple: 'from-purple-500 to-purple-600',
    green: 'from-green-500 to-green-600',
  };

  const trendInfo = getTrendInfo(trend ?? 0);
  const TrendIcon = trendInfo.Icon;

  return (
    <div className="bg-white rounded-lg shadow p-6">
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-sm font-medium text-gray-600">{title}</h3>
        <div className={`p-2 rounded-lg bg-gradient-to-br ${colorClasses[color]}`}>
          <Icon className="h-5 w-5 text-white" />
        </div>
      </div>
      <div className="space-y-1">
        <div className="flex items-baseline gap-2">
          <span className="text-3xl font-bold text-gray-900">{value ?? '-'}</span>
          {unit && <span className="text-sm text-gray-500">{unit}</span>}
        </div>
        {trend !== undefined && TrendIcon && (
          <div className={`flex items-center gap-1 text-sm ${trendInfo.color}`}>
            <TrendIcon className="h-4 w-4" />
            <span>{trendInfo.sign}{trend.toFixed(1)}%</span>
          </div>
        )}
      </div>
    </div>
  );
}
