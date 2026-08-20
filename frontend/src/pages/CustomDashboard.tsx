import { useState, useEffect, type FormEvent, type ReactNode } from 'react';
import { LayoutDashboard, Plus, Trash2, Settings, X } from 'lucide-react';
import { dashboardsApi } from '../api/client';
import ChartWidget from '../components/charts/ChartWidget';
import BurndownChart from '../components/charts/BurndownChart';
import BurnupChart from '../components/charts/BurnupChart';
import VelocityChart from '../components/charts/VelocityChart';
import CumulativeFlowChart from '../components/charts/CumulativeFlowChart';
import DefectTrendChart from '../components/charts/DefectTrendChart';
import DefectDistributionChart from '../components/charts/DefectDistributionChart';
import NumberCard from '../components/charts/NumberCard';
import DashboardGrid from '../components/dashboard/DashboardGrid';
import WidgetPicker from '../components/dashboard/WidgetPicker';

type WidgetConfig = { metric?: string };

type DashboardWidget = {
  id: string;
  widget_type: string;
  title: string;
  size?: string;
  config?: WidgetConfig;
};

type Dashboard = { id: string; name: string; description?: string; widgets: DashboardWidget[] };

const mockBurndown = [
  { date: '01-01', ideal: 40, actual: 40 },
  { date: '01-03', ideal: 34, actual: 38 },
  { date: '01-05', ideal: 28, actual: 32 },
  { date: '01-07', ideal: 22, actual: 25 },
  { date: '01-09', ideal: 16, actual: 20 },
  { date: '01-11', ideal: 10, actual: 14 },
  { date: '01-14', ideal: 0, actual: 8 },
];

const mockVelocity = [
  { sprint: 'Sprint 1', total_points: 30, completed_points: 28 },
  { sprint: 'Sprint 2', total_points: 35, completed_points: 32 },
  { sprint: 'Sprint 3', total_points: 40, completed_points: 36 },
];

const mockDefectTrend = [
  { date: '05-01', opened: 3, resolved: 1, cumulative: 15 },
  { date: '05-05', opened: 2, resolved: 4, cumulative: 13 },
  { date: '05-10', opened: 1, resolved: 2, cumulative: 12 },
  { date: '05-15', opened: 4, resolved: 3, cumulative: 13 },
  { date: '05-20', opened: 2, resolved: 5, cumulative: 10 },
];

const mockDistribution = {
  severity: [
    { name: '致命', value: 3 },
    { name: '严重', value: 8 },
    { name: '一般', value: 20 },
  ],
};

const defaultWidgets: DashboardWidget[] = [
  { id: 'w1', widget_type: 'burndown', title: '燃尽图', size: 'medium', config: {} },
  { id: 'w2', widget_type: 'velocity', title: '迭代速率', size: 'medium', config: {} },
  { id: 'w3', widget_type: 'defect_trend', title: '缺陷趋势', size: 'medium', config: {} },
  { id: 'w4', widget_type: 'defect_distribution', title: '缺陷分布', size: 'medium', config: {} },
];

const mockDashboards: Dashboard[] = [
  { id: 'd1', name: '研发总览', description: '项目整体进度和质量概览', widgets: defaultWidgets },
];

const WIDGET_RENDERERS: Record<string, (widget: DashboardWidget) => ReactNode> = {
  burndown: () => <BurndownChart data={mockBurndown} />,
  burnup: () => <BurnupChart data={mockBurndown.map((d) => ({ date: d.date, total: d.ideal + 5, completed: d.ideal - d.actual }))} />,
  velocity: () => <VelocityChart data={mockVelocity} />,
  cumulative_flow: () => <CumulativeFlowChart data={[]} />,
  defect_trend: () => <DefectTrendChart data={mockDefectTrend} />,
  defect_distribution: () => <DefectDistributionChart data={mockDistribution} />,
  number_card: (widget) => <NumberCard title={widget.title} value="12" />,
  text: (widget) => <div className="text-sm text-gray-600">{String((widget.config as { text?: unknown } | undefined)?.text ?? '自定义文本内容')}</div>,
};

function renderWidgetContent(widget: DashboardWidget) {
  const render = WIDGET_RENDERERS[widget.widget_type];
  return render ? render(widget) : <div className="text-sm text-gray-400">未知组件类型</div>;
}

type NewDashboardForm = { name: string; description: string };

