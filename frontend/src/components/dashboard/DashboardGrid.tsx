import { useState, useCallback, type ReactNode } from 'react';

const LAYOUTS = {
  '2col': {
    label: '2 列',
    className: 'grid grid-cols-2 gap-4',
  },
  '3col': {
    label: '3 列',
    className: 'grid grid-cols-3 gap-4',
  },
  'mixed': {
    label: '混合',
    className: 'grid grid-cols-6 gap-4',
  },
};

type DashboardWidget = { id: string | number; size?: string };

export default function DashboardGrid({ widgets = [], children }: {
  widgets?: DashboardWidget[];
  children: ReactNode | ((widget: DashboardWidget) => ReactNode);
}) {
  const [layout, setLayout] = useState('mixed');

  const getWidgetSpan = useCallback((size?: string) => {
    switch (size) {
      case 'small': return 'col-span-2';
      case 'medium': return 'col-span-3';
      case 'large': return 'col-span-6';
      case 'half': return 'col-span-3';
      default: return 'col-span-3';
    }
  }, []);

  if (layout === '2col' || layout === '3col') {
    const current = LAYOUTS[layout];
    return (
      <div>
        <div className="flex items-center justify-end gap-2 mb-4">
          {Object.entries(LAYOUTS).map(([key, val]) => (
            <button
              key={key}
              onClick={() => setLayout(key)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                layout === key ? 'bg-indigo-600 text-white' : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
              }`}
            >
              {val.label}
            </button>
          ))}
        </div>
        <div className={current.className}>
          {children as ReactNode}
        </div>
      </div>
    );
  }

  // Mixed layout with variable spans
  return (
    <div>
      <div className="flex items-center justify-end gap-2 mb-4">
        {Object.entries(LAYOUTS).map(([key, val]) => (
          <button
            key={key}
            onClick={() => setLayout(key)}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
              layout === key ? 'bg-indigo-600 text-white' : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
            }`}
          >
            {val.label}
          </button>
        ))}
      </div>
      <div className="grid grid-cols-6 gap-4">
        {widgets.map((widget) => (
          <div key={widget.id} className={getWidgetSpan(widget.size)}>
            {typeof children === 'function' ? children(widget) : children}
          </div>
        ))}
      </div>
    </div>
  );
}
