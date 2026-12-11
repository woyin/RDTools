import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { GitPullRequestArrow, Plus, ShieldCheck, ToggleLeft, ToggleRight } from 'lucide-react';
import { kanbanApi, projectsApi, workflowsApi } from '../api/client';
import WorkflowGraph from '../components/WorkflowGraph';

type Project = { id: string; name: string; key?: string };
type WorkflowStatus = {
  id: string;
  project_id: string;
  key: string;
  name: string;
  category: 'todo' | 'in_progress' | 'done';
  position: number;
  is_system: boolean;
  is_active: boolean;
};
type WorkflowTransition = {
  id: string;
  project_id: string;
  entity_type: string;
  name: string;
  from_status: string;
  to_status: string;
  role_required?: string;
  guard_description?: string;
  is_active: boolean;
};
type BoardColumn = {
  id: string;
  name: string;
  status_key: string;
  statuses: string[];
};
type BoardDetail = { id: string; name: string; columns: BoardColumn[] };
type GraphDataShape = { nodes?: never[]; edges?: never[] };

const entityLabels: Record<string, string> = {
  requirement: '需求',
  issue: 'Issue',
  work_item: '工作项',
  test_run: '测试运行',
  release: '发布',
  approval: '审批',
};
const categoryLabels: Record<WorkflowStatus['category'], string> = {
  todo: '待处理',
  in_progress: '进行中',
  done: '已完成',
};

function errorMessage(error: unknown): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object' && 'message' in detail) {
    return String((detail as { message: unknown }).message);
  }
  return '请求失败，请检查权限或稍后重试';
}

type BoardMappingSectionProps = {
  board: BoardDetail | null;
  loading: boolean;
  statuses: WorkflowStatus[];
  savingColumnId: string | null;
  onToggle: (column: BoardColumn, statusKey: string) => void;
};

/** The kanban column mapping of the selected project. Its loading and empty
 * states never keep the rows of a previously selected project on screen. */
