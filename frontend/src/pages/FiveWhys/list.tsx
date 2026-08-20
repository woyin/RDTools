import { CATEGORY_COLORS, CATEGORY_LABELS, STATUS_COLORS, STATUS_LABELS, type FiveWhysAnalysis } from './constants';

export function AnalysisList({ analyses, loading, selectedAnalysis, onSelect }: {
  analyses: FiveWhysAnalysis[];
  loading: boolean;
  selectedAnalysis: string | number | null;
  onSelect: (id: string | number) => void;
}) {
  return (
    <div className="lg:col-span-1 space-y-2">
      <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">分析列表</h3>
      {loading ? (
        <div className="text-center py-8 text-gray-500">加载中...</div>
      ) : analyses.length === 0 ? (
        <div className="text-center py-8 text-gray-500 text-sm">暂无分析记录</div>
      ) : (
        analyses.map(a => (
          <AnalysisListItem key={a.id} item={a} selected={selectedAnalysis === a.id} onSelect={onSelect} />
        ))
      )}
    </div>
  );
}

export function AnalysisListItem({ item, selected, onSelect }: {
  item: FiveWhysAnalysis;
  selected: boolean;
  onSelect: (id: string | number) => void;
}) {
  const statusColor = STATUS_COLORS[item.status] || 'bg-gray-100 text-gray-600';
  const statusLabel = STATUS_LABELS[item.status] || item.status;

  return (
    <div onClick={() => onSelect(item.id)} className={`p-3 rounded-lg border cursor-pointer transition-all ${selected ? 'border-indigo-300 bg-indigo-50 dark:bg-indigo-900/20 ring-2 ring-indigo-100' : 'border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 hover:border-gray-300'}`}>
      <div className="flex items-start justify-between">
        <div className="flex-1 min-w-0">
          <h4 className="text-sm font-medium text-gray-800 dark:text-gray-200 truncate">{item.title}</h4>
          <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5 line-clamp-1">{item.problem_statement}</p>
        </div>
        <span className={`ml-2 text-xs px-2 py-0.5 rounded-full shrink-0 ${statusColor}`}>{statusLabel}</span>
      </div>
      <div className="flex items-center gap-2 mt-2 text-xs text-gray-400">
        <span>{item.why_chain?.length || 0} 层</span>
        <span>·</span>
        <span>{item.actions?.length || 0} 措施</span>
        {item.root_cause_category && (
          <>
            <span>·</span>
            <span className={`px-1.5 py-0.5 rounded ${CATEGORY_COLORS[item.root_cause_category] || ''}`}>{CATEGORY_LABELS[item.root_cause_category]}</span>
          </>
        )}
      </div>
    </div>
  );
}
