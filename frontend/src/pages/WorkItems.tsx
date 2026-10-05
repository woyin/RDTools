import { useCallback, useEffect, useRef, useState, type Dispatch, type FormEvent, type SetStateAction } from 'react';
import { Bot, ChevronDown, FileText, Send, X } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import { intakeDraftsApi, workItemsApi } from '../api/client';
import { describeApiError } from '../lib/apiError';

import EmptyState from '../components/EmptyState';
import { useWorkItemBrief } from '../features/work-item-brief/useWorkItemBrief';
import { WorkItemDetail } from '../features/work-item-detail/WorkItemDetailPage';
import { BriefEditor } from '../features/work-item-brief/BriefEditor';
import { IntakeDraftReview, type IntakeDraft, type ReviewSnapshot } from '../features/work-item-brief/IntakeDraftReview';
// JR-U06: the pool is now an issue navigator (RQL search / saved filters / export).
import ItemNavigator from '../features/work-item-navigator/ItemNavigator';

type WorkItem = {
  id: string;
  title: string;
  description?: string;
  type: string;
  status: string;
  priority: string;
  acceptance_criteria?: string;
  revision?: number;
  clarification_questions?: Array<{ id: string; question: string; answer: string | null; required: boolean }>;
  execution_constraints?: string | null;
  target_repository_id?: string | null;
  acceptance_items?: Array<{ id?: string | null; text?: string }>;
  // JR-M03: planning fields.
  number?: number | null;
  key?: string | null;
  canonical_key?: string | null;
  story_points?: number | null;
  resolution?: string | null;
  labels?: string[];
};

type IntakeDraftSummary = Pick<IntakeDraft, 'id' | 'revision' | 'status' | 'payload'>;

