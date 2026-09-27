/** Task-brief editor UI: constraints, target repo, acceptance entries,
 * missing-requirement list, and version-guarded save (R06). */
import { useEffect, useRef } from 'react';
import type { AcceptanceEntry } from './types';
import type { BriefItemInput, WorkItemBrief } from './useWorkItemBrief';

export function BriefEditor({ brief, selected, onChanged }: {
  brief: WorkItemBrief;
  selected?: BriefItemInput | null;
  onChanged?: () => void;
}) {
  const loadedId = useRef<string | null>(null);
  const unresolved = brief.fields.clarification_questions.filter(
    (question) => question.required && !question.answer?.trim(),
  );

  // Load the brief whenever a different item is selected.
  useEffect(() => {
    if (selected && selected.id !== loadedId.current) {
      loadedId.current = selected.id;
      void brief.load(selected);
    }
    if (!selected) {
      loadedId.current = null;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected?.id]);

  if (!brief.itemId) return null;

  return (
    <div className="space-y-3" data-testid="work-item-brief">
      <div className="text-sm font-semibold text-gray-700 dark:text-gray-200">任务说明</div>

      {brief.saveState === 'conflict' && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-700" data-testid="brief-conflict">
          {brief.error}
          <button className="ml-2 underline font-medium" data-testid="brief-reload" onClick={() => window.location.reload()}>
            重新加载
          </button>
        </div>
      )}
      {brief.saveState === 'error' && (
        <div className="rounded-lg border border-red-100 bg-red-50 px-3 py-2 text-sm text-red-700" data-testid="brief-error">
          {brief.error}
        </div>
      )}
      {brief.saveState === 'saved' && (
        <div className="rounded-lg border border-green-100 bg-green-50 px-3 py-2 text-sm text-green-700" data-testid="brief-saved">
          已保存
        </div>
      )}

      <label className="block text-xs font-medium text-gray-500">
        执行约束
        <textarea
          value={brief.fields.execution_constraints}
          onChange={(e) => brief.setConstraints(e.target.value)}
          rows={2}
          data-testid="brief-constraints"
          className="mt-1 w-full rounded-lg border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-400"
        />
      </label>

      <label className="block text-xs font-medium text-gray-500">
        目标仓库
        <select
          value={brief.fields.target_repository_id ?? ''}
          onChange={(e) => brief.setRepository(e.target.value || null)}
          data-testid="brief-repo"
          className="mt-1 w-full rounded-lg border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-400"
        >
          <option value="">暂不指定</option>
          {brief.repos.map((repo) => (
            <option key={repo.id} value={repo.id}>{repo.name}</option>
          ))}
        </select>
      </label>

      <div>
        <div className="mb-1 flex items-center justify-between">
          <span className="text-xs font-medium text-gray-500">验收条目</span>
          <button className="text-xs text-indigo-600 hover:underline" data-testid="brief-add-entry" onClick={brief.addEntry}>
            添加条目
          </button>
        </div>
        <div className="space-y-1.5">
          {brief.fields.acceptance_items.map((entry: AcceptanceEntry, index: number) => (
            <div key={entry.id ?? `new-${index}`} className="flex items-center gap-1.5">
              <input
                value={entry.text}
                onChange={(e) => brief.setEntryText(index, e.target.value)}
                placeholder={`验收条目 ${index + 1}`}
                aria-label={`验收条目 ${index + 1}`}
                className="flex-1 rounded-lg border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-400"
              />
              <button
                onClick={() => brief.removeEntry(index)}
                aria-label={`删除条目 ${index + 1}`}
                className="text-xs text-gray-400 hover:text-red-500"
              >
                删除
              </button>
            </div>
          ))}
        </div>
      </div>

      {brief.missingRequirements.length > 0 && (
        <div className="rounded-lg bg-gray-50 px-3 py-2 text-xs text-gray-500" data-testid="brief-missing">
          启动执行前仍缺：{brief.missingRequirements.join('、')}（不影响保存说明）
        </div>
      )}

      {brief.fields.clarification_questions.length > 0 && (
        <section className="space-y-2 rounded-lg border border-gray-200 p-3 dark:border-gray-700" data-testid="brief-clarifications">
          <h3 className="text-xs font-semibold text-gray-700 dark:text-gray-200">PO 澄清问题</h3>
          {brief.fields.clarification_questions.map((question, index) => (
            <label key={question.id} className="block text-xs text-gray-600 dark:text-gray-300">
              {question.question}{question.required ? ' · 必答' : ' · 可选'}
              <input
                aria-label={`回答：${question.question}`}
                value={question.answer ?? ''}
                onChange={(event) => brief.setClarificationAnswer(index, event.target.value)}
                className="mt-1 w-full rounded-lg border border-gray-200 px-2 py-1.5 text-sm"
              />
            </label>
          ))}
          {unresolved.length > 0 && (
            <div role="alert" data-testid="brief-clarification-blockers" className="rounded bg-amber-50 px-2 py-1.5 text-xs text-amber-800">
              委托执行被阻止，仍需回答：{unresolved.map((question) => question.question).join('；')}
            </div>
          )}
        </section>
      )}

      <button
        onClick={() => void brief.save().then((ok) => { if (ok && onChanged) onChanged(); })}
        disabled={brief.saveState === 'saving'}
        data-testid="brief-save"
        className="w-full rounded-lg bg-indigo-600 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
      >
        {brief.saveState === 'saving' ? '保存中…' : '保存任务说明'}
      </button>
    </div>
  );
}
