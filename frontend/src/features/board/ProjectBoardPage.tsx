/**
 * JR-U03: project kanban board page.
 *
 * Route: /projects/:key/board
 * - Data: GET /work-items/board?project=KEY (active sprint items, else backlog)
 * - Cross-column drag = status transition (transitions API gates validity;
 *   unreachable columns are disabled while dragging; backend rejection rolls
 *   the board back and shows the reason)
 * - In-column drag = fractional rank persistence (POST /work-items/{id}/rank)
 * - Swimlanes: none / assignee / epic; quick filters: mine / recently updated / label
 * - WIP over-limit columns show a red header (advisory only, never blocking)
 * - Keyboard dragging supported via dnd-kit keyboard sensor
 */

import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCorners,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from '@dnd-kit/core';
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { workItemsApi } from '../../api/client';
import AdmissionDialog, { admissionFrom, type Admission } from '../../components/AdmissionDialog';
import useAuth from '../../hooks/useAuth';
import { useProjectStream, type ProjectStreamEvent } from '../../hooks/useProjectStream';

interface BoardColumn {
  key: string;
  label: string;
  statuses: string[];
  wip_limit: number | null;
}

interface BoardItem {
  id: string;
  key: string;
  title: string;
  type: string;
  status: string;
  priority: string | null;
  story_points: number | null;
  labels: string[];
  owner_id: string | null;
  parent_id: string | null;
  revision: number;
  updated_at: string;
}

interface BoardData {
  project_id: string;
  project_key: string;
  mode: string;
  sprint: { id: string; name: string } | null;
  columns: BoardColumn[];
  unmapped_statuses: { key: string; name: string }[];
  items: BoardItem[];
  epic_titles: Record<string, string>;
  users: Record<string, string>;
}

const TYPE_LABELS: Record<string, string> = {
  requirement: '需求', story: '故事', epic: '史诗', task: '任务', subtask: '子任务', bug: '缺陷',
};
const TYPE_COLORS: Record<string, string> = {
  requirement: 'bg-blue-100 text-blue-700',
  story: 'bg-blue-100 text-blue-700',
  epic: 'bg-purple-100 text-purple-700',
  task: 'bg-orange-100 text-orange-700',
  subtask: 'bg-orange-100 text-orange-700',
  bug: 'bg-red-100 text-red-700',
};
const PRIORITY_LABELS: Record<string, string> = {
  critical: '紧急', high: '高', medium: '中', low: '低',
};
const RECENT_DAYS = 7;

type SwimlaneMode = 'none' | 'assignee' | 'epic';

// Click-after-drag guard: the browser fires a click after mouse.up even when
// the gesture was a drag; ignore clicks right after a drag ends.
let lastDragEndAt = 0;

function bucketOf(item: BoardItem, columns: BoardColumn[]): string {
  const col = columns.find((c) => c.statuses.includes(item.status));
  return col ? col.key : 'unmapped';
}

const BoardCard = memo(function BoardCard({ item }: { item: BoardItem }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: item.id });
  const navigate = useNavigate();
  return (
    <div
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      data-testid={`board-card-${item.key}`}
      className={`bg-white dark:bg-gray-800 rounded border border-gray-200 dark:border-gray-700 p-2 mb-2 shadow-sm cursor-grab active:cursor-grabbing hover:border-blue-400 ${
        isDragging ? 'opacity-40' : ''
      }`}
      {...attributes}
      {...listeners}
      onClick={() => {
        if (!isDragging && Date.now() - lastDragEndAt > 250) navigate(`/browse/${item.key}`);
      }}
    >
      <div className="flex items-center gap-1 mb-1 flex-wrap">
        <span className={`text-xs px-1 rounded ${TYPE_COLORS[item.type] ?? 'bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-300'}`}>
          {TYPE_LABELS[item.type] ?? item.type}
        </span>
        <span className="text-xs text-gray-500 dark:text-gray-400 font-mono">{item.key}</span>
        {item.priority && (
          <span className="text-xs text-gray-500 dark:text-gray-400">· {PRIORITY_LABELS[item.priority] ?? item.priority}</span>
        )}
        {item.story_points != null && <span className="text-xs text-gray-500 dark:text-gray-400">· {item.story_points} 点</span>}
      </div>
      <div className="text-sm text-gray-800 dark:text-gray-100 break-words">{item.title}</div>
      <div className="flex items-center gap-1 mt-1 flex-wrap">
        {item.labels.map((label) => (
          <span key={label} className="text-xs bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-300 px-1 rounded">{label}</span>
        ))}
      </div>
    </div>
  );
});

