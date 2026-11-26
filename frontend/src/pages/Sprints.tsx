import { useState, useEffect, type Dispatch, type FormEvent, type SetStateAction } from 'react';
import {
  Zap,
  Plus,
  Calendar,
  Target,
  X,
  Bot,
  Sparkles,
  Loader2,
  AlertTriangle,
  CheckCircle2,
  User,
  Cpu,
  RefreshCw,
  Gauge,
  ShieldCheck,
} from 'lucide-react';
import { sprintsApi, aiApi, teamsApi } from '../api/client';
import AdoptionFeedbackPrompt from '../features/work-item-detail/AdoptionFeedbackPrompt';

export type SprintItem = {
  id: number | string;
  title: string;
  status: string;
  assignee: string;
  assignee_id?: string | null;
  type: string;
  reviewer?: string;
  reviewer_id?: string | null;
  work_item_id?: string | null;
  work_item_status?: string | null;
  work_item_owner_id?: string | null;
  work_item_revision?: number | null;
};

export type Sprint = {
  id: number | string;
  name: string;
  status: string;
  start_date: string;
  end_date: string;
  goal: string;
  items: SprintItem[];
};

export type SuggestedAssignment = {
  item_id: string;
  title: string;
  assignee_id?: string | null;
  assignee_name?: string | null;
  assignee_kind?: 'human' | 'agent' | string;
  item_type?: string;
  reason?: string;
  warnings?: string[];
  story_points?: number | null;
};

export type SuggestionPlan = {
  assignments?: SuggestedAssignment[];
  candidate_versions?: Record<string, number>;
  risks?: string[];
  warnings?: string[];
  planning_validation?: {
    capacity_story_points?: number | null;
    planned_story_points?: number;
    unknown_story_points_count?: number;
  };
};

export type ScheduleSuggestion = {
  id: string;
  project_id: string;
  sprint_id?: string | null;
  suggestion: SuggestionPlan & {
    /** GET /sprints/{id}/schedule-suggestions/{sid} returns the stored row:
     * {plan: <verified>, candidate_versions, current_sprint_items, generation}. */
    plan?: SuggestionPlan;
  };
};

/** F5: two evidenced shapes carry the same verified plan.
 * - GET schedule-suggestion returns the stored row, so the plan is under the
 *   plan key (save_schedule_suggestion in ai/schedule_drafts.py).
 * - POST /ai/suggest-schedule returns row.suggestion[plan] directly, i.e. the
 *   flat plan with assignments (normalize_schedule_suggestion).
 * No other key is read: the backend pops items before persisting. */
export function readSuggestionPlan(payload?: ScheduleSuggestion['suggestion'] | null): {
  assignments: SuggestedAssignment[];
  candidate_versions: Record<string, number>;
  risks: string[];
  warnings: string[];
  planning_validation: SuggestionPlan['planning_validation'];
} {
  const plan = payload?.plan ?? payload;
  return {
    assignments: plan?.assignments ?? [],
    candidate_versions: plan?.candidate_versions ?? {},
    risks: plan?.risks ?? [],
    warnings: plan?.warnings ?? [],
    planning_validation: plan?.planning_validation,
  };
}

export type ExecutorCapacityRecord = {
  id: string;
  project_id: string;
  sprint_id?: string | null;
  user_id: string;
  capacity_kind: 'human' | 'agent';
  available_hours_per_day?: number | null;
  capacity_share?: number | null;
  unavailable_dates?: string[];
  max_review_slots?: number | null;
  max_concurrency?: number | null;
  token_budget?: number | null;
  timeout_seconds_budget?: number | null;
  revision: number;
};

export type ProjectMemberItem = {
  id: string;
  user_id: string;
  role: string;
  user?: {
    id: string;
    username: string;
    user_kind?: string;
  };
};

const sprintStatusColors: Record<string, string> = {
  '规划中': 'bg-yellow-100 text-yellow-700 border-yellow-200',
  '进行中': 'bg-blue-100 text-blue-700 border-blue-200',
  '已完成': 'bg-green-100 text-green-700 border-green-200',
};

// JR-M09：迭代条目是纯成员关系，状态/看板桶均由关联的工作事项状态推导。
const WORK_ITEM_BUCKETS: Record<string, string> = {
  needs_triage: 'todo',
  needs_review: 'todo',
  ready_for_planning: 'todo',
  in_progress: 'in_progress',
  needs_validation: 'in_review',
  done: 'done',
  closed: 'done',
};

function itemBucket(status: string | null | undefined): string {
  return WORK_ITEM_BUCKETS[status || ''] || 'todo';
}

function bucketLabel(status: string | null | undefined): string {
  const labels: Record<string, string> = {
    todo: '待办',
    in_progress: '进行中',
    in_review: '评审中',
    done: '已完成',
  };
  return labels[itemBucket(status)] || '待办';
}

const boardColumns = [
  { key: 'todo', label: '待办', color: 'border-t-gray-400' },
  { key: 'in_progress', label: '进行中', color: 'border-t-blue-500' },
  { key: 'in_review', label: '评审中', color: 'border-t-yellow-500' },
  { key: 'done', label: '已完成', color: 'border-t-green-500' },
];

const itemTypeColors: Record<string, string> = {
  '需求': 'bg-blue-100 text-blue-600',
  'requirement': 'bg-blue-100 text-blue-600',
  'story': 'bg-blue-100 text-blue-600',
  'epic': 'bg-blue-100 text-blue-600',
  '测试': 'bg-orange-100 text-orange-600',
  'task': 'bg-orange-100 text-orange-600',
  'subtask': 'bg-orange-100 text-orange-600',
  '缺陷': 'bg-red-100 text-red-600',
  'bug': 'bg-red-100 text-red-600',
};

function itemStatusClass(status: string) {
  const bucket = itemBucket(status);
  if (bucket === 'done') return 'bg-green-100 text-green-700';
  if (bucket === 'in_progress') return 'bg-blue-100 text-blue-700';
  if (bucket === 'in_review') return 'bg-yellow-100 text-yellow-700';
  return 'bg-gray-100 text-gray-600';
}

