import { useState, useMemo } from 'react';
import { GripVertical, ChevronDown, ChevronUp } from 'lucide-react';

const STATUS_COLUMNS = [
  { key: 'needs_triage', label: '待整理', color: 'border-t-gray-400' },
  { key: 'in_progress', label: '进行中', color: 'border-t-blue-500' },
  { key: 'needs_validation', label: '待验证', color: 'border-t-yellow-500' },
  { key: 'done', label: '已完成', color: 'border-t-green-500' },
  { key: 'closed', label: '已关闭', color: 'border-t-purple-500' },
];

const PRIORITY_BADGE = {
  critical: 'bg-red-100 text-red-700',
  high: 'bg-orange-100 text-orange-700',
  medium: 'bg-blue-100 text-blue-700',
  low: 'bg-gray-100 text-gray-600',
};

const PRIORITY_LABEL = {
  critical: 'P0',
  high: 'P1',
  medium: 'P2',
  low: 'P3',
};

export default function KanbanBoard({ items = [], onMoveItem }) {
  const [selectedId, setSelectedId] = useState(null);
  const [moveMenuId, setMoveMenuId] = useState(null);

  const columns = useMemo(() => {
    return STATUS_COLUMNS.map((col) => ({
      ...col,
      items: items.filter((item) => item.status === col.key),
    }));
  }, [items]);

  const handleMove = (item, newStatus) => {
    onMoveItem?.(item, newStatus);
    setMoveMenuId(null);
  };

  return (
    <div className="grid grid-cols-5 gap-3">
      {columns.map((col) => (
        <div key={col.key} className="rounded-xl bg-gray-50 p-3 border-t-4 pt-2 min-h-[400px]">
          <div className="flex items-center justify-between mb-3">
            <h4 className="text-sm font-semibold text-gray-700">{col.label}</h4>
            <span className="rounded-full bg-white px-2 py-0.5 text-xs text-gray-500 shadow-sm">
              {col.items.length}
            </span>
          </div>
          <div className="space-y-2">
            {col.items.map((item) => (
              <div
                key={item.id}
                className={`relative rounded-lg bg-white p-3 shadow-sm border transition-all hover:shadow-md cursor-pointer ${
                  selectedId === item.id ? 'border-indigo-300 ring-2 ring-indigo-100' : 'border-gray-100'
                }`}
                onClick={() => setSelectedId(selectedId === item.id ? null : item.id)}
              >
                <div className="flex items-start justify-between gap-2">
                  <p className="text-sm font-medium text-gray-800 line-clamp-2 flex-1">{item.title}</p>
                  <div className="relative">
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        setMoveMenuId(moveMenuId === item.id ? null : item.id);
                      }}
                      className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600"
                    >
                      <GripVertical className="w-3.5 h-3.5" />
                    </button>
                    {moveMenuId === item.id && (
                      <div className="absolute right-0 top-6 z-10 w-36 rounded-lg border border-gray-200 bg-white shadow-lg py-1">
                        {STATUS_COLUMNS.filter((c) => c.key !== item.status).map((c) => (
                          <button
                            key={c.key}
                            onClick={(e) => {
                              e.stopPropagation();
                              handleMove(item, c.key);
                            }}
                            className="w-full px-3 py-1.5 text-left text-xs text-gray-600 hover:bg-indigo-50 hover:text-indigo-600"
                          >
                            移至 {c.label}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
                <div className="mt-2 flex items-center justify-between">
                  <span className={`text-xs px-1.5 py-0.5 rounded ${PRIORITY_BADGE[item.priority] || 'bg-gray-100 text-gray-600'}`}>
                    {PRIORITY_LABEL[item.priority] || item.priority}
                  </span>
                  {item.assignee && (
                    <div className="flex items-center gap-1.5">
                      <span className="text-xs text-gray-400">{item.assignee}</span>
                      <div className="w-6 h-6 rounded-full bg-indigo-100 flex items-center justify-center">
                        <span className="text-xs text-indigo-600">{item.assignee[0]}</span>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            ))}
            {col.items.length === 0 && (
              <div className="rounded-lg border-2 border-dashed border-gray-200 p-6 text-center text-xs text-gray-400">
                拖拽或移动事项到此列
              </div>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}
