import { useState, useEffect, type Dispatch, type FormEvent, type SetStateAction } from 'react';
import { Zap, Plus, Calendar, Target, X, BarChart3 } from 'lucide-react';
import { sprintsApi } from '../api/client';

type SprintItem = { id: number | string; title: string; status: string; assignee: string; type: string };

type Sprint = {
  id: number | string;
  name: string;
  status: string;
  start_date: string;
  end_date: string;
  goal: string;
  items: SprintItem[];
};

const mockSprints: Sprint[] = [
  {
    id: 1, name: 'Sprint 1 - 基础功能', status: '已完成',
    start_date: '2024-01-01', end_date: '2024-01-14',
    goal: '完成用户注册登录和基础权限管理功能',
    items: [
      { id: 101, title: '用户注册功能开发', status: '已完成', assignee: '李四', type: '需求' },
      { id: 102, title: '用户登录功能开发', status: '已完成', assignee: '王五', type: '需求' },
      { id: 103, title: '注册登录接口测试', status: '已完成', assignee: '赵六', type: '测试' },
    ],
  },
  {
    id: 2, name: 'Sprint 2 - 核心业务', status: '进行中',
    start_date: '2024-01-15', end_date: '2024-01-28',
    goal: '实现智能路由分配和数据看板功能',
    items: [
      { id: 201, title: '智能路由算法设计', status: '已完成', assignee: '李四', type: '需求' },
      { id: 202, title: '数据看板前端开发', status: '进行中', assignee: '王五', type: '需求' },
      { id: 203, title: '路由分配接口联调', status: '进行中', assignee: '张三', type: '需求' },
      { id: 204, title: '性能基准测试', status: '评审中', assignee: '赵六', type: '测试' },
      { id: 205, title: '数据看板UI设计', status: '待办', assignee: '钱七', type: '需求' },
      { id: 206, title: '历史会话查询', status: '待办', assignee: '李四', type: '需求' },
    ],
  },
  {
    id: 3, name: 'Sprint 3 - 优化完善', status: '规划中',
    start_date: '2024-01-29', end_date: '2024-02-11',
    goal: '性能优化和用户体验改善',
    items: [
      { id: 301, title: 'API响应时间优化', status: '待办', assignee: '李四', type: '需求' },
      { id: 302, title: '前端加载速度优化', status: '待办', assignee: '王五', type: '需求' },
    ],
  },
];

const sprintStatusColors: Record<string, string> = {
  '规划中': 'bg-yellow-100 text-yellow-700 border-yellow-200',
  '进行中': 'bg-blue-100 text-blue-700 border-blue-200',
  '已完成': 'bg-green-100 text-green-700 border-green-200',
};

const boardColumns = [
  { key: '待办', label: '待办', color: 'border-t-gray-400' },
  { key: '进行中', label: '进行中', color: 'border-t-blue-500' },
  { key: '评审中', label: '评审中', color: 'border-t-yellow-500' },
  { key: '已完成', label: '已完成', color: 'border-t-green-500' },
];

const itemTypeColors: Record<string, string> = {
  '需求': 'bg-blue-100 text-blue-600',
  '测试': 'bg-orange-100 text-orange-600',
  '缺陷': 'bg-red-100 text-red-600',
};

function itemStatusClass(status: string) {
  if (status === '已完成') return 'bg-green-100 text-green-700';
  if (status === '进行中') return 'bg-blue-100 text-blue-700';
  if (status === '评审中') return 'bg-yellow-100 text-yellow-700';
  return 'bg-gray-100 text-gray-600';
}

function computeProgress(sprint: Sprint) {
  const items = sprint.items || [];
  if (!items.length) return { percent: 0, done: 0, total: 0 };
  const done = items.filter((i) => i.status === '已完成').length;
  return { percent: (done / items.length) * 100, done, total: items.length };
}

type NewSprint = { name: string; start_date: string; end_date: string; goal: string };