interface LaneGroup {
  key: string;
  label: string;
  items: BoardItem[];
}

function BoardColumnView({
  column, items, laneGroups, swimlane, disabled, wipOver,
}: {
  column: BoardColumn;
  items: DragItem[];
  laneGroups: LaneGroup[];
  swimlane: SwimlaneMode;
  disabled: boolean;
  wipOver: boolean;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: `col:${column.key}`, disabled });
  const groups: LaneGroup[] = useMemo(() => {
    if (swimlane === 'none') return [{ key: '', label: '', items }];
    return laneGroups.map((lane) => ({ ...lane, items: items.filter((i) => i.__lane === lane.key) }));
  }, [swimlane, laneGroups, items]);
  return (
    <div
      ref={setNodeRef}
      data-testid={`board-column-${column.key}`}
      className={`flex flex-col w-72 shrink-0 rounded-lg p-2 transition-opacity ${
        isOver ? 'bg-blue-50 ring-2 ring-blue-300' : 'bg-gray-50 dark:bg-gray-850'
      } ${disabled ? 'opacity-40 pointer-events-none' : ''}`}
    >
      <div
        data-testid={`board-column-header-${column.key}`}
        className={`flex items-center justify-between px-2 py-1 mb-2 rounded ${
          wipOver ? 'bg-red-100 text-red-700' : 'text-gray-700 dark:text-gray-200'
        }`}
      >
        <span className="text-sm font-medium">
          {column.label}
          {wipOver && <span data-testid={`board-wip-over-${column.key}`}> ⚠ WIP 超限</span>}
        </span>
        <span className="text-xs text-gray-500 dark:text-gray-400">
          {items.length}
          {column.wip_limit != null ? ` / ${column.wip_limit}` : ''}
        </span>
      </div>
      <SortableContext items={items.map((i) => i.id)} strategy={verticalListSortingStrategy}>
        <div className="flex-1 min-h-16">
          {groups.map((lane) => (
            <div key={lane.key || '__all'}>
              {swimlane !== 'none' && (
                <div className="text-xs text-gray-500 dark:text-gray-400 font-medium px-2 py-1 border-t border-gray-200 dark:border-gray-700 mt-1">
                  {lane.label}
                </div>
              )}
              {lane.items.map((item) => (
                <BoardCard key={item.id} item={item} />
              ))}
            </div>
          ))}
          {items.length === 0 && <div className="text-xs text-gray-400 px-2 py-4">拖拽卡片到此处</div>}
        </div>
      </SortableContext>
    </div>
  );
}

interface DragItem extends BoardItem {
  __lane: string;
}