function BoardMappingSection({ board, loading, statuses, savingColumnId, onToggle }: BoardMappingSectionProps) {
  return (
    <section className="rounded-lg border border-gray-100 bg-white shadow-sm">
      <div className="border-b border-gray-100 p-4">
        <h2 className="font-semibold text-gray-800">看板列映射</h2>
        <p className="mt-1 text-sm text-gray-500">新建状态默认不映射。可把它加入一列；未映射事项仍会在看板单独显示。</p>
      </div>
      {!board && loading && <div className="p-4 text-sm text-gray-500">看板加载中...</div>}
      {!board && !loading && <div className="p-4 text-sm text-gray-500">项目尚无可配置的看板。</div>}
      {board && <div className="space-y-4 p-4">
        <p className="text-sm font-medium text-gray-700">{board.name} · 映射预览会即时更新</p>
        <div className="grid gap-3 md:grid-cols-2">
          {board.columns.map((column) => (
            <div key={column.id} data-testid={`workflow-board-column-${column.id}`} className="rounded border border-gray-200 p-3">
              <h3 className="font-medium text-gray-800">{column.name}</h3>
              <div className="mt-2 space-y-2">
                {statuses.map((status) => (
                  <label key={status.key} className="flex items-center gap-2 text-sm text-gray-700">
                    <input
                      type="checkbox"
                      aria-label={`映射 ${status.name} 到 ${column.name}`}
                      checked={column.statuses.includes(status.key)}
                      disabled={savingColumnId === column.id}
                      onChange={() => onToggle(column, status.key)}
                    />
                    {status.name}
                  </label>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>}
    </section>
  );
}

/** 按项目编辑工作流，并通过显式提交保存修改。 */
export default function Workflows() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [entityType, setEntityType] = useState('work_item');
  const [transitions, setTransitions] = useState<WorkflowTransition[]>([]);
  const [statuses, setStatuses] = useState<WorkflowStatus[]>([]);
  const [graph, setGraph] = useState<GraphDataShape | null>(null);
  const [board, setBoard] = useState<BoardDetail | null>(null);
  const [boardLoading, setBoardLoading] = useState(true);
  const [loadingProjects, setLoadingProjects] = useState(true);
  const [loadingTemplate, setLoadingTemplate] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [statusDraft, setStatusDraft] = useState({ key: '', name: '', category: 'todo' as WorkflowStatus['category'] });
  const [ruleDraft, setRuleDraft] = useState({ name: '', from_status: '', to_status: '', guard_description: '' });
  const [savingStatus, setSavingStatus] = useState(false);
  const [savingRule, setSavingRule] = useState(false);
  const [savingBoardColumn, setSavingBoardColumn] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    projectsApi.list()
      .then((res) => {
        if (!active) return;
        const rows = (res.data ?? []) as Project[];
        setProjects(rows);
        setSelectedProjectId((current) => current ?? rows[0]?.id ?? null);
      })
      .catch((reason: unknown) => {
        if (active) setError(`项目列表加载失败：${errorMessage(reason)}`);
      })
      .finally(() => { if (active) setLoadingProjects(false); });
    return () => { active = false; };
  }, []);

  const reloadStatuses = useCallback(async () => {
    if (!selectedProjectId) return;
    const res = await workflowsApi.listStatuses(selectedProjectId);
    setStatuses((res.data ?? []) as WorkflowStatus[]);
  }, [selectedProjectId]);

  const reloadTransitions = useCallback(async () => {
    if (!selectedProjectId) return;
    const res = await workflowsApi.list({ project_id: selectedProjectId });
    setTransitions((res.data ?? []) as WorkflowTransition[]);
  }, [selectedProjectId]);

  const reloadBoard = useCallback(async () => {
    if (!selectedProjectId) return;
    const list = await kanbanApi.listBoards(selectedProjectId);
    const first = (list.data ?? [])[0] as { id: string } | undefined;
    setBoard(first ? (await kanbanApi.getBoard(first.id)).data as BoardDetail : null);
  }, [selectedProjectId]);

  useEffect(() => {
    if (!selectedProjectId) {
      setStatuses([]);
      setTransitions([]);
      setGraph(null);
      setBoard(null);
      setBoardLoading(false);
      return;
    }
    let active = true;
    setError(null);
    // Another project was selected: drop its rows at once. Until the new project
    // has loaded, nothing of the previous one may be shown or saved.
    setStatuses([]);
    setTransitions([]);
    setGraph(null);
    setBoard(null);
    setBoardLoading(true);
    Promise.all([
      workflowsApi.listStatuses(selectedProjectId),
      workflowsApi.list({ project_id: selectedProjectId }),
      kanbanApi.listBoards(selectedProjectId),
    ]).then(async ([statusRes, transitionRes, boardRes]) => {
      if (!active) return;
      setStatuses((statusRes.data ?? []) as WorkflowStatus[]);
      setTransitions((transitionRes.data ?? []) as WorkflowTransition[]);
      const first = (boardRes.data ?? [])[0] as { id: string } | undefined;
      if (first) {
        const detail = await kanbanApi.getBoard(first.id);
        if (active) setBoard(detail.data as BoardDetail);
      } else {
        setBoard(null);
      }
    }).catch((reason: unknown) => {
      if (active) setError(`工作流配置加载失败：${errorMessage(reason)}`);
    }).finally(() => {
      if (active) setBoardLoading(false);
    });
    return () => { active = false; };
  }, [selectedProjectId]);

  useEffect(() => {
    if (!selectedProjectId) return;
    let active = true;
    workflowsApi.graph({ project_id: selectedProjectId, entity_type: entityType })
      .then((res) => { if (active) setGraph(res.data); })
      .catch(() => { if (active) setGraph(null); });
    return () => { active = false; };
  }, [selectedProjectId, entityType, transitions]);

  const filtered = useMemo(
    () => transitions.filter((transition) => transition.entity_type === entityType),
    [entityType, transitions],
  );
  const workItemStatuses = useMemo(
    () => statuses.filter((status) => status.is_active),
    [statuses],
  );
  const counts = useMemo(() => ({
    total: transitions.length,
    active: transitions.filter((transition) => transition.is_active).length,
    guarded: transitions.filter((transition) => transition.guard_description).length,
  }), [transitions]);

  const handleTemplate = async () => {
    if (!selectedProjectId) return;
    setLoadingTemplate(true);
    setError(null);
    try {
      await workflowsApi.createFromTemplate({ project_id: selectedProjectId, entity_type: entityType });
      await reloadTransitions();
    } catch (reason) {
      setError(`模板创建失败：${errorMessage(reason)}`);
    } finally {
      setLoadingTemplate(false);
    }
  };

  const createStatus = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedProjectId) return;
    setSavingStatus(true);
    setError(null);
    try {
      await workflowsApi.createStatus({ project_id: selectedProjectId, ...statusDraft, position: 100 });
      setStatusDraft({ key: '', name: '', category: 'todo' });
      await reloadStatuses();
    } catch (reason) {
      setError(`状态创建失败：${errorMessage(reason)}`);
    } finally {
      setSavingStatus(false);
    }
  };

  const updateStatus = async (status: WorkflowStatus, data: { name?: string; position?: number; is_active?: boolean }) => {
    setError(null);
    try {
      await workflowsApi.updateStatus(status.id, data);
      await reloadStatuses();
    } catch (reason) {
      setError(`状态更新失败：${errorMessage(reason)}`);
    }
  };

  const createRule = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedProjectId) return;
    setSavingRule(true);
    setError(null);
    try {
      await workflowsApi.create({
        project_id: selectedProjectId,
        entity_type: 'work_item',
        ...ruleDraft,
        is_active: true,
      });
      setRuleDraft({ name: '', from_status: '', to_status: '', guard_description: '' });
      await reloadTransitions();
    } catch (reason) {
      setError(`流转规则创建失败：${errorMessage(reason)}`);
    } finally {
      setSavingRule(false);
    }
  };

  const toggleActive = async (transition: WorkflowTransition) => {
    setError(null);
    try {
      await workflowsApi.update(transition.id, { is_active: !transition.is_active });
      await reloadTransitions();
    } catch (reason) {
      setError(`规则更新失败：${errorMessage(reason)}`);
    }
  };

  const toggleColumnStatus = async (column: BoardColumn, statusKey: string) => {
    if (!board) return;
    const nextStatuses = column.statuses.includes(statusKey)
      ? column.statuses.filter((key) => key !== statusKey)
      : [...column.statuses, statusKey];
    setSavingBoardColumn(column.id);
    setError(null);
    setBoard({ ...board, columns: board.columns.map((item) => (
      item.id === column.id ? { ...item, statuses: nextStatuses } : item
    )) });
    try {
      await kanbanApi.updateColumn(board.id, column.id, { statuses: nextStatuses });
      await reloadBoard();
    } catch (reason) {
      setError(`看板映射保存失败：${errorMessage(reason)}`);
      await reloadBoard();
    } finally {
      setSavingBoardColumn(null);
    }
  };

  const renderWorkflowHeader = () => (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 className="text-xl font-bold text-gray-800">工作流规则</h1>
        <p className="mt-1 text-sm text-gray-500">管理事项状态、流转规则和看板列映射</p>
      </div>
      <div className="flex items-center gap-3">
        <select
          aria-label="选择项目"
          value={selectedProjectId ?? ''}
          onChange={(event) => setSelectedProjectId(event.target.value || null)}
          className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm"
          disabled={loadingProjects || projects.length === 0}
        >
          {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
        </select>
        <button
          onClick={handleTemplate}
          disabled={loadingTemplate || !selectedProjectId}
          className="flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white disabled:opacity-60"
        >
          <Plus className="h-4 w-4" />{loadingTemplate ? '生成中...' : '使用模板'}
        </button>
      </div>
    </div>
  );

  return (
    <div className="space-y-6">
      {renderWorkflowHeader()}

      {error && <div role="alert" className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
      {!loadingProjects && projects.length === 0 && (
        <div className="rounded border border-gray-200 bg-white p-8 text-center text-sm text-gray-600">
          当前账号没有可配置的项目。创建项目或请项目所有者授予访问权限后再配置工作流。
        </div>
      )}

      {selectedProjectId && (
        <>
          <div className="grid grid-cols-3 gap-4">
            <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
              <div className="flex items-center gap-2 text-sm text-gray-500"><GitPullRequestArrow className="h-4 w-4 text-indigo-500" />流转规则</div>
              <div className="mt-3 text-2xl font-bold text-gray-800">{counts.total}</div>
            </div>
            <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
              <div className="flex items-center gap-2 text-sm text-gray-500"><ToggleRight className="h-4 w-4 text-green-500" />启用中</div>
              <div className="mt-3 text-2xl font-bold text-gray-800">{counts.active}</div>
            </div>
            <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
              <div className="flex items-center gap-2 text-sm text-gray-500"><ShieldCheck className="h-4 w-4 text-amber-500" />带门禁</div>
              <div className="mt-3 text-2xl font-bold text-gray-800">{counts.guarded}</div>
            </div>
          </div>

          <section className="rounded-lg border border-gray-100 bg-white shadow-sm">
            <div className="border-b border-gray-100 p-4">
              <h2 className="font-semibold text-gray-800">工作项状态</h2>
              <p className="mt-1 text-sm text-gray-500">内置状态的 key 和生命周期分类固定；自定义状态可以改名、排序或停用。</p>
            </div>
            <div className="grid gap-6 p-4 lg:grid-cols-[1.5fr_1fr]">
              <div className="space-y-2">
                {statuses.map((status) => (
                  <div key={status.id} className="flex flex-wrap items-center gap-3 rounded border border-gray-100 p-3">
                    <span className="min-w-36 font-medium text-gray-800">{status.name}</span>
                    <code className="text-xs text-gray-500">{status.key}</code>
                    <span className="rounded bg-gray-100 px-2 py-1 text-xs text-gray-600">{categoryLabels[status.category]}</span>
                    {!status.is_active && <span className="text-xs text-red-600">已停用</span>}
                    <div className="ml-auto flex items-center gap-2">
                      <input
                        aria-label={`${status.name}排序`}
                        type="number"
                        min={0}
                        value={status.position}
                        onChange={(event) => {
                          const position = Number(event.target.value);
                          setStatuses((current) => current.map((row) => row.id === status.id ? { ...row, position } : row));
                        }}
                        onBlur={(event) => void updateStatus(status, { position: Number(event.target.value) })}
                        className="w-20 rounded border px-2 py-1 text-sm"
                      />
                      {!status.is_system && (
                        <>
                          <button
                            className="rounded border px-2 py-1 text-sm text-gray-700"
                            onClick={() => {
                              const name = window.prompt('修改状态名称', status.name)?.trim();
                              if (name && name !== status.name) void updateStatus(status, { name });
                            }}
                          >修改名称</button>
                          {status.is_active && (
                            <button className="rounded border px-2 py-1 text-sm text-red-700" onClick={() => void updateStatus(status, { is_active: false })}>
                              停用
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                ))}
                {statuses.length === 0 && <p className="text-sm text-gray-500">状态目录加载后会显示在这里。</p>}
              </div>
              <form onSubmit={createStatus} className="space-y-3 rounded bg-gray-50 p-4">
                <h3 className="font-medium text-gray-800">新增状态</h3>
                <input required pattern="[a-z][a-z0-9_]{0,49}" value={statusDraft.key} onChange={(event) => setStatusDraft({ ...statusDraft, key: event.target.value })} placeholder="状态 key，例如 awaiting_qa" className="w-full rounded border px-3 py-2 text-sm" />
                <input required maxLength={80} value={statusDraft.name} onChange={(event) => setStatusDraft({ ...statusDraft, name: event.target.value })} placeholder="显示名称" className="w-full rounded border px-3 py-2 text-sm" />
                <select aria-label="状态分类" value={statusDraft.category} onChange={(event) => setStatusDraft({ ...statusDraft, category: event.target.value as WorkflowStatus['category'] })} className="w-full rounded border bg-white px-3 py-2 text-sm">
                  {Object.entries(categoryLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
                <div className="rounded border border-indigo-100 bg-white p-3 text-sm text-gray-600">
                  预览：<span className="font-medium text-gray-800">{statusDraft.name || '新状态'}</span> · {categoryLabels[statusDraft.category]}
                </div>
                <button disabled={savingStatus} className="rounded bg-indigo-600 px-3 py-2 text-sm text-white disabled:opacity-60">{savingStatus ? '保存中...' : '创建状态'}</button>
              </form>
            </div>
          </section>

          {entityType === 'work_item' && (
            <section className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
              <h2 className="font-semibold text-gray-800">新增事项流转规则</h2>
              <p className="mt-1 text-sm text-gray-500">自定义状态之间只允许通过已启用规则流转。</p>
              <form onSubmit={createRule} className="mt-4 grid gap-3 md:grid-cols-4">
                <input required value={ruleDraft.name} onChange={(event) => setRuleDraft({ ...ruleDraft, name: event.target.value })} placeholder="规则名称" className="rounded border px-3 py-2 text-sm" />
                <select aria-label="起始状态" required value={ruleDraft.from_status} onChange={(event) => setRuleDraft({ ...ruleDraft, from_status: event.target.value })} className="rounded border bg-white px-3 py-2 text-sm">
                  <option value="">起始状态</option>{workItemStatuses.map((status) => <option key={status.key} value={status.key}>{status.name}</option>)}
                </select>
                <select aria-label="目标状态" required value={ruleDraft.to_status} onChange={(event) => setRuleDraft({ ...ruleDraft, to_status: event.target.value })} className="rounded border bg-white px-3 py-2 text-sm">
                  <option value="">目标状态</option>{workItemStatuses.map((status) => <option key={status.key} value={status.key}>{status.name}</option>)}
                </select>
                <input value={ruleDraft.guard_description} onChange={(event) => setRuleDraft({ ...ruleDraft, guard_description: event.target.value })} placeholder="流转门禁说明（可选）" className="rounded border px-3 py-2 text-sm" />
                <div className="rounded border border-indigo-100 bg-indigo-50 p-3 text-sm text-indigo-800 md:col-span-3">
                  预览：{statuses.find((status) => status.key === ruleDraft.from_status)?.name ?? '起始状态'} → {statuses.find((status) => status.key === ruleDraft.to_status)?.name ?? '目标状态'}
                </div>
                <button disabled={savingRule} className="rounded bg-indigo-600 px-3 py-2 text-sm text-white disabled:opacity-60">{savingRule ? '保存中...' : '创建规则'}</button>
              </form>
            </section>
          )}

          <div className="flex w-fit gap-2 rounded-lg bg-gray-100 p-1">
            {Object.entries(entityLabels).map(([value, label]) => (
              <button key={value} onClick={() => setEntityType(value)} className={`rounded-md px-3 py-1.5 text-sm ${entityType === value ? 'bg-white text-gray-800 shadow-sm' : 'text-gray-500'}`}>
                {label}
              </button>
            ))}
          </div>
          <WorkflowGraph graph={graph ?? undefined} />

          <section className="rounded-lg border border-gray-100 bg-white shadow-sm">
            <div className="border-b border-gray-100 p-4">
              <h2 className="font-semibold text-gray-800">{entityLabels[entityType]} 工作流</h2>
              <p className="mt-1 text-sm text-gray-500">工作项流转规则会由 API 和自动化写入路径共同校验。</p>
            </div>
            <div className="divide-y divide-gray-100">
              {filtered.map((transition) => (
                <div key={transition.id} className="flex items-center justify-between gap-4 p-4">
                  <div className="min-w-0">
                    <div className="flex items-center gap-3">
                      <h3 className="font-semibold text-gray-800">{transition.name}</h3>
                      <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-600">{transition.role_required || '任意角色'}</span>
                    </div>
                    <div className="mt-2 flex items-center gap-2 text-sm text-gray-600">
                      <span className="rounded bg-gray-100 px-2 py-1">{statuses.find((status) => status.key === transition.from_status)?.name ?? transition.from_status}</span>
                      <span>→</span>
                      <span className="rounded bg-indigo-50 px-2 py-1 text-indigo-700">{statuses.find((status) => status.key === transition.to_status)?.name ?? transition.to_status}</span>
                    </div>
                    {transition.guard_description && <p className="mt-2 text-sm text-gray-500">{transition.guard_description}</p>}
                  </div>
                  <button onClick={() => void toggleActive(transition)} className={`inline-flex shrink-0 items-center gap-2 rounded-lg px-3 py-2 text-sm ${transition.is_active ? 'bg-green-50 text-green-700' : 'bg-gray-100 text-gray-500'}`}>
                    {transition.is_active ? <ToggleRight className="h-4 w-4" /> : <ToggleLeft className="h-4 w-4" />}
                    {transition.is_active ? '启用' : '停用'}
                  </button>
                </div>
              ))}
              {!filtered.length && <div className="p-10 text-center text-sm text-gray-500">当前对象类型暂无工作流规则</div>}
            </div>
          </section>

          <BoardMappingSection
            board={board}
            loading={boardLoading}
            statuses={workItemStatuses}
            savingColumnId={savingBoardColumn}
            onToggle={(column, statusKey) => void toggleColumnStatus(column, statusKey)}
          />
        </>
      )}
    </div>
  );
}