export default function CustomDashboard() {
  const [dashboards, setDashboards] = useState<Dashboard[]>(mockDashboards);
  const [selected, setSelected] = useState<Dashboard | null>(mockDashboards[0]);
  const [showPicker, setShowPicker] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [newDash, setNewDash] = useState<NewDashboardForm>({ name: '', description: '' });

  useEffect(() => {
    const load = async () => {
      try {
        const res = await dashboardsApi.list('1');
        if (res.data?.length) {
          setDashboards(res.data);
          setSelected(res.data[0]);
        }
      } catch { /* keep mock */ }
    };
    load();
  }, []);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    if (!newDash.name.trim()) return;
    const created: Dashboard = {
      id: `d-${Date.now()}`,
      name: newDash.name,
      description: newDash.description,
      widgets: [],
    };
    try {
      const res = await dashboardsApi.create({ ...newDash, project_id: 1 });
      if (res.data) created.id = res.data.id;
    } catch { /* local */ }
    setDashboards((prev) => [...prev, created]);
    setSelected(created);
    setShowCreate(false);
    setNewDash({ name: '', description: '' });
  };

  const handleDelete = async (id: string) => {
    try { await dashboardsApi.delete(id); } catch { /* */ }
    const updated = dashboards.filter((d) => d.id !== id);
    setDashboards(updated);
    if (selected?.id === id) setSelected(updated[0] || null);
  };

  const handleAddWidget = async (widgetData: { widget_type: string | null; title: string; size: string; config: WidgetConfig }) => {
    if (!selected) return;
    const widget: DashboardWidget = {
      id: `w-${Date.now()}`,
      widget_type: widgetData.widget_type || 'text',
      title: widgetData.title,
      size: widgetData.size,
      config: widgetData.config,
    };
    const updatedDash: Dashboard = {
      ...selected,
      widgets: [...(selected.widgets || []), widget],
    };
    try {
      await dashboardsApi.addWidget(selected.id, widgetData);
    } catch { /* local */ }
    setSelected(updatedDash);
    setDashboards((prev) => prev.map((d) => (d.id === selected.id ? updatedDash : d)));
  };

  const handleRemoveWidget = async (widgetId: string) => {
    if (!selected) return;
    const updatedDash: Dashboard = {
      ...selected,
      widgets: (selected.widgets || []).filter((w) => w.id !== widgetId),
    };
    try {
      await dashboardsApi.deleteWidget(selected.id, widgetId);
    } catch { /* local */ }
    setSelected(updatedDash);
    setDashboards((prev) => prev.map((d) => (d.id === selected.id ? updatedDash : d)));
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">自定义仪表盘</h1>
          <p className="mt-1 text-sm text-gray-500">创建和配置自定义数据看板</p>
        </div>
        <div className="flex items-center gap-3">
          {dashboards.length > 0 && (
            <select
              value={selected?.id || ''}
              onChange={(e) => setSelected(dashboards.find((d) => String(d.id) === e.target.value) || null)}
              className="rounded-lg border border-gray-200 px-3 py-1.5 text-sm outline-none"
            >
              {dashboards.map((d) => (
                <option key={d.id} value={d.id}>{d.name}</option>
              ))}
            </select>
          )}
          <button
            onClick={() => setShowCreate(true)}
            className="flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
          >
            <Plus className="w-4 h-4" />
            新建仪表盘
          </button>
        </div>
      </div>

      {/* Dashboard Tabs */}
      {dashboards.length > 1 && (
        <div className="flex gap-2">
          {dashboards.map((d) => (
            <button
              key={d.id}
              onClick={() => setSelected(d)}
              className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors ${
                selected?.id === d.id
                  ? 'bg-indigo-100 text-indigo-700'
                  : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
              }`}
            >
              <LayoutDashboard className="w-4 h-4" />
              {d.name}
              {dashboards.length > 1 && (
                <button
                  onClick={(e) => { e.stopPropagation(); handleDelete(d.id); }}
                  className="ml-1 text-gray-400 hover:text-red-500"
                >
                  <Trash2 className="w-3 h-3" />
                </button>
              )}
            </button>
          ))}
        </div>
      )}

      {/* Selected Dashboard */}
      {selected ? (
        <div>
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-lg font-semibold text-gray-800">{selected.name}</h2>
              {selected.description && <p className="text-sm text-gray-500">{selected.description}</p>}
            </div>
            <button
              onClick={() => setShowPicker(true)}
              className="flex items-center gap-1.5 rounded-lg border border-gray-200 px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-50"
            >
              <Plus className="w-4 h-4" />
              添加组件
            </button>
          </div>

          <DashboardGrid widgets={selected.widgets || []}>
            {(widget) => {
              const w = widget as DashboardWidget;
              return (
                <ChartWidget
                  key={w.id}
                  widgetId={w.id}
                  title={w.title}
                  onRemove={(id) => void handleRemoveWidget(String(id))}
                >
                  {renderWidgetContent(w)}
                </ChartWidget>
              );
            }}
          </DashboardGrid>
        </div>
      ) : (
        <div className="rounded-lg border border-gray-200 bg-white p-12 text-center">
          <LayoutDashboard className="w-12 h-12 text-gray-300 mx-auto mb-3" />
          <p className="text-sm text-gray-500">创建一个仪表盘开始使用</p>
        </div>
      )}

      {/* Create Dashboard Modal */}
      {showCreate && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-md mx-4 p-6">
            <div className="flex items-center justify-between mb-5">
              <h3 className="text-lg font-semibold text-gray-800">新建仪表盘</h3>
              <button onClick={() => setShowCreate(false)} className="text-gray-400 hover:text-gray-600">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleCreate} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">名称</label>
                <input
                  value={newDash.name}
                  onChange={(e) => setNewDash({ ...newDash, name: e.target.value })}
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
                  placeholder="如: 研发总览"
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">描述</label>
                <textarea
                  value={newDash.description}
                  onChange={(e) => setNewDash({ ...newDash, description: e.target.value })}
                  rows={2}
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-indigo-500 resize-none"
                  placeholder="仪表盘用途..."
                />
              </div>
              <div className="flex justify-end gap-3 pt-2">
                <button type="button" onClick={() => setShowCreate(false)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">
                  取消
                </button>
                <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">
                  创建
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <WidgetPicker open={showPicker} onClose={() => setShowPicker(false)} onAdd={handleAddWidget} />
    </div>
  );
}
