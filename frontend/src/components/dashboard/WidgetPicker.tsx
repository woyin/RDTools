import { useState } from 'react';
import { X, BarChart3, PieChart, Activity, TrendingUp, FileText, LayoutDashboard } from 'lucide-react';

const WIDGET_TYPES = [
  { type: 'burndown', label: '燃尽图', icon: TrendingUp, description: 'Sprint 燃尽趋势' },
  { type: 'burnup', label: '燃起图', icon: TrendingUp, description: '范围与完成进度' },
  { type: 'velocity', label: '速率图', icon: BarChart3, description: '迭代速率对比' },
  { type: 'cumulative_flow', label: '累积流量图', icon: Activity, description: '状态流动趋势' },
  { type: 'defect_trend', label: '缺陷趋势', icon: TrendingUp, description: '缺陷开合趋势' },
  { type: 'defect_distribution', label: '缺陷分布', icon: PieChart, description: '缺陷分类占比' },
  { type: 'number_card', label: '指标卡', icon: LayoutDashboard, description: '单个关键指标' },
  { type: 'text', label: '文本', icon: FileText, description: '自定义文本内容' },
];

const SIZES = [
  { value: 'small', label: '小' },
  { value: 'medium', label: '中' },
  { value: 'large', label: '大' },
];

type WidgetConfig = { metric?: string };

type WidgetPickerProps = {
  open: boolean;
  onClose: () => void;
  onAdd: (widget: { widget_type: string | null; title: string; size: string; config: WidgetConfig }) => void;
};

export default function WidgetPicker({ open, onClose, onAdd }: WidgetPickerProps) {
  const [selectedType, setSelectedType] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [size, setSize] = useState('medium');
  const [config, setConfig] = useState<WidgetConfig>({});

  if (!open) return null;

  const handleAdd = () => {
    onAdd({
      widget_type: selectedType,
      title: title || WIDGET_TYPES.find((w) => w.type === selectedType)?.label || selectedType || '',
      size,
      config,
    });
    setSelectedType(null);
    setTitle('');
    setSize('medium');
    setConfig({});
    onClose();
  };

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">添加组件</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X className="w-5 h-5" />
          </button>
        </div>

        {!selectedType ? (
          <div className="grid grid-cols-2 gap-3">
            {WIDGET_TYPES.map((w) => (
              <button
                key={w.type}
                onClick={() => setSelectedType(w.type)}
                className="flex items-start gap-3 rounded-lg border border-gray-200 p-3 text-left hover:border-indigo-300 hover:bg-indigo-50 transition-colors"
              >
                <w.icon className="w-5 h-5 text-indigo-500 shrink-0 mt-0.5" />
                <div>
                  <p className="text-sm font-medium text-gray-800">{w.label}</p>
                  <p className="text-xs text-gray-500">{w.description}</p>
                </div>
              </button>
            ))}
          </div>
        ) : (
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">标题</label>
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder={WIDGET_TYPES.find((w) => w.type === selectedType)?.label}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">大小</label>
              <div className="flex gap-2">
                {SIZES.map((s) => (
                  <button
                    key={s.value}
                    onClick={() => setSize(s.value)}
                    className={`rounded-lg px-4 py-2 text-sm ${
                      size === s.value ? 'bg-indigo-600 text-white' : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
                    }`}
                  >
                    {s.label}
                  </button>
                ))}
              </div>
            </div>
            {selectedType === 'number_card' && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">指标类型</label>
                <select
                  value={config.metric || 'backlog_count'}
                  onChange={(e) => setConfig({ ...config, metric: e.target.value })}
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
                >
                  <option value="backlog_count">积压事项数</option>
                  <option value="in_progress_count">进行中事项数</option>
                  <option value="done_count">已完成事项数</option>
                  <option value="defect_count">缺陷总数</option>
                  <option value="open_defects">未解决缺陷</option>
                </select>
              </div>
            )}
            <div className="flex justify-between pt-2">
              <button
                onClick={() => setSelectedType(null)}
                className="rounded-lg border border-gray-200 px-4 py-2 text-sm text-gray-600 hover:bg-gray-50"
              >
                返回
              </button>
              <button
                onClick={handleAdd}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
              >
                添加
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
