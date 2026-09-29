import { useEffect, useMemo, useRef, useState, type Dispatch, type FormEvent, type SetStateAction } from 'react';
import { Bot, BookOpen, Bug, CheckCircle2, ChevronDown, ClipboardList, FileText, Filter, GitBranch, Landmark, Lightbulb, ListTree, Repeat, Save, Send, Wrench, X } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { intakeDraftsApi, workItemsApi } from '../api/client';

import EmptyState from '../components/EmptyState';
import { useWorkItemBrief } from '../features/work-item-brief/useWorkItemBrief';
import { BriefEditor } from '../features/work-item-brief/BriefEditor';
import { IntakeDraftReview, type IntakeDraft, type ReviewSnapshot } from '../features/work-item-brief/IntakeDraftReview';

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

const statuses: [string, string][] = [
  ['needs_triage', '待整理'],
  ['needs_review', '待评审'],
  ['ready_for_planning', '待排期'],
  ['in_progress', '进行中'],
  ['needs_validation', '待验证'],
  ['done', '已完成'],
];

const typeLabels: Record<string, string> = {
  epic: 'Epic',
  story: '故事',
  subtask: '子任务',
  requirement: '需求',
  bug: 'Bug',
  change: '变更',
  task: '任务',
  idea: '想法',
  decision_follow_up: '决策跟进',
  technical_debt: '技术债',
};

// JR-M02: every type renders with an icon (epic/story/subtask included).
const typeIcons: Record<string, typeof FileText> = {
  epic: Landmark,
  story: BookOpen,
  subtask: ListTree,
  requirement: FileText,
  bug: Bug,
  change: Repeat,
  task: CheckCircle2,
  idea: Lightbulb,
  decision_follow_up: GitBranch,
  technical_debt: Wrench,
};

function TypeBadge({ type }: { type: string }) {
  const Icon = typeIcons[type];
  return (
    <span className="inline-flex items-center gap-1 rounded bg-gray-100 dark:bg-gray-700 px-1.5 py-0.5 text-xs text-gray-600 dark:text-gray-400">
      {Icon ? <Icon className="h-3 w-3" aria-hidden="true" /> : null}
      {typeLabels[type] || type}
    </span>
  );
}

const priorityLabels: Record<string, string> = {
  critical: 'P0',
  high: 'P1',
  medium: 'P2',
  low: 'P3',
};

// JR-M03: resolution options mirror backend WorkItemResolution.
const resolutionLabels: Record<string, string> = {
  done: '已完成',
  wont_do: '不做',
  duplicate: '重复',
  cannot_reproduce: '无法复现',
  obsolete: '过时',
};

