import { useState, useEffect } from 'react';
import { Bug, TrendingDown, AlertTriangle, CheckCircle2, Clock, type LucideIcon } from 'lucide-react';
import { defectAnalysisApi } from '../api/client';
import NumberCard from '../components/charts/NumberCard';
import DefectTrendChart from '../components/charts/DefectTrendChart';
import DefectDistributionChart from '../components/charts/DefectDistributionChart';
import ChartWidget from '../components/charts/ChartWidget';

interface DefectMetrics {
  total_defects: number;
  open_defects: number;
  resolved_defects: number;
  closed_defects: number;
  defect_density: number;
  avg_resolution_days: number;
  reopen_rate: number;
  critical_count: number;
}

interface TrendPoint {
  date: string;
  opened: number;
  resolved: number;
  cumulative: number;
}

interface DistributionBucket {
  name: string;
  value: number;
}

interface DefectDistribution {
  severity: DistributionBucket[];
  status: DistributionBucket[];
  assignee: DistributionBucket[];
  // Allow arbitrary groups from the API (e.g. severity/status/assignee).
  [key: string]: DistributionBucket[];
}

const mockMetrics: DefectMetrics = {
  total_defects: 45,
  open_defects: 12,
  resolved_defects: 30,
  closed_defects: 28,
  defect_density: 0.23,
  avg_resolution_days: 4.5,
  reopen_rate: 0.08,
  critical_count: 3,
};

const mockTrend: TrendPoint[] = [
  { date: '04-20', opened: 3, resolved: 1, cumulative: 15 },
  { date: '04-22', opened: 2, resolved: 3, cumulative: 14 },
  { date: '04-24', opened: 5, resolved: 2, cumulative: 17 },
  { date: '04-26', opened: 1, resolved: 4, cumulative: 14 },
  { date: '04-28', opened: 3, resolved: 3, cumulative: 14 },
  { date: '04-30', opened: 4, resolved: 5, cumulative: 13 },
  { date: '05-02', opened: 2, resolved: 3, cumulative: 12 },
  { date: '05-04', opened: 1, resolved: 4, cumulative: 9 },
  { date: '05-06', opened: 3, resolved: 2, cumulative: 10 },
  { date: '05-08', opened: 2, resolved: 3, cumulative: 9 },
  { date: '05-10', opened: 0, resolved: 2, cumulative: 7 },
  { date: '05-12', opened: 1, resolved: 3, cumulative: 5 },
];

const mockDistribution: DefectDistribution = {
  severity: [
    { name: '致命', value: 3 },
    { name: '严重', value: 8 },
    { name: '一般', value: 20 },
    { name: '轻微', value: 14 },
  ],
  status: [
    { name: '新建', value: 5 },
    { name: '处理中', value: 7 },
    { name: '已解决', value: 20 },
    { name: '已关闭', value: 13 },
  ],
  assignee: [
    { name: '李四', value: 12 },
    { name: '王五', value: 10 },
    { name: '赵六', value: 8 },
    { name: '张三', value: 6 },
    { name: '钱七', value: 9 },
  ],
};

export default function DefectAnalysis() {
  const [metrics, setMetrics] = useState<DefectMetrics>(mockMetrics);
  const [trendData, setTrendData] = useState<TrendPoint[]>(mockTrend);
  const [distributionData, setDistributionData] = useState<DefectDistribution>(mockDistribution);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      try {
        const [mRes, tRes, dRes] = await Promise.all([
          defectAnalysisApi.metrics('1'),
          defectAnalysisApi.trend('1', 30),
          defectAnalysisApi.distribution('1'),
        ]);
        if (mRes.data) setMetrics({ ...mockMetrics, ...mRes.data });
        if (tRes.data?.length) setTrendData(tRes.data);
        if (dRes.data) setDistributionData({ ...mockDistribution, ...dRes.data });
      } catch {
        /* keep mock data on failure */
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  const metricCards: { title: string; value: number | string; icon: LucideIcon; color: string; bgColor: string; subtitle?: string }[] = [
    { title: '缺陷总数', value: metrics.total_defects, icon: Bug, color: 'text-indigo-600', bgColor: 'bg-indigo-50' },
    { title: '未解决缺陷', value: metrics.open_defects, icon: AlertTriangle, color: 'text-red-600', bgColor: 'bg-red-50' },
    { title: '已解决缺陷', value: metrics.resolved_defects, icon: CheckCircle2, color: 'text-emerald-600', bgColor: 'bg-emerald-50' },
    { title: '平均修复天数', value: `${metrics.avg_resolution_days}天`, icon: Clock, color: 'text-blue-600', bgColor: 'bg-blue-50' },
    { title: '缺陷密度', value: metrics.defect_density, icon: TrendingDown, color: 'text-orange-600', bgColor: 'bg-orange-50' },
    { title: '致命缺陷', value: metrics.critical_count, icon: AlertTriangle, color: 'text-red-700', bgColor: 'bg-red-50', subtitle: `重开率 ${(metrics.reopen_rate * 100).toFixed(0)}%` },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-gray-800">缺陷分析</h1>
        <p className="mt-1 text-sm text-gray-500">跟踪缺陷指标、趋势和分布情况</p>
      </div>

      {/* Metric Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4">
        {metricCards.map((card) => (
          <NumberCard key={card.title} {...card} />
        ))}
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <ChartWidget title="缺陷趋势 (近30天)">
          <DefectTrendChart data={trendData} loading={loading} />
        </ChartWidget>

        <ChartWidget title="缺陷分布">
          <DefectDistributionChart data={distributionData} loading={loading} />
        </ChartWidget>
      </div>
    </div>
  );
}