function computeProgress(sprint: Sprint) {
  const items = sprint.items || [];
  if (!items.length) return { percent: 0, done: 0, total: 0 };
  const done = items.filter((i) => itemBucket(i.status) === 'done').length;
  return { percent: (done / items.length) * 100, done, total: items.length };
}

type NewSprint = { name: string; start_date: string; end_date: string; goal: string };

const SPRINT_STATUS_LABELS: Record<string, string> = {
  planning: '规划中', active: '进行中', completed: '已完成', cancelled: '已取消',
};

function requestError(error: unknown): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response;
  if (typeof response?.data?.detail === 'string') return response.data.detail;
  if (response?.status === 403) return '没有权限查看或修改此项目的迭代';
  if (response?.status) return `请求失败（HTTP ${response.status}）`;
  return error instanceof Error ? error.message : '网络请求失败';
}

async function fetchProjectSprints(projectId: string): Promise<Sprint[]> {
  const response = await sprintsApi.list(projectId);
  const sprintRows = (response.data || []) as Array<Omit<Sprint, 'items'> & { status: string }>;
  return Promise.all(sprintRows.map(async (row) => {
    const itemResponse = await sprintsApi.listItems(String(row.id));
    const itemRows = (itemResponse.data || []) as Array<{
      id: string;
      work_item_id: string;
      title: string;
      status: string;
      item_type?: string | null;
      assignee_id?: string | null;
      reviewer_id?: string | null;
      work_item_owner_id?: string | null;
      work_item_status?: string | null;
    }>;
    return {
      ...row,
      status: SPRINT_STATUS_LABELS[row.status] || row.status,
      items: itemRows.map((item) => ({
        id: item.id,
        work_item_id: item.work_item_id,
        title: item.title,
        status: item.work_item_status || item.status,
        assignee: item.assignee_id || '',
        assignee_id: item.assignee_id,
        work_item_owner_id: item.work_item_owner_id,
        reviewer_id: item.reviewer_id,
        type: item.item_type || 'task',
      })),
    };
  }));
}

