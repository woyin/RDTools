import { useEffect, useMemo, useRef, useState, type Dispatch, type FormEvent, type SetStateAction } from 'react';
import { Bot, CheckCircle2, ChevronDown, ClipboardList, FileText, Filter, Send, X } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { intakeDraftsApi, workItemsApi } from '../api/client';

type IntakeDraftSummary = {
  id: string;
  status: string;
  payload?: {
    title?: string;
    description?: string;
    raw_text?: string;
    type?: string;
    priority?: string;
  };
};
import EmptyState from '../components/EmptyState';
import { useWorkItemBrief } from '../features/work-item-brief/useWorkItemBrief';
import { BriefEditor } from '../features/work-item-brief/BriefEditor';

type WorkItem = {
  id: string;
  title: string;
  description?: string;
  type: string;
  status: string;
  priority: string;
  acceptance_criteria?: string;
  revision?: number;
};

type AiSuggestion = {
  title?: string;
  description?: string;
  type?: string;
  priority?: string;
  acceptance_criteria?: string;
};

type IntakePreview = { degraded?: boolean; ai_suggestion?: AiSuggestion };

const statuses: [string, string][] = [
  ['needs_triage', '待整理'],
  ['needs_review', '待评审'],
  ['ready_for_planning', '待排期'],
  ['in_progress', '进行中'],
  ['needs_validation', '待验证'],
  ['done', '已完成'],
];

const typeLabels: Record<string, string> = {
  requirement: '需求',
  bug: 'Bug',
  change: '变更',
  task: '任务',
  idea: '想法',
  decision_follow_up: '决策跟进',
  technical_debt: '技术债',
};

const priorityLabels: Record<string, string> = {
  critical: 'P0',
  high: 'P1',
  medium: 'P2',
  low: 'P3',
};

function buildLocalItem(rawText: string, preview: IntakePreview | null): WorkItem {
  const suggestion = preview?.ai_suggestion || {};
  return {
    id: `local-${Date.now()}`,
    title: suggestion.title || rawText.trim().split('\n')[0].slice(0, 120),
    description: suggestion.description || rawText,
    type: suggestion.type || 'task',
    status: 'needs_triage',
    priority: suggestion.priority || 'medium',
    acceptance_criteria: suggestion.acceptance_criteria || '',
  };
}

export default function WorkItems() {
  const [items, setItems] = useState<WorkItem[]>([]);
  const [rawText, setRawText] = useState('');
  const [selected, setSelected] = useState<WorkItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [statusError, setStatusError] = useState(false);
  const [view, setView] = useState('board');
  const [preview, setPreview] = useState<IntakePreview | null>(null);
  const [intakeOpen, setIntakeOpen] = useState(true);
  const [intakeError, setIntakeError] = useState('');
  const [pendingDrafts, setPendingDrafts] = useState<IntakeDraftSummary[]>([]);
  const [selectedDraft, setSelectedDraft] = useState<{
    id: string; revision: number; reviewed: Record<string, string | undefined>;
  } | null>(null);
  const autoCollapsed = useRef(false);
  const [typeFilter, setTypeFilter] = useState('all');
  const [priorityFilter, setPriorityFilter] = useState('all');
  const [searchParams] = useSearchParams();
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
      setItems(res.data || []);
      setSelected((current) => current || res.data?.[0] || null);
    } catch {
      setItems([]);
      setSelected(null);
      setLoadError(true);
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


  // Auto-collapse IntakeForm when items load with data (initial only)
  useEffect(() => {
    if (items.length > 0 && !autoCollapsed.current) {
      setIntakeOpen(false);
      autoCollapsed.current = true;
    }
  }, [items]);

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
    setLoading(true);
    try {
      const res = await workItemsApi.previewIntake({
        raw_text: rawText,
        source_type: 'pasted_text',
        source_reference: '手动粘贴',
      });
      setPreview(res.data);
    } catch {
      setPreview({
        degraded: true,
        ai_suggestion: {
          title: rawText.trim().split('\n')[0].slice(0, 120),
          description: rawText,
          type: 'task',
          priority: 'medium',
        },
      });
    } finally {
      setLoading(false);
    }
  };

  // D10: the preview PERSISTS as an adoptable draft first, so the reviewed
  // version survives refreshes; adoption creates the item without another
  // model call.
  const confirmIntake = async (reviewed?: {
    title?: string;
    description?: string;
    type?: string;
    priority?: string;
    acceptance_criteria?: string;
  }) => {
    if (!rawText.trim()) return;
    setLoading(true);
    try {
      const projectId = localStorage.getItem('selectedProjectId') || '';
      const draftRes = await intakeDraftsApi.create({
        project_id: projectId,
        raw_text: rawText,
        source_type: 'pasted_text',
        source_reference: '手动粘贴',
      });
      const draft = draftRes.data;
      setPendingDrafts((current) => [draft, ...current]);
      setSelectedDraft({ id: draft.id, revision: draft.revision, reviewed: {
        title: reviewed?.title ?? draft.payload?.title ?? '',
        description: reviewed?.description ?? draft.payload?.description ?? '',
        type: reviewed?.type ?? draft.payload?.type ?? 'task',
        priority: reviewed?.priority ?? draft.payload?.priority ?? 'medium',
        acceptance_criteria:
          reviewed?.acceptance_criteria ?? draft.payload?.acceptance_criteria ?? '',
      } });
      await adoptDraft(draft);
    } catch {
      setIntakeError('整理结果保存失败，原文已保留，请重试');
    } finally {
      setLoading(false);
    }
  };

  const adoptDraft = async (draft: { id: string; revision: number }, reviewed?: Record<string, string | undefined>) => {
    setLoading(true);
    try {
      const res = await intakeDraftsApi.adopt(draft.id, {
        expected_revision: draft.revision,
        operation_id: `ui-${draft.id}-${Date.now()}`,
        ...(reviewed?.title ? { title: reviewed.title } : {}),
      });
      const created = res.data;
      setItems((current) => current.some((i) => i.id === created.id) ? current : [created, ...current]);
      setSelected(created);
      setRawText('');
      setPreview(null);
      setSelectedDraft(null);
      setIntakeError('');
    } catch {
      setIntakeError('采纳失败，草稿仍保留在待处理列表');
    } finally {
      setLoading(false);
    }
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
                onClick={() => setSelectedDraft({
                  id: draft.id,
                  revision: 1,
                  reviewed: {
                    title: draft.payload?.title ?? '',
                    description: draft.payload?.description ?? '',
                  },
                })}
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

      <IntakeForm
        rawText={rawText}
        setRawText={setRawText}
        loading={loading}
        preview={preview}
        onIntake={handleIntake}
        onConfirm={confirmIntake}
        onReset={() => setPreview(null)}
        open={intakeOpen}
        onToggle={() => setIntakeOpen((v) => !v)}
      />

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[1fr_380px]">
        {view === 'board' ? (
          <BoardView grouped={filteredGrouped} setSelected={setSelected} />
        ) : (
          <ListView items={filteredItems} setSelected={setSelected} />
        )}

        <DetailPanel brief={brief} selected={selected} moveItem={moveItem} onClose={() => setSelected(null)} itemsCount={items.length} onChanged={reloadQuietly} />
      </div>
    </div>
  );
}