export default function ProjectBoardPage() {
  const { key } = useParams<{ key: string }>();
  const { user } = useAuth();
  const [data, setData] = useState<BoardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [toast, setToast] = useState<{ kind: 'error' | 'success'; text: string } | null>(null);
  const [swimlane, setSwimlane] = useState<SwimlaneMode>('none');
  const [onlyMine, setOnlyMine] = useState(false);
  const [recentOnly, setRecentOnly] = useState(false);
  const [labelFilter, setLabelFilter] = useState<string>('all');
  const [disabledBuckets, setDisabledBuckets] = useState<Set<string>>(new Set());
  const [pendingChoice, setPendingChoice] = useState<{
    item: BoardItem; bucket: string; options: string[];
  } | null>(null);
  const [firstRenderMs, setFirstRenderMs] = useState<number | null>(null);
  const [lastDragMs, setLastDragMs] = useState<number | null>(null);
  const [admission, setAdmission] = useState<Admission | null>(null);

  const transitionTargetsRef = useRef<Set<string> | null>(null);
  const loadStartRef = useRef<number>(0);
  const measuredRef = useRef(false);

  const loadBoard = useCallback(async () => {
    loadStartRef.current = performance.now();
    measuredRef.current = false;
    try {
      setLoadError(null);
      const res = await workItemsApi.board(key ?? '');
      setData(res.data as BoardData);
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
      setLoadError(typeof detail === 'string' ? detail : '加载看板失败');
    } finally {
      setLoading(false);
    }
  }, [key]);

  useEffect(() => {
    loadBoard();
  }, [loadBoard]);

  // JR-U10: live updates — someone else moves a card, this board reloads
  // within a beat. Own events are suppressed (skipUserIds); remote events
  // are debounced so a burst of moves collapses into one reload.
  const liveReloadTimer = useRef<number | null>(null);
  useProjectStream(data?.project_id ?? null, {
    onEvent: useCallback(
      (event: ProjectStreamEvent) => {
        if (event.entity_type !== 'work_item' && event.entity_type !== 'comment') return;
        if (liveReloadTimer.current) window.clearTimeout(liveReloadTimer.current);
        liveReloadTimer.current = window.setTimeout(() => {
          liveReloadTimer.current = null;
          void loadBoard();
        }, 400);
      },
      [loadBoard],
    ),
  });
  useEffect(
    () => () => {
      if (liveReloadTimer.current) window.clearTimeout(liveReloadTimer.current);
    },
    [],
  );

  // First-render measurement (500-card performance evidence).
  useEffect(() => {
    if (data && !measuredRef.current) {
      measuredRef.current = true;
      setFirstRenderMs(Math.round(performance.now() - loadStartRef.current));
    }
  }, [data]);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(timer);
  }, [toast]);

  const filteredItems = useMemo<DragItem[]>(() => {
    if (!data) return [];
    const now = Date.now();
    return data.items
      .filter((item) => {
        if (onlyMine && item.owner_id !== String(user?.id ?? '')) return false;
        if (recentOnly && now - new Date(item.updated_at).getTime() > RECENT_DAYS * 86_400_000) return false;
        if (labelFilter !== 'all' && !item.labels.includes(labelFilter)) return false;
        return true;
      })
      .map((item) => ({ ...item, __lane: swimlane === 'none' ? '' : resolveLane(item, swimlane, data) }));
  }, [data, onlyMine, recentOnly, labelFilter, user, swimlane]);

  const itemsByColumn = useMemo(() => {
    const map: Record<string, DragItem[]> = {};
    for (const col of data?.columns ?? []) map[col.key] = [];
    for (const item of filteredItems) {
      (map[bucketOf(item, data?.columns ?? [])] ??= []).push(item);
    }
    return map;
  }, [data, filteredItems]);

  const unmappedItems = useMemo(() => {
    if (!data) return [];
    return (data.unmapped_statuses ?? [])
      .map((status) => ({
        ...status,
        items: filteredItems.filter((item) => item.status === status.key),
      }))
      .filter((status) => status.items.length > 0);
  }, [data, filteredItems]);

  const laneGroups = useMemo<LaneGroup[]>(() => {
    if (!data || swimlane === 'none') return [];
    const seen = new Set<string>();
    const lanes: LaneGroup[] = [];
    for (const item of filteredItems) {
      if (!seen.has(item.__lane)) {
        seen.add(item.__lane);
        lanes.push({ key: item.__lane, label: item.__lane, items: [] });
      }
    }
    return lanes;
  }, [data, swimlane, filteredItems]);

  const allLabels = useMemo(() => {
    const set = new Set<string>();
    for (const item of data?.items ?? []) for (const label of item.labels) set.add(label);
    return Array.from(set).sort();
  }, [data]);

  const wipOverBuckets = useMemo(() => {
    const over = new Set<string>();
    if (!data) return over;
    for (const col of data.columns) {
      if (col.wip_limit == null || col.wip_limit <= 0) continue;
      const count = data.items.filter((i) => col.statuses.includes(i.status)).length;
      if (count > col.wip_limit) over.add(col.key);
    }
    return over;
  }, [data]);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const handleDragStart = useCallback(
    async (event: DragStartEvent) => {
      if (!data) return;
      const id = String(event.active.id);
      const item = data.items.find((i) => i.id === id);
      if (!item) return;
      transitionTargetsRef.current = null;
      setDisabledBuckets(new Set());
      try {
        const res = await workItemsApi.transitions(item.id);
        const toStatuses: string[] = (res.data?.transitions ?? []).map((t: { to_status: string }) => t.to_status);
        transitionTargetsRef.current = new Set(toStatuses);
        const valid = new Set<string>();
        for (const col of data.columns) {
          if (col.statuses.some((s) => s === item.status || toStatuses.includes(s))) valid.add(col.key);
        }
        setDisabledBuckets(new Set(data.columns.map((c) => c.key).filter((k) => !valid.has(k))));
      } catch {
        // transitions lookup failed: keep all columns enabled; backend still enforces rules
        transitionTargetsRef.current = null;
      }
    },
    [data],
  );

  const doStatusMove = useCallback(
    async (item: BoardItem, bucket: string, status: string) => {
      const started = performance.now();
      try {
        await workItemsApi.updateStatus(item.id, status, item.revision);
        // Best-effort: place at the tail of the target column for stable order.
        const targetList = (data?.items ?? []).filter(
          (i) => i.id !== item.id && bucketOf(i, data?.columns ?? []) === bucket,
        );
        if (targetList.length > 0) {
          try {
            await workItemsApi.rank(item.id, { after_id: targetList[targetList.length - 1].id });
          } catch {
            // rank is advisory ordering only; status move already succeeded
          }
        }
        await loadBoard();
        setToast({ kind: 'success', text: `已移动到「${columnLabelOf(bucket, data)}」` });
      } catch (e) {
        await loadBoard(); // 回弹：以服务端状态为准
        const gate = admissionFrom(e, item.id);
        if (gate) {
          setAdmission(gate);
          return;
        }
        const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
        setToast({
          kind: 'error',
          text: typeof detail === 'string' ? detail : '状态更新失败，请重试',
        });
      } finally {
        setLastDragMs(Math.round(performance.now() - started));
      }
    },
    [data, loadBoard],
  );

  const handleDragEnd = useCallback(
    (event: DragEndEvent) => {
      lastDragEndAt = Date.now();
      setDisabledBuckets(new Set());
      if (!data) return;
      const activeId = String(event.active.id);
      const overId = event.over ? String(event.over.id) : null;
      const item = data.items.find((i) => i.id === activeId);
      if (!overId || !item) return;

      const sourceBucket = bucketOf(item, data.columns);
      const overItem = data.items.find((i) => i.id === overId);
      const targetBucket = overId.startsWith('col:') ? overId.slice(4) : bucketOf(overItem ?? item, data.columns);

      if (targetBucket !== sourceBucket) {
        const col = data.columns.find((c) => c.key === targetBucket);
        if (!col) return;
        const targets = transitionTargetsRef.current;
        if (targets && !col.statuses.some((s) => targets.has(s))) {
          setToast({
            kind: 'error',
            text: `无法移动到「${col.label}」：当前状态不允许流转到该列`,
          });
          return;
        }
        const reachable = col.statuses.filter((s) => !targets || targets.has(s));
        if (reachable.length === 0) {
          setToast({ kind: 'error', text: `无法移动到「${col.label}」：没有可用的目标状态` });
          return;
        }
        if (reachable.length === 1) {
          void doStatusMove(item, targetBucket, reachable[0]);
        } else {
          setPendingChoice({ item, bucket: targetBucket, options: reachable });
        }
        return;
      }

      // In-column reorder → fractional rank persistence.
      const fullList = data.items.filter(
        (i) => bucketOf(i, data.columns) === sourceBucket,
      );
      const from = fullList.findIndex((i) => i.id === item.id);
      const to = fullList.findIndex((i) => i.id === overItem?.id);
      const started = performance.now();
      let reordered: BoardItem[];
      if (to === -1) {
        // Dropped on the column background: move to tail.
        if (from === fullList.length - 1) return;
        reordered = [...fullList.filter((i) => i.id !== item.id), item];
      } else {
        if (from === to) return;
        reordered = arrayMove(fullList, from, to);
      }
      const idx = reordered.findIndex((i) => i.id === item.id);
      const rankPayload =
        idx > 0 ? { after_id: reordered[idx - 1].id } : { before_id: reordered[1].id };
      // Optimistic local reorder
      setData((prev) => {
        if (!prev) return prev;
        const others = prev.items.filter(
          (i) => i.id !== item.id && bucketOf(i, prev.columns) !== sourceBucket,
        );
        return { ...prev, items: [...reordered, ...others] };
      });
      workItemsApi
        .rank(item.id, rankPayload)
        .catch(async () => {
          await loadBoard();
          setToast({ kind: 'error', text: '排序失败，已恢复原顺序' });
        })
        .finally(() => setLastDragMs(Math.round(performance.now() - started)));
    },
    [data, doStatusMove, loadBoard],
  );

  if (loading) {
    return <div className="p-6 text-sm text-gray-500 dark:text-gray-400" data-testid="board-loading">看板加载中...</div>;
  }
  if (loadError || !data) {
    return (
      <div className="p-6">
        <div className="text-sm text-red-600" data-testid="board-load-error">{loadError ?? '看板不可用'}</div>
        <button className="mt-2 text-sm text-blue-600 underline" onClick={() => { setLoading(true); loadBoard(); }}>
          重试
        </button>
      </div>
    );
  }

  return (
    <div className="p-4 h-full flex flex-col text-gray-900 dark:text-gray-100">
      <div className="flex items-center gap-3 mb-3 flex-wrap">
        <h1 className="text-lg font-semibold text-gray-800 dark:text-gray-100" data-testid="board-title">
          看板 · {data.project_key}
        </h1>
        {data.mode === 'sprint' && data.sprint ? (
          <span className="text-xs bg-green-100 text-green-700 px-2 py-0.5 rounded" data-testid="board-mode-sprint">
            迭代：{data.sprint.name}
          </span>
        ) : (
          <span className="text-xs bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-300 px-2 py-0.5 rounded" data-testid="board-mode-backlog">
            全部未完成事项
          </span>
        )}
        <button
          className="text-sm text-blue-600 underline"
          data-testid="board-refresh"
          onClick={() => loadBoard()}
        >
          刷新
        </button>
        <span className="text-xs text-gray-400" data-testid="board-perf">
          首屏 {firstRenderMs ?? '-'}ms
          {lastDragMs != null && ` · 拖拽 ${lastDragMs}ms`}
        </span>
      </div>

      <div className="flex items-center gap-3 mb-3 flex-wrap text-sm">
        <label className="flex items-center gap-1">
          泳道
          <select
            className="border rounded px-2 py-1 text-sm"
            data-testid="swimlane-select"
            value={swimlane}
            onChange={(e) => setSwimlane(e.target.value as SwimlaneMode)}
          >
            <option value="none">无</option>
            <option value="assignee">负责人</option>
            <option value="epic">史诗</option>
          </select>
        </label>
        <label className="flex items-center gap-1">
          <input
            type="checkbox"
            data-testid="filter-only-mine"
            checked={onlyMine}
            onChange={(e) => setOnlyMine(e.target.checked)}
          />
          只看我的
        </label>
        <label className="flex items-center gap-1">
          <input
            type="checkbox"
            data-testid="filter-recent"
            checked={recentOnly}
            onChange={(e) => setRecentOnly(e.target.checked)}
          />
          最近更新（{RECENT_DAYS} 天）
        </label>
        <label className="flex items-center gap-1">
          标签
          <select
            className="border rounded px-2 py-1 text-sm"
            data-testid="filter-label"
            value={labelFilter}
            onChange={(e) => setLabelFilter(e.target.value)}
          >
            <option value="all">全部</option>
            {allLabels.map((label) => (
              <option key={label} value={label}>{label}</option>
            ))}
          </select>
        </label>
      </div>

      <DndContext
        sensors={sensors}
        collisionDetection={closestCorners}
        onDragStart={handleDragStart}
        onDragEnd={handleDragEnd}
        onDragCancel={() => {
          lastDragEndAt = Date.now();
          setDisabledBuckets(new Set());
          transitionTargetsRef.current = null;
        }}
      >
        <div className="flex gap-3 overflow-x-auto flex-1 items-start">
          {data.columns.map((col) => (
            <BoardColumnView
              key={col.key}
              column={col}
              items={itemsByColumn[col.key] ?? []}
              laneGroups={laneGroups}
              swimlane={swimlane}
              disabled={disabledBuckets.has(col.key)}
              wipOver={wipOverBuckets.has(col.key)}
            />
          ))}
        </div>
      </DndContext>

      {(data.unmapped_statuses ?? []).length > 0 && (
        <section
          data-testid="unmapped-status-items"
          className="rounded-lg border border-amber-300 bg-amber-50 p-4"
        >
          <h2 className="font-medium text-amber-900">有状态尚未映射到看板列</h2>
          <p className="mt-1 text-sm text-amber-800">
            这些事项会保留在此处。请在工作流设置中把状态加入看板列。
          </p>
          <div className="mt-3 flex flex-wrap gap-3">
            {unmappedItems.map((status) => (
              <div
                key={status.key}
                data-testid={`unmapped-status-${status.key}`}
                className="min-w-64 rounded border border-amber-200 bg-white dark:bg-gray-800 p-3"
              >
                <h3 className="text-sm font-medium text-gray-800 dark:text-gray-100">
                  {status.name} <span className="text-gray-500 dark:text-gray-400">({status.items.length})</span>
                </h3>
                <ul className="mt-2 space-y-2">
                  {status.items.map((item) => (
                    <li key={item.id}>
                      <a
                        className="block text-sm text-indigo-700 dark:text-indigo-300 hover:underline"
                        href={`/browse/${item.key}`}
                      >
                        <span className="font-mono">{item.key}</span> · {item.title}
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </section>
      )}

      {pendingChoice && (
        <div className="fixed inset-0 bg-black/30 flex items-center justify-center z-50" data-testid="status-choice-overlay">
          <div className="bg-white dark:bg-gray-800 rounded-lg p-4 shadow-lg">
            <div className="text-sm font-medium text-gray-800 dark:text-gray-100 mb-2">选择目标状态</div>
            <div className="flex flex-col gap-2">
              {pendingChoice.options.map((status) => (
                <button
                  key={status}
                  className="border rounded px-3 py-1 text-sm hover:bg-blue-50 text-left"
                  data-testid={`status-choice-${status}`}
                  onClick={() => {
                    const choice = pendingChoice;
                    setPendingChoice(null);
                    void doStatusMove(choice.item, choice.bucket, status);
                  }}
                >
                  {status}
                </button>
              ))}
            </div>
            <button
              className="mt-3 text-sm text-gray-500 dark:text-gray-400 underline"
              data-testid="status-choice-cancel"
              onClick={() => setPendingChoice(null)}
            >
              取消
            </button>
          </div>
        </div>
      )}

      {admission && <AdmissionDialog key={admission.itemId} admission={admission} onClose={()=>setAdmission(null)} />}

      {toast && (
        <div
          data-testid="board-toast"
          className={`fixed top-4 left-1/2 -translate-x-1/2 z-50 px-4 py-2 rounded shadow text-sm ${
            toast.kind === 'error' ? 'bg-red-600 text-white' : 'bg-green-600 text-white'
          }`}
        >
          {toast.text}
        </div>
      )}
    </div>
  );
}

function columnLabelOf(bucket: string, d: BoardData | null): string {
  return d?.columns.find((c) => c.key === bucket)?.label ?? bucket;
}

function resolveLane(item: BoardItem, mode: SwimlaneMode, data: BoardData): string {
  if (mode === 'assignee') {
    if (!item.owner_id) return '未分配';
    return data.users[item.owner_id] ?? item.owner_id;
  }
  if (mode === 'epic') {
    if (!item.parent_id) return '无史诗';
    return data.epic_titles[item.parent_id] ?? '无史诗';
  }
  return '';
}
