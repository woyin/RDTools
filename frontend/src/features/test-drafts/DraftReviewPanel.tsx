/** Review UI for one AI test-case draft: edit entries, select the adopt
 * scope, give a rejection reason, and see conflicts/receipts clearly. */
import { useEffect, useState } from 'react';
import type { DraftDecisionResult } from './types';
import type { DraftReview } from './useDraftReview';

export function DraftReviewPanel({ review, onDecision }: {
  review: DraftReview;
  onDecision?: (decision: DraftDecisionResult) => void;
}) {
  const [rejectReason, setRejectReason] = useState('');
  const selectedCount = review.items.filter((item) => item.selected).length;
  const decided = review.conflict === 'decided' && (review.decision !== null || review.rejected);
  const landedDecision = review.decision;

  useEffect(() => {
    if (landedDecision && onDecision) onDecision(landedDecision);
    // Notify exactly once per landed decision.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [landedDecision]);

  if (decided) {
    return (
      <div className="space-y-3" data-testid="draft-decision">
        <div className={`rounded-lg border p-4 text-sm ${review.rejected
          ? 'border-gray-200 bg-gray-50 text-gray-700'
          : 'border-green-100 bg-green-50 text-green-700'}`}>
          {review.rejected
            ? '草稿已拒绝。'
            : `已采纳 ${review.decision?.adoptedCaseIds.length} 条用例${review.decision?.replayed ? '（重复请求，返回原回执）' : ''}。`}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3" data-testid="draft-review-panel">
      {review.conflict === 'conflict' && (
        <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-sm text-amber-700" data-testid="draft-conflict">
          {review.error}
          <button
            onClick={() => void review.reloadAfterConflict()}
            data-testid="draft-reload"
            className="ml-2 underline font-medium"
          >
            重新加载
          </button>
        </div>
      )}
      {review.error && review.conflict !== 'conflict' && (
        <div className="bg-red-50 border border-red-100 rounded-lg p-3 text-sm text-red-700" data-testid="draft-error">
          {review.error}
        </div>
      )}

      <div className="flex items-center justify-between">
        <h4 className="text-sm font-medium text-gray-700">
          草稿审阅（{review.items.length} 条，已选 {selectedCount} 条）
        </h4>
        <button
          onClick={() => review.items.forEach((_, i) => {
            if (review.items[i].selected === (selectedCount === review.items.length)) review.toggleItem(i);
          })}
          data-testid="draft-toggle-all"
          className="text-xs text-indigo-600 hover:underline"
        >
          {selectedCount === review.items.length ? '全不选' : '全选'}
        </button>
      </div>

      {review.items.map((item, index) => (
        <div
          key={item.item_id ?? `new-${index}`}
          className={`border rounded-lg p-3 ${item.selected ? 'border-indigo-200 bg-indigo-50/40' : 'border-gray-200'}`}
        >
          <div className="flex items-start gap-2 mb-2">
            <input
              type="checkbox"
              checked={item.selected}
              onChange={() => review.toggleItem(index)}
              aria-label={`选择条目 ${index + 1}`}
              className="mt-1"
            />
            <input
              value={item.title}
              onChange={(e) => review.editItem(index, 'title', e.target.value)}
              placeholder="用例标题"
              aria-label={`条目 ${index + 1} 标题`}
              className="flex-1 px-2 py-1 border border-gray-200 rounded text-sm outline-none focus:border-indigo-400"
            />
          </div>
          <textarea
            value={item.steps}
            onChange={(e) => review.editItem(index, 'steps', e.target.value)}
            placeholder="测试步骤"
            aria-label={`条目 ${index + 1} 步骤`}
            rows={2}
            className="w-full px-2 py-1 border border-gray-200 rounded text-xs outline-none focus:border-indigo-400"
          />
          <input
            value={item.expected_result}
            onChange={(e) => review.editItem(index, 'expected_result', e.target.value)}
            placeholder="预期结果"
            aria-label={`条目 ${index + 1} 预期结果`}
            className="w-full mt-1 px-2 py-1 border border-gray-200 rounded text-xs outline-none focus:border-indigo-400"
          />
          {review.coverageItems.length > 0 && <fieldset className="mt-2 rounded border border-gray-200 p-2">
            <legend className="px-1 text-xs font-medium text-gray-600">覆盖的验收项</legend>
            {review.coverageItems.map((criterion) => <label key={criterion.id} className="flex items-start gap-2 py-1 text-xs text-gray-700">
              <input
                type="checkbox"
                checked={item.covered_acceptance_item_ids.includes(criterion.id)}
                onChange={() => review.toggleCoverage(index, criterion.id)}
                aria-label={`条目 ${index + 1} 覆盖验收项 ${criterion.text}`}
                data-testid="draft-coverage-option"
              />
              <span>{criterion.text}</span>
            </label>)}
          </fieldset>}
        </div>
      ))}

      <input
        value={rejectReason}
        onChange={(e) => setRejectReason(e.target.value)}
        placeholder="拒绝原因（可选）"
        aria-label="拒绝原因"
        className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm outline-none focus:border-indigo-400"
      />

      <div className="flex gap-2">
        <button
          onClick={() => void review.save()}
          disabled={review.saving || review.conflict === 'conflict'}
          data-testid="draft-save"
          className="flex-1 py-2.5 bg-white border border-indigo-200 text-indigo-700 rounded-lg hover:bg-indigo-50 transition-colors text-sm font-medium disabled:opacity-50"
        >
          {review.saving ? '保存中…' : '保存编辑'}
        </button>
        <button
          onClick={() => void review.reject(rejectReason)}
          disabled={review.rejecting || review.adopting}
          data-testid="draft-reject"
          className="flex-1 py-2.5 bg-gray-100 text-gray-700 rounded-lg hover:bg-gray-200 transition-colors text-sm font-medium disabled:opacity-50"
        >
          {review.rejecting ? '拒绝中…' : '拒绝草稿'}
        </button>
        <button
          onClick={() => void review.adopt()}
          disabled={review.adopting || review.rejecting || selectedCount === 0}
          data-testid="draft-adopt"
          className="flex-1 py-2.5 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium disabled:opacity-50"
        >
          {review.adopting ? '采纳中…' : `采纳选中（${selectedCount}）`}
        </button>
      </div>
    </div>
  );
}