/** 管理迭代与迭代事项，并在应用前预览排期建议。 */
export default function Sprints() {
  const [sprints, setSprints] = useState<Sprint[]>([]);
  const [sprintsLoading, setSprintsLoading] = useState(true);
  const [sprintsError, setSprintsError] = useState('');
  const [teamDataError, setTeamDataError] = useState('');
  const [reviewerError, setReviewerError] = useState('');
  const [createError, setCreateError] = useState('');
  const [creating, setCreating] = useState(false);
  const [reloadSprintsKey, setReloadSprintsKey] = useState(0);
  const [selectedSprint, setSelectedSprint] = useState<Sprint | null>(null);
  const [viewMode, setViewMode] = useState('list');
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newSprint, setNewSprint] = useState<NewSprint>({ name: '', start_date: '', end_date: '', goal: '' });

  // D13: Schedule Suggestion Drawer State
  const [showSuggestionDrawer, setShowSuggestionDrawer] = useState(false);
  const [suggestion, setSuggestion] = useState<ScheduleSuggestion | null>(null);
  const [suggestionLoading, setSuggestionLoading] = useState(false);
  const [adopting, setAdopting] = useState(false);
  const [suggestionError, setSuggestionError] = useState('');
  const [conflictWarning, setConflictWarning] = useState(false);
  const [adoptSuccess, setAdoptSuccess] = useState(false);
  // F5: per-entry selection and executor overrides, keyed by work item id.
  const [selectedItemIds, setSelectedItemIds] = useState<string[]>([]);
  const [assigneeOverrides, setAssigneeOverrides] = useState<Record<string, string>>({});
  const [executorMembers, setExecutorMembers] = useState<ProjectMemberItem[]>([]);
  const [adoptedSuggestionId, setAdoptedSuggestionId] = useState<string | null>(null);

  // T05: Capacity & Reviewer State
  const [capacities, setCapacities] = useState<ExecutorCapacityRecord[]>([]);
  const [projectMembers, setProjectMembers] = useState<ProjectMemberItem[]>([]);
  const [updatingReviewerItemId, setUpdatingReviewerItemId] = useState<string | number | null>(null);
  const [updatingAssigneeItemId, setUpdatingAssigneeItemId] = useState<string | number | null>(null);
  const [assigneeError, setAssigneeError] = useState('');

  const currentProjectId = (localStorage.getItem('selectedProjectId') || undefined) as string | undefined;

  useEffect(() => {
    let active = true;
    setSprintsLoading(true);
    setSprintsError('');
    if (!currentProjectId) {
      setSprints([]);
      setSelectedSprint(null);
      setSprintsError('请先选择一个项目以查看迭代');
      setSprintsLoading(false);
      return () => { active = false; };
    }
    fetchProjectSprints(currentProjectId).then((records) => {
      if (active) {
        setSprints(records);
        setSelectedSprint((current) => current ? records.find((sprint) => String(sprint.id) === String(current.id)) || null : null);
      }
    }).catch((error: unknown) => {
      if (active) {
        setSprints([]);
        setSelectedSprint(null);
        setSprintsError(requestError(error));
      }
    }).finally(() => { if (active) setSprintsLoading(false); });
    return () => { active = false; };
  }, [currentProjectId, reloadSprintsKey]);

  // Load capacities and project members for T05.
  useEffect(() => {
    let active = true;
    setCapacities([]);
    setProjectMembers([]);
    setTeamDataError('');
    if (!currentProjectId) return () => { active = false; };
    const loadTeamData = async () => {
      const results = await Promise.allSettled([
        sprintsApi.listCapacities(currentProjectId),
        teamsApi.listUsers(currentProjectId),
      ]);
      if (!active) return;
      const [capacityResult, membersResult] = results;
      if (capacityResult.status === 'fulfilled') setCapacities(capacityResult.value.data || []);
      else setTeamDataError(`人员容量加载失败：${requestError(capacityResult.reason)}`);
      if (membersResult.status === 'fulfilled') {
        const users = membersResult.value.data as Array<{
          id: string;
          username: string;
          full_name?: string | null;
          user_kind?: string;
          role?: string;
        }>;
        setProjectMembers(users.map((user) => ({
          id: user.id,
          user_id: user.id,
          role: user.role || 'member',
          user: {
            id: user.id,
            username: user.full_name || user.username,
            user_kind: user.user_kind || 'human',
          },
        })));
      } else setTeamDataError((current) => `${current ? `${current}；` : ''}项目成员加载失败：${requestError(membersResult.reason)}`);
    };
    void loadTeamData();
    return () => { active = false; };
  }, [currentProjectId]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    setCreateError('');
    if (!currentProjectId) {
      setCreateError('请先选择项目，再创建迭代');
      return;
    }
    setCreating(true);
    try {
      const res = await sprintsApi.create({
        ...newSprint,
        project_id: currentProjectId,
        start_date: newSprint.start_date || null,
        end_date: newSprint.end_date || null,
      });
      const created = res.data as Sprint;
      setSprints((current) => [...current, { ...created, status: SPRINT_STATUS_LABELS[created.status] || created.status, items: [] }]);
      setShowCreateModal(false);
      setNewSprint({ name: '', start_date: '', end_date: '', goal: '' });
    } catch (error: unknown) {
      setCreateError(requestError(error));
    } finally {
      setCreating(false);
    }
  };

  /*
   * Schedule and adoption use the same persisted sprint list, so refreshing
   * after a successful write always rereads the API and its real item links.
   */
  const refreshSprints = () => setReloadSprintsKey((value) => value + 1);

  const activeSprint = selectedSprint || sprints.find((s) => s.status === '进行中') || sprints[0];

  // F5: executor candidates come from the project member list (teamsApi.listMembers).
  useEffect(() => {
    let active = true;
    if (!currentProjectId) { setExecutorMembers([]); return () => { active = false; }; }
    teamsApi.listMembers(currentProjectId).then((response) => {
      if (!active) return;
      const rows = (response.data || []) as Array<{
        id?: string;
        user_id: string;
        role?: string;
        username?: string | null;
        full_name?: string | null;
        user_kind?: string;
      }>;
      setExecutorMembers(rows.map((row) => ({
        id: row.id || row.user_id,
        user_id: row.user_id,
        role: row.role || 'member',
        user: {
          id: row.user_id,
          username: row.full_name || row.username || row.user_id,
          user_kind: row.user_kind || 'human',
        },
      })));
    }).catch(() => { if (active) setExecutorMembers([]); });
    return () => { active = false; };
  }, [currentProjectId]);

  const handleOpenSuggestions = async () => {
    setShowSuggestionDrawer(true);
    setSuggestionError('');
    setConflictWarning(false);
    setAdoptSuccess(false);
    setAdoptedSuggestionId(null);
    setSelectedItemIds([]);
    setAssigneeOverrides({});

    if (!activeSprint) {
      setSuggestionError(currentProjectId ? '当前项目还没有迭代，请先创建迭代' : '请先选择一个项目');
      return;
    }

    if (!suggestion && activeSprint && currentProjectId) {
      setSuggestionLoading(true);
      try {
        const res = await aiApi.suggestSchedule({
          project_id: currentProjectId,
          sprint_id: String(activeSprint.id),
        });
        const sugId = res.data?.suggestion_id;
        const payload = res.data?.suggestion || {};
        setSuggestion({
          id: sugId,
          project_id: currentProjectId,
          sprint_id: String(activeSprint.id),
          suggestion: payload,
        });
        // Design §4.5: every suggested entry starts checked.
        setSelectedItemIds(readSuggestionPlan(payload).assignments.map((entry) => entry.item_id));
        setAssigneeOverrides({});
      } catch (err) {
        setSuggestionError(requestError(err));
      } finally {
        setSuggestionLoading(false);
      }
    }
  };

  // 用户确认后才提交排期建议。
  const handleApplySuggestion = async () => {
    if (!suggestion || !activeSprint) return;
    setAdopting(true);
    setSuggestionError('');
    setConflictWarning(false);
    setAdoptSuccess(false);

    // F5: submit every checked entry (edited or not) with one operation id so
    // the backend can preflight, apply atomically and replay safely.
    const assignments = readSuggestionPlan(suggestion.suggestion).assignments
      .filter((entry) => selectedItemIds.includes(entry.item_id))
      .map((entry) => ({
        item_id: entry.item_id,
        assignee_id: assigneeOverrides[entry.item_id] ?? entry.assignee_id ?? null,
        replace_existing: Boolean(assigneeOverrides[entry.item_id]),
      }));
    if (assignments.length === 0) {
      setSuggestionError('请至少选择一条建议进行应用');
      setAdopting(false);
      return;
    }
    try {
      await sprintsApi.applyScheduleSuggestion(String(activeSprint.id), suggestion.id, {
        operation_id: crypto.randomUUID(),
        assignments,
      });
      setAdoptSuccess(true);
      setAdoptedSuggestionId(suggestion.id);
      refreshSprints();
    } catch (err: unknown) {
      const resp = (err as { response?: { status?: number; data?: { detail?: unknown } } }).response;
      if (resp?.status === 409) {
        setConflictWarning(true);
        setSuggestionError('事项已被其他人更新，建议基于旧版本，请重新获取建议');
      } else {
        const detail = resp?.data?.detail;
        // The whole plan rolls back; the user's selection and edits stay.
        setSuggestionError(`整份未生效：${typeof detail === 'string' ? detail : '采纳排期建议失败'}`);
      }
    } finally {
      setAdopting(false);
    }
  };

  const handleRefreshSuggestion = async () => {
    if (!activeSprint || !currentProjectId) return;
    setSuggestionLoading(true);
    setSuggestionError('');
    setConflictWarning(false);
    try {
      const res = await aiApi.suggestSchedule({
        project_id: currentProjectId,
        sprint_id: String(activeSprint.id),
      });
      const payload = res.data?.suggestion || {};
      setSuggestion({
        id: res.data?.suggestion_id,
        project_id: currentProjectId,
        sprint_id: String(activeSprint.id),
        suggestion: payload,
      });
      setSelectedItemIds(readSuggestionPlan(payload).assignments.map((entry) => entry.item_id));
      setAssigneeOverrides({});
      setAdoptSuccess(false);
      setAdoptedSuggestionId(null);
    } catch (err) {
      setSuggestionError(requestError(err));
    } finally {
      setSuggestionLoading(false);
    }
  };

  const handleUpdateReviewer = async (item: SprintItem, reviewerId: string) => {
    if (!activeSprint) return;
    setUpdatingReviewerItemId(item.id);
    setReviewerError('');
    try {
      await sprintsApi.updateItem(String(activeSprint.id), String(item.id), {
        reviewer_id: reviewerId || null,
      });
      // Update local item
      const reviewerObj = projectMembers.find((m) => m.user_id === reviewerId || m.user?.id === reviewerId);
      const reviewerName = reviewerObj?.user?.username || '未指定';
      setSprints((currSprints) =>
        currSprints.map((s) =>
          s.id === activeSprint.id
            ? {
                ...s,
                items: (s.items || []).map((i) =>
                  i.id === item.id ? { ...i, reviewer_id: reviewerId, reviewer: reviewerName } : i
                ),
              }
            : s
        )
      );
    } catch (error: unknown) {
      setReviewerError(`更新评审人失败：${requestError(error)}`);
    } finally {
      setUpdatingReviewerItemId(null);
    }
  };

  const handleUpdateAssignee = async (item: SprintItem, assigneeId: string) => {
    if (!activeSprint) return;
    setUpdatingAssigneeItemId(item.id);
    setAssigneeError('');
    try {
      await sprintsApi.updateItem(String(activeSprint.id), String(item.id), {
        assignee_id: assigneeId || null,
      });
      const assignee = projectMembers.find((member) => member.user_id === assigneeId);
      const assigneeName = assignee?.user?.username || '';
      setSprints((current) => current.map((sprint) =>
        sprint.id === activeSprint.id
          ? {
              ...sprint,
              items: (sprint.items || []).map((row) => row.id === item.id
                ? { ...row, assignee_id: assigneeId || null, assignee: assigneeName }
                : row),
            }
          : sprint,
      ));
    } catch (error: unknown) {
      setAssigneeError(`更新执行者失败：${requestError(error)}`);
    } finally {
      setUpdatingAssigneeItemId(null);
    }
  };

  // Only human members can be reviewers (T02/T05)
  const humanReviewerCandidates = projectMembers.filter(
    (m) => m.user?.user_kind !== 'agent'
  );

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-xl font-bold text-gray-800">迭代管理</h1>
          <p className="text-sm text-gray-500 mt-1">管理项目迭代和工作项</p>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={handleOpenSuggestions}
            className="flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-sm font-medium text-indigo-700 hover:bg-indigo-100 transition-colors"
          >
            <Sparkles className="w-4 h-4 text-indigo-600" />
            AI 排期建议
          </button>
          <div className="flex bg-gray-100 rounded-lg p-0.5">
            <button
              onClick={() => setViewMode('list')}
              className={`px-3 py-1.5 text-sm rounded-md transition-colors ${
                viewMode === 'list' ? 'bg-white shadow-sm text-gray-800' : 'text-gray-500'
              }`}
            >
              列表
            </button>
            <button
              onClick={() => setViewMode('board')}
              className={`px-3 py-1.5 text-sm rounded-md transition-colors ${
                viewMode === 'board' ? 'bg-white shadow-sm text-gray-800' : 'text-gray-500'
              }`}
            >
              看板
            </button>
          </div>
          <button
            onClick={() => setShowCreateModal(true)}
            className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium"
          >
            <Plus className="w-4 h-4" />
            新建迭代
          </button>
        </div>
      </div>

      {/* T05: Capacity overview bar */}
      <CapacityOverviewBar capacities={capacities} />
      {teamDataError && <p role="alert" className="mb-4 text-sm text-red-600">{teamDataError}</p>}
      {assigneeError && <p role="alert" className="mb-4 text-sm text-red-600">{assigneeError}</p>}
      {reviewerError && <p role="alert" className="mb-4 text-sm text-red-600">{reviewerError}</p>}

      {sprintsLoading ? (
        <p role="status" className="rounded-xl border border-gray-100 bg-white p-8 text-center text-sm text-gray-500">正在加载迭代…</p>
      ) : sprintsError ? (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-5 text-sm text-red-700">
          <p>{sprintsError}</p>
          {currentProjectId && <button type="button" onClick={refreshSprints} className="mt-2 font-medium underline">重试</button>}
        </div>
      ) : sprints.length === 0 ? (
        <div className="rounded-xl border border-gray-100 bg-white p-8 text-center text-sm text-gray-500">
          <p>该项目暂无迭代</p>
          {currentProjectId && <button type="button" onClick={() => setShowCreateModal(true)} className="mt-3 font-medium text-indigo-600 hover:underline">创建第一个迭代</button>}
        </div>
      ) : viewMode === 'list' ? (
        <div className="space-y-4">
          {sprints.map((sprint) => (
            <SprintListItem
              key={sprint.id}
              sprint={sprint}
              isSelected={selectedSprint?.id === sprint.id}
              onSelect={() => setSelectedSprint(sprint)}
              humanReviewers={humanReviewerCandidates}
              executors={projectMembers}
              onUpdateAssignee={handleUpdateAssignee}
              updatingAssigneeItemId={updatingAssigneeItemId}
              onUpdateReviewer={handleUpdateReviewer}
              updatingReviewerItemId={updatingReviewerItemId}
            />
          ))}
        </div>
      ) : (
        <BoardView sprints={sprints} activeSprint={activeSprint} setSelectedSprint={setSelectedSprint} executors={projectMembers} />
      )}

      {showCreateModal && (
        <CreateSprintModal
          newSprint={newSprint}
          setNewSprint={setNewSprint}
          error={createError}
          creating={creating}
          onClose={() => setShowCreateModal(false)}
          onSubmit={handleCreate}
        />
      )}

      {/* D13: Schedule Suggestion Drawer */}
      {showSuggestionDrawer && (
        <ScheduleSuggestionDrawer
          sprintName={activeSprint?.name || '当前迭代'}
          sprintId={activeSprint ? String(activeSprint.id) : null}
          suggestion={suggestion}
          loading={suggestionLoading}
          adopting={adopting}
          error={suggestionError}
          conflictWarning={conflictWarning}
          adoptSuccess={adoptSuccess}
          selectedItemIds={selectedItemIds}
          assigneeOverrides={assigneeOverrides}
          executors={executorMembers}
          adoptedSuggestionId={adoptedSuggestionId}
          onToggleItem={(itemId, checked) => setSelectedItemIds((current) => checked ? [...current, itemId] : current.filter((id) => id !== itemId))}
          onChangeAssignee={(itemId, assigneeId) => setAssigneeOverrides((current) => ({ ...current, [itemId]: assigneeId }))}
          onFeedback={(suggestionId, value) => sprintsApi.scheduleAdoptionFeedback(String(activeSprint?.id), suggestionId, value)}
          onClose={() => setShowSuggestionDrawer(false)}
          onApply={handleApplySuggestion}
          onRefresh={handleRefreshSuggestion}
        />
      )}
    </div>
  );
}

