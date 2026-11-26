/**
 * JR-U04: ranked backlog with sprint planning lifecycle.
 *
 * Route: /projects/:key/backlog
 * - Top: planning/active sprint sections (sorted by work item rank), each with
 *   story point totals, executor capacity summary, start/complete controls.
 * - Bottom: project backlog (unfinished items of no planning/active sprint).
 * - Drag & drop: reorder inside a section (fractional rank), move between a
 *   sprint and the backlog (membership add/remove), multi-select dragging.
 * - Complete sprint modal: settle unfinished items into the backlog or the
 *   next planning sprint; the backend writes a final snapshot.
 * - Left: epic panel filtering every section by parent epic.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
} from '@dnd-kit/core';
import { sortableKeyboardCoordinates } from '@dnd-kit/sortable';
import { sprintsApi, workItemsApi } from '../../api/client';
import { useProjectStream, type ProjectStreamEvent } from '../../hooks/useProjectStream';

interface PlanItem {
  workItemId: string;
  membershipId: string | null;
  key: string;
  title: string;
  type: string;
  status: string;
  priority: string | null;
  storyPoints: number | null;
  ownerId: string | null;
  parentId: string | null;
  revision: number;
  rank: string | null;
}

interface SprintT {
  id: string;
  name: string;
  goal: string | null;
  status: string;
}

interface EpicInfo {
  id: string;
  title: string;
}

const TYPE_LABELS: Record<string, string> = {
  requirement: '需求', story: '故事', epic: '史诗', task: '任务', subtask: '子任务', bug: '缺陷',
};
const PRIORITY_LABELS: Record<string, string> = {
  critical: '紧急', high: '高', medium: '中', low: '低',
};
const DONE_STATUSES = new Set(['done', 'closed']);

function errorMessage(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  return fallback;
}

function toPlanItemFromBoard(raw: Record<string, unknown>): PlanItem {
  return {
    workItemId: raw.id as string,
    membershipId: null,
    key: raw.key as string,
    title: raw.title as string,
    type: raw.type as string,
    status: raw.status as string,
    priority: (raw.priority as string | null) ?? null,
    storyPoints: (raw.story_points as number | null) ?? null,
    ownerId: (raw.owner_id as string | null) ?? null,
    parentId: (raw.parent_id as string | null) ?? null,
    revision: raw.revision as number,
    rank: (raw.rank as string | null) ?? null,
  };
}

function toPlanItemFromMembership(raw: Record<string, unknown>): PlanItem {
  return {
    workItemId: raw.work_item_id as string,
    membershipId: raw.id as string,
    key: (raw.work_item_key as string) ?? '',
    title: raw.title as string,
    type: raw.item_type as string,
    status: raw.work_item_status as string,
    priority: null,
    storyPoints: (raw.story_points as number | null) ?? null,
    ownerId: (raw.work_item_owner_id as string | null) ?? null,
    parentId: null,
    revision: (raw.work_item_revision as number) ?? 1,
    rank: (raw.work_item_rank as string | null) ?? null,
  };
}

function PlanCard({
  item,
  selected,
  onSelect,
  onOpen,
}: {
  item: PlanItem;
  selected: boolean;
  onSelect: (workItemId: string, additive: boolean) => void;
  onOpen: (key: string) => void;
}) {
  const { attributes, listeners, setNodeRef, transform } = useDraggable({
    id: `item:${item.workItemId}`,
    data: { workItemId: item.workItemId, membershipId: item.membershipId },
  });
  const { setNodeRef: setDropRef, isOver } = useDroppable({
    id: `item:${item.workItemId}`,
    data: { workItemId: item.workItemId },
  });
  const style = transform
    ? { transform: `translate3d(${transform.x}px, ${transform.y}px, 0)`, zIndex: 50 }
    : undefined;
  return (
    <div
      ref={setDropRef}
      data-testid={`plan-card-${item.key}`}
      className={`group flex items-start gap-2 rounded border px-3 py-2 text-sm ${
        isOver ? 'border-blue-400 bg-blue-50' : 'border-slate-200 bg-white dark:bg-gray-800'
      } ${selected ? 'ring-2 ring-blue-400' : ''}`}
    >
      <input
        type="checkbox"
        aria-label={`选择 ${item.key}`}
        className="mt-1"
        checked={selected}
        onChange={(e) => onSelect(item.workItemId, (e.nativeEvent as MouseEvent).shiftKey)}
      />
      <button
        type="button"
        ref={setNodeRef}
        {...attributes}
        {...listeners}
        style={style}
        data-testid={`plan-handle-${item.key}`}
        className="cursor-grab flex-1 text-left"
        onClick={() => onOpen(item.key)}
      >
        <span className="mr-2 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs text-slate-600">
          {item.key}
        </span>
        <span className="mr-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">
          {TYPE_LABELS[item.type] ?? item.type}
        </span>
        <span className="font-medium text-slate-800">{item.title}</span>
        <span className="ml-2 text-xs text-slate-500">
          · {PRIORITY_LABELS[item.priority ?? ''] ?? '无优先级'}
          {item.storyPoints != null ? ` · ${item.storyPoints} 点` : ''}
        </span>
        {DONE_STATUSES.has(item.status) && (
          <span className="ml-2 rounded bg-green-100 px-1.5 py-0.5 text-xs text-green-700">已完成</span>
        )}
      </button>
    </div>
  );
}

function PlanSection({
  id,
  title,
  subtitle,
  testid,
  items,
  selected,
  onSelect,
  onOpen,
  controls,
  accent = 'border-slate-300',
}: {
  id: string;
  title: string;
  subtitle?: string;
  testid: string;
  items: PlanItem[];
  selected: Set<string>;
  onSelect: (workItemId: string, additive: boolean) => void;
  onOpen: (key: string) => void;
  controls?: React.ReactNode;
  accent?: string;
}) {
  const { setNodeRef, isOver } = useDroppable({ id, data: { container: id } });
  const points = items.reduce((sum, i) => sum + (i.storyPoints ?? 0), 0);
  return (
    <section data-testid={testid} className={`rounded-lg border-2 ${accent} bg-slate-50 p-3`}>
      <header className="mb-2 flex items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-800">{title}</h2>
          {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
          <p className="text-xs text-slate-500" data-testid={`${testid}-points`}>
            {items.length} 个事项 · {points} 故事点
          </p>
        </div>
        <div className="flex items-center gap-2">{controls}</div>
      </header>
      <div ref={setNodeRef} className={`flex flex-col gap-2 rounded p-1 ${isOver ? 'bg-blue-50' : ''}`}>
        {items.length === 0 && (
          <p className="rounded border border-dashed border-slate-300 px-3 py-4 text-center text-xs text-slate-400">
            拖动事项到这里
          </p>
        )}
        {items.map((item) => (
          <PlanCard
            key={item.workItemId}
            item={item}
            selected={selected.has(item.workItemId)}
            onSelect={onSelect}
            onOpen={onOpen}
          />
        ))}
      </div>
    </section>
  );
}

/** Resolve the drop container from the explicit target or hovered item. */
function resolveDropTarget(
  overData: { workItemId?: string; container?: string } | undefined,
  dragged: string,
  sprints: SprintT[],
  itemsBySprint: Record<string, PlanItem[]>,
) {
  let targetContainer: string | null = overData?.container ?? null;
  const overWorkItemId: string | null = overData?.workItemId ?? null;
  if (!targetContainer && overWorkItemId) {
    targetContainer =
      sprints.find((s) =>
        (itemsBySprint[s.id] ?? []).some((i) => i.workItemId === overWorkItemId),
      )?.id ?? 'backlog';
  }
  if (!targetContainer) return null;
  // Container ids carry a `sprint:` prefix; bare ids drive the API calls.
  const targetSprintId = targetContainer.startsWith('sprint:')
    ? targetContainer.slice('sprint:'.length)
    : null;

  const sourceContainer = sprints.find((s) =>
    (itemsBySprint[s.id] ?? []).some((i) => i.workItemId === dragged),
  )?.id ?? 'backlog';

  return { targetContainer, targetSprintId, overWorkItemId, sourceContainer };
}

