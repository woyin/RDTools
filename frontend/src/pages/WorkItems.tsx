import { useEffect, useMemo, useState, type Dispatch, type FormEvent, type SetStateAction } from 'react';
import { Bot, CheckCircle2, ClipboardList, Filter, Send, X } from 'lucide-react';
import { workItemsApi } from '../api/client';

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

  useEffect(() => {
    load();
  }, []);

  const grouped = useMemo(() => {
    return statuses.reduce<Record<string, WorkItem[]>>((acc, [status]) => {
      acc[status] = items.filter((item) => item.status === status);
      return acc;
    }, {});
  }, [items]);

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

  const confirmIntake = async () => {
    if (!rawText.trim()) return;
    setLoading(true);
    try {
      const res = await workItemsApi.intake({
        raw_text: rawText,
        source_type: 'pasted_text',
        source_reference: '手动粘贴',
      });
      const created = res.data.work_item;
      setItems((current) => [created, ...current]);
      setSelected(created);
    } catch {
      const created = buildLocalItem(rawText, preview);
      setItems((current) => [created, ...current]);
      setSelected(created);
    } finally {
      setRawText('');
      setPreview(null);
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
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">事项池</h1>
          <p className="mt-1 text-sm text-gray-500">统一收集、整理、分流和推进研发工作</p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => setView('list')} className={`rounded-lg px-3 py-2 text-sm ${view === 'list' ? 'bg-gray-900 text-white' : 'bg-white text-gray-600 border border-gray-200'}`}>列表</button>
          <button onClick={() => setView('board')} className={`rounded-lg px-3 py-2 text-sm ${view === 'board' ? 'bg-gray-900 text-white' : 'bg-white text-gray-600 border border-gray-200'}`}>看板</button>
        </div>
      </div>

      {loadError && (
        <div role="alert" className="flex items-center justify-between rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          <span>无法加载事项，请重试。</span>
          <button type="button" onClick={load} className="rounded border border-red-300 px-3 py-1 hover:bg-red-100">重试</button>
        </div>
      )}

      {statusError && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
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
      />

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[1fr_380px]">
        {view === 'board' ? (
          <BoardView grouped={grouped} setSelected={setSelected} />
        ) : (
          <ListView items={items} setSelected={setSelected} />
        )}

        <DetailPanel selected={selected} moveItem={moveItem} onClose={() => setSelected(null)} />
      </div>
    </div>
  );
}

