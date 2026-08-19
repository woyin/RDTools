import { ResponsiveContainer, AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip } from 'recharts';

const STATUS_COLORS: Record<string, string> = {
  needs_triage: '#9ca3af',
  in_progress: '#3b82f6',
  needs_validation: '#f59e0b',
  done: '#10b981',
  closed: '#8b5cf6',
};

const STATUS_LABELS: Record<string, string> = {
  needs_triage: '待整理',
  in_progress: '进行中',
  needs_validation: '待验证',
  done: '已完成',
  closed: '已关闭',
};

export default function CumulativeFlowChart({ data = [], statuses = [], loading = false }: {
  data?: Record<string, unknown>[];
  statuses?: string[];
  loading?: boolean;
}) {
  if (loading) {
    return <div className="h-64 flex items-center justify-center text-sm text-gray-400">加载中...</div>;
  }

  if (!data.length) {
    return <div className="h-64 flex items-center justify-center text-sm text-gray-400">暂无累积流量数据</div>;
  }

  const activeStatuses = statuses.length > 0 ? statuses : Object.keys(STATUS_COLORS);

  return (
    <ResponsiveContainer width="100%" height={300}>
      <AreaChart data={data} margin={{ top: 5, right: 30, left: 20, bottom: 5 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#f0f0f0" />
        <XAxis dataKey="date" tick={{ fontSize: 12 }} stroke="#9ca3af" />
        <YAxis tick={{ fontSize: 12 }} stroke="#9ca3af" />
        <Tooltip
          contentStyle={{ fontSize: 12, borderRadius: 8, border: '1px solid #e5e7eb' }}
        />
        {activeStatuses.map((status) => (
          <Area
            key={status}
            type="monotone"
            dataKey={status}
            name={STATUS_LABELS[status] || status}
            stackId="1"
            stroke={STATUS_COLORS[status] || '#9ca3af'}
            fill={STATUS_COLORS[status] || '#f3f4f6'}
            fillOpacity={0.7}
          />
        ))}
      </AreaChart>
    </ResponsiveContainer>
  );
}