type DropMove = { item: PlanItem; mode: 'rank' | 'toSprint' | 'toBacklog' | 'crossSprint' };

/** Resolve a multi-item drop against the source and target lists before the first write. */
function planDropMoves(
  group: string[],
  sourceContainer: string,
  targetContainer: string,
  sourceList: PlanItem[],
  targetList: PlanItem[],
  overWorkItemId: string | null,
): DropMove[] {
  const sameContainer = sourceContainer === targetContainer;
  const moves: DropMove[] = [];

  for (const wid of group) {
    const item =
      sourceList.find((i) => i.workItemId === wid) ??
      targetList.find((i) => i.workItemId === wid);
    if (!item) continue;
    if (!sameContainer) {
      if (targetContainer === 'backlog') moves.push({ item, mode: 'toBacklog' });
      else if (sourceContainer === 'backlog') moves.push({ item, mode: 'toSprint' });
      else moves.push({ item, mode: 'crossSprint' });
    } else if (overWorkItemId && overWorkItemId !== wid) {
      moves.push({ item, mode: 'rank' });
    }
  }

  return moves;
}

/** Save neighbor IDs against the dragged item revision. */
async function rankMove(workItemId: string, beforeId: string | null, afterId: string | null, revision: number) {
  await workItemsApi.rank(workItemId, {
    before_id: beforeId,
    after_id: afterId,
    expected_revision: revision,
  });
}