function IntakeForm({ rawText, setRawText, loading, preview, onIntake, onConfirm, onReset, open, onToggle }: {
  rawText: string;
  setRawText: Dispatch<SetStateAction<string>>;
  loading: boolean;
  preview: IntakePreview | null;
  onIntake: (e: FormEvent) => void;
  onConfirm: () => void;
  onReset: () => void;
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
            <button type="submit" onClick={onIntake}   disabled={loading} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60">
              <Send className="h-4 w-4" />
              {loading ? '整理中' : 'AI 整理预览'}
            </button>
          </div>
          {preview && <IntakePreview preview={preview} loading={loading} onConfirm={onConfirm} onReset={onReset} />}
        </>
      )}
    </form>
  );
}

function IntakePreview({ preview, loading, onConfirm, onReset }: {
  preview: IntakePreview;
  loading: boolean;
  onConfirm: () => void;
  onReset: () => void;
}) {
  const suggestion = preview.ai_suggestion || {};
  const title = suggestion.title || '未识别';
  const type = typeLabels[suggestion.type || ''] || suggestion.type || '任务';
  const priority = priorityLabels[suggestion.priority || ''] || suggestion.priority || 'P2';
  const criteria = suggestion.acceptance_criteria || '待补充';

  return (
    <div className="mt-4 rounded-lg border border-indigo-100 dark:border-indigo-800/50 bg-indigo-50 dark:bg-indigo-900/30 p-4">
      <div className="flex items-center justify-between gap-3">
        <div className="text-sm font-semibold text-indigo-900 dark:text-indigo-100">AI 整理预览</div>
        {preview.degraded && <span className="rounded bg-amber-100 dark:bg-amber-900/30 px-2 py-1 text-xs text-amber-700 dark:text-amber-300">降级结果</span>}
      </div>
      <div className="mt-3 grid gap-3 text-sm lg:grid-cols-2">
        <div>
          <div className="text-indigo-700 dark:text-indigo-300">标题</div>
          <div className="mt-1 font-medium text-gray-800 dark:text-gray-100">{title}</div>
        </div>
        <div>
          <div className="text-indigo-700 dark:text-indigo-300">类型 / 优先级</div>
          <div className="mt-1 font-medium text-gray-800 dark:text-gray-100">
            {type} · {priority}
          </div>
        </div>
        <div className="lg:col-span-2">
          <div className="text-indigo-700 dark:text-indigo-300">验收标准</div>
          <div className="mt-1 whitespace-pre-wrap text-gray-700 dark:text-gray-300">{criteria}</div>
        </div>
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <button type="button" onClick={onReset} className="rounded-lg border border-indigo-200 px-3 py-2 text-sm text-indigo-700 dark:text-indigo-300 hover:bg-white dark:hover:bg-gray-800">
          重新整理
        </button>
        <button type="button" onClick={onConfirm} disabled={loading} className="rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60">
          确认入池
        </button>
      </div>
    </div>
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
                  <span className="rounded bg-gray-100 dark:bg-gray-700 px-1.5 py-0.5 text-xs text-gray-600 dark:text-gray-400">{typeLabels[item.type] || item.type}</span>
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
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{typeLabels[item.type] || item.type} · {item.status}</p>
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
        <div className="grid grid-cols-2 gap-3 text-sm">
          <div className="rounded-lg bg-gray-50 dark:bg-gray-750 p-3">
            <div className="text-gray-400 dark:text-gray-500">类型</div>
            <div className="mt-1 font-medium text-gray-700 dark:text-gray-300">{typeLabels[selected.type] || selected.type}</div>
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
