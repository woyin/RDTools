import { ResponsiveContainer, AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, Legend } from 'recharts';

export default function BurnupChart({ data = [], loading = false }: {
  data?: { date: string; total: number | null; completed: number | null }[];
  loading?: boolean;
}) {
  if (loading) {
    return <div className="h-64 flex items-center justify-center text-sm text-gray-400">加载中...</div>;
  }

  if (!data.length) {
    return <div className="h-64 flex items-center justify-center text-sm text-gray-400">暂无燃起数据</div>;
  }

  return (
    <ResponsiveContainer width="100%" height={300}>
      <AreaChart data={data} margin={{ top: 5, right: 30, left: 20, bottom: 5 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#f0f0f0" />
        <XAxis dataKey="date" tick={{ fontSize: 12 }} stroke="#9ca3af" />
        <YAxis tick={{ fontSize: 12 }} stroke="#9ca3af" />
        <Tooltip
          contentStyle={{ fontSize: 12, borderRadius: 8, border: '1px solid #e5e7eb' }}
        />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Area
          type="monotone"
          dataKey="total"
          name="总范围"
          stroke="#9ca3af"
          fill="#f3f4f6"
          strokeWidth={1.5}
        />
        <Area
          type="monotone"
          dataKey="completed"
          name="已完成"
          stroke="#6366f1"
          fill="#eef2ff"
          strokeWidth={2}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}
