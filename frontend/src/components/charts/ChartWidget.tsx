import { useState, type ReactNode } from 'react';
import { Settings, X, GripVertical } from 'lucide-react';

type ChartWidgetProps = {
  title: string;
  children: ReactNode;
  // Only required when onRemove/onConfigure are wired up (dashboard widgets).
  widgetId?: string | number;
  onRemove?: (widgetId: string | number) => void;
  onConfigure?: (widgetId: string | number) => void;
};

export default function ChartWidget({ title, children, onRemove, onConfigure, widgetId }: ChartWidgetProps) {
  const [showActions, setShowActions] = useState(false);

  return (
    <div
      className="rounded-lg border border-gray-100 bg-white shadow-sm"
      onMouseEnter={() => setShowActions(true)}
      onMouseLeave={() => setShowActions(false)}
    >
      <div className="flex items-center justify-between border-b border-gray-100 px-4 py-2.5">
        <div className="flex items-center gap-2">
          <GripVertical className="w-4 h-4 text-gray-300 cursor-grab" />
          <h3 className="text-sm font-semibold text-gray-700">{title}</h3>
        </div>
        {showActions && (
          <div className="flex items-center gap-1">
            {onConfigure && widgetId !== undefined && (
              <button onClick={() => onConfigure(widgetId)} className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600">
                <Settings className="w-3.5 h-3.5" />
              </button>
            )}
            {onRemove && widgetId !== undefined && (
              <button onClick={() => onRemove(widgetId)} className="rounded p-1 text-gray-400 hover:bg-red-50 hover:text-red-500">
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        )}
      </div>
      <div className="p-4">{children}</div>
    </div>
  );
}