function CapacityOverviewBar({ capacities }: { capacities: ExecutorCapacityRecord[] }) {
  if (capacities.length === 0) return null;

  const humanCaps = capacities.filter((c) => c.capacity_kind === 'human');
  const agentCaps = capacities.filter((c) => c.capacity_kind === 'agent');

  const knownHumanHours = humanCaps.reduce((sum, c) => (
    c.available_hours_per_day != null && c.capacity_share != null
      ? sum + c.available_hours_per_day * c.capacity_share
      : sum
  ), 0);
  const unknownHumanCapacityCount = humanCaps.filter(
    (c) => c.available_hours_per_day == null || c.capacity_share == null,
  ).length;
  const totalReviewSlots = humanCaps.reduce((sum, c) => sum + (c.max_review_slots || 0), 0);
  const totalAgentConcurrency = agentCaps.reduce((sum, c) => sum + (c.max_concurrency || 0), 0);
  const totalTokenBudget = agentCaps.reduce((sum, c) => sum + (c.token_budget || 0), 0);

  return (
    <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4" data-testid="capacity-overview-bar">
      <div className="rounded-xl border border-blue-100 bg-blue-50/60 p-4">
        <div className="flex items-center justify-between text-xs text-blue-700">
          <span className="flex items-center gap-1 font-medium"><User className="h-3.5 w-3.5" /> 项目人类可用工时</span>
          <Gauge className="h-3.5 w-3.5" />
        </div>
        <div className="mt-2 text-lg font-bold text-blue-900">
          {humanCaps.length === 0 ? '未知' : `${Number(knownHumanHours.toFixed(2))}h`}
          {humanCaps.length > 0 && <span className="text-xs font-normal text-blue-600">/天已知</span>}
        </div>
        <p className="mt-1 text-[11px] text-blue-600">
          {humanCaps.length === 0
            ? '尚未配置人类容量'
            : unknownHumanCapacityCount > 0
              ? `${unknownHumanCapacityCount} 人份额或工时未知`
              : `已配置 ${humanCaps.length} 名人类成员`}
        </p>
      </div>

      <div className="rounded-xl border border-indigo-100 bg-indigo-50/60 p-4">
        <div className="flex items-center justify-between text-xs text-indigo-700">
          <span className="flex items-center gap-1 font-medium"><ShieldCheck className="h-3.5 w-3.5" /> 评审可用槽位</span>
          <ShieldCheck className="h-3.5 w-3.5" />
        </div>
        <div className="mt-2 text-lg font-bold text-indigo-900">{totalReviewSlots} <span className="text-xs font-normal text-indigo-600">slots</span></div>
        <p className="mt-1 text-[11px] text-indigo-600">独立评审人最大并行评审容量</p>
      </div>

      <div className="rounded-xl border border-purple-100 bg-purple-50/60 p-4">
        <div className="flex items-center justify-between text-xs text-purple-700">
          <span className="flex items-center gap-1 font-medium"><Cpu className="h-3.5 w-3.5" /> Agent 并发上限</span>
          <Cpu className="h-3.5 w-3.5" />
        </div>
        <div className="mt-2 text-lg font-bold text-purple-900">{totalAgentConcurrency} <span className="text-xs font-normal text-purple-600">concurrency</span></div>
        <p className="mt-1 text-[11px] text-purple-600">已配置 {agentCaps.length} 款编码 Agent</p>
      </div>

      <div className="rounded-xl border border-cyan-100 bg-cyan-50/60 p-4">
        <div className="flex items-center justify-between text-xs text-cyan-700">
          <span className="flex items-center gap-1 font-medium"><Sparkles className="h-3.5 w-3.5" /> Agent Token 预算</span>
          <Sparkles className="h-3.5 w-3.5" />
        </div>
        <div className="mt-2 text-lg font-bold text-cyan-900">{(totalTokenBudget / 1000).toFixed(0)}k <span className="text-xs font-normal text-cyan-600">tokens</span></div>
        <p className="mt-1 text-[11px] text-cyan-600">防失控总配额保护</p>
      </div>
    </div>
  );
}

