import { useState, useEffect, useMemo } from 'react';
import { Search, Filter, ChevronDown, ChevronUp, User, Clock } from 'lucide-react';
import { auditLogsApi } from '../api/client';

const ACTION_LABELS = {
  create: '创建',
  update: '更新',
  delete: '删除',
  login: '登录',
  logout: '登出',
  approve: '审批通过',
  reject: '审批拒绝',
  assign: '分配',
  status_change: '状态变更',
  import: '导入',
  export: '导出',
};

const ACTION_COLORS = {
  create: 'bg-green-100 text-green-700',
  update: 'bg-blue-100 text-blue-700',
  delete: 'bg-red-100 text-red-700',
  login: 'bg-gray-100 text-gray-600',
  logout: 'bg-gray-100 text-gray-600',
  approve: 'bg-emerald-100 text-emerald-700',
  reject: 'bg-orange-100 text-orange-700',
  assign: 'bg-purple-100 text-purple-700',
  status_change: 'bg-yellow-100 text-yellow-700',
  import: 'bg-indigo-100 text-indigo-700',
  export: 'bg-indigo-100 text-indigo-700',
};

const ENTITY_LABELS = {
  project: '项目',
  work_item: '工作项',
  requirement: '需求',
  defect: '缺陷',
  test_case: '测试用例',
  test_run: '测试执行',
  sprint: '迭代',
  release: '发布',
  user: '用户',
  integration: '集成',
  workflow: '工作流',
  wiki_page: '文档',
};

function matchesText(log, q) {
  if (!q) return true;
  return (
    log.entity_title?.toLowerCase().includes(q) ||
    log.user_name?.toLowerCase().includes(q) ||
    log.entity_id?.toLowerCase().includes(q)
  );
}

function matchesFilters(log, q, actionFilter, entityFilter) {
  if (!matchesText(log, q)) return false;
  if (actionFilter && log.action !== actionFilter) return false;
  if (entityFilter && log.entity_type !== entityFilter) return false;
  return true;
}

function ActionBadge({ action }) {
  return (
    <span className={`text-xs px-2 py-0.5 rounded ${ACTION_COLORS[action] || 'bg-gray-100 text-gray-600'}`}>
      {ACTION_LABELS[action] || action}
    </span>
  );
}

function DetailsToggle({ log, isExpanded }) {
  if (!log.details || Object.keys(log.details).length === 0) return null;
  return isExpanded ? <ChevronUp className="w-4 h-4 text-gray-400 shrink-0" /> : <ChevronDown className="w-4 h-4 text-gray-400 shrink-0" />;
}