/** Persist moves in selection order and reload the plan after the writes finish. */
async function persistDropMoves(
  moves: DropMove[],
  targetList: PlanItem[],
  { overWorkItemId, targetSprintId, sourceContainer }: NonNullable<ReturnType<typeof resolveDropTarget>>,
  insertAfter: boolean,
  load: () => Promise<void>,
  showToast: (message: string) => void,
) {
  for (const { item, mode } of moves) {
    if (mode === 'rank') {
      const idx = targetList.findIndex((i) => i.workItemId === item.workItemId);
      const overIdx = targetList.findIndex((i) => i.workItemId === overWorkItemId);
      const reordered = [...targetList];
      reordered.splice(idx, 1);
      const insertAt = insertAfter ? overIdx : overIdx - (idx < overIdx ? 1 : 0);
      const after = insertAfter ? reordered[insertAt] : reordered[insertAt - 1];
      const before = insertAfter ? reordered[insertAt + 1] : reordered[insertAt];
      await rankMove(
        item.workItemId,
        before?.workItemId ?? null,
        after?.workItemId ?? null,
        item.revision,
      );
    } else if (mode === 'toSprint') {
      await sprintsApi.addItem(targetSprintId!, { work_item_id: item.workItemId });
    } else if (mode === 'toBacklog') {
      if (item.membershipId && sourceContainer !== 'backlog') {
        await sprintsApi.removeItem(sourceContainer, item.membershipId);
      }
    } else if (mode === 'crossSprint') {
      // One membership per planning/active sprint (JR-M09): remove the
      // old membership first, then add the new one.
      if (item.membershipId) {
        await sprintsApi.removeItem(sourceContainer, item.membershipId);
      }
      await sprintsApi.addItem(targetSprintId!, { work_item_id: item.workItemId });
    }
  }
  await load();
  showToast('已更新规划');
}