export default function Sprints() {
  const [sprints, setSprints] = useState<Sprint[]>(mockSprints);
  const [selectedSprint, setSelectedSprint] = useState<Sprint | null>(null);
  const [viewMode, setViewMode] = useState('list');
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newSprint, setNewSprint] = useState<NewSprint>({ name: '', start_date: '', end_date: '', goal: '' });

  useEffect(() => {
    const load = async () => {
      try {
        const res = await sprintsApi.list((localStorage.getItem('selectedProjectId') || undefined) as string);
        if (res.data?.length) setSprints(res.data);
      } catch { /* keep mock sprints */ }
    };
    load();
  }, []);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const res = await sprintsApi.create(newSprint);
      setSprints([...sprints, res.data]);
    } catch {
      setSprints([...sprints, { ...newSprint, id: Date.now(), status: '规划中', items: [] }]);
    }
    setShowCreateModal(false);
    setNewSprint({ name: '', start_date: '', end_date: '', goal: '' });
  };

  const activeSprint = selectedSprint || sprints.find((s) => s.status === '进行中') || sprints[0];

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-xl font-bold text-gray-800">迭代管理</h1>
          <p className="text-sm text-gray-500 mt-1">管理项目迭代和工作项</p>
        </div>
        <div className="flex items-center gap-3">
          <div className="flex bg-gray-100 rounded-lg p-0.5">
            <button onClick={() => setViewMode('list')} className={`px-3 py-1.5 text-sm rounded-md transition-colors ${viewMode === 'list' ? 'bg-white shadow-sm text-gray-800' : 'text-gray-500'}`}>列表</button>
            <button onClick={() => setViewMode('board')} className={`px-3 py-1.5 text-sm rounded-md transition-colors ${viewMode === 'board' ? 'bg-white shadow-sm text-gray-800' : 'text-gray-500'}`}>看板</button>
          </div>
          <button onClick={() => setShowCreateModal(true)} className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium">
            <Plus className="w-4 h-4" />
            新建迭代
          </button>
        </div>
      </div>

      {viewMode === 'list' ? (
        <div className="space-y-4">
          {sprints.map((sprint) => (
            <SprintListItem
              key={sprint.id}
              sprint={sprint}
              isSelected={selectedSprint?.id === sprint.id}
              onSelect={() => setSelectedSprint(sprint)}
            />
          ))}
        </div>
      ) : (
        <BoardView sprints={sprints} activeSprint={activeSprint} setSelectedSprint={setSelectedSprint} />
      )}

      {showCreateModal && (
        <CreateSprintModal
          newSprint={newSprint}
          setNewSprint={setNewSprint}
          onClose={() => setShowCreateModal(false)}
          onSubmit={handleCreate}
        />
      )}
    </div>
  );
}

function SprintListItem({ sprint, isSelected, onSelect }: { sprint: Sprint; isSelected: boolean; onSelect: () => void }) {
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
          <p className="text-sm text-gray-500">{sprint.goal}</p>
        </div>

        <div className="flex items-center gap-3">
          <div className="flex-1 h-2 bg-gray-100 rounded-full overflow-hidden">
            <div
              className="h-full bg-indigo-500 rounded-full transition-all"
              style={{ width: `${progress.percent}%` }}
            />
          </div>
          <span className="text-xs text-gray-400">{progress.done}/{progress.total}</span>
        </div>
      </div>

      {isSelected && sprint.items?.length > 0 && (
        <div className="border-t border-gray-100 p-5">
          <h4 className="text-sm font-medium text-gray-700 mb-3">工作项</h4>
          <div className="space-y-2">
            {sprint.items.map((item) => (
              <SprintItemRow key={item.id} item={item} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function SprintItemRow({ item }: { item: SprintItem }) {
  return (
    <div className="flex items-center justify-between p-3 bg-gray-50 rounded-lg">
      <div className="flex items-center gap-3">
        <span className={`text-xs px-1.5 py-0.5 rounded ${itemTypeColors[item.type] || 'bg-gray-100 text-gray-600'}`}>{item.type}</span>
        <span className="text-sm text-gray-800">{item.title}</span>
      </div>
      <div className="flex items-center gap-3">
        <span className="text-xs text-gray-400">{item.assignee}</span>
        <span className={`text-xs px-2 py-0.5 rounded-full ${itemStatusClass(item.status)}`}>{item.status}</span>
      </div>
    </div>
  );
}

function BoardView({ sprints, activeSprint, setSelectedSprint }: {
  sprints: Sprint[];
  activeSprint?: Sprint;
  setSelectedSprint: Dispatch<SetStateAction<Sprint | null>>;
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
          const items = activeSprint?.items?.filter((i) => i.status === col.key) || [];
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

function CreateSprintModal({ newSprint, setNewSprint, onClose, onSubmit }: {
  newSprint: NewSprint;
  setNewSprint: Dispatch<SetStateAction<NewSprint>>;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">新建迭代</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">迭代名称</label>
            <input type="text" value={newSprint.name} onChange={(e) => setNewSprint({ ...newSprint, name: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 outline-none text-sm" placeholder="如: Sprint 4" required />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">开始日期</label>
              <input type="date" value={newSprint.start_date} onChange={(e) => setNewSprint({ ...newSprint, start_date: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" required />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">结束日期</label>
              <input type="date" value={newSprint.end_date} onChange={(e) => setNewSprint({ ...newSprint, end_date: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" required />
            </div>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">迭代目标</label>
            <textarea value={newSprint.goal} onChange={(e) => setNewSprint({ ...newSprint, goal: e.target.value })} rows={3} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" placeholder="本迭代要达成的目标" />
          </div>
          <div className="flex justify-end gap-3 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
            <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">创建</button>
          </div>
        </form>
      </div>
    </div>
  );
}
