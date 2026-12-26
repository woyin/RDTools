import { useEffect, useState, useCallback, useRef, type Dispatch, type SetStateAction } from 'react';
import {
  AlertTriangle, BarChart3, Clock, Columns,
  GripVertical, LayoutGrid, LineChart, Plus, RefreshCw,
  AlertCircle, CheckCircle2,
  TrendingUp, Zap, type LucideIcon,
} from 'lucide-react';
import { projectsApi } from '../api/client';
import api from '../api/client';
import { useProjectStream, type ProjectStreamEvent } from '../hooks/useProjectStream';
import AdmissionDialog, { admissionFrom, type Admission } from '../components/AdmissionDialog';

type Project = { id: string; name: string; key?: string };

type KanbanColumnT = {
  id: string;
  name: string;
  status_key: string;
  statuses?: string[];
  color?: string;
  wip_limit?: number;
  current_wip?: number;
  wip_exceeded?: boolean;
  is_done_column?: boolean;
  is_blocked_column?: boolean;
};

function containsStatus(column: KanbanColumnT, status: string) {
  return column.statuses?.length ? column.statuses.includes(status) : column.status_key === status;
}

type Swimlane = {
  id: string;
  name: string;
  color?: string;
  filter_priority?: string;
  filter_type?: string;
};

type KanbanItem = { id: string; title: string; status: string; priority?: string; type?: string };

type Board = { id: string; name: string; project_id?: string };

type BoardData = { columns: KanbanColumnT[]; swimlanes: Swimlane[]; items: KanbanItem[] };

type Metrics = {
  avg_cycle_time_days?: number;
  avg_lead_time_days?: number;
  throughput_items?: number;
  total_moves?: number;
  cycle_time_distribution?: number[];
  cfd_data?: Record<string, Record<string, number>>;
};

const PRIORITY_BADGE: Record<string, string> = { critical: 'bg-red-100 text-red-700', high: 'bg-orange-100 text-orange-700', medium: 'bg-blue-100 text-blue-700', low: 'bg-gray-100 text-gray-600' };
const PRIORITY_LABEL: Record<string, string> = { critical: 'P0', high: 'P1', medium: 'P2', low: 'P3' };

const TABS: { key: string; label: string; icon: LucideIcon }[] = [
  { key: 'board', label: '看板', icon: Columns },
  { key: 'metrics', label: '精益指标', icon: LineChart },
];