function DetailsGrid({ details }) {
  return (
    <div className="bg-gray-50 px-4 py-3">
      <p className="text-xs font-medium text-gray-500 mb-2">变更详情</p>
      <div className="grid grid-cols-2 gap-2">
        {Object.entries(details).map(([key, value]) => (
          <div key={key} className="rounded bg-white px-3 py-2 text-xs">
            <span className="text-gray-400">{key}: </span>
            <span className="text-gray-700">{typeof value === 'object' ? JSON.stringify(value) : String(value)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function AuditLogRow({ log, isExpanded, onToggle }) {
  return (
    <div>
      <div
        className="flex items-center gap-4 px-4 py-3 hover:bg-gray-50 cursor-pointer"
        onClick={onToggle}
      >
        <div className="flex items-center gap-2 shrink-0">
          <div className="w-7 h-7 rounded-full bg-gray-100 flex items-center justify-center">
            <span className="text-xs font-medium text-gray-600">{(log.user_name || '?')[0]}</span>
          </div>
          <span className="text-sm font-medium text-gray-700 w-12">{log.user_name}</span>
        </div>

        <ActionBadge action={log.action} />

        <span className="text-xs text-gray-400">{ENTITY_LABELS[log.entity_type] || log.entity_type}</span>

        <span className="text-sm text-gray-800 truncate flex-1">{log.entity_title || log.entity_id}</span>

        <div className="flex items-center gap-1 text-xs text-gray-400 shrink-0">
          <Clock className="w-3 h-3" />
          {new Date(log.created_at).toLocaleString('zh-CN')}
        </div>

        <DetailsToggle log={log} isExpanded={isExpanded} />
      </div>

      {isExpanded && log.details && <DetailsGrid details={log.details} />}
    </div>
  );
}

const mockLogs = [
  { id: 1, user_name: '张三', action: 'create', entity_type: 'work_item', entity_id: 'WI-101', entity_title: '用户登录优化', details: { type: 'requirement', priority: 'high' }, created_at: '2024-01-15T10:30:00' },
  { id: 2, user_name: '李四', action: 'status_change', entity_type: 'work_item', entity_id: 'WI-98', entity_title: '数据导出功能', details: { from: 'in_progress', to: 'done' }, created_at: '2024-01-15T09:15:00' },
  { id: 3, user_name: '王五', action: 'delete', entity_type: 'test_case', entity_id: 'TC-45', entity_title: '过期测试用例', details: {}, created_at: '2024-01-14T16:00:00' },
  { id: 4, user_name: '赵六', action: 'approve', entity_type: 'release', entity_id: 'REL-3', entity_title: 'v2.1.0 发布', details: {}, created_at: '2024-01-14T14:20:00' },
  { id: 5, user_name: '张三', action: 'update', entity_type: 'sprint', entity_id: 'SP-5', entity_title: 'Sprint 5', details: { field: 'end_date', from: '2024-01-20', to: '2024-01-25' }, created_at: '2024-01-14T11:00:00' },
  { id: 6, user_name: '钱七', action: 'login', entity_type: 'user', entity_id: 'U-1', entity_title: '钱七', details: { ip: '192.168.1.100' }, created_at: '2024-01-14T08:30:00' },
];

export default function AuditLogViewer({ projectId }) {
  const [logs, setLogs] = useState(mockLogs);
  const [search, setSearch] = useState('');
  const [actionFilter, setActionFilter] = useState('');
  const [entityFilter, setEntityFilter] = useState('');
  const [expandedId, setExpandedId] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      try {
        const res = await auditLogsApi.list({ project_id: projectId, limit: 100 });
        if (res.data?.length) setLogs(res.data);
      } catch { /* keep mock */ }
      setLoading(false);
    };
    load();
  }, [projectId]);

  // Memoize derived data so filter typing and unrelated re-renders don't
  // re-scan the entire log list or rebuild unique-option sets every time.
  const uniqueActions = useMemo(
    () => [...new Set(logs.map((l) => l.action))],
    [logs],
  );
  const uniqueEntities = useMemo(
    () => [...new Set(logs.map((l) => l.entity_type))],
    [logs],
  );
  const filtered = useMemo(() => {
    const q = search?.toLowerCase();
    return logs.filter((log) => matchesFilters(log, q, actionFilter, entityFilter));
  }, [logs, search, actionFilter, entityFilter]);

  return (
    <div className="rounded-lg border border-gray-100 bg-white shadow-sm">
      {/* Filters */}
      <div className="flex items-center gap-3 border-b border-gray-100 px-4 py-3">
        <div className="flex-1 relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="搜索用户、事项..."
            className="w-full rounded-lg border border-gray-200 pl-9 pr-3 py-1.5 text-sm outline-none focus:border-indigo-500"
          />
        </div>
        <select
          value={actionFilter}
          onChange={(e) => setActionFilter(e.target.value)}
          className="rounded-lg border border-gray-200 px-3 py-1.5 text-sm outline-none"
        >
          <option value="">全部操作</option>
          {uniqueActions.map((a) => (
            <option key={a} value={a}>{ACTION_LABELS[a] || a}</option>
          ))}
        </select>
        <select
          value={entityFilter}
          onChange={(e) => setEntityFilter(e.target.value)}
          className="rounded-lg border border-gray-200 px-3 py-1.5 text-sm outline-none"
        >
          <option value="">全部类型</option>
          {uniqueEntities.map((e) => (
            <option key={e} value={e}>{ENTITY_LABELS[e] || e}</option>
          ))}
        </select>
      </div>

      {/* Log entries */}
      <div className="divide-y divide-gray-50 max-h-[500px] overflow-auto">
        {loading ? (
          <div className="py-8 text-center text-sm text-gray-400">加载中...</div>
        ) : filtered.length === 0 ? (
          <div className="py-8 text-center text-sm text-gray-400">暂无审计日志</div>
        ) : (
          filtered.map((log) => (
            <AuditLogRow
              key={log.id}
              log={log}
              isExpanded={expandedId === log.id}
              onToggle={() => setExpandedId(expandedId === log.id ? null : log.id)}
            />
          ))
        )}
      </div>

      {filtered.length > 0 && (
        <div className="border-t border-gray-100 px-4 py-2 text-xs text-gray-400">
          共 {filtered.length} 条记录
        </div>
      )}
    </div>
  );
}
