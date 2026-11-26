/**
 * JR-U06: issue navigator — RQL search, saved filters, CSV export.
 *
 * - Basic mode: condition rows (field/operator/value) that generate RQL.
 * - Advanced mode: raw RQL text with field/value suggestions and error
 *   position display.
 * - Both modes switch without losing conditions for common constructs.
 * - Results table: configurable columns, header-click sorting (rewrites the
 *   ORDER BY), pagination, row click opens the detail side panel.
 * - The current RQL is encoded in ?q= for shareable URLs (results are still
 *   permission-filtered per user server-side).
 * - Saved filters store RQL: private or project-shared, favorite star.
 * - Export the current query as CSV (10000-row server cap).
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { filtersApi, projectsApi, searchApi, teamsApi, workItemsApi } from '../../api/client';
import { useProjectStream, type ProjectStreamEvent } from '../../hooks/useProjectStream';

interface RqlItem {
  id: string;
  key: string;
  title: string;
  type: string;
  status: string;
  priority: string | null;
  story_points: number | null;
  revision: number;
  updated_at: string;
}

interface SavedFilterT {
  id: string;
  name: string;
  owner_id: string;
  project_id: string | null;
  is_shared: boolean;
  favorite: boolean;
  rql: string | null;
}

interface ConditionRow {
  field: string;
  operator: string;
  value: string;
}

const BASIC_FIELDS: Array<{ value: string; label: string; operators: string[] }> = [
  { value: 'type', label: '类型', operators: ['=', '!=', 'IN'] },
  { value: 'status', label: '状态', operators: ['=', '!=', 'IN'] },
  { value: 'priority', label: '优先级', operators: ['=', '!=', 'IN'] },
  { value: 'labels', label: '标签', operators: ['=', '!='] },
  { value: 'assignee', label: '负责人', operators: ['=', '!=', 'IS EMPTY', 'IS NOT EMPTY'] },
  { value: 'sprint', label: '迭代', operators: ['=', '!='] },
  { value: 'epic', label: '史诗', operators: ['=', '!='] },
  { value: 'resolution', label: '解决结果', operators: ['=', '!=', 'IS EMPTY'] },
  { value: 'storyPoints', label: '故事点', operators: ['=', '>', '>=', '<', '<='] },
  { value: 'text', label: '文本', operators: ['~', '!~'] },
  { value: 'created', label: '创建时间', operators: ['>', '>=', '<', '<='] },
  { value: 'updated', label: '更新时间', operators: ['>', '>=', '<', '<='] },
  { value: 'due', label: '截止日期', operators: ['>', '>=', '<', '<=', 'IS EMPTY', 'IS NOT EMPTY'] },
];

const SORTABLE_FIELDS = [
  { value: 'key', label: '事项编号' },
  { value: 'created', label: '创建时间' },
  { value: 'updated', label: '更新时间' },
  { value: 'priority', label: '优先级' },
  { value: 'status', label: '状态' },
  { value: 'storyPoints', label: '故事点' },
];

const ALL_COLUMNS = [
  { value: 'key', label: 'Key', always: true },
  { value: 'title', label: '标题', always: true },
  { value: 'type', label: '类型' },
  { value: 'status', label: '状态' },
  { value: 'priority', label: '优先级' },
  { value: 'story_points', label: '故事点' },
  { value: 'updated_at', label: '更新时间' },
];

const TYPE_LABELS: Record<string, string> = {
  requirement: '需求', story: '故事', epic: '史诗', task: '任务', subtask: '子任务', bug: '缺陷',
};
const PRIORITY_LABELS: Record<string, string> = {
  critical: '紧急', high: '高', medium: '中', low: '低',
};
const STATUS_LABELS: Record<string, string> = {
  needs_triage: '待分诊', needs_review: '待评审', ready_for_planning: '待规划',
  in_progress: '进行中', needs_validation: '待验收', done: '完成', closed: '已关闭',
};
const ALL_STATUSES = Object.keys(STATUS_LABELS);
interface MemberT { user_id: string; username?: string; full_name?: string | null }
const COLUMN_STORAGE_KEY = 'navigator-columns';

function quoteValue(value: string): string {
  if (value.includes("'") && !value.includes('"')) return `"${value}"`;
  return `'${value}'`;
}

function buildRqlFromConditions(
  conditions: ConditionRow[],
  orderField: string,
  orderDir: 'ASC' | 'DESC',
): string {
  const parts = conditions
    .filter((c) => c.field && c.operator)
    .map((c) => {
      const op = c.operator;
      if (op === 'IS EMPTY' || op === 'IS NOT EMPTY') return `${c.field} ${op}`;
      const raw = c.value.trim();
      if (!raw) return null;
      if (op === 'IN') {
        const values = raw.split(',').map((v) => quoteValue(v.trim())).filter(Boolean);
        if (values.length === 0) return null;
        return `${c.field} IN (${values.join(', ')})`;
      }
      return `${c.field} ${op} ${quoteValue(raw)}`;
    })
    .filter(Boolean) as string[];
  if (parts.length === 0) return orderField ? '' : '';
  const where = parts.join(' AND ');
  return orderField ? `${where} ORDER BY ${orderField} ${orderDir}` : where;
}

/** Parse a common-construct RQL back into basic-mode conditions. */
function parseRqlToConditions(
  rql: string,
): { conditions: ConditionRow[]; orderField: string; orderDir: 'ASC' | 'DESC' } | null {
  const fieldNames = new Set(BASIC_FIELDS.map((f) => f.value));
  let text = rql.trim();
  let orderField = '';
  let orderDir: 'ASC' | 'DESC' = 'DESC';
  const orderMatch = text.match(/\s+ORDER\s+BY\s+([A-Za-z]+)\s+(ASC|DESC)\s*$/i);
  if (orderMatch) {
    orderField = orderMatch[1];
    orderDir = orderMatch[2].toUpperCase() as 'ASC' | 'DESC';
    text = text.slice(0, orderMatch.index).trim();
  }
  if (!/^[^()]*$/.test(text.replace(/\bIN\s*\([^)]*\)/gi, ''))) return null; // grouping parens unsupported in basic mode
  if (/\bOR\b/i.test(text)) return null;
  const parts = text.split(/\s+AND\s+/i).filter(Boolean);
  if (parts.length === 0) return null;
  const conditions: ConditionRow[] = [];
  for (const part of parts) {
    const emptyMatch = part.match(/^([A-Za-z]+)\s+IS\s+(NOT\s+)?EMPTY$/i);
    if (emptyMatch) {
      if (!fieldNames.has(emptyMatch[1])) return null;
      conditions.push({ field: emptyMatch[1], operator: emptyMatch[2] ? 'IS NOT EMPTY' : 'IS EMPTY', value: '' });
      continue;
    }
    const inMatch = part.match(/^([A-Za-z]+)\s+IN\s*\((.+)\)$/i);
    if (inMatch) {
      if (!fieldNames.has(inMatch[1])) return null;
      const values = inMatch[2].split(',').map((v) => v.trim().replace(/^['"]|['"]$/g, ''));
      conditions.push({ field: inMatch[1], operator: 'IN', value: values.join(',') });
      continue;
    }
    const cmpMatch = part.match(/^([A-Za-z]+)\s*(=|!=|~|!~|>=|<=|>|<)\s*(.+)$/);
    if (!cmpMatch) return null;
    if (!fieldNames.has(cmpMatch[1])) return null;
    conditions.push({
      field: cmpMatch[1],
      operator: cmpMatch[2],
      value: cmpMatch[3].trim().replace(/^['"]|['"]$/g, ''),
    });
  }
  return { conditions, orderField, orderDir };
}

/** 维护查询模式、保存筛选器和结果选择状态。 */
export default function ItemNavigator({
  onSelect,
  initialRql,
}: {
  onSelect: (item: RqlItem) => void;
  initialRql?: string;
}) {
  const [searchParams, setSearchParams] = useSearchParams();
  const [mode, setMode] = useState<'basic' | 'advanced'>(
    searchParams.get('q') ? 'advanced' : 'basic',
  );
  const [rqlText, setRqlText] = useState(searchParams.get('q') ?? '');
  const [conditions, setConditions] = useState<ConditionRow[]>([
    { field: 'status', operator: '=', value: '' },
  ]);
  const [orderField, setOrderField] = useState('created');
  const [orderDir, setOrderDir] = useState<'ASC' | 'DESC'>('DESC');
  const [results, setResults] = useState<{ total: number; items: RqlItem[] } | null>(null);
  const [page, setPage] = useState(1);
  const [pageSize] = useState(25);
  const [error, setError] = useState<{ message: string; position: number | null } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [columns, setColumns] = useState<string[]>(() => {
    try {
      const stored = localStorage.getItem(COLUMN_STORAGE_KEY);
      if (stored) return JSON.parse(stored) as string[];
    } catch { /* ignore */ }
    return ['key', 'title', 'type', 'status', 'priority'];
  });
  const [sortOverride, setSortOverride] = useState<{ field: string; dir: 'ASC' | 'DESC' } | null>(null);
  const [savedFilters, setSavedFilters] = useState<SavedFilterT[]>([]);
  const [saveName, setSaveName] = useState('');
  const [saveShared, setSaveShared] = useState(false);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [bulkStatus, setBulkStatus] = useState('');
  const [bulkAssignee, setBulkAssignee] = useState('');
  const [bulkBusy, setBulkBusy] = useState(false);
  const [members, setMembers] = useState<MemberT[]>([]);
  const [nlEnabled, setNlEnabled] = useState(false);
  const [nlText, setNlText] = useState('');
  const [nlBusy, setNlBusy] = useState(false);
  const [nlError, setNlError] = useState('');
  const [nlExplanation, setNlExplanation] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const projectId = localStorage.getItem('selectedProjectId') || '';

  useEffect(() => {
    let active = true;
    setNlEnabled(false);
    if (!projectId || typeof projectsApi?.aiFeatures !== 'function') return () => { active = false; };
    projectsApi.aiFeatures(projectId).then((response) => {
      if (!active) return;
      const features = (response.data as { features?: { id: string; enabled: boolean }[] }).features || [];
      setNlEnabled(features.some((feature) => feature.id === 'search.semantic' && feature.enabled));
    }).catch(() => { if (active) setNlEnabled(false); });
    return () => { active = false; };
  }, [projectId]);

  const effectiveRql = useMemo(() => {
    if (sortOverride) {
      const base = mode === 'advanced' ? rqlText : buildRqlFromConditions(conditions, '', 'DESC');
      const stripped = base.replace(/\s+ORDER\s+BY\s+.+$/i, '').trim();
      if (!stripped) return '';
      return `${stripped} ORDER BY ${sortOverride.field} ${sortOverride.dir}`;
    }
    return mode === 'advanced' ? rqlText : buildRqlFromConditions(conditions, orderField, orderDir);
  }, [mode, rqlText, conditions, orderField, orderDir, sortOverride]);

  const loadFilters = useCallback(async () => {
    try {
      const res = await filtersApi.list(projectId);
      setSavedFilters((res.data as SavedFilterT[]) ?? []);
    } catch {
      setSavedFilters([]);
    }
  }, [projectId]);

  const execute = useCallback(
    async (rql: string, targetPage: number) => {
      const query = rql.trim();
      if (!query) {
        setResults(null);
        setError({ message: '请先构造查询条件', position: null });
        return;
      }
      setLoading(true);
      setError(null);
      setNotice(null);
      setSelectedIds(new Set());
      try {
        const res = await searchApi.rqlSearch({ rql: query, page: targetPage, page_size: pageSize });
        setResults(res.data as { total: number; items: RqlItem[] });
        setPage(targetPage);
        setSearchParams(
          (prev) => {
            const next = new URLSearchParams(prev);
            next.set('q', query);
            return next;
          },
          { replace: true },
        );
      } catch (err) {
        const detail = (
          err as { response?: { data?: { detail?: { message?: string; position?: number } | string } } }
        ).response?.data?.detail;
        if (typeof detail === 'object' && detail !== null) {
          setError({ message: detail.message ?? '查询失败', position: detail.position ?? null });
        } else if (typeof detail === 'string') {
          setError({ message: detail, position: null });
        } else {
          setError({ message: '查询失败，请重试', position: null });
        }
        setResults(null);
      } finally {
        setLoading(false);
      }
    },
    [pageSize, setSearchParams],
  );

  const executeNaturalLanguage = async () => {
    if (!projectId || !nlText.trim() || nlBusy) return;
    setNlBusy(true);
    setNlError('');
    setNlExplanation('');
    setError(null);
    try {
      const response = await searchApi.nlQuery({ query: nlText.trim(), project_id: projectId });
      const data = (response.data as { data?: { rql?: string; explanation?: string; total?: number; items?: RqlItem[] } }).data;
      if (!data?.rql || !Array.isArray(data.items)) throw new Error('AI 返回的查询无效');
      setRqlText(data.rql);
      setMode('advanced');
      setSortOverride(null);
      setSelectedIds(new Set());
      setResults({ total: Number(data.total || 0), items: data.items.slice(0, pageSize) });
      setPage(1);
      setNlExplanation(data.explanation || '已转换为经过校验的项目内 RQL 查询。');
      setSearchParams((previous) => {
        const next = new URLSearchParams(previous);
        next.set('q', data.rql || '');
        return next;
      }, { replace: true });
    } catch (reason) {
      const detail = (reason as { response?: { data?: { detail?: { message?: string } | string } } })?.response?.data?.detail;
      setNlError(typeof detail === 'string' ? detail : typeof detail === 'object' && detail?.message ? detail.message : reason instanceof Error ? reason.message : '自然语言搜索失败，请重试。');
      setResults(null);
    } finally {
      setNlBusy(false);
    }
  };

  useEffect(() => {
    void loadFilters();
    if (projectId) {
      teamsApi
        .listMembers(projectId)
        .then((res) => setMembers((res.data as MemberT[]) ?? []))
        .catch(() => setMembers([]));
    }
  }, [loadFilters, projectId]);

  // Initial execution for shared ?q= URLs (or a legacy ?type= filter translated
  // into RQL by the host page).
  useEffect(() => {
    const shared = searchParams.get('q') ?? initialRql;
    if (shared) {
      setMode('advanced');
      setRqlText(shared);
      void execute(shared, 1);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // JR-U10: live result list — remote edits/deletes refresh the current page
  // (own events are suppressed by the hook). RQL/page are read through refs
  // so the subscription does not need to re-open on every keystroke.
  const liveRqlRef = useRef('');
  liveRqlRef.current = effectiveRql;
  const livePageRef = useRef(1);
  livePageRef.current = page;
  const liveReloadTimer = useRef<number | null>(null);
  useProjectStream(projectId || null, {
    onEvent: useCallback(
      (event: ProjectStreamEvent) => {
        if (event.entity_type !== 'work_item') return;
        if (liveReloadTimer.current) window.clearTimeout(liveReloadTimer.current);
        liveReloadTimer.current = window.setTimeout(() => {
          liveReloadTimer.current = null;
          if (liveRqlRef.current.trim()) void execute(liveRqlRef.current, livePageRef.current);
        }, 500);
      },
      [execute],
    ),
  });
  useEffect(
    () => () => {
      if (liveReloadTimer.current) window.clearTimeout(liveReloadTimer.current);
    },
    [],
  );

  const switchToAdvanced = () => {
    const generated = buildRqlFromConditions(conditions, orderField, orderDir);
    setMode('advanced');
    setRqlText(generated || rqlText);
  };

  const switchToBasic = () => {
    const parsed = parseRqlToConditions(rqlText);
    if (parsed) {
      setConditions(parsed.conditions.length > 0 ? parsed.conditions : [{ field: 'status', operator: '=', value: '' }]);
      if (parsed.orderField) {
        setOrderField(parsed.orderField);
        setOrderDir(parsed.orderDir);
      }
      setMode('basic');
      setNotice(null);
    } else {
      setNotice('查询包含基础模式不支持的条件（OR/括号/函数），已保留高级模式');
    }
  };

  const headerSort = (field: string) => {
    const dir = sortOverride?.field === field && sortOverride.dir === 'ASC' ? 'DESC' : 'ASC';
    setSortOverride({ field, dir });
    const base = mode === 'advanced' ? rqlText : buildRqlFromConditions(conditions, '', 'DESC');
    const stripped = base.replace(/\s+ORDER\s+BY\s+.+$/i, '').trim();
    if (stripped) {
      const next = `${stripped} ORDER BY ${field} ${dir}`;
      if (mode === 'advanced') setRqlText(next);
      void execute(next, 1);
    }
  };

  const saveCurrent = async () => {
    const name = saveName.trim();
    if (!name) return;
    try {
      await filtersApi.save({
        name,
        rql: effectiveRql.trim() || rqlText.trim(),
        is_shared: saveShared,
        ...(projectId ? { project_id: projectId } : {}),
      });
      setSaveName('');
      setSaveShared(false);
      await loadFilters();
      setNotice(`筛选器「${name}」已保存`);
    } catch (err) {
      const detail = (
        err as { response?: { data?: { detail?: { message?: string } | string } } }
      ).response?.data?.detail;
      setNotice(typeof detail === 'object' && detail !== null ? detail.message ?? '保存失败' : '保存失败');
    }
  };

  const toggleFavorite = async (filter: SavedFilterT) => {
    try {
      await filtersApi.update(filter.id, { favorite: !filter.favorite });
      await loadFilters();
    } catch {
      setNotice('无法更新收藏状态');
    }
  };

  const applyFilter = (filter: SavedFilterT) => {
    if (!filter.rql) {
      setNotice(`筛选器「${filter.name}」包含无法迁移的旧条件，不能在导航器中使用`);
      return;
    }
    setMode('advanced');
    setRqlText(filter.rql);
    setSortOverride(null);
    void execute(filter.rql, 1);
  };

  const exportCsv = async () => {
    const query = (effectiveRql.trim() || rqlText.trim());
    if (!query) return;
    try {
      const res = await searchApi.rqlExport({ rql: query });
      const blob = new Blob([res.data as Blob], { type: 'text/csv' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'work_items_search.csv';
      link.click();
      URL.revokeObjectURL(url);
    } catch {
      setNotice('导出失败，请重试');
    }
  };

  const suggestForCaret = async () => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    const before = textarea.value.slice(0, textarea.selectionStart ?? 0);
    const word = (before.split(/[\s(]/).pop() ?? '').trim();
    if (!word) {
      setSuggestions([]);
      return;
    }
    try {
      const res = await searchApi.rqlSuggest(word);
      const data = res.data as { suggestions?: string[] };
      setSuggestions(data.suggestions ?? []);
    } catch {
      setSuggestions([]);
    }
  };

  const applySuggestion = (suggestion: string) => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    const caret = textarea.selectionStart ?? textarea.value.length;
    const before = textarea.value.slice(0, caret);
    const word = before.split(/[\s(]/).pop() ?? '';
    const next = textarea.value.slice(0, caret - word.length) + suggestion + textarea.value.slice(caret);
    setRqlText(next);
    setSuggestions([]);
  };

  const totalPages = results ? Math.max(1, Math.ceil(results.total / pageSize)) : 1;
  const visibleColumns = ALL_COLUMNS.filter((c) => c.always || columns.includes(c.value));

  const toggleSelected = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const allVisibleSelected =
    results != null && results.items.length > 0 && results.items.every((i) => selectedIds.has(i.id));

  const toggleSelectAll = () => {
    setSelectedIds((prev) => {
      if (results == null) return prev;
      if (results.items.every((i) => prev.has(i.id))) {
        const next = new Set(prev);
        for (const item of results.items) next.delete(item.id);
        return next;
      }
      const next = new Set(prev);
      for (const item of results.items) next.add(item.id);
      return next;
    });
  };

  const applyBulkEdit = async () => {
    if (selectedIds.size === 0 || bulkBusy) return;
    const payload: Record<string, unknown> = { ids: [...selectedIds] };
    if (bulkStatus) payload.status = bulkStatus;
    if (bulkAssignee) payload.owner_id = bulkAssignee;
    if (!bulkStatus && !bulkAssignee) {
      setNotice('请选择要批量应用的字段（状态或负责人）');
      return;
    }
    setBulkBusy(true);
    setNotice(null);
    try {
      await workItemsApi.bulkEdit(payload);
      setSelectedIds(new Set());
      setBulkStatus('');
      setBulkAssignee('');
      const query = (effectiveRql.trim() || rqlText.trim());
      if (query) await execute(query, page);
      setNotice(`已批量更新 ${selectedIds.size} 个事项`);
    } catch (err) {
      const detail = (
        err as { response?: { data?: { detail?: { errors?: Array<{ reason?: string }>; message?: string } | string } } }
      ).response?.data?.detail;
      if (typeof detail === 'object' && detail !== null) {
        const reason = detail.errors?.[0]?.reason;
        setNotice(reason ? `批量编辑被拒绝：${reason}（未做任何修改）` : detail.message ?? '批量编辑失败，未做任何修改');
      } else if (typeof detail === 'string') {
        setNotice(`批量编辑被拒绝：${detail}`);
      } else {
        setNotice('批量编辑失败，请重试');
      }
    } finally {
      setBulkBusy(false);
    }
  };

  const renderNaturalLanguageSearch = () => (
    nlEnabled && <section className="rounded-lg border border-indigo-100 bg-indigo-50 dark:bg-indigo-950/60 p-3" aria-label="自然语言搜索">
      <label className="block text-sm font-medium text-indigo-900 dark:text-indigo-200" htmlFor="natural-language-query">自然语言搜索</label>
      <div className="mt-2 flex flex-col gap-2 sm:flex-row">
        <input id="natural-language-query" aria-label="自然语言搜索" value={nlText} onChange={(event) => setNlText(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter') void executeNaturalLanguage(); }} placeholder="例如：找出本周更新的高优先级缺陷" className="min-w-0 flex-1 rounded border border-indigo-200 bg-white dark:bg-gray-800 px-3 py-2 text-sm" />
        <button type="button" disabled={nlBusy || !nlText.trim()} onClick={() => void executeNaturalLanguage()} className="rounded bg-indigo-700 px-3 py-2 text-sm text-white disabled:opacity-50">{nlBusy ? '正在转换…' : '转换并搜索'}</button>
      </div>
      {nlExplanation && <p role="status" className="mt-2 text-xs text-indigo-800 dark:text-indigo-200">{nlExplanation}</p>}
      {nlError && <p role="alert" className="mt-2 text-xs text-red-700">{nlError}</p>}
    </section>
  );

  const renderAdvancedSearch = () => (
    mode === 'advanced' && (
      <div className="rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-3" data-testid="advanced-panel">
        <textarea
          ref={textareaRef}
          value={rqlText}
          data-testid="rql-input"
          onChange={(e) => setRqlText(e.target.value)}
          onKeyUp={suggestForCaret}
          rows={3}
          placeholder="例如: type = 'bug' AND status IN ('needs_triage', 'in_progress') ORDER BY priority ASC"
          className="w-full rounded border border-gray-200 dark:border-gray-700 p-2 font-mono text-sm outline-none focus:border-indigo-400"
        />
        {suggestions.length > 0 && (
          <div className="mt-1 flex flex-wrap gap-1" data-testid="rql-suggestions">
            {suggestions.map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => applySuggestion(s)}
                className="rounded bg-indigo-50 dark:bg-indigo-950 px-2 py-0.5 text-xs text-indigo-700 dark:text-indigo-300"
              >
                {s}
              </button>
            ))}
          </div>
        )}
        {error?.position != null && (
          <p className="mt-1 text-xs text-red-600" data-testid="rql-error-position">
            位置 {error.position}：{error.message}
          </p>
        )}
        <div className="mt-2 flex items-center gap-2">
          <button
            type="button"
            data-testid="run-search-advanced"
            onClick={() => { setSortOverride(null); void execute(rqlText, 1); }}
            className="rounded bg-indigo-600 px-4 py-1.5 text-sm text-white hover:bg-indigo-700"
          >
            搜索
          </button>
          <span className="text-xs text-gray-400">语法见 docs/rql.md；结果按您的权限过滤</span>
        </div>
      </div>
    )
  );

  return (
    <div className="space-y-3" data-testid="item-navigator">
      {/* Mode toolbar */}
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          data-testid="mode-basic"
          onClick={() => mode === 'advanced' && switchToBasic()}
          className={`rounded px-3 py-1.5 text-sm ${mode === 'basic' ? 'bg-gray-900 text-white' : 'border border-gray-200 dark:border-gray-700 text-gray-600 dark:text-gray-300'}`}
        >
          基础模式
        </button>
        <button
          type="button"
          data-testid="mode-advanced"
          onClick={() => mode === 'basic' && switchToAdvanced()}
          className={`rounded px-3 py-1.5 text-sm ${mode === 'advanced' ? 'bg-gray-900 text-white' : 'border border-gray-200 dark:border-gray-700 text-gray-600 dark:text-gray-300'}`}
        >
          高级模式 (RQL)
        </button>
        <div className="ml-auto flex items-center gap-2">
          <div className="flex items-center gap-1 rounded border border-gray-200 dark:border-gray-700 px-2 py-1 text-xs">
            {ALL_COLUMNS.filter((c) => !c.always).map((c) => (
              <label key={c.value} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={columns.includes(c.value)}
                  onChange={(e) => {
                    const next = e.target.checked
                      ? [...columns, c.value]
                      : columns.filter((v) => v !== c.value);
                    setColumns(next);
                    localStorage.setItem(COLUMN_STORAGE_KEY, JSON.stringify(next));
                  }}
                  data-testid={`column-toggle-${c.value}`}
                />
                {c.label}
              </label>
            ))}
          </div>
          <button
            type="button"
            data-testid="export-csv"
            onClick={exportCsv}
            className="rounded border border-gray-300 dark:border-gray-600 px-3 py-1.5 text-sm text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700"
          >
            导出 CSV
          </button>
        </div>
      </div>

      {renderNaturalLanguageSearch()}

      {/* Basic mode */}
      {mode === 'basic' && (
        <div className="rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-3" data-testid="basic-panel">
          {conditions.map((cond, idx) => {
            const fieldDef = BASIC_FIELDS.find((f) => f.value === cond.field) ?? BASIC_FIELDS[0];
            return (
              <div key={idx} className="mb-2 flex items-center gap-2">
                <select
                  value={cond.field}
                  data-testid={`cond-field-${idx}`}
                  onChange={(e) => {
                    const next = [...conditions];
                    next[idx] = { ...cond, field: e.target.value, operator: '=' };
                    setConditions(next);
                  }}
                  className="rounded border border-gray-200 dark:border-gray-700 px-2 py-1.5 text-sm"
                >
                  {BASIC_FIELDS.map((f) => (
                    <option key={f.value} value={f.value}>{f.label}</option>
                  ))}
                </select>
                <select
                  value={cond.operator}
                  data-testid={`cond-op-${idx}`}
                  onChange={(e) => {
                    const next = [...conditions];
                    next[idx] = { ...cond, operator: e.target.value };
                    setConditions(next);
                  }}
                  className="rounded border border-gray-200 dark:border-gray-700 px-2 py-1.5 text-sm"
                >
                  {fieldDef.operators.map((op) => (
                    <option key={op} value={op}>{op}</option>
                  ))}
                </select>
                {!cond.operator.startsWith('IS ') && (
                  <input
                    value={cond.value}
                    data-testid={`cond-value-${idx}`}
                    placeholder="值（IN 用英文逗号分隔）"
                    onChange={(e) => {
                      const next = [...conditions];
                      next[idx] = { ...cond, value: e.target.value };
                      setConditions(next);
                    }}
                    className="flex-1 rounded border border-gray-200 dark:border-gray-700 px-2 py-1.5 text-sm"
                  />
                )}
                <button
                  type="button"
                  data-testid={`cond-remove-${idx}`}
                  onClick={() => setConditions(conditions.filter((_, i) => i !== idx))}
                  className="rounded px-2 py-1 text-xs text-gray-400 hover:text-red-500"
                >
                  删除
                </button>
              </div>
            );
          })}
          <div className="flex items-center gap-2">
            <button
              type="button"
              data-testid="cond-add"
              onClick={() => setConditions([...conditions, { field: 'type', operator: '=', value: '' }])}
              className="rounded border border-gray-200 dark:border-gray-700 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-300"
            >
              添加条件
            </button>
            <select
              value={orderField}
              data-testid="order-field"
              onChange={(e) => setOrderField(e.target.value)}
              className="rounded border border-gray-200 dark:border-gray-700 px-2 py-1.5 text-sm"
            >
              {SORTABLE_FIELDS.map((f) => (
                <option key={f.value} value={f.value}>按{f.label}排序</option>
              ))}
            </select>
            <select
              value={orderDir}
              data-testid="order-dir"
              onChange={(e) => setOrderDir(e.target.value as 'ASC' | 'DESC')}
              className="rounded border border-gray-200 dark:border-gray-700 px-2 py-1.5 text-sm"
            >
              <option value="DESC">倒序</option>
              <option value="ASC">正序</option>
            </select>
            <button
              type="button"
              data-testid="run-search"
              onClick={() => { setSortOverride(null); void execute(buildRqlFromConditions(conditions, orderField, orderDir), 1); }}
              className="rounded bg-indigo-600 px-4 py-1.5 text-sm text-white hover:bg-indigo-700"
            >
              搜索
            </button>
          </div>
        </div>
      )}

      {/* Advanced mode */}
      {renderAdvancedSearch()}

      {notice && <p className="text-sm text-amber-700" data-testid="navigator-notice">{notice}</p>}
      {error && !error.position && (
        <p className="text-sm text-red-600" data-testid="navigator-error">{error.message}</p>
      )}

      {/* Saved filters */}
      <div className="flex flex-wrap items-center gap-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-slate-50 p-2" data-testid="saved-filters">
        <span className="text-xs font-medium text-gray-500 dark:text-gray-400">保存的过滤器：</span>
        {savedFilters.length === 0 && <span className="text-xs text-gray-400">暂无</span>}
        {savedFilters.map((f) => (
          <span key={f.id} className="flex items-center gap-1 rounded-full bg-white dark:bg-gray-800 px-2 py-1 text-xs shadow-sm">
            <button
              type="button"
              data-testid={`apply-filter-${f.id}`}
              onClick={() => applyFilter(f)}
              className="text-gray-700 dark:text-gray-200 hover:text-indigo-600"
            >
              {f.favorite ? '★ ' : ''}{f.name}{f.is_shared ? ' · 共享' : ''}
            </button>
            <button
              type="button"
              data-testid={`favorite-filter-${f.id}`}
              onClick={() => toggleFavorite(f)}
              className="text-amber-400 hover:text-amber-500"
              aria-label={f.favorite ? '取消收藏' : '收藏'}
            >
              {f.favorite ? '★' : '☆'}
            </button>
          </span>
        ))}
        <span className="mx-2 h-4 w-px bg-gray-200" />
        <input
          value={saveName}
          onChange={(e) => setSaveName(e.target.value)}
          placeholder="保存当前查询为…"
          data-testid="save-filter-name"
          className="rounded border border-gray-200 dark:border-gray-700 px-2 py-1 text-xs"
        />
        <label className="flex items-center gap-1 text-xs text-gray-600 dark:text-gray-300">
          <input type="checkbox" checked={saveShared} onChange={(e) => setSaveShared(e.target.checked)} data-testid="save-filter-shared" />
          项目共享
        </label>
        <button
          type="button"
          data-testid="save-filter"
          onClick={saveCurrent}
          className="rounded bg-gray-900 px-3 py-1 text-xs text-white"
        >
          保存
        </button>
      </div>

      {/* Bulk edit bar (JR-U07) */}
      {selectedIds.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-indigo-200 bg-indigo-50 dark:bg-indigo-950 p-2" data-testid="bulk-bar">
          <span className="text-xs font-medium text-indigo-900 dark:text-indigo-200" data-testid="bulk-count">已选 {selectedIds.size} 项</span>
          <select
            value={bulkStatus}
            data-testid="bulk-status-select"
            onChange={(e) => setBulkStatus(e.target.value)}
            className="rounded border border-gray-200 dark:border-gray-700 px-2 py-1 text-sm"
          >
            <option value="">状态：不修改</option>
            {ALL_STATUSES.map((s) => (
              <option key={s} value={s}>{STATUS_LABELS[s] ?? s}</option>
            ))}
          </select>
          <select
            value={bulkAssignee}
            data-testid="bulk-assignee-select"
            onChange={(e) => setBulkAssignee(e.target.value)}
            className="rounded border border-gray-200 dark:border-gray-700 px-2 py-1 text-sm"
          >
            <option value="">负责人：不修改</option>
            {members.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {m.full_name || m.username || m.user_id.slice(0, 8)}
              </option>
            ))}
          </select>
          <button
            type="button"
            data-testid="bulk-apply"
            disabled={bulkBusy}
            onClick={() => void applyBulkEdit()}
            className="rounded bg-indigo-600 px-3 py-1 text-sm text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            批量应用
          </button>
          <button
            type="button"
            data-testid="bulk-clear"
            onClick={() => setSelectedIds(new Set())}
            className="rounded border border-gray-300 dark:border-gray-600 px-3 py-1 text-sm text-gray-600 dark:text-gray-300"
          >
            取消选择
          </button>
        </div>
      )}

      {/* Results table */}
      {results && (
        <div className="overflow-hidden rounded-lg border border-gray-200 dark:border-gray-700" data-testid="results-table">
          <table className="w-full text-sm text-gray-900 dark:text-gray-100">
            <thead className="bg-gray-50 dark:bg-gray-850 text-left text-xs text-gray-500 dark:text-gray-400">
              <tr>
                <th className="w-8 px-2 py-2">
                  <input
                    type="checkbox"
                    aria-label="全选本页"
                    data-testid="select-all"
                    checked={allVisibleSelected}
                    onChange={toggleSelectAll}
                  />
                </th>
                {visibleColumns.map((c) => (
                  <th key={c.value} className="px-3 py-2">
                    {SORTABLE_FIELDS.some((f) => f.value === c.value) || c.value === 'updated_at' || c.value === 'created_at' ? (
                      <button
                        type="button"
                        data-testid={`sort-by-${c.value}`}
                        onClick={() => headerSort(c.value === 'updated_at' ? 'updated' : c.value)}
                        className="hover:text-gray-800 dark:hover:text-gray-100"
                      >
                        {c.label}
                        {sortOverride?.field === (c.value === 'updated_at' ? 'updated' : c.value) && (sortOverride.dir === 'ASC' ? ' ↑' : ' ↓')}
                      </button>
                    ) : (
                      c.label
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {results.items.map((item) => (
                <tr
                  key={item.id}
                  data-testid={`result-row-${item.key}`}
                  onClick={() => onSelect(item as unknown as Parameters<typeof onSelect>[0])}
                  className="cursor-pointer border-t border-gray-100 dark:border-gray-700 hover:bg-indigo-50 dark:hover:bg-indigo-950"
                >
                  <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                    <input
                      type="checkbox"
                      aria-label={`选择 ${item.key}`}
                      data-testid={`row-select-${item.key}`}
                      checked={selectedIds.has(item.id)}
                      onChange={() => toggleSelected(item.id)}
                    />
                  </td>
                  {visibleColumns.map((c) => (
                    <td key={c.value} className="px-3 py-2">
                      {c.value === 'type' ? (TYPE_LABELS[item.type] ?? item.type)
                        : c.value === 'status' ? (STATUS_LABELS[item.status] ?? item.status)
                        : c.value === 'priority' ? (PRIORITY_LABELS[item.priority ?? ''] ?? '—')
                        : c.value === 'story_points' ? (item.story_points ?? '—')
                        : c.value === 'updated_at' ? new Date(item.updated_at).toLocaleDateString()
                        : item[c.value as keyof RqlItem] as string}
                    </td>
                  ))}
                </tr>
              ))}
              {results.items.length === 0 && (
                <tr><td className="px-3 py-6 text-center text-gray-400" colSpan={visibleColumns.length + 1}>没有匹配的事项</td></tr>
              )}
            </tbody>
          </table>
          <div className="flex items-center justify-between border-t border-gray-100 dark:border-gray-700 px-3 py-2 text-xs text-gray-500 dark:text-gray-400">
            <span data-testid="results-total">共 {results.total} 条</span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                data-testid="page-prev"
                disabled={page <= 1}
                onClick={() => void execute(mode === 'advanced' ? rqlText : buildRqlFromConditions(conditions, '', 'DESC'), page - 1)}
                className="rounded border border-gray-200 dark:border-gray-700 px-2 py-0.5 disabled:opacity-40"
              >
                上一页
              </button>
              <span data-testid="page-indicator">{page} / {totalPages}</span>
              <button
                type="button"
                data-testid="page-next"
                disabled={page >= totalPages}
                onClick={() => void execute(mode === 'advanced' ? rqlText : buildRqlFromConditions(conditions, '', 'DESC'), page + 1)}
                className="rounded border border-gray-200 dark:border-gray-700 px-2 py-0.5 disabled:opacity-40"
              >
                下一页
              </button>
            </div>
          </div>
        </div>
      )}
      {loading && <p className="text-sm text-gray-400" data-testid="navigator-loading">查询中…</p>}
    </div>
  );
}