function IntakeForm({ rawText, setRawText, loading, preview, onIntake, onConfirm, onReset }: {
  rawText: string;
  setRawText: Dispatch<SetStateAction<string>>;
  loading: boolean;
  preview: IntakePreview | null;
  onIntake: (e: FormEvent) => void;
  onConfirm: () => void;
  onReset: () => void;
}) {
  return (
    <form onSubmit={onIntake} className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
      <div className="flex items-center gap-2 text-sm font-semibold text-gray-800">
        <Bot className="h-4 w-4 text-indigo-500" />
        多入口粘贴整理
      </div>
      <div className="mt-3 grid grid-cols-[1fr_auto] gap-3">
        <textarea
          value={rawText}
          onChange={(event) => setRawText(event.target.value)}
          rows={3}
          className="w-full rounded-lg border border-gray-200 px-3 py-2 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
          placeholder="粘贴需求、Bug、会议结论、客户反馈或临时任务..."
        />
        <button disabled={loading} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60">
          <Send className="h-4 w-4" />
          {loading ? '整理中' : 'AI 整理预览'}
        </button>
      </div>
      {preview && <IntakePreview preview={preview} loading={loading} onConfirm={onConfirm} onReset={onReset} />}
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
    <div className="mt-4 rounded-lg border border-indigo-100 bg-indigo-50 p-4">
      <div className="flex items-center justify-between gap-3">
        <div className="text-sm font-semibold text-indigo-900">AI 整理预览</div>
        {preview.degraded && <span className="rounded bg-amber-100 px-2 py-1 text-xs text-amber-700">降级结果</span>}
      </div>
      <div className="mt-3 grid gap-3 text-sm lg:grid-cols-2">
        <div>
          <div className="text-indigo-700">标题</div>
          <div className="mt-1 font-medium text-gray-800">{title}</div>
        </div>
        <div>
          <div className="text-indigo-700">类型 / 优先级</div>
          <div className="mt-1 font-medium text-gray-800">
            {type} · {priority}
          </div>
        </div>
        <div className="lg:col-span-2">
          <div className="text-indigo-700">验收标准</div>
          <div className="mt-1 whitespace-pre-wrap text-gray-700">{criteria}</div>
        </div>
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <button type="button" onClick={onReset} className="rounded-lg border border-indigo-200 px-3 py-2 text-sm text-indigo-700 hover:bg-white">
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
        <div key={status} className="rounded-lg bg-gray-50 p-3">
          <div className="mb-3 flex items-center justify-between">
            <span className="text-sm font-semibold text-gray-700">{label}</span>
            <span className="rounded-full bg-white px-2 py-0.5 text-xs text-gray-500">{grouped[status]?.length || 0}</span>
          </div>
          <div className="space-y-2">
            {(grouped[status] || []).map((item) => (
              <button key={item.id} onClick={() => setSelected(item)} className="w-full rounded-lg border border-gray-100 bg-white p-3 text-left shadow-sm hover:border-indigo-200">
                <div className="flex items-center justify-between">
                  <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600">{typeLabels[item.type] || item.type}</span>
                  <span className="text-xs font-medium text-gray-500">{priorityLabels[item.priority] || item.priority}</span>
                </div>
                <p className="mt-2 text-sm font-medium text-gray-800">{item.title}</p>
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
    <div className="rounded-lg border border-gray-100 bg-white shadow-sm">
      <div className="flex items-center gap-2 border-b border-gray-100 px-4 py-3 text-sm font-semibold text-gray-700">
        <Filter className="h-4 w-4" />
        全部事项
      </div>
      <div className="divide-y divide-gray-100">
        {items.map((item) => (
          <button key={item.id} onClick={() => setSelected(item)} className="flex w-full items-center justify-between gap-4 px-4 py-3 text-left hover:bg-gray-50">
            <div>
              <p className="text-sm font-medium text-gray-800">{item.title}</p>
              <p className="mt-1 text-xs text-gray-500">{typeLabels[item.type] || item.type} · {item.status}</p>
            </div>
            <span className="rounded bg-gray-100 px-2 py-1 text-xs text-gray-600">{priorityLabels[item.priority] || item.priority}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

function DetailPanel({ selected, moveItem, onClose }: {
  selected: WorkItem | null;
  moveItem: (item: WorkItem, status: string) => Promise<void>;
  onClose: () => void;
}) {
  return (
    <aside className="rounded-lg border border-gray-100 bg-white shadow-sm">
      {selected ? (
        <Detail selected={selected} moveItem={moveItem} onClose={onClose} />
      ) : (
        <div className="p-8 text-center text-sm text-gray-500">选择一个事项查看详情</div>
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
      <div className="flex items-center justify-between border-b border-gray-100 px-4 py-3">
        <div className="flex items-center gap-2 text-sm font-semibold text-gray-800">
          <ClipboardList className="h-4 w-4 text-indigo-500" />
          事项详情
        </div>
        <button onClick={onClose} className="rounded p-1 hover:bg-gray-100">
          <X className="h-4 w-4 text-gray-400" />
        </button>
      </div>
      <div className="space-y-4 p-4">
        <div>
          <h2 className="font-semibold text-gray-800">{selected.title}</h2>
          <p className="mt-2 text-sm leading-6 text-gray-500">{selected.description || '暂无描述'}</p>
        </div>
        <div className="grid grid-cols-2 gap-3 text-sm">
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">类型</div>
            <div className="mt-1 font-medium text-gray-700">{typeLabels[selected.type] || selected.type}</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">优先级</div>
            <div className="mt-1 font-medium text-gray-700">{priorityLabels[selected.priority] || selected.priority}</div>
          </div>
        </div>
        <div>
          <div className="mb-2 text-sm font-medium text-gray-700">推进状态</div>
          <div className="grid grid-cols-2 gap-2">
            {statuses.map(([status, label]) => (
              <button key={status} onClick={() => moveItem(selected, status)} className={`rounded-lg border px-3 py-2 text-sm ${selected.status === status ? 'border-indigo-500 bg-indigo-50 text-indigo-700' : 'border-gray-200 text-gray-600 hover:bg-gray-50'}`}>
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
      </div>
    </>
  );
}
