import { LEVEL_COLORS } from './constants';

export function ScoreBar({ score, maxScore = 100, showLabel = true }: {
  score: number;
  maxScore?: number;
  showLabel?: boolean;
}) {
  const pct = Math.min(100, (score / maxScore) * 100);
  let color = 'bg-emerald-500';
  if (pct < 60) color = 'bg-red-500';
  else if (pct < 70) color = 'bg-orange-500';
  else if (pct < 80) color = 'bg-blue-500';
  else if (pct < 90) color = 'bg-indigo-500';

  return (
    <div className="flex items-center gap-2 w-full">
      <div className="flex-1 h-2.5 bg-gray-200 dark:bg-gray-700 rounded-full overflow-hidden">
        <div className={`h-full rounded-full transition-all duration-500 ${color}`} style={{ width: `${pct}%` }} />
      </div>
      {showLabel && <span className="text-sm font-medium text-gray-700 dark:text-gray-300 w-12 text-right">{score.toFixed(1)}</span>}
    </div>
  );
}

export function LevelBadge({ level }: { level?: string | null }) {
  const cls = LEVEL_COLORS[level ?? ''] || 'bg-gray-100 text-gray-600 border-gray-200';
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold border ${cls}`}>
      {level || '未评定'}
    </span>
  );
}
