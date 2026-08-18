import { useState, useEffect } from 'react';
import { metricsApi } from '../api/client';
import { TrendingUp, TrendingDown, AlertTriangle, Clock, Activity, BarChart3, Zap, AlertCircle } from 'lucide-react';

export default function MetricsDashboard() {
  const [loading, setLoading] = useState(true);
  const [metrics, setMetrics] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    loadMetrics();
  }, []);

  async function loadMetrics() {
    try {
      setLoading(true);
      setError(null);
      const [throughput, wip, bottlenecks, leadTime, quality] = await Promise.all([
        metricsApi.throughput(),
        metricsApi.wipStatus(),
        metricsApi.bottlenecks(),
        metricsApi.leadTimeStats(),
        metricsApi.qualityTrends(),
      ]);
      setMetrics({ throughput, wip, bottlenecks, leadTime, quality });
    } catch (err) {
      setError(err.message || '加载指标失败');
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
        <button
          onClick={loadMetrics}
          className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors"
        >
          刷新数据
        </button>
      </div>

      <MetricCards throughput={throughput} leadTime={leadTime} wip={wip} />
      <ThroughputTrend daily={throughput?.daily} />
      <WipBreakdown wip={wip} />
      <LeadTimeBreakdown byStatus={leadTime?.by_status} />
      <QualityTrends quality={quality} />
      <Bottlenecks bottlenecks={bottlenecks} />
    </div>
  );
}

function MetricCards({ throughput, leadTime, wip }) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
      <MetricCard
        title="吞吐量"
        value={throughput?.current_period}
        unit="项/周期"
        trend={throughput?.trend_percentage}
        icon={Zap}
        color="blue"
      />
      <MetricCard
        title="交付周期"
        value={leadTime?.avg ? `${Math.round(leadTime.avg)}h` : '-'}
        unit="平均"
        trend={leadTime?.trend_percentage}
        icon={Clock}
        color="purple"
        trendInverted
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

function ThroughputTrend({ daily }) {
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

function WipBreakdown({ wip }) {
  if (!wip?.statuses) return null;

  return (
    <div className="bg-white rounded-lg shadow p-6">
      <h2 className="text-lg font-semibold text-gray-900 mb-4">WIP 状态分布</h2>
      <div className="space-y-2">
        {Object.entries(wip.statuses).map(([status, count]) => (
          <div key={status} className="flex items-center gap-3">
            <div className="w-32 text-sm text-gray-700">{status}</div>
            <div className="flex-1 bg-gray-200 rounded-full h-6 relative">
              <div
                className="bg-gradient-to-r from-blue-500 to-blue-600 h-6 rounded-full flex items-center justify-end pr-2 transition-all"
                style={{ width: `${Math.min((count / wip.total) * 100, 100)}%`, minWidth: count > 0 ? '2rem' : '0' }}
              >
                <span className="text-xs text-white font-medium">{count}</span>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function LeadTimeBreakdown({ byStatus }) {
  if (!byStatus) return null;

  return (
    <div className="bg-white rounded-lg shadow p-6">
      <h2 className="text-lg font-semibold text-gray-900 mb-4">各状态平均耗时</h2>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {Object.entries(byStatus).map(([status, hours]) => (
          <div key={status} className="flex items-center justify-between p-3 bg-gray-50 rounded-lg">
            <span className="text-sm text-gray-700">{status}</span>
            <span className="text-lg font-semibold text-purple-600">
              {Math.round(hours)}h
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function QualityTrends({ quality }) {
  if (!quality?.defect_density) return null;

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
            {quality.defect_escape_rate.toFixed(1)}%
          </div>
          <div className="text-xs text-orange-600">发布后发现的缺陷占比</div>
        </div>
      </div>
    </div>
  );
}

function Bottlenecks({ bottlenecks }) {
  if (bottlenecks?.length > 0) {
    return (
      <div className="bg-white rounded-lg shadow p-6 border-l-4 border-orange-500">
        <h2 className="text-lg font-semibold text-gray-900 mb-4 flex items-center gap-2">
          <AlertTriangle className="h-5 w-5 text-orange-600" />
          瓶颈警告 ({bottlenecks.length})
        </h2>
        <div className="space-y-3">
          {bottlenecks.map((bottleneck, idx) => (
            <div key={idx} className="p-4 bg-orange-50 rounded-lg">
              <div className="flex items-center justify-between mb-2">
                <span className="font-medium text-orange-900">
                  {bottleneck.status} 状态
                </span>
                <span className="text-sm text-orange-700">
                  {bottleneck.count} 个项目
                </span>
              </div>
              <div className="text-sm text-orange-800">
                平均等待: {Math.round(bottleneck.avg_wait_hours)}h |
                最久等待: {Math.round(bottleneck.max_wait_hours)}h
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (bottlenecks?.length === 0) {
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

function getTrendInfo(trend, trendInverted) {
  if (trend > 0) {
    return { color: trendInverted ? 'text-red-600' : 'text-green-600', Icon: TrendingUp, sign: '+' };
  }
  if (trend < 0) {
    return { color: trendInverted ? 'text-green-600' : 'text-red-600', Icon: TrendingDown, sign: '' };
  }
  return { color: 'text-gray-600', Icon: null, sign: '' };
}

function MetricCard({ title, value, unit, trend, icon: Icon, color, trendInverted }) {
  const colorClasses = {
    blue: 'from-blue-500 to-blue-600',
    purple: 'from-purple-500 to-purple-600',
    green: 'from-green-500 to-green-600',
  };

  const trendInfo = getTrendInfo(trend, trendInverted);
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
        {trend !== undefined && trend !== null && TrendIcon && (
          <div className={`flex items-center gap-1 text-sm ${trendInfo.color}`}>
            <TrendIcon className="h-4 w-4" />
            <span>{trendInfo.sign}{trend.toFixed(1)}%</span>
          </div>
        )}
      </div>
    </div>
  );
}
