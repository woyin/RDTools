import { useMemo } from 'react';
import { parseDate, daysBetween } from '../utils/format';

const STATUS_COLORS: Record<string, string> = {
  needs_triage: '#9ca3af',
  in_progress: '#3b82f6',
  needs_validation: '#f59e0b',
  done: '#10b981',
  closed: '#8b5cf6',
};

type GanttItem = {
  id?: string | number;
  title?: string;
  status?: string;
  start_date?: string | null;
  due_date?: string | null;
};

type GanttBar = {
  id?: string | number;
  title?: string;
  status?: string;
  offset: number;
  width: number;
  startDate?: string;
  dueDate?: string;
};

type DatedItem = GanttItem & { start_date: string; due_date: string };

export default function GanttChart({ items = [] }: { items?: GanttItem[] }) {
  const chartData = useMemo(() => {
    const dated = items.filter((it): it is DatedItem => Boolean(it.start_date && it.due_date));
    if (!dated.length) return { bars: [] as GanttBar[], totalDays: 0, startDate: null as Date | null };

    const allStarts = dated
      .map((it) => parseDate(it.start_date))
      .filter((d): d is Date => d !== null);
    const allEnds = dated
      .map((it) => parseDate(it.due_date))
      .filter((d): d is Date => d !== null);
    const minDate = new Date(Math.min(...allStarts.map((d) => d.getTime())));
    const maxDate = new Date(Math.max(...allEnds.map((d) => d.getTime())));

    minDate.setDate(minDate.getDate() - 1);
    maxDate.setDate(maxDate.getDate() + 1);

    const totalDays = daysBetween(minDate, maxDate);
    if (totalDays <= 0) return { bars: [] as GanttBar[], totalDays: 0, startDate: null as Date | null };

    const bars: GanttBar[] = dated.map((it) => {
      // start_date/due_date are non-empty strings here, so parseDate returns a Date.
      const start = parseDate(it.start_date)!;
      const end = parseDate(it.due_date)!;
      const offsetDays = daysBetween(minDate, start);
      const durationDays = Math.max(daysBetween(start, end), 1);
      return {
        id: it.id,
        title: it.title,
        status: it.status,
        offset: (offsetDays / totalDays) * 100,
        width: (durationDays / totalDays) * 100,
        startDate: it.start_date,
        dueDate: it.due_date,
      };
    });

    return { bars, totalDays, startDate: minDate };
  }, [items]);

  const dateHeaders = useMemo(() => {
    if (!chartData.startDate || chartData.totalDays <= 0) return [] as { label: string; offset: number }[];
    const headers: { label: string; offset: number }[] = [];
    const step = Math.max(1, Math.floor(chartData.totalDays / 8));
    for (let i = 0; i <= chartData.totalDays; i += step) {
      const d = new Date(chartData.startDate);
      d.setDate(d.getDate() + i);
      headers.push({
        label: `${d.getMonth() + 1}/${d.getDate()}`,
        offset: (i / chartData.totalDays) * 100,
      });
    }
    return headers;
  }, [chartData]);

  if (!chartData.bars.length) {
    return (
      <div className="rounded-lg border border-gray-100 bg-white p-6 text-center text-sm text-gray-500">
        暂无带有起止日期的事项，无法显示甘特图
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-gray-100 bg-white shadow-sm">
      <div className="flex items-center justify-between border-b border-gray-100 px-4 py-3">
        <h3 className="text-sm font-semibold text-gray-700">甘特图</h3>
        <div className="flex items-center gap-3">
          {Object.entries(STATUS_COLORS).map(([status, color]) => (
            <div key={status} className="flex items-center gap-1">
              <div className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: color }} />
              <span className="text-xs text-gray-500">{status}</span>
            </div>
          ))}
        </div>
      </div>

      {/* Timeline header */}
      <div className="relative h-8 border-b border-gray-100 ml-40 mr-4">
        {dateHeaders.map((h, i) => (
          <span
            key={i}
            className="absolute top-1 text-xs text-gray-400 -translate-x-1/2"
            style={{ left: `${h.offset}%` }}
          >
            {h.label}
          </span>
        ))}
      </div>

      {/* Rows */}
      <div className="p-4 space-y-1">
        {chartData.bars.map((bar) => (
          <div key={bar.id} className="flex items-center gap-0">
            <div className="w-40 shrink-0 truncate pr-3 text-xs text-gray-600">{bar.title}</div>
            <div className="flex-1 relative h-7">
              <div className="absolute inset-0 flex items-center">
                <div
                  className="h-5 rounded-md flex items-center px-2 text-xs text-white font-medium truncate"
                  style={{
                    marginLeft: `${bar.offset}%`,
                    width: `${Math.max(bar.width, 2)}%`,
                    backgroundColor: STATUS_COLORS[bar.status || ''] || '#9ca3af',
                  }}
                  title={`${bar.startDate} ~ ${bar.dueDate}`}
                >
                  {bar.width > 8 ? bar.title : ''}
                </div>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