export default function LeanKanban() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [boards, setBoards] = useState<Board[]>([]);
  const [activeBoard, setActiveBoard] = useState<string | null>(null);
  const [boardData, setBoardData] = useState<BoardData | null>(null);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [, setLoading] = useState(false);
  const [showCreateBoard, setShowCreateBoard] = useState(false);
  const [newBoardName, setNewBoardName] = useState('');
  const [activeTab, setActiveTab] = useState('board');
  const [moveMenuId, setMoveMenuId] = useState<string | null>(null);
  const [admission, setAdmission] = useState<Admission | null>(null);

  const selectedProjectRef = useRef(selectedProjectId);
  const activeBoardRef = useRef(activeBoard);
  useEffect(() => {
    selectedProjectRef.current = selectedProjectId;
    activeBoardRef.current = activeBoard;
    setAdmission(null);
    setMoveMenuId(null);
  }, [selectedProjectId, activeBoard]);
  const liveReloadTimer = useRef<number | null>(null);

  const loadProjects = useCallback(async () => {
    try {
      const res = await projectsApi.list();
      setProjects(res.data || []);
      if (res.data?.length) setSelectedProjectId((current) => current || res.data[0].id);
    } catch { /* empty */ }
  }, []);

  const loadBoards = useCallback(async () => {
    if (!selectedProjectId) return;
    const projectId = selectedProjectId;
    try {
      const res = await api.get('/kanban/boards', { params: { project_id: projectId } });
      if (selectedProjectRef.current !== projectId) return;
      const bds = res.data || [];
      setBoards(bds);
      setActiveBoard((current) => (current && bds.some((b: Board) => b.id === current) ? current : bds[0]?.id ?? null));
    } catch {
      if (selectedProjectRef.current !== projectId) return;
      setBoards([]);
    }
  }, [selectedProjectId]);

  const loadBoardData = useCallback(async () => {
    if (!activeBoard) return;
    const boardId = activeBoard;
    setLoading(true);
    try {
      const res = await api.get(`/kanban/boards/${boardId}`);
      if (activeBoardRef.current !== boardId) return;
      setBoardData(res.data);
    } catch {
      if (activeBoardRef.current !== boardId) return;
      setBoardData(null);
    } finally {
      if (activeBoardRef.current === boardId) setLoading(false);
    }
  }, [activeBoard]);

  const loadMetrics = useCallback(async () => {
    if (!activeBoard) return;
    const boardId = activeBoard;
    try {
      const res = await api.get(`/kanban/boards/${boardId}/metrics`);
      if (activeBoardRef.current !== boardId) return;
      setMetrics(res.data);
    } catch {
      if (activeBoardRef.current !== boardId) return;
      setMetrics(null);
    }
  }, [activeBoard]);

  useEffect(() => { loadProjects(); }, [loadProjects]);
  useEffect(() => {
    setActiveBoard(null);
    setBoardData(null);
    setMetrics(null);
    setBoards([]);
    if (selectedProjectId) loadBoards();
  }, [selectedProjectId, loadBoards]);
  useEffect(() => { if (activeBoard) { loadBoardData(); loadMetrics(); } }, [activeBoard, loadBoardData, loadMetrics]);

  useProjectStream(selectedProjectId || null, {
    onEvent: (event: ProjectStreamEvent) => {
      if (event.entity_type !== 'work_item' && event.type !== 'work_item') return;
      if (event.project_id && event.project_id !== selectedProjectRef.current) return;
      if (liveReloadTimer.current) window.clearTimeout(liveReloadTimer.current);
      liveReloadTimer.current = window.setTimeout(() => {
        liveReloadTimer.current = null;
        loadBoardData();
        loadMetrics();
      }, 400);
    },
  });
  useEffect(
    () => () => {
      if (liveReloadTimer.current) window.clearTimeout(liveReloadTimer.current);
      liveReloadTimer.current = null;
    },
    [selectedProjectId, activeBoard],
  );

  const handleCreateBoard = async () => {
    if (!newBoardName) return;
    try {
      await api.post('/kanban/boards', { name: newBoardName, project_id: selectedProjectId });
      setShowCreateBoard(false);
      setNewBoardName('');
      loadBoards();
    } catch (err) { alert('创建失败: ' + (err as { message?: string }).message); }
  };

  const handleMoveCard = async (workItemId: string, toColumn: string) => {
    if (!activeBoard) return;
    try {
      await api.post(`/kanban/boards/${activeBoard}/move`, { work_item_id: workItemId, to_column: toColumn });
      loadBoardData();
      loadMetrics();
    } catch (err) {
      if (activeBoardRef.current !== activeBoard) return;
      const gate = admissionFrom(err, workItemId);
      if (gate) {
        setAdmission(gate);
      } else {
        alert('移动失败: ' + ((err as { response?: { data?: { detail?: string } }; message?: string }).response?.data?.detail || (err as { message?: string }).message));
      }
    }
    setMoveMenuId(null);
  };

  const { columns = [], swimlanes = [], items = [] } = boardData || {};

  const getItemsForColumn = (col: KanbanColumnT, swimlane: Swimlane | null) => {
    let filtered = items.filter(it => containsStatus(col, it.status));
    if (swimlane) {
      if (swimlane.filter_priority) filtered = filtered.filter(it => it.priority === swimlane.filter_priority);
      if (swimlane.filter_type) filtered = filtered.filter(it => it.type === swimlane.filter_type);
    }
    return filtered;
  };

  return (
    <div className="space-y-4">
      <HeaderControls
        projects={projects}
        boards={boards}
        selectedProjectId={selectedProjectId}
        activeBoard={activeBoard}
        onSelectProject={setSelectedProjectId}
        onSelectBoard={setActiveBoard}
        onCreateBoard={() => setShowCreateBoard(true)}
        onRefresh={() => { loadBoardData(); loadMetrics(); }}
      />

      <div className="flex gap-1 bg-gray-100 dark:bg-gray-800 rounded-xl p-1">
        {TABS.map(tab => (
          <button key={tab.key} onClick={() => setActiveTab(tab.key)} className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${activeTab === tab.key ? 'bg-white dark:bg-gray-700 text-indigo-600 shadow-sm' : 'text-gray-600 dark:text-gray-400'}`}>
            <tab.icon className="w-4 h-4" />{tab.label}
          </button>
        ))}
      </div>

      {!boardData ? (
        <div className="text-center py-12 text-gray-500">
          <LayoutGrid className="w-12 h-12 mx-auto mb-3 opacity-40" />
          <p>{selectedProjectId ? '请选择或创建看板' : '请选择项目'}</p>
        </div>
      ) : activeTab === 'board' ? (
        <BoardView
          columns={columns}
          swimlanes={swimlanes}
          getItemsForColumn={getItemsForColumn}
          handleMoveCard={handleMoveCard}
          moveMenuId={moveMenuId}
          setMoveMenuId={setMoveMenuId}
        />
      ) : (
        <MetricsView metrics={metrics} columns={columns} />
      )}

      {admission && <AdmissionDialog key={admission.itemId} admission={admission} onClose={() => setAdmission(null)} />}

      {showCreateBoard && (
        <CreateBoardModal
          newBoardName={newBoardName}
          setNewBoardName={setNewBoardName}
          onClose={() => setShowCreateBoard(false)}
          onCreate={handleCreateBoard}
        />
      )}
    </div>
  );
}

function HeaderControls({ projects, boards, selectedProjectId, activeBoard, onSelectProject, onSelectBoard, onCreateBoard, onRefresh }: {
  projects: Project[];
  boards: Board[];
  selectedProjectId: string;
  activeBoard: string | null;
  onSelectProject: (id: string) => void;
  onSelectBoard: (id: string) => void;
  onCreateBoard: () => void;
  onRefresh: () => void;
}) {
  return (
    <div className="flex items-center justify-between">
      <div className="flex items-center gap-2">
        <LayoutGrid className="w-6 h-6 text-indigo-600" />
        <h1 className="text-xl font-semibold text-gray-800 dark:text-gray-100">精益看板</h1>
      </div>
      <div className="flex items-center gap-2">
        <select aria-label="精益看板项目" value={selectedProjectId} onChange={e => onSelectProject(e.target.value)} className="border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-1.5 text-sm bg-white dark:bg-gray-800 dark:text-gray-200">
          <option value="">选择项目</option>
          {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select value={activeBoard || ''} onChange={e => onSelectBoard(e.target.value)} className="border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-1.5 text-sm bg-white dark:bg-gray-800 dark:text-gray-200">
          <option value="">选择看板</option>
          {boards.map(b => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        <button onClick={onCreateBoard} className="flex items-center gap-1.5 px-3 py-1.5 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">
          <Plus className="w-4 h-4" /> 新建看板
        </button>
        <button onClick={onRefresh} className="p-1.5 text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 rounded"><RefreshCw className="w-4 h-4" /></button>
      </div>
    </div>
  );
}

function BoardView({ columns, swimlanes, getItemsForColumn, handleMoveCard, moveMenuId, setMoveMenuId }: {
  columns: KanbanColumnT[];
  swimlanes: Swimlane[];
  getItemsForColumn: (col: KanbanColumnT, swimlane: Swimlane | null) => KanbanItem[];
  handleMoveCard: (workItemId: string, toColumn: string) => Promise<void>;
  moveMenuId: string | null;
  setMoveMenuId: Dispatch<SetStateAction<string | null>>;
}) {
  if (swimlanes.length > 0) {
    return (
      <div className="space-y-4">
        {swimlanes.map(sl => (
          <div key={sl.id} className="space-y-2">
            <div className="flex items-center gap-2 px-2">
              <div className="w-3 h-3 rounded-sm" style={{ backgroundColor: sl.color || '#6366f1' }} />
              <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">{sl.name}</h3>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {columns.map(col => (
                <KanbanColumn
                  key={col.id}
                  column={col}
                  items={getItemsForColumn(col, sl)}
                  onMoveCard={handleMoveCard}
                  moveMenuId={moveMenuId}
                  setMoveMenuId={setMoveMenuId}
                  columns={columns}
                />
              ))}
            </div>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
      {columns.map(col => (
        <KanbanColumn
          key={col.id}
          column={col}
          items={getItemsForColumn(col, null)}
          onMoveCard={handleMoveCard}
          moveMenuId={moveMenuId}
          setMoveMenuId={setMoveMenuId}
          columns={columns}
        />
      ))}
    </div>
  );
}

function MetricsView({ metrics, columns }: { metrics: Metrics | null; columns: KanbanColumnT[] }) {
  return (
    <div className="space-y-6">
      <MetricCards metrics={metrics} />
      <CycleTimeDistribution distribution={metrics?.cycle_time_distribution} />
      <CfdTable cfdData={metrics?.cfd_data} columns={columns} />
    </div>
  );
}

function MetricCards({ metrics }: { metrics: Metrics | null }) {
  const cards = [
    { label: '平均周期时间', value: metrics?.avg_cycle_time_days ? `${metrics.avg_cycle_time_days}天` : '-', icon: Clock, color: 'text-blue-600 bg-blue-50' },
    { label: '平均前置时间', value: metrics?.avg_lead_time_days ? `${metrics.avg_lead_time_days}天` : '-', icon: TrendingUp, color: 'text-emerald-600 bg-emerald-50' },
    { label: '吞吐量(完成)', value: metrics?.throughput_items ?? '-', icon: Zap, color: 'text-amber-600 bg-amber-50' },
    { label: '总移动次数', value: metrics?.total_moves ?? '-', icon: BarChart3, color: 'text-purple-600 bg-purple-50' },
  ];

  return (
    <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
      {cards.map(m => (
        <div key={m.label} className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-4">
          <div className={`inline-flex p-2 rounded-lg ${m.color} mb-2`}><m.icon className="w-5 h-5" /></div>
          <div className="text-2xl font-bold text-gray-800 dark:text-gray-100">{m.value}</div>
          <div className="text-sm text-gray-500 dark:text-gray-400 mt-1">{m.label}</div>
        </div>
      ))}
    </div>
  );
}

function CycleTimeDistribution({ distribution }: { distribution?: number[] }) {
  if (!distribution?.length) return null;

  return (
    <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-5">
      <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-3">周期时间分布</h3>
      <div className="flex items-end gap-1 h-32">
        {distribution.map((ct, i) => {
          const max = Math.max(...distribution);
          const height = max > 0 ? (ct / max) * 100 : 0;
          return <div key={i} className="flex-1 bg-indigo-400 rounded-t-sm" style={{ height: `${height}%` }} title={`${ct}天`} />;
        })}
      </div>
      <div className="flex justify-between mt-1">
        <span className="text-xs text-gray-400">快</span>
        <span className="text-xs text-gray-400">慢</span>
      </div>
    </div>
  );
}

function CfdTable({ cfdData, columns }: { cfdData?: Record<string, Record<string, number>>; columns: KanbanColumnT[] }) {
  if (!cfdData || Object.keys(cfdData).length === 0) return null;

  return (
    <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-5">
      <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-3">累积流量图数据</h3>
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr>
              <th className="text-left py-1 px-2 text-gray-500">日期</th>
              {columns.map(c => <th key={c.id} className="text-right py-1 px-2 text-gray-500">{c.name}</th>)}
            </tr>
          </thead>
          <tbody>
            {Object.entries(cfdData).sort().slice(-14).map(([date, counts]) => (
              <tr key={date} className="border-t border-gray-100 dark:border-gray-700">
                <td className="py-1 px-2 text-gray-700 dark:text-gray-300">{date}</td>
                {columns.map(c => <td key={c.id} className="text-right py-1 px-2 text-gray-600 dark:text-gray-400">{counts[c.status_key] || 0}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function CreateBoardModal({ newBoardName, setNewBoardName, onClose, onCreate }: {
  newBoardName: string;
  setNewBoardName: Dispatch<SetStateAction<string>>;
  onClose: () => void;
  onCreate: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
      <div className="bg-white dark:bg-gray-800 rounded-2xl max-w-md w-full shadow-xl p-6" onClick={e => e.stopPropagation()}>
        <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100 mb-4">新建精益看板</h2>
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">看板名称</label>
          <input value={newBoardName} onChange={e => setNewBoardName(e.target.value)} placeholder="输入看板名称" className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" />
        </div>
        <div className="flex justify-end gap-3 mt-5">
          <button onClick={onClose} className="px-4 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg">取消</button>
          <button onClick={onCreate} className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">创建</button>
        </div>
      </div>
    </div>
  );
}

function KanbanColumn({ column, items, onMoveCard, moveMenuId, setMoveMenuId, columns }: {
  column: KanbanColumnT;
  items: KanbanItem[];
  onMoveCard: (workItemId: string, toColumn: string) => Promise<void>;
  moveMenuId: string | null;
  setMoveMenuId: Dispatch<SetStateAction<string | null>>;
  columns: KanbanColumnT[];
}) {
  const wipExceeded = column.wip_exceeded;
  return (
    <div className={`rounded-xl p-3 min-h-[300px] ${wipExceeded ? 'ring-2 ring-red-300 bg-red-50 dark:bg-red-900/10' : 'bg-gray-50 dark:bg-gray-900'}`}>
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <div className="w-2 h-2 rounded-full" style={{ backgroundColor: column.color || '#6366f1' }} />
          <h4 className="text-sm font-semibold text-gray-700 dark:text-gray-200">{column.name}</h4>
        </div>
        <div className="flex items-center gap-1.5">
          <span className={`text-xs px-1.5 py-0.5 rounded-full ${wipExceeded ? 'bg-red-100 text-red-700 font-bold' : 'bg-white dark:bg-gray-800 text-gray-500'}`}>
            {column.current_wip}{column.wip_limit ? `/${column.wip_limit}` : ''}
          </span>
          {column.is_done_column && <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />}
          {column.is_blocked_column && <AlertCircle className="w-3.5 h-3.5 text-red-500" />}
        </div>
      </div>
      {wipExceeded && (
        <div className="flex items-center gap-1 px-2 py-1 mb-2 text-xs text-red-700 bg-red-100 rounded">
          <AlertTriangle className="w-3 h-3" /> WIP超限！
        </div>
      )}
      <div className="space-y-2">
        {items.map(item => (
          <KanbanCard key={item.id} item={item} onMoveCard={onMoveCard} moveMenuId={moveMenuId} setMoveMenuId={setMoveMenuId} columns={columns} />
        ))}
        {items.length === 0 && (
          <div className="rounded-lg border-2 border-dashed border-gray-200 dark:border-gray-700 p-4 text-center text-xs text-gray-400">空</div>
        )}
      </div>
    </div>
  );
}

function KanbanCard({ item, onMoveCard, moveMenuId, setMoveMenuId, columns }: {
  item: KanbanItem;
  onMoveCard: (workItemId: string, toColumn: string) => Promise<void>;
  moveMenuId: string | null;
  setMoveMenuId: Dispatch<SetStateAction<string | null>>;
  columns: KanbanColumnT[];
}) {
  return (
    <div className="relative rounded-lg bg-white dark:bg-gray-800 p-3 shadow-sm border border-gray-100 dark:border-gray-700 hover:shadow-md cursor-pointer transition-shadow">
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm font-medium text-gray-800 dark:text-gray-200 line-clamp-2 flex-1">{item.title}</p>
        <div className="relative">
          <button onClick={e => { e.stopPropagation(); setMoveMenuId(moveMenuId === item.id ? null : item.id); }} className="rounded p-1 text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700">
            <GripVertical className="w-3.5 h-3.5" />
          </button>
          {moveMenuId === item.id && (
            <div className="absolute right-0 top-6 z-10 w-32 rounded-lg border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 shadow-lg py-1">
              {columns.filter(c => !containsStatus(c, item.status)).map(c => (
                <button key={c.id} onClick={e => { e.stopPropagation(); onMoveCard(item.id, c.status_key); }} className="w-full px-3 py-1.5 text-left text-xs text-gray-600 dark:text-gray-300 hover:bg-indigo-50 dark:hover:bg-indigo-900/30 hover:text-indigo-600">
                  移至 {c.name}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
      <div className="mt-2 flex items-center justify-between">
        <span className={`text-xs px-1.5 py-0.5 rounded ${PRIORITY_BADGE[item.priority || ''] || 'bg-gray-100 text-gray-600'}`}>
          {PRIORITY_LABEL[item.priority || ''] || item.priority || ''}
        </span>
      </div>
    </div>
  );
}