/** 预览排期建议，待用户确认后提交应用。 */
function ScheduleSuggestionDrawer({
  sprintName,
  sprintId,
  suggestion,
  loading,
  adopting,
  error,
  conflictWarning,
  adoptSuccess,
  selectedItemIds,
  assigneeOverrides,
  executors,
  adoptedSuggestionId,
  onToggleItem,
  onChangeAssignee,
  onFeedback,
  onClose,
  onApply,
  onRefresh,
}: {
  sprintName: string;
  sprintId: string | null;
  suggestion: ScheduleSuggestion | null;
  loading: boolean;
  adopting: boolean;
  error: string;
  conflictWarning: boolean;
  adoptSuccess: boolean;
  selectedItemIds: string[];
  assigneeOverrides: Record<string, string>;
  executors: ProjectMemberItem[];
  adoptedSuggestionId: string | null;
  onToggleItem: (itemId: string, checked: boolean) => void;
  onChangeAssignee: (itemId: string, assigneeId: string) => void;
  onFeedback: (suggestionId: string, value: { usefulness: 'useful' | 'not_useful'; reason: string | null }) => Promise<unknown>;
  onClose: () => void;
  onApply: () => void;
  onRefresh: () => void;
}) {
  const { assignments, candidate_versions: versions, risks, warnings } = readSuggestionPlan(suggestion?.suggestion);

  const renderSuggestionActions = () => (
    <div className="border-t border-gray-100 bg-gray-50 px-6 py-4 flex items-center justify-between">
      <button
        onClick={onClose}
        className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50"
      >
        取消
      </button>
      <button
        onClick={onApply}
        disabled={loading || adopting || selectedItemIds.length === 0 || conflictWarning || adoptSuccess}
        className="flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
      >
        {adopting ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}
        原子采纳排期
      </button>
    </div>
  );

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40" data-testid="schedule-suggestion-drawer">
      <div className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-gray-100 px-6 py-4">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
              <Bot className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-gray-900">AI 排期建议</h2>
              <p className="text-xs text-gray-500">目标迭代：{sprintName}</p>
            </div>
          </div>
          <button onClick={onClose} className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-6 space-y-5">
          {loading ? (
            <div className="flex min-h-[300px] flex-col items-center justify-center gap-3">
              <Loader2 className="h-8 w-8 animate-spin text-indigo-600" />
              <p className="text-sm text-gray-500">正在生成基于事项版本与人机团队的排期方案...</p>
            </div>
          ) : (
            <>
              {error && (
                <div className={`rounded-xl p-4 text-sm ${conflictWarning ? 'bg-amber-50 text-amber-900 border border-amber-200' : 'bg-red-50 text-red-700'}`}>
                  <div className="flex items-start gap-2.5">
                    <AlertTriangle className={`h-5 w-5 shrink-0 ${conflictWarning ? 'text-amber-600' : 'text-red-500'}`} />
                    <div className="flex-1">
                      <div className="font-medium">{conflictWarning ? '事项版本冲突' : '处理失败'}</div>
                      <p className="mt-1 text-xs">{error}</p>
                      {conflictWarning && (
                        <button
                          onClick={onRefresh}
                          className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-700"
                        >
                          <RefreshCw className="h-3.5 w-3.5" />
                          刷新并重新获取建议
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {adoptSuccess && (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800" data-testid="adopt-success-banner">
                  <div className="flex items-center gap-2 font-medium">
                    <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                    排期方案已成功原子采纳并生效！
                  </div>
                  <p className="mt-1 text-xs text-emerald-700">相关迭代条目已写入，事项负责人不受指派影响。</p>
                </div>
              )}

              {adoptSuccess && adoptedSuggestionId && sprintId && (
                <AdoptionFeedbackPrompt onSubmit={async (value) => { await onFeedback(adoptedSuggestionId, value); }} />
              )}

              {risks.length > 0 && (
                <div className="rounded-xl border border-gray-100 bg-gray-50 p-4">
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-gray-500">排期风险与负载提示</h4>
                  <ul className="mt-2 space-y-1 text-xs text-gray-600">
                    {risks.map((risk, idx) => (
                      <li key={idx} className="flex items-start gap-1.5">
                        <span className="text-amber-500">•</span>
                        <span>{risk}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {warnings.length > 0 && <div className="rounded-xl border border-amber-200 bg-amber-50 p-4" data-testid="schedule-planning-warnings">
                <h4 className="text-xs font-semibold text-amber-900">容量与依赖核对</h4>
                <ul className="mt-2 space-y-1 text-xs text-amber-800">
                  {warnings.map((warning, idx) => <li key={idx}>• {warning}</li>)}
                </ul>
              </div>}

              <div>
                <div className="mb-3 flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-gray-800">
                    建议排期条目 ({selectedItemIds.length}/{assignments.length})
                  </h3>
                  <button
                    onClick={onRefresh}
                    disabled={loading || adopting}
                    className="flex items-center gap-1 text-xs text-indigo-600 hover:text-indigo-800 disabled:opacity-50"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    重新生成
                  </button>
                </div>

                {assignments.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-gray-200 p-8 text-center text-sm text-gray-400">
                    暂无可建议排期的事项
                  </div>
                ) : (
                  <div className="space-y-3">
                    {assignments.map((item, idx) => {
                      const rev = versions[item.item_id];
                      const effectiveAssignee = assigneeOverrides[item.item_id] ?? item.assignee_id ?? '';
                      const effectiveMember = executors.find((member) => member.user_id === effectiveAssignee || member.user?.id === effectiveAssignee);
                      const effectiveKind = effectiveMember?.user?.user_kind || item.assignee_kind;
                      const isAgent = effectiveKind === 'agent';
                      return (
                        <div
                          key={item.item_id || idx}
                          className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm"
                          data-testid={`suggested-item-${item.item_id}`}
                        >
                          <div className="flex items-start justify-between gap-3">
                            <div className="flex-1">
                              <div className="flex items-center gap-2">
                                <input
                                  type="checkbox"
                                  aria-label={`选择建议 ${item.title}`}
                                  checked={selectedItemIds.includes(item.item_id)}
                                  disabled={adopting || adoptSuccess}
                                  onChange={(event) => onToggleItem(item.item_id, event.target.checked)}
                                />
                                <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[11px] font-medium text-indigo-700">
                                  {item.item_type || 'task'}
                                </span>
                                {rev !== undefined && (
                                  <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[10px] text-gray-500">
                                    v{rev}
                                  </span>
                                )}
                              </div>
                          <h4 className="mt-1 text-sm font-medium text-gray-900">{item.title}</h4>
                              {item.story_points !== null && item.story_points !== undefined && <p className="mt-1 text-xs text-gray-500">{item.story_points} 故事点</p>}
                            </div>

                            <div className="flex shrink-0 items-center gap-1.5">
                              {isAgent ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-purple-50 px-2.5 py-1 text-xs font-medium text-purple-700 border border-purple-200">
                                  <Cpu className="h-3 w-3" /> Agent
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2.5 py-1 text-xs font-medium text-blue-700 border border-blue-200">
                                  <User className="h-3 w-3" /> Human
                                </span>
                              )}
                              <span className="text-xs font-medium text-gray-700">
                                {effectiveMember?.user?.username || item.assignee_name || (effectiveAssignee ? '已指定' : '未分配')}
                              </span>
                            </div>
                          </div>

                          <label className="mt-2 block text-xs text-gray-500">
                            执行者
                            <select
                              aria-label={`执行者建议 ${item.title}`}
                              value={effectiveAssignee}
                              disabled={adopting || adoptSuccess}
                              onChange={(event) => onChangeAssignee(item.item_id, event.target.value)}
                              className="mt-1 w-full rounded border border-gray-300 px-2 py-1 text-sm text-gray-800 disabled:opacity-50 dark:bg-gray-700"
                            >
                              <option value="">未分配</option>
                              {executors.map((member) => (
                                <option key={member.user_id} value={member.user_id}>
                                  {member.user?.username || member.user_id}{member.user?.user_kind === 'agent' ? '（Agent）' : ''}
                                </option>
                              ))}
                            </select>
                          </label>

                          {item.reason && (
                            <p className="mt-2 text-xs text-gray-500">{item.reason}</p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </>
          )}
        </div>

        {renderSuggestionActions()}
      </div>
    </div>
  );
}

function SprintListItem({
  sprint,
  isSelected,
  onSelect,
  humanReviewers,
  executors,
  onUpdateAssignee,
  updatingAssigneeItemId,
  onUpdateReviewer,
  updatingReviewerItemId,
}: {
  sprint: Sprint;
  isSelected: boolean;
  onSelect: () => void;
  humanReviewers: ProjectMemberItem[];
  executors: ProjectMemberItem[];
  onUpdateAssignee: (item: SprintItem, assigneeId: string) => void;
  updatingAssigneeItemId: string | number | null;
  onUpdateReviewer: (item: SprintItem, reviewerId: string) => void;
  updatingReviewerItemId: string | number | null;
}) {
  const progress = computeProgress(sprint);
  return (
    <div
      onClick={onSelect}
      className={`bg-white rounded-xl shadow-sm border cursor-pointer transition-all hover:shadow-md ${
        isSelected ? 'border-indigo-300 ring-2 ring-indigo-100' : 'border-gray-100'
      }`}
    >
      <div className="p-5">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-3">
            <Zap className="w-5 h-5 text-indigo-500" />
            <h3 className="font-semibold text-gray-800">{sprint.name}</h3>
            <span className={`text-xs px-2 py-0.5 rounded-full border ${sprintStatusColors[sprint.status] || 'bg-gray-100 text-gray-600'}`}>
              {sprint.status}
            </span>
          </div>
          <div className="flex items-center gap-1 text-xs text-gray-400">
            <Calendar className="w-3 h-3" />
            {sprint.start_date} ~ {sprint.end_date}
          </div>
        </div>

        <div className="flex items-center gap-2 mb-3">
          <Target className="w-4 h-4 text-gray-400" />
          <p className="text-xs text-gray-500 line-clamp-1">{sprint.goal || '暂无目标'}</p>
        </div>

        <div className="flex items-center gap-3">
          <div className="flex-1 bg-gray-100 rounded-full h-1.5 overflow-hidden">
            <div className="bg-indigo-500 h-full rounded-full transition-all" style={{ width: `${progress.percent}%` }} />
          </div>
          <span className="text-xs text-gray-400">{progress.done}/{progress.total}</span>
        </div>
      </div>

      {isSelected && sprint.items?.length > 0 && (
        <div className="border-t border-gray-100 p-5">
          <h4 className="text-sm font-medium text-gray-700 mb-3">工作项与独立评审人配置 (T05)</h4>
          <div className="space-y-2">
            {sprint.items.map((item) => (
              <SprintItemRow
                key={item.id}
                item={item}
                humanReviewers={humanReviewers}
                executors={executors}
                onUpdateAssignee={onUpdateAssignee}
                isAssigneeUpdating={updatingAssigneeItemId === item.id}
                onUpdateReviewer={onUpdateReviewer}
                isUpdating={updatingReviewerItemId === item.id}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function SprintItemRow({
  item,
  humanReviewers,
  executors,
  onUpdateAssignee,
  isAssigneeUpdating,
  onUpdateReviewer,
  isUpdating,
}: {
  item: SprintItem;
  humanReviewers: ProjectMemberItem[];
  executors: ProjectMemberItem[];
  onUpdateAssignee: (item: SprintItem, assigneeId: string) => void;
  isAssigneeUpdating: boolean;
  onUpdateReviewer: (item: SprintItem, reviewerId: string) => void;
  isUpdating: boolean;
}) {
  return (
    <div className="flex items-center justify-between p-3 bg-gray-50 rounded-lg">
      <div className="flex items-center gap-3 flex-1">
        <span className={`text-xs px-1.5 py-0.5 rounded ${itemTypeColors[item.type] || 'bg-gray-100 text-gray-600'}`}>{item.type}</span>
        <span className="text-sm text-gray-800">{item.title}</span>
      </div>

      <div className="flex items-center gap-4">
        {/* Executor */}
        <div className="flex items-center gap-1.5 text-xs text-gray-600" onClick={(e) => e.stopPropagation()}>
          <span className="text-gray-400">执行者:</span>
          {executors.length > 0 ? (
            <select
              value={item.assignee_id || ''}
              onChange={(e) => onUpdateAssignee(item, e.target.value)}
              disabled={isAssigneeUpdating}
              className="rounded border border-gray-200 bg-white px-2 py-1 text-xs outline-none focus:border-indigo-500"
              aria-label={`执行者-${item.id}`}
            >
              <option value="">
                {item.work_item_owner_id
                  ? `跟随事项负责人（${executors.find((member) => member.user_id === item.work_item_owner_id)?.user?.username || '已配置'}）`
                  : '未配置事项负责人'}
              </option>
              {executors.map((member) => (
                <option key={member.user_id} value={member.user_id}>
                  {member.user?.username || member.user_id}{member.user?.user_kind === 'agent' ? '（Agent）' : ''}
                </option>
              ))}
            </select>
          ) : (
            <span className="font-medium text-gray-700">{item.assignee || '跟随事项负责人'}</span>
          )}
        </div>

        {/* Independent Reviewer Selection (T05) */}
        <div className="flex items-center gap-1.5 text-xs" onClick={(e) => e.stopPropagation()}>
          <span className="text-gray-400">评审人:</span>
          {humanReviewers.length > 0 ? (
            <select
              value={item.reviewer_id || ''}
              onChange={(e) => onUpdateReviewer(item, e.target.value)}
              disabled={isUpdating}
              className="rounded border border-gray-200 bg-white px-2 py-1 text-xs outline-none focus:border-indigo-500"
              aria-label={`评审人-${item.id}`}
            >
              <option value="">未指定</option>
              {humanReviewers.map((m) => (
                <option key={m.user_id || m.user?.id} value={m.user_id || m.user?.id}>
                  {m.user?.username || m.user_id}
                </option>
              ))}
            </select>
          ) : (
            <span className="text-gray-500">{item.reviewer || '未指定'}</span>
          )}
        </div>

        <span className={`text-xs px-2 py-0.5 rounded-full ${itemStatusClass(item.status)}`}>{bucketLabel(item.status)}</span>
      </div>
    </div>
  );
}

function BoardView({ sprints, activeSprint, setSelectedSprint, executors }: {
  sprints: Sprint[];
  activeSprint?: Sprint;
  setSelectedSprint: Dispatch<SetStateAction<Sprint | null>>;
  executors: ProjectMemberItem[];
}) {
  return (
    <div>
      <div className="flex items-center gap-3 mb-4">
        <span className="text-sm font-medium text-gray-600">当前迭代:</span>
        <select
          value={activeSprint?.id || ''}
          onChange={(e) => setSelectedSprint(sprints.find((s) => String(s.id) === e.target.value) || null)}
          className="px-3 py-1.5 border border-gray-200 rounded-lg text-sm outline-none"
        >
          {sprints.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
      </div>

      <div className="grid grid-cols-4 gap-4">
        {boardColumns.map((col) => {
          const items = activeSprint?.items
            ?.filter((item) => itemBucket(item.status) === col.key)
            .map((item) => {
              const effectiveExecutorId = item.assignee_id || item.work_item_owner_id;
              const executor = executors.find((candidate) => candidate.user_id === effectiveExecutorId);
              return {
                ...item,
                assignee: executor?.user?.username || (effectiveExecutorId ? '已指定成员' : '未分配'),
              };
            }) || [];
          return <BoardColumn key={col.key} col={col} items={items} />;
        })}
      </div>
    </div>
  );
}

function BoardColumn({ col, items }: { col: { key: string; label: string; color: string }; items: SprintItem[] }) {
  return (
    <div className={`bg-gray-50 rounded-xl p-3 border-t-4 ${col.color}`}>
      <div className="flex items-center justify-between mb-3">
        <h4 className="text-sm font-semibold text-gray-700">{col.label}</h4>
        <span className="text-xs bg-white text-gray-400 px-2 py-0.5 rounded-full">{items.length}</span>
      </div>
      <div className="space-y-2 min-h-[200px]">
        {items.map((item) => (
          <BoardItemCard key={item.id} item={item} />
        ))}
      </div>
    </div>
  );
}

function BoardItemCard({ item }: { item: SprintItem }) {
  return (
    <div className="bg-white rounded-lg p-3 shadow-sm border border-gray-100 hover:shadow-md transition-shadow cursor-pointer">
      <div className="flex items-center gap-2 mb-2">
        <span className={`text-xs px-1.5 py-0.5 rounded ${itemTypeColors[item.type] || 'bg-gray-100 text-gray-600'}`}>{item.type}</span>
      </div>
      <p className="text-sm text-gray-800 mb-2">{item.title}</p>
      <div className="flex items-center justify-between">
        <span className="text-xs text-gray-400">{item.assignee}</span>
        <div className="w-6 h-6 rounded-full bg-indigo-100 flex items-center justify-center">
          <span className="text-xs text-indigo-600">{item.assignee?.[0]}</span>
        </div>
      </div>
    </div>
  );
}

function CreateSprintModal({ newSprint, setNewSprint, error, creating, onClose, onSubmit }: {
  newSprint: NewSprint;
  setNewSprint: Dispatch<SetStateAction<NewSprint>>;
  error: string;
  creating: boolean;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-lg p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-bold text-gray-800">新建迭代</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X className="w-5 h-5" />
          </button>
        </div>
        {error && <p role="alert" className="mb-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">创建失败：{error}</p>}
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label htmlFor="sprint-name" className="block text-sm font-medium text-gray-700 mb-1">迭代名称 *</label>
            <input
              id="sprint-name"
              type="text"
              required
              value={newSprint.name}
              onChange={(e) => setNewSprint({ ...newSprint, name: e.target.value })}
              className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm outline-none focus:border-indigo-500"
              placeholder="例如: Sprint 4 - 性能优化"
            />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">开始日期</label>
              <input
                type="date"
                value={newSprint.start_date}
                onChange={(e) => setNewSprint({ ...newSprint, start_date: e.target.value })}
                className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm outline-none focus:border-indigo-500"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">结束日期</label>
              <input
                type="date"
                value={newSprint.end_date}
                onChange={(e) => setNewSprint({ ...newSprint, end_date: e.target.value })}
                className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm outline-none focus:border-indigo-500"
              />
            </div>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">迭代目标</label>
            <textarea
              value={newSprint.goal}
              onChange={(e) => setNewSprint({ ...newSprint, goal: e.target.value })}
              rows={3}
              className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm outline-none focus:border-indigo-500 resize-none"
              placeholder="简述本次迭代的主要目标..."
            />
          </div>
          <div className="flex justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 border border-gray-200 rounded-lg text-sm text-gray-600 hover:bg-gray-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={creating}
              className="px-4 py-2 bg-indigo-600 text-white rounded-lg text-sm hover:bg-indigo-700"
            >
              {creating ? '正在创建…' : '创建'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
