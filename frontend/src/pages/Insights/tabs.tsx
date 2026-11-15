import {
  Activity, AlertTriangle, CheckCircle2, ClipboardList, Gauge, ShieldAlert, type LucideIcon,
} from 'lucide-react';
import type { DeliveryStats } from './constants';

export function DeliveryTab({ stats }: { stats: DeliveryStats }) {
  const cards: { label: string; value: number; icon: LucideIcon; color: string }[] = [
    { label: '积压事项', value: stats.backlog_count, icon: ClipboardList, color: stats.backlog_count > 0 ? 'text-indigo-600 bg-indigo-50' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
    { label: '进行中', value: stats.in_progress_count, icon: Activity, color: stats.in_progress_count > 0 ? 'text-blue-600 bg-blue-50' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
    { label: '已完成', value: stats.done_count, icon: CheckCircle2, color: stats.done_count > 0 ? 'text-emerald-600 bg-emerald-50' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
    { label: '待验证', value: stats.validation_pending_count, icon: Gauge, color: stats.validation_pending_count > 0 ? 'text-amber-600 bg-amber-50' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
    { label: '验证失败', value: stats.validation_failure_count, icon: AlertTriangle, color: stats.validation_failure_count > 0 ? 'text-red-600 bg-red-50' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
    { label: '发布风险', value: stats.release_risk_count, icon: ShieldAlert, color: stats.release_risk_count > 0 ? 'text-orange-600 bg-orange-50' : 'text-gray-400 bg-gray-50 dark:bg-gray-750' },
  ];

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {cards.map((card) => (
          <div key={card.label} className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-5 shadow-sm">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm text-gray-500 dark:text-gray-400">{card.label}</p>
                <p className="mt-2 text-3xl font-semibold text-gray-800 dark:text-gray-100">{card.value}</p>
              </div>
              <div className={`flex h-11 w-11 items-center justify-center rounded-lg ${card.color}`}>
                <card.icon className="h-5 w-5" />
              </div>
            </div>
          </div>
        
        ))}
      </div>
      <div className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-5 shadow-sm">
        <h2 className="font-semibold text-gray-800 dark:text-gray-100">闭环健康度</h2>
        <div className="mt-4 grid gap-4 lg:grid-cols-3">
          <div className="rounded-lg bg-gray-50 dark:bg-gray-750 p-4">
            <div className="text-sm text-gray-500 dark:text-gray-400">流动效率</div>
            <div className="mt-2 text-sm text-gray-700 dark:text-gray-300">进行中事项越少、已完成事项越多，说明计划切分更稳定。</div>
          </div>
          <div className="rounded-lg bg-gray-50 dark:bg-gray-750 p-4">
            <div className="text-sm text-gray-500 dark:text-gray-400">验证质量</div>
            <div className="mt-2 text-sm text-gray-700 dark:text-gray-300">验证失败会回流为 Bug 事项，避免发布记录和问题脱节。</div>
          </div>
          <div className="rounded-lg bg-gray-50 dark:bg-gray-750 p-4">
            <div className="text-sm text-gray-500 dark:text-gray-400">发布风险</div>
            <div className="mt-2 text-sm text-gray-700 dark:text-gray-300">发布项风险会汇总到发布记录，作为上线前检查依据。</div>
          </div>
        </div>
      </div>
    </div>
  );
}