export default function WorkItems() {
  const [items, setItems] = useState<WorkItem[]>([]);
  const [rawText, setRawText] = useState('');
  const [selected, setSelected] = useState<WorkItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [intakeOpen, setIntakeOpen] = useState(true);
  const [intakeError, setIntakeError] = useState('');
  const [pendingDrafts, setPendingDrafts] = useState<IntakeDraftSummary[]>([]);
  const [activeDraft, setActiveDraft] = useState<IntakeDraft | null>(null);
  const autoCollapsed = useRef(false);
  const [initialLoadSettled, setInitialLoadSettled] = useState(false);
  const [searchParams, setSearchParams] = useSearchParams();
  // JR-M06: /issues redirects here with ?type=bug — translate the legacy type
  // filter into an initial RQL query for the navigator (JR-U06).
  const initialType = searchParams.get('type');
  const initialRql =
    initialType && ['epic', 'story', 'subtask', 'requirement', 'bug', 'task'].includes(initialType)
      ? `type = '${initialType}'`
      : '';
  const projectFilter = searchParams.get('project_id');
  const requestedKey = searchParams.get('selected');
  const brief = useWorkItemBrief();
  const reloadQuietly = async () => {
    try {
      const res = await workItemsApi.list({ ...(projectFilter ? { project_id: projectFilter } : {}), limit: 100 });
      if (res.data) {
        setItems(res.data);
        setSelected((current) =>
          current ? res.data?.find((i: WorkItem) => i.id === current.id) || current : current,
        );
      }
    } catch { /* keep current view */ }
  };

  const load = useCallback(async () => {
    setLoadError(false);
    try {
      const res = await workItemsApi.list({ ...(projectFilter ? { project_id: projectFilter } : {}), limit: 100 });
      // JR-M09: collapse inline with the first load so the panel never shows
      // as expanded and then snaps shut once items arrive (E2E race).
      if ((res.data || []).length > 0 && !autoCollapsed.current) {
        autoCollapsed.current = true;
        setIntakeOpen(false);
      }
      setItems(res.data || []);
      setSelected((current) => (current && res.data?.some((item: WorkItem) => item.id === current.id))
        ? current
        : res.data?.[0] || null);
    } catch {
      setItems([]);
      setSelected(null);
      setLoadError(true);
    } finally {
      setInitialLoadSettled(true);
    }
  }, [projectFilter]);

  const loadPendingDrafts = useCallback(async () => {
    try {
      const res = await intakeDraftsApi.list({ pending_only: true });
      setPendingDrafts(res.data || []);
    } catch {
      setPendingDrafts([]); // never fabricate drafts
    }
  }, []);

  useEffect(() => {
    load();
    void loadPendingDrafts();
  }, [load, loadPendingDrafts]);

  // Stable project-scoped and item-key links select the matching row once it loads.
  useEffect(() => {
    const focusId = searchParams.get('focus');
    const focused = requestedKey
      ? items.find((item) => item.key === requestedKey || item.canonical_key === requestedKey)
      : focusId ? items.find((item) => item.id === focusId) : undefined;
    if (focused) setSelected(focused);
  }, [items, requestedKey, searchParams]);




  const handleIntake = async (event: FormEvent) => {
    event.preventDefault();
    if (!rawText.trim()) return;
    const projectId = localStorage.getItem('selectedProjectId') || '';
    if (!projectId) {
      setIntakeError('请先选择项目，再保存需求草稿');
      return;
    }
    setLoading(true);
    setIntakeError('');
    try {
      const response = await intakeDraftsApi.create({
        project_id: projectId,
        raw_text: rawText.trim(),
        source_type: 'pasted_text',
        source_reference: '手动粘贴',
      });
      const draft = response.data as IntakeDraft;
      setActiveDraft(draft);
      setPendingDrafts((current) => [draft, ...current.filter((item) => item.id !== draft.id)]);
      setRawText('');
    } catch (reason) {
      // R6-F01: show the explicit AI error code/message; the raw input stays in
      // the textarea so the user can retry.
      setIntakeError(describeApiError(reason, 'PO 草稿生成失败，原始输入仍保留，请重试'));
    } finally {
      setLoading(false);
    }
  };

  const resumeDraft = async (draftId: string) => {
    setLoading(true);
    setIntakeError('');
    try {
      const response = await intakeDraftsApi.get(draftId);
      setActiveDraft(response.data as IntakeDraft);
    } catch {
      setIntakeError('无法读取草稿，列表内容未更改，请重试');
    } finally {
      setLoading(false);
    }
  };

  const saveDraftReview = async (snapshot: ReviewSnapshot): Promise<IntakeDraft> => {
    if (!activeDraft) throw new Error('no active draft');
    const response = await intakeDraftsApi.review(activeDraft.id, snapshot);
    const updated = response.data as IntakeDraft;
    setActiveDraft(updated);
    setPendingDrafts((current) => current.map((draft) => draft.id === updated.id ? updated : draft));
    setIntakeError('');
    return updated;
  };

  const rebaseDraftReview = async (): Promise<IntakeDraft> => {
    if (!activeDraft) throw new Error('no active draft');
    const response = await intakeDraftsApi.get(activeDraft.id);
    const latest = response.data as IntakeDraft;
    setActiveDraft(latest);
    setPendingDrafts((current) => current.map((draft) => draft.id === latest.id ? latest : draft));
    return latest;
  };

  const adoptReviewedDraft = async (expectedRevision: number): Promise<void> => {
    if (!activeDraft) throw new Error('no active draft');
    const response = await intakeDraftsApi.adopt(activeDraft.id, {
      expected_revision: expectedRevision,
      operation_id: `ui-${activeDraft.id}-${Date.now()}`,
    });
    const created = response.data as WorkItem;
    setItems((current) => current.some((item) => item.id === created.id) ? current : [created, ...current]);
    setSelected(created);
    setActiveDraft(null);
    setIntakeError('');
    await loadPendingDrafts();
  };

  // JR-U01: selecting an item keeps ?selected=KEY in the URL (shareable panel state).
  const selectItem = (item: WorkItem | null | ((prev: WorkItem | null) => WorkItem | null)) => {
    setSelected(item);
    if (typeof item === 'function') return; // updater form carries no key for the URL
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (item?.key) next.set('selected', item.key);
      else next.delete('selected');
      return next;
    }, { replace: true });
  };


  return (
    <div className="space-y-5">
      {intakeError && (
        <div className="rounded-lg border border-red-100 bg-red-50 px-4 py-3 text-sm text-red-700" data-testid="intake-error">
          {intakeError}
        </div>
      )}

      {pendingDrafts.length > 0 && (
        <div className="rounded-lg border border-indigo-100 bg-indigo-50 p-4" data-testid="intake-pending">
          <div className="text-sm font-medium text-indigo-700 mb-2">
            {pendingDrafts.length} 份 AI 整理草稿待确认
          </div>
          <div className="flex flex-wrap gap-2">
            {pendingDrafts.map((draft) => (
              <button
                key={draft.id}
                data-testid={`intake-draft-${draft.id}`}
                onClick={() => void resumeDraft(draft.id)}
                disabled={loading}
                className="bg-white border border-indigo-200 text-indigo-700 px-3 py-1.5 rounded-lg text-xs hover:bg-indigo-100"
              >
                {draft.payload?.title || '未命名草稿'} · 继续审阅
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800 dark:text-gray-100">事项池</h1>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">统一收集、整理、分流和推进研发工作</p>
        </div>
      </div>

      {loadError && (
        <div role="alert" className="flex items-center justify-between rounded-lg border border-red-200 bg-red-50 dark:bg-red-900/30 px-4 py-3 text-sm text-red-800 dark:text-red-300">
          <span>无法加载事项，请重试。</span>
          <button type="button" onClick={load} className="rounded border border-red-300 px-3 py-1 hover:bg-red-100">重试</button>
        </div>
      )}


      {initialLoadSettled && (
      <IntakeForm
        rawText={rawText}
        setRawText={setRawText}
        loading={loading}
        onIntake={handleIntake}
        open={intakeOpen}
        onToggle={() => setIntakeOpen((v) => !v)}
      />
      )}
      {activeDraft && (
        <IntakeDraftReview
          key={activeDraft.id}
          draft={activeDraft}
          onSave={saveDraftReview}
          onRebase={rebaseDraftReview}
          onAdopt={adoptReviewedDraft}
        />
      )}

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[1fr_380px]">
        <ItemNavigator initialRql={initialRql} onSelect={(item) => selectItem(item as WorkItem)} />

        <DetailPanel brief={brief} selected={selected} onClose={() => selectItem(null)} itemsCount={items.length} onChanged={reloadQuietly} />
      </div>
    </div>
  );
}

function IntakeForm({ rawText, setRawText, loading, onIntake, open, onToggle }: {
  rawText: string;
  setRawText: Dispatch<SetStateAction<string>>;
  loading: boolean;
  onIntake: (e: FormEvent) => void;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <form onSubmit={onIntake} className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 shadow-sm">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm font-semibold text-gray-800 dark:text-gray-100">
          <Bot className="h-4 w-4 text-indigo-500" />
          多入口粘贴整理
        </div>
        <button type="button" onClick={onToggle} aria-label="展开或收起多入口粘贴整理" className="rounded p-1 text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700 hover:text-gray-600 dark:hover:text-gray-400">
          <ChevronDown className={`h-5 w-5 transition-transform ${open ? 'rotate-180' : ''}`} />
        </button>
      </div>
      {open && (
        <>
          <div className="mt-3 grid grid-cols-[1fr_auto] gap-3">
            <textarea
              value={rawText}
              onChange={(event) => setRawText(event.target.value)}
              rows={3}
              className="w-full rounded-lg border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-100 px-3 py-2 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 dark:focus:ring-indigo-900/50"
              placeholder="粘贴需求、Bug、会议结论、客户反馈或临时任务..."
            />
            <button type="submit" disabled={loading} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60">
              <Send className="h-4 w-4" />
              {loading ? '整理中' : '生成并审阅 PO 草稿'}
            </button>
          </div>
        </>
      )}
    </form>
  );
}

function DetailPanel({ selected, onClose, itemsCount, brief, onChanged }: {
  selected: WorkItem | null;
  onClose: () => void;
  itemsCount: number;
  brief: ReturnType<typeof useWorkItemBrief>;
  onChanged?: () => void;
}) {
  return (
    <aside className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm">
      {selected ? (
        <>
          <button type="button" onClick={onClose} aria-label="关闭事项详情"><X className="h-4 w-4" /></button>
          <WorkItemDetail key={selected.id} itemId={selected.id} onChanged={onChanged} />
          <BriefEditor brief={brief} selected={selected} onChanged={onChanged} />
        </>
      ) : itemsCount === 0 ? (
        <EmptyState
          icon={FileText}
          title="暂无事项"
          description="请先粘贴整理，事项将显示在这里"
        />
      ) : (
        <EmptyState
          icon={FileText}
          title="选择事项"
          description="点击左侧列表中的事项查看详细信息和操作"
        />
      )}
    </aside>
  );
}
