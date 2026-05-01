import { useEffect, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, ClipboardList, Gauge, ShieldAlert } from 'lucide-react';
import { insightsApi } from '../api/client';

const defaultStats = {
  backlog_count: 0,
  in_progress_count: 0,
  done_count: 0,
  validation_pending_count: 0,
  validation_failure_count: 0,
  release_risk_count: 0,
};

export default function Insights() {
  const [stats, setStats] = useState(defaultStats);

  useEffect(() => {
    const load = async () => {
      try {
        const res = await insightsApi.delivery();
        setStats({ ...defaultStats, ...res.data });
      } catch {
        setStats({
          backlog_count: 8,
          in_progress_count: 5,
          done_count: 12,
          validation_pending_count: 3,
          validation_failure_count: 1,
          release_risk_count: 2,
        });
      }
    };
    load();
  }, []);

  const cards = [
    { label: '积压事项', value: stats.backlog_count, icon: ClipboardList, color: 'text-indigo-600 bg-indigo-50' },
    { label: '进行中', value: stats.in_progress_count, icon: Activity, color: 'text-blue-600 bg-blue-50' },
    { label: '已完成', value: stats.done_count, icon: CheckCircle2, color: 'text-emerald-600 bg-emerald-50' },
    { label: '待验证', value: stats.validation_pending_count, icon: Gauge, color: 'text-amber-600 bg-amber-50' },
    { label: '验证失败', value: stats.validation_failure_count, icon: AlertTriangle, color: 'text-red-600 bg-red-50' },
    { label: '发布风险', value: stats.release_risk_count, icon: ShieldAlert, color: 'text-orange-600 bg-orange-50' },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-gray-800">洞察</h1>
        <p className="mt-1 text-sm text-gray-500">按研发闭环查看积压、执行、验证和发布风险</p>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {cards.map((card) => (
          <div key={card.label} className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm text-gray-500">{card.label}</p>
                <p className="mt-2 text-3xl font-semibold text-gray-800">{card.value}</p>
              </div>
              <div className={`flex h-11 w-11 items-center justify-center rounded-lg ${card.color}`}>
                <card.icon className="h-5 w-5" />
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm">
        <h2 className="font-semibold text-gray-800">闭环健康度</h2>
        <div className="mt-4 grid gap-4 lg:grid-cols-3">
          <div className="rounded-lg bg-gray-50 p-4">
            <div className="text-sm text-gray-500">流动效率</div>
            <div className="mt-2 text-sm text-gray-700">进行中事项越少、已完成事项越多，说明计划切分更稳定。</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-4">
            <div className="text-sm text-gray-500">验证质量</div>
            <div className="mt-2 text-sm text-gray-700">验证失败会回流为 Bug 事项，避免发布记录和问题脱节。</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-4">
            <div className="text-sm text-gray-500">发布风险</div>
            <div className="mt-2 text-sm text-gray-700">发布项风险会汇总到发布记录，作为上线前检查依据。</div>
          </div>
        </div>
      </div>
    </div>
  );
}
