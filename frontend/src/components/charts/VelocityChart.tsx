import { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend } from 'recharts';

export default function VelocityChart({ data = [], loading = false }: {
  data?: (
    | { sprint_name: string; planned_points: number | null; completed_points: number | null }
    | { sprint: string; total_points: number; completed_points: number }
  )[];
  loading?: boolean;
}) {
  if (loading) {
    return <div className="h-64 flex items-center justify-center text-sm text-gray-400">加载中...</div>;
  }

  if (!data.length) {
    return <div className="h-64 flex items-center justify-center text-sm text-gray-400">暂无速率数据</div>;
  }

  const chartData = data.map((point) => 'sprint_name' in point
    ? point
    : { sprint_name: point.sprint, planned_points: point.total_points, completed_points: point.completed_points });

  return (
    <ResponsiveContainer width="100%" height={300}>
      <BarChart data={chartData} margin={{ top: 5, right: 30, left: 20, bottom: 5 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#f0f0f0" />
        <XAxis dataKey="sprint_name" tick={{ fontSize: 12 }} stroke="#9ca3af" />
        <YAxis tick={{ fontSize: 12 }} stroke="#9ca3af" />
        <Tooltip
          contentStyle={{ fontSize: 12, borderRadius: 8, border: '1px solid #e5e7eb' }}
        />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="planned_points" name="计划故事点" fill="#e0e7ff" radius={[4, 4, 0, 0]} />
        <Bar dataKey="completed_points" name="已完成故事点" fill="#6366f1" radius={[4, 4, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}