/** Plan item order and sprint membership from the backlog board. */
export default function BacklogPage() {
  const { key } = useParams<{ key: string }>();
  const [projectId, setProjectId] = useState<string | null>(null);
  const [sprints, setSprints] = useState<SprintT[]>([]);
  const [itemsBySprint, setItemsBySprint] = useState<Record<string, PlanItem[]>>({});
  const [capacities, setCapacities] = useState<Record<string, { label: string; userId: string; hoursPerDay: number | null }[]>>({});
  const [backlog, setBacklog] = useState<PlanItem[]>([]);
  const [epics, setEpics] = useState<EpicInfo[]>([]);
  const [epicFilter, setEpicFilter] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [toast, setToast] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [newSprintName, setNewSprintName] = useState('');
  const [newBacklogTitle, setNewBacklogTitle] = useState('');
  const [completeTarget, setCompleteTarget] = useState<SprintT | null>(null);
  const [completeChoice, setCompleteChoice] = useState<'backlog' | 'next_sprint'>('backlog');
  const [completeNextId, setCompleteNextId] = useState<string>('');
  const [completeResult, setCompleteResult] = useState<Record<string, unknown> | null>(null);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const showToast = useCallback((message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(null), 4000);
  }, []);

  const load = useCallback(async () => {
    if (!key) return;
    try {
      const boardRes = await workItemsApi.board(key);
      const board = boardRes.data as { project_id: string; epic_titles: Record<string, string> };
      setProjectId(board.project_id);

      const sprintRes = await sprintsApi.list(board.project_id);
      const all = (sprintRes.data as Array<Record<string, unknown>>).filter(
        (s) => s.status === 'planning' || s.status === 'active',
      ) as unknown as SprintT[];
      const ordered = [...all].sort((a, b) =>
        a.status === b.status ? 0 : a.status === 'active' ? -1 : 1,
      );
      setSprints(ordered);

      const bySprint: Record<string, PlanItem[]> = {};
      const caps: Record<string, { label: string; userId: string; hoursPerDay: number | null }[]> = {};
      for (const sprint of ordered) {
        const itemsRes = await sprintsApi.listItems(sprint.id);
        const rows = (itemsRes.data as Array<Record<string, unknown>>).map(toPlanItemFromMembership);
        rows.sort((a, b) => (a.rank ?? '~').localeCompare(b.rank ?? '~'));
        bySprint[sprint.id] = rows;
        const capRes = await sprintsApi.listCapacities(board.project_id, sprint.id);
        const capacityByUser = new Map<string, { project: Record<string, unknown> | null; sprint: Record<string, unknown> | null }>();
        for (const row of capRes.data as Array<Record<string, unknown>>) {
          const userId = String(row.user_id ?? '');
          const previous = capacityByUser.get(userId) ?? { project: null, sprint: null };
          if (row.sprint_id === sprint.id) previous.sprint = row;
          else previous.project = row;
          capacityByUser.set(userId, previous);
        }
        caps[sprint.id] = [...capacityByUser.values()]
          .filter(({ project, sprint: sprintCapacity }) =>
            (sprintCapacity ?? project)?.capacity_kind !== 'agent'
          )
          .map(({ project, sprint: sprintCapacity }) => {
            const row = { ...(project ?? {}), ...(sprintCapacity ?? {}) };
            return {
              label: '成员',
              userId: String(row.user_id ?? ''),
              hoursPerDay:
                typeof row.available_hours_per_day === 'number' &&
                typeof project?.capacity_share === 'number'
                  ? Number(row.available_hours_per_day) * Number(project.capacity_share)
                  : null,
            };
          });
      }
      setItemsBySprint(bySprint);
      setCapacities(caps);

      const backlogRes = await workItemsApi.board(key, { params: { view: 'backlog' } });
      const rows = ((backlogRes.data as { items: Array<Record<string, unknown>> }).items ?? []).map(
        toPlanItemFromBoard,
      );
      setBacklog(rows);

      const epicMap = new Map<string, string>();
      for (const [id, title] of Object.entries(board.epic_titles ?? {})) epicMap.set(id, title);
      for (const item of rows) {
        if (item.type === 'epic') epicMap.set(item.workItemId, item.title);
      }
      for (const items of Object.values(bySprint)) {
        for (const item of items) if (item.type === 'epic') epicMap.set(item.workItemId, item.title);
      }
      setEpics([...epicMap.entries()].map(([id, title]) => ({ id, title })));
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err, '看板加载失败，请稍后重试'));
    }
  }, [key]);

  useEffect(() => {
    load();
  }, [load]);

  // JR-U10: live backlog — remote creations/edits re-rank or move items;
  // debounce bursts into one reload and never react to our own writes
  // (the hook suppresses events from the current user).
  const liveReloadTimer = useRef<number | null>(null);
  useProjectStream(projectId, {
    onEvent: useCallback(
      (event: ProjectStreamEvent) => {
        if (event.entity_type !== 'work_item') return;
        if (liveReloadTimer.current) window.clearTimeout(liveReloadTimer.current);
        liveReloadTimer.current = window.setTimeout(() => {
          liveReloadTimer.current = null;
          void load();
        }, 400);
      },
      [load],
    ),
  });
  useEffect(
    () => () => {
      if (liveReloadTimer.current) window.clearTimeout(liveReloadTimer.current);
    },
    [],
  );

  const applyEpicFilter = useCallback(
    (items: PlanItem[]) =>
      epicFilter ? items.filter((i) => i.parentId === epicFilter || i.workItemId === epicFilter) : items,
    [epicFilter],
  );

  const handleSelect = useCallback((workItemId: string, additive: boolean) => {
    setSelected((prev) => {
      const next = new Set(additive ? prev : []);
      if (!additive && prev.has(workItemId) && prev.size === 1) {
        next.delete(workItemId);
      } else if (prev.has(workItemId) && additive) {
        next.delete(workItemId);
      } else {
        next.add(workItemId);
      }
      return next;
    });
  }, []);

  const handleDragEnd = useCallback(
    async (event: DragEndEvent) => {
      const { active, over } = event;
      if (!over) return;
      const activeData = active.data.current as
        | { workItemId: string; membershipId: string | null }
        | undefined;
      if (!activeData) return;

      const dragged = activeData.workItemId;
      const group = selected.has(dragged) && selected.size > 1
        ? [...selected]
        : [dragged];

      const overData = over.data.current as
        | { workItemId?: string; container?: string }
        | undefined;
      const target = resolveDropTarget(overData, dragged, sprints, itemsBySprint);
      if (!target) return;
      const { targetContainer, targetSprintId, overWorkItemId, sourceContainer } = target;

      try {
        // Determine insertion relative to the hovered card.
        const overRect = over.rect;
        const activeRect = active.rect.current.translated;
        const insertAfter =
          overWorkItemId && activeRect
            ? activeRect.top + activeRect.height / 2 > overRect.top + overRect.height / 2
            : true;

        const targetList = targetSprintId
          ? (itemsBySprint[targetSprintId] ?? [])
          : backlog;
        const sourceList =
          sourceContainer === 'backlog' ? backlog : (itemsBySprint[sourceContainer] ?? []);

        const moves = planDropMoves(group, sourceContainer, targetContainer, sourceList, targetList, overWorkItemId);

        await persistDropMoves(moves, targetList, target, insertAfter, load, showToast);
      } catch (err) {
        // A group move can fail after earlier writes succeeded. Reload the server order.
        await load();
        showToast(errorMessage(err, '操作失败，请重试'));
      }
    },
    [selected, sprints, itemsBySprint, backlog, load, showToast],
  );

  const createSprint = useCallback(async () => {
    if (!projectId || !newSprintName.trim()) return;
    try {
      await sprintsApi.create({ project_id: projectId, name: newSprintName.trim() });
      setNewSprintName('');
      await load();
      showToast('迭代已创建');
    } catch (err) {
      showToast(errorMessage(err, '创建迭代失败'));
    }
  }, [projectId, newSprintName, load, showToast]);

  const startSprint = useCallback(
    async (sprint: SprintT) => {
      try {
        await sprintsApi.start(sprint.id);
        await load();
        showToast(`迭代「${sprint.name}」已开始`);
      } catch (err) {
        showToast(errorMessage(err, '开始迭代失败'));
      }
    },
    [load, showToast],
  );

  const submitComplete = useCallback(async () => {
    if (!completeTarget) return;
    try {
      const res = await sprintsApi.complete(completeTarget.id, {
        move_unfinished: completeChoice,
        next_sprint_id: completeChoice === 'next_sprint' ? completeNextId || null : null,
      });
      setCompleteResult(res.data as Record<string, unknown>);
      await load();
    } catch (err) {
      showToast(errorMessage(err, '完成迭代失败'));
    }
  }, [completeTarget, completeChoice, completeNextId, load, showToast]);

  const createBacklogItem = useCallback(async () => {
    if (!projectId || !newBacklogTitle.trim()) return;
    try {
      await workItemsApi.create({ title: newBacklogTitle.trim(), project_id: projectId });
      setNewBacklogTitle('');
      await load();
      showToast('事项已加入待办池');
    } catch (err) {
      showToast(errorMessage(err, '创建事项失败'));
    }
  }, [projectId, newBacklogTitle, load, showToast]);

  const openItem = useCallback((itemKey: string) => {
    window.location.assign(`/browse/${itemKey}`);
  }, []);

  const planningSprints = useMemo(() => sprints.filter((s) => s.status === 'planning'), [sprints]);

  if (loadError) {
    return (
      <div className="p-6" data-testid="backlog-load-error">
        <p className="text-red-600">{loadError}</p>
        <button type="button" className="mt-3 rounded bg-blue-600 px-3 py-1.5 text-white" onClick={() => load()}>
          重试
        </button>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen bg-slate-100">
      {/* Epic panel */}
      <aside className="w-56 shrink-0 border-r border-slate-200 bg-white dark:bg-gray-800 p-4">
        <h2 className="mb-2 text-sm font-semibold text-slate-700">史诗</h2>
        <ul className="flex flex-col gap-1 text-sm">
          <li>
            <button
              type="button"
              data-testid="epic-all"
              className={`w-full rounded px-2 py-1 text-left ${epicFilter === null ? 'bg-blue-100 text-blue-700' : 'hover:bg-slate-100'}`}
              onClick={() => setEpicFilter(null)}
            >
              全部事项
            </button>
          </li>
          {epics.map((epic) => (
            <li key={epic.id}>
              <button
                type="button"
                data-testid={`epic-${epic.id}`}
                className={`w-full rounded px-2 py-1 text-left ${epicFilter === epic.id ? 'bg-blue-100 text-blue-700' : 'hover:bg-slate-100'}`}
                onClick={() => setEpicFilter(epic.id)}
              >
                {epic.title}
              </button>
            </li>
          ))}
          {epics.length === 0 && <li className="text-xs text-slate-400">暂无史诗</li>}
        </ul>
      </aside>

      <main className="flex-1 p-6">
        <div className="mb-4 flex items-center justify-between">
          <h1 className="text-xl font-semibold text-slate-900">Backlog 规划</h1>
          <Link to={`/projects/${key}/board`} className="text-sm text-blue-600 hover:underline">
            前往看板 →
          </Link>
        </div>

        <div className="mb-4 flex items-center gap-2">
          <input
            value={newSprintName}
            onChange={(e) => setNewSprintName(e.target.value)}
            placeholder="新迭代名称"
            data-testid="new-sprint-name"
            className="rounded border border-slate-300 px-2 py-1.5 text-sm"
          />
          <button
            type="button"
            data-testid="create-sprint"
            onClick={createSprint}
            className="rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-700"
          >
            创建迭代
          </button>
        </div>

        <DndContext sensors={sensors} onDragEnd={handleDragEnd}>
          <div className="flex flex-col gap-4">
            {sprints.map((sprint) => {
              const items = applyEpicFilter(itemsBySprint[sprint.id] ?? []);
              const capRows = capacities[sprint.id] ?? [];
              const knownHours = capRows.reduce((s, c) => s + (c.hoursPerDay ?? 0), 0);
              const unknownCapacityCount = capRows.filter((c) => c.hoursPerDay === null).length;
              const controls = (
                <>
                  <span className="rounded bg-slate-200 px-2 py-0.5 text-xs text-slate-600">
                    {capRows.length === 0
                      ? '人类容量尚未配置'
                      : `人类容量 ${knownHours}h/天已知${unknownCapacityCount > 0 ? ` · ${unknownCapacityCount} 人容量未知` : ''}`}
                  </span>
                  {sprint.status === 'planning' && (
                    <button
                      type="button"
                      data-testid={`start-sprint-${sprint.id}`}
                      onClick={() => startSprint(sprint)}
                      className="rounded bg-green-600 px-2.5 py-1 text-xs text-white hover:bg-green-700"
                    >
                      开始迭代
                    </button>
                  )}
                  {sprint.status === 'active' && (
                    <button
                      type="button"
                      data-testid={`complete-sprint-${sprint.id}`}
                      onClick={() => {
                        setCompleteTarget(sprint);
                        setCompleteChoice('backlog');
                        setCompleteNextId('');
                        setCompleteResult(null);
                      }}
                      className="rounded bg-purple-600 px-2.5 py-1 text-xs text-white hover:bg-purple-700"
                    >
                      完成迭代
                    </button>
                  )}
                </>
              );
              return (
                <PlanSection
                  key={sprint.id}
                  id={`sprint:${sprint.id}`}
                  testid={`plan-section-sprint-${sprint.id}`}
                  title={`迭代：${sprint.name}${sprint.status === 'active' ? '（进行中）' : '（规划中）'}`}
                  subtitle={sprint.goal ?? undefined}
                  items={items}
                  selected={selected}
                  onSelect={handleSelect}
                  onOpen={openItem}
                  controls={controls}
                  accent={sprint.status === 'active' ? 'border-green-400' : 'border-blue-300'}
                />
              );
            })}

            <PlanSection
              id="backlog"
              testid="plan-section-backlog"
              title="Backlog（待办池）"
              subtitle="未完成且未规划进迭代的事项，按 rank 排序"
              items={applyEpicFilter(backlog)}
              selected={selected}
              onSelect={handleSelect}
              onOpen={openItem}
            />
          </div>
        </DndContext>

        <div className="mt-4 flex items-center gap-2">
          <input
            value={newBacklogTitle}
            onChange={(e) => setNewBacklogTitle(e.target.value)}
            placeholder="新事项标题，回车加入待办池末尾"
            data-testid="new-backlog-title"
            className="flex-1 rounded border border-slate-300 px-2 py-1.5 text-sm"
            onKeyDown={(e) => {
              if (e.key === 'Enter') createBacklogItem();
            }}
          />
          <button
            type="button"
            data-testid="add-backlog-item"
            onClick={createBacklogItem}
            className="rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-700"
          >
            添加事项
          </button>
        </div>
      </main>

      {toast && (
        <div
          data-testid="backlog-toast"
          className="fixed bottom-6 left-1/2 -translate-x-1/2 rounded bg-slate-900 px-4 py-2 text-sm text-white shadow-lg"
        >
          {toast}
        </div>
      )}

      {completeTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" data-testid="complete-modal">
          <div className="w-96 rounded-lg bg-white dark:bg-gray-800 p-5 shadow-xl">
            {completeResult ? (
              <>
                <h3 className="mb-2 text-base font-semibold text-slate-900">迭代已完成</h3>
                <p className="text-sm text-slate-700" data-testid="complete-result">
                  完成 {String(completeResult.completed_items)} · 未完成{' '}
                  {String(completeResult.unfinished_items)} · 结转{' '}
                  {String(completeResult.moved_items)} · 快照{' '}
                  {String(completeResult.snapshot_date)}
                </p>
                <button
                  type="button"
                  data-testid="complete-close"
                  className="mt-4 w-full rounded bg-blue-600 px-3 py-1.5 text-sm text-white"
                  onClick={() => setCompleteTarget(null)}
                >
                  关闭
                </button>
              </>
            ) : (
              <>
                <h3 className="mb-3 text-base font-semibold text-slate-900">
                  完成迭代「{completeTarget.name}」
                </h3>
                <label className="mb-2 flex items-center gap-2 text-sm">
                  <input
                    type="radio"
                    name="complete-choice"
                    checked={completeChoice === 'backlog'}
                    onChange={() => setCompleteChoice('backlog')}
                    data-testid="complete-choice-backlog"
                  />
                  未完成事项移回 Backlog
                </label>
                <label className="mb-3 flex flex-col gap-2 text-sm">
                  <span className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="complete-choice"
                      checked={completeChoice === 'next_sprint'}
                      onChange={() => setCompleteChoice('next_sprint')}
                      data-testid="complete-choice-next"
                    />
                    移到下一个迭代
                  </span>
                  {completeChoice === 'next_sprint' && (
                    <select
                      value={completeNextId}
                      onChange={(e) => setCompleteNextId(e.target.value)}
                      data-testid="complete-next-select"
                      className="rounded border border-slate-300 px-2 py-1 text-sm"
                    >
                      <option value="">选择迭代…</option>
                      {planningSprints
                        .filter((s) => s.id !== completeTarget.id)
                        .map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.name}
                          </option>
                        ))}
                    </select>
                  )}
                </label>
                <div className="flex gap-2">
                  <button
                    type="button"
                    data-testid="complete-confirm"
                    className="flex-1 rounded bg-purple-600 px-3 py-1.5 text-sm text-white"
                    onClick={submitComplete}
                  >
                    确认完成
                  </button>
                  <button
                    type="button"
                    data-testid="complete-cancel"
                    className="flex-1 rounded border border-slate-300 px-3 py-1.5 text-sm"
                    onClick={() => setCompleteTarget(null)}
                  >
                    取消
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
