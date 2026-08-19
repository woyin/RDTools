import { useState } from 'react';
import { ResponsiveContainer, PieChart, Pie, Cell, Tooltip, Legend } from 'recharts';

const COLORS = ['#6366f1', '#3b82f6', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#ec4899', '#14b8a6'];

const VIEW_MODES = [
  { value: 'severity', label: '按严重程度' },
  { value: 'status', label: '按状态' },
  { value: 'assignee', label: '按负责人' },
];

type DistributionItem = {
  name?: string;
  label?: string;
  key?: string;
  count?: number;
  value?: number;
};

export default function DefectDistributionChart({ data = {}, loading = false }: {
  data?: Record<string, DistributionItem[]>;
  loading?: boolean;
}) {
  const [view, setView] = useState('severity');

  if (loading) {
    return <div className="h-64 flex items-center justify-center text-sm text-gray-400">加载中...</div>;
  }

  const currentData = data[view] || [];
  if (!currentData.length) {
    return <div className="h-64 flex items-center justify-center text-sm text-gray-400">暂无缺陷分布数据</div>;
  }

  const chartData = currentData.map((item) => ({
    name: item.name || item.label || item.key,
    value: item.count || item.value || 0,
  }));

  return (
    <div>
      <div className="flex items-center gap-2 mb-3">
        {VIEW_MODES.map((mode) => (
          <button
            key={mode.value}
            onClick={() => setView(mode.value)}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
              view === mode.value ? 'bg-indigo-600 text-white' : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
            }`}
          >
            {mode.label}
          </button>
        ))}
      </div>
      <ResponsiveContainer width="100%" height={300}>
        <PieChart>
          <Pie
            data={chartData}
            cx="50%"
            cy="50%"
            innerRadius={60}
            outerRadius={100}
            paddingAngle={2}
            dataKey="value"
            label={({ name, percent }) => `${name} ${((percent ?? 0) * 100).toFixed(0)}%`}
            labelLine={{ strokeWidth: 1 }}
          >
            {chartData.map((_, index) => (
              <Cell key={index} fill={COLORS[index % COLORS.length]} />
            ))}
          </Pie>
          <Tooltip contentStyle={{ fontSize: 12, borderRadius: 8, border: '1px solid #e5e7eb' }} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
        </PieChart>
      </ResponsiveContainer>
    </div>
  );
}