export default function WorkItems() {
  const [items, setItems] = useState<WorkItem[]>([]);
  const [rawText, setRawText] = useState('');
  const [selected, setSelected] = useState<WorkItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [statusError, setStatusError] = useState(false);
  const [view, setView] = useState('board');
  const [intakeOpen, setIntakeOpen] = useState(true);
  const [intakeError, setIntakeError] = useState('');
  const [pendingDrafts, setPendingDrafts] = useState<IntakeDraftSummary[]>([]);
  const [activeDraft, setActiveDraft] = useState<IntakeDraft | null>(null);
  const autoCollapsed = useRef(false);
  const [initialLoadSettled, setInitialLoadSettled] = useState(false);
  const [searchParams, setSearchParams] = useSearchParams();
  // JR-M06: /issues redirects here with ?type=bug — honor the defect filter
  // from the URL on first load (unknown values fall back to 'all').
  const initialType = searchParams.get('type');
  const [typeFilter, setTypeFilter] = useState(
    initialType && ['epic', 'story', 'subtask', 'requirement', 'bug', 'task'].includes(initialType)
      ? initialType
      : 'all',
  );
  const [priorityFilter, setPriorityFilter] = useState('all');
  const brief = useWorkItemBrief();
  const reloadQuietly = async () => {
    try {
      const res = await workItemsApi.list({ limit: 100 });
      if (res.data) {
        setItems(res.data);
        setSelected((current) =>
          current ? res.data?.find((i: WorkItem) => i.id === current.id) || current : current,
        );
      }
    } catch { /* keep current view */ }
  };

  const load = async () => {
    setLoadError(false);
    try {
      const res = await workItemsApi.list({ limit: 100 });
      // JR-M09: collapse inline with the first load so the panel never shows
      // as expanded and then snaps shut once items arrive (E2E race).
      if ((res.data || []).length > 0 && !autoCollapsed.current) {
        autoCollapsed.current = true;
        setIntakeOpen(false);
      }
      setItems(res.data || []);
      // JR-U01: ?selected=KEY opens the matching item in the side panel.
      const requestedKey = searchParams.get('selected');
      const byKey = requestedKey
        ? (res.data || []).find((i: WorkItem) => i.key === requestedKey || i.canonical_key === requestedKey)
        : undefined;
      if (byKey) {
        setSelected(byKey);
      } else {
        setSelected((current) => current || res.data?.[0] || null);
      }
    } catch {
      setItems([]);
      setSelected(null);
      setLoadError(true);
    } finally {
      setInitialLoadSettled(true);
    }
  };

  const loadPendingDrafts = async () => {
    try {
      const res = await intakeDraftsApi.list({ pending_only: true });
      setPendingDrafts(res.data || []);
    } catch {
      setPendingDrafts([]); // never fabricate drafts
    }
  };

  useEffect(() => {
    load();
    void loadPendingDrafts();
  }, []);

  // ?focus=<id> deep link: select that item once the list arrives.
  useEffect(() => {
    const focusId = searchParams.get('focus');
    if (!focusId) return;
    setSelected((current) =>
      current && current.id === focusId ? current : items.find((i) => i.id === focusId) || current,
    );
  }, [items, searchParams]);




  const filteredItems = useMemo(() => {
    return items.filter((item) => {
      if (typeFilter !== 'all' && item.type !== typeFilter) return false;
      if (priorityFilter !== 'all' && item.priority !== priorityFilter) return false;
      return true;
    });
  }, [items, typeFilter, priorityFilter]);

  const filteredGrouped = useMemo(() => {
    if (view === 'board') {
      return statuses.reduce<Record<string, WorkItem[]>>((acc, [status]) => {
        acc[status] = items.filter(
          (item) => item.status === status &&
            (typeFilter === 'all' || item.type === typeFilter) &&
            (priorityFilter === 'all' || item.priority === priorityFilter)
        );
        return acc;
      }, {});
    }
    return {};
  }, [items, typeFilter, priorityFilter, view]);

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
    } catch {
      setIntakeError('PO 草稿生成失败，原始输入仍保留，请重试');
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

  const moveItem = async (item: WorkItem, status: string) => {
    setStatusError(false);
    try {
      const res = await workItemsApi.updateStatus(item.id, status, item.revision ?? 0);
      setItems((current) => current.map((candidate) => candidate.id === item.id ? res.data : candidate));
      setSelected(res.data);
    } catch {
      setStatusError(true);
    }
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
        <div className="flex items-center gap-2">
          <select
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="rounded-lg border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 px-2.5 py-2 text-sm text-gray-600 dark:text-gray-400 outline-none focus:border-indigo-500"
          >
            <option value="all">全部类型</option>
            <option value="epic">Epic</option>
            <option value="story">故事</option>
            <option value="subtask">子任务</option>
            <option value="requirement">需求</option>
            <option value="bug">Bug</option>
            <option value="task">任务</option>
          </select>
          <select
            value={priorityFilter}
            onChange={(e) => setPriorityFilter(e.target.value)}
            className="rounded-lg border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 px-2.5 py-2 text-sm text-gray-600 dark:text-gray-400 outline-none focus:border-indigo-500"
          >
            <option value="all">全部优先级</option>
            <option value="critical">P0</option>
            <option value="high">P1</option>
            <option value="medium">P2</option>
            <option value="low">P3</option>
          </select>
          <button onClick={() => setView('list')} className={`rounded-lg px-3 py-2 text-sm ${view === 'list' ? 'bg-gray-900 text-white' : 'bg-white dark:bg-gray-800 text-gray-600 dark:text-gray-400 border border-gray-200 dark:border-gray-600'}`}>列表</button>
          <button onClick={() => setView('board')} className={`rounded-lg px-3 py-2 text-sm ${view === 'board' ? 'bg-gray-900 text-white' : 'bg-white dark:bg-gray-800 text-gray-600 dark:text-gray-400 border border-gray-200 dark:border-gray-600'}`}>看板</button>
        </div>
      </div>

      {loadError && (
        <div role="alert" className="flex items-center justify-between rounded-lg border border-red-200 bg-red-50 dark:bg-red-900/30 px-4 py-3 text-sm text-red-800 dark:text-red-300">
          <span>无法加载事项，请重试。</span>
          <button type="button" onClick={load} className="rounded border border-red-300 px-3 py-1 hover:bg-red-100">重试</button>
        </div>
      )}

      {statusError && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 dark:bg-red-900/30 px-4 py-3 text-sm text-red-800 dark:text-red-300">
          无法更新事项，请重试。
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
        {view === 'board' ? (
          <BoardView grouped={filteredGrouped} setSelected={selectItem} />
        ) : (
          <ListView items={filteredItems} setSelected={selectItem} />
        )}

        <DetailPanel brief={brief} selected={selected} moveItem={moveItem} onClose={() => selectItem(null)} itemsCount={items.length} onChanged={reloadQuietly} />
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

function BoardView({ grouped, setSelected }: {
  grouped: Record<string, WorkItem[]>;
  setSelected: Dispatch<SetStateAction<WorkItem | null>>;
}) {
  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-3 2xl:grid-cols-6">
      {statuses.map(([status, label]) => (
        <div key={status} className="rounded-lg bg-gray-50 dark:bg-gray-750 p-3">
          <div className="mb-3 flex items-center justify-between">
            <span className="text-sm font-semibold text-gray-700 dark:text-gray-300">{label}</span>
            <span className="rounded-full bg-white dark:bg-gray-800 px-2 py-0.5 text-xs text-gray-500 dark:text-gray-400">{grouped[status]?.length || 0}</span>
          </div>
          <div className="space-y-2">
            {(grouped[status] || []).map((item) => (
              <button key={item.id} onClick={() => setSelected(item)} className="w-full rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 p-3 text-left shadow-sm hover:border-indigo-200">
                <div className="flex items-center justify-between">
                  <TypeBadge type={item.type} />
                  <span className="text-xs font-medium text-gray-500 dark:text-gray-400">{priorityLabels[item.priority] || item.priority}</span>
                </div>
                <p className="mt-2 text-sm font-medium text-gray-800 dark:text-gray-100">{item.title}</p>
              </button>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

function ListView({ items, setSelected }: {
  items: WorkItem[];
  setSelected: Dispatch<SetStateAction<WorkItem | null>>;
}) {
  return (
    <div className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm">
      <div className="flex items-center gap-2 border-b border-gray-100 dark:border-gray-700 px-4 py-3 text-sm font-semibold text-gray-700 dark:text-gray-300">
        <Filter className="h-4 w-4" />
        全部事项
      </div>
      <div className="divide-y divide-gray-100 dark:divide-gray-700">
        {items.map((item) => (
          <button key={item.id} onClick={() => setSelected(item)} className="flex w-full items-center justify-between gap-4 px-4 py-3 text-left hover:bg-gray-50 dark:hover:bg-gray-750">
            <div>
              <p className="text-sm font-medium text-gray-800 dark:text-gray-100">{item.title}</p>
              <p className="mt-1 flex items-center gap-1 text-xs text-gray-500 dark:text-gray-400"><TypeBadge type={item.type} /> · {item.status}</p>
            </div>
            <span className="rounded bg-gray-100 dark:bg-gray-700 px-2 py-1 text-xs text-gray-600 dark:text-gray-400">{priorityLabels[item.priority] || item.priority}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

function DetailPanel({ selected, moveItem, onClose, itemsCount, brief, onChanged }: {
  selected: WorkItem | null;
  moveItem: (item: WorkItem, status: string) => Promise<void>;
  onClose: () => void;
  itemsCount: number;
  brief: ReturnType<typeof useWorkItemBrief>;
  onChanged?: () => void;
}) {
  return (
    <aside className="rounded-lg border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm">
      {selected ? (
        <>
          <Detail selected={selected} moveItem={moveItem} onClose={onClose} />
          <PlanningFields selected={selected} onSaved={onChanged} />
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

function Detail({ selected, moveItem, onClose }: {
  selected: WorkItem;
  moveItem: (item: WorkItem, status: string) => Promise<void>;
  onClose: () => void;
}) {
  return (
    <>
      <div className="flex items-center justify-between border-b border-gray-100 dark:border-gray-700 px-4 py-3">
        <div className="flex items-center gap-2 text-sm font-semibold text-gray-800 dark:text-gray-100">
          <ClipboardList className="h-4 w-4 text-indigo-500" />
          事项详情
        </div>
        <button onClick={onClose} className="rounded p-1 hover:bg-gray-100 dark:hover:bg-gray-700">
          <X className="h-4 w-4 text-gray-400" />
        </button>
      </div>
      <div className="space-y-4 p-4">
        <div>
          <h2 className="font-semibold text-gray-800 dark:text-gray-100">{selected.title}</h2>
          <p className="mt-2 text-sm leading-6 text-gray-500 dark:text-gray-400">{selected.description || '暂无描述'}</p>
        </div>
        {selected.key ? (
          <div className="text-xs font-medium text-indigo-600 dark:text-indigo-400">{selected.key}</div>
        ) : null}
        {(selected.labels || []).length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {(selected.labels || []).map((label) => (
              <span key={label} className="rounded bg-indigo-50 dark:bg-indigo-900/40 px-1.5 py-0.5 text-xs text-indigo-700 dark:text-indigo-300">{label}</span>
            ))}
          </div>
        ) : null}
        <div className="grid grid-cols-2 gap-3 text-sm">
          <div className="rounded-lg bg-gray-50 dark:bg-gray-750 p-3">
            <div className="text-gray-400 dark:text-gray-500">类型</div>
            <div className="mt-1 font-medium text-gray-700 dark:text-gray-300"><TypeBadge type={selected.type} /></div>
          </div>
          <div className="rounded-lg bg-gray-50 dark:bg-gray-750 p-3">
            <div className="text-gray-400 dark:text-gray-500">优先级</div>
            <div className="mt-1 font-medium text-gray-700 dark:text-gray-300">{priorityLabels[selected.priority] || selected.priority}</div>
          </div>
        </div>
        <div>
          <div className="mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">推进状态</div>
          <div className="grid grid-cols-2 gap-2">
            {statuses.map(([status, label]) => (
              <button key={status} onClick={() => moveItem(selected, status)} className={`rounded-lg border px-3 py-2 text-sm ${selected.status === status ? 'border-indigo-500 bg-indigo-50 dark:bg-indigo-900/30 text-indigo-700 dark:text-indigo-300' : 'border-gray-200 dark:border-gray-600 text-gray-600 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-750'}`}>
                {label}
              </button>
            ))}
          </div>
        </div>
        <div className="rounded-lg border border-emerald-100 bg-emerald-50 p-3">
          <div className="flex items-center gap-2 text-sm font-medium text-emerald-800">
            <CheckCircle2 className="h-4 w-4" />
            验收标准
          </div>
          <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-emerald-800">{selected.acceptance_criteria || '待 AI 或负责人补充'}</p>
        </div>
        {selected.id && (
          <Link
            to={`/test-runs?work_item_id=${selected.id}`}
            data-testid="item-test-runs-link"
            className="flex items-center gap-2 rounded-lg border border-indigo-100 bg-indigo-50 px-3 py-2 text-sm font-medium text-indigo-700 hover:bg-indigo-100"
          >
            查看该事项的测试执行
          </Link>
        )}
      </div>
    </>
  );
}

// JR-M03: story points / resolution / labels planning fields on the detail panel.
function PlanningFields({ selected, onSaved }: {
  selected: WorkItem;
  onSaved?: () => void;
}) {
  const [storyPoints, setStoryPoints] = useState('');
  const [resolution, setResolution] = useState('');
  const [labelsText, setLabelsText] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    setStoryPoints(selected.story_points == null ? '' : String(selected.story_points));
    setResolution(selected.resolution || '');
    setLabelsText((selected.labels || []).join(', '));
    setError('');
  }, [selected.id, selected.revision, selected.story_points, selected.resolution, selected.labels]);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (saving) return;
    const payload: Record<string, unknown> = {};
    const trimmedPoints = storyPoints.trim();
    const points = trimmedPoints === '' ? null : Number(trimmedPoints);
    if (trimmedPoints !== '' && (!Number.isFinite(points) || (points as number) < 0)) {
      setError('故事点必须是不小于 0 的数字');
      return;
    }
    if (points !== (selected.story_points ?? null)) payload.story_points = points;
    const nextResolution = resolution || null;
    if (nextResolution !== (selected.resolution || null)) payload.resolution = nextResolution;
    const nextLabels = labelsText.split(/[,;，；\n]+/).map((entry) => entry.trim()).filter(Boolean);
    if (JSON.stringify(nextLabels) !== JSON.stringify(selected.labels || [])) payload.labels = nextLabels;
    if (Object.keys(payload).length === 0) return; // 没有改动就不发请求，也不消耗 revision
    payload.expected_revision = selected.revision;
    setSaving(true);
    setError('');
    try {
      await workItemsApi.update(selected.id, payload);
      await onSaved?.();
    } catch (err) {
      const status = (err as { response?: { status?: number } }).response?.status;
      if (status === 409) setError('事项已被其他人更新，请刷新后重试');
      else if (status === 422) setError('输入不合法：故事点必须不小于 0');
      else setError('保存失败，请重试');
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={save} className="space-y-3 border-t border-gray-100 dark:border-gray-700 p-4">
      <div className="flex items-center gap-2 text-sm font-medium text-gray-700 dark:text-gray-300">
        <Save className="h-4 w-4 text-indigo-500" />
        规划字段
      </div>
      <div className="grid grid-cols-2 gap-3">
        <label className="block text-sm">
          <span className="text-gray-400 dark:text-gray-500">故事点</span>
          <input
            type="number"
            min={0}
            step="any"
            value={storyPoints}
            onChange={(event) => setStoryPoints(event.target.value)}
            data-testid="story-points-input"
            className="mt-1 w-full rounded border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-750 px-2 py-1.5 text-sm text-gray-800 dark:text-gray-100"
          />
        </label>
        <label className="block text-sm">
          <span className="text-gray-400 dark:text-gray-500">解决结果</span>
          <select
            value={resolution}
            onChange={(event) => setResolution(event.target.value)}
            data-testid="resolution-select"
            className="mt-1 w-full rounded border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-750 px-2 py-1.5 text-sm text-gray-800 dark:text-gray-100"
          >
            <option value="">未设置</option>
            {Object.entries(resolutionLabels).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </label>
      </div>
      <label className="block text-sm">
        <span className="text-gray-400 dark:text-gray-500">标签（逗号分隔）</span>
        <input
          type="text"
          value={labelsText}
          onChange={(event) => setLabelsText(event.target.value)}
          data-testid="labels-input"
          placeholder="例如：前端, 性能"
          className="mt-1 w-full rounded border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-750 px-2 py-1.5 text-sm text-gray-800 dark:text-gray-100"
        />
      </label>
      {error ? <p className="text-xs text-red-600 dark:text-red-400">{error}</p> : null}
      <button
        type="submit"
        disabled={saving}
        data-testid="planning-save"
        className="rounded bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
      >
        {saving ? '保存中…' : '保存'}
      </button>
    </form>
  );
}
