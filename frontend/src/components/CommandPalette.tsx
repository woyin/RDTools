/** Command palette for project-scoped search, shortcuts, and recent items. */
import { useCallback, useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  BookOpen, Bug, ClipboardList, FileText, LayoutDashboard, Map, Plus, Search as SearchIcon,
  Settings, Zap, type LucideIcon,
} from 'lucide-react';
import { searchApi, workItemsApi } from '../api/client';
import {
  readRecentWorkItems, rememberRecentWorkItem,
  type RecentWorkItem,
} from '../lib/recentWorkItems';

type CommandItem = {
  id?: string | number;
  entity_id?: string | number;
  entity_type?: string;
  label?: string;
  title?: string;
  subtitle?: string;
  status?: string;
  key?: string;
  icon?: LucideIcon;
  action?: string;
};

type Props = {
  projectId: string;
  userId: string;
  onQuickCreate: () => void;
};

const entityIcons: Record<string, LucideIcon> = {
  work_item: ClipboardList,
  requirement: FileText,
  wiki_page: BookOpen,
  issue: Bug,
  comment: FileText,
};

const entityLabels: Record<string, string> = {
  work_item: '事项',
  requirement: '需求事项',
  wiki_page: 'Wiki',
  issue: '缺陷事项',
  comment: '评论',
};

const quickActions: CommandItem[] = [
  { id: 'create-wi', label: '创建事项', icon: Plus, action: 'quick-create' },
  { id: 'go-dashboard', label: '前往仪表盘', icon: LayoutDashboard, action: '/dashboard' },
  { id: 'go-value-map', label: '价值地图', icon: Map, action: '/value-map' },
  { id: 'go-ai', label: 'AI 助手', icon: Zap, action: '/ai' },
  { id: 'go-wiki', label: '知识库', icon: BookOpen, action: '/wiki' },
  { id: 'go-integrations', label: '集成管理', icon: Settings, action: '/integrations' },
];

function apiError(error: unknown): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? detail : '搜索失败，请检查项目权限后重试';
}

export default function CommandPalette({ projectId, userId, onQuickCreate }: Props) {
  const [isOpen, setIsOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<CommandItem[]>([]);
  const [recentItems, setRecentItems] = useState<RecentWorkItem[]>([]);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const inputRef = useRef<HTMLInputElement | null>(null);
  const navigate = useNavigate();

  const open = useCallback(() => {
    setIsOpen(true);
    setQuery('');
    setResults([]);
    setError('');
    setSelectedIndex(0);
    setRecentItems(readRecentWorkItems(userId));
  }, [userId]);
  const close = useCallback(() => {
    setIsOpen(false);
    setQuery('');
    setResults([]);
    setError('');
  }, []);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        if (isOpen) close(); else open();
      }
      if (event.key === 'Escape' && isOpen) close();
    };
    document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, [isOpen, open, close]);

  useEffect(() => {
    if (isOpen) window.setTimeout(() => inputRef.current?.focus(), 0);
  }, [isOpen]);

  useEffect(() => {
    const trimmed = query.trim();
    if (!isOpen || !trimmed) {
      setResults([]);
      setError('');
      return;
    }
    let active = true;
    const timer = window.setTimeout(async () => {
      setLoading(true);
      setError('');
      try {
        const keyMatch = trimmed.match(/^[A-Z][A-Z0-9]*-\d+$/i);
        if (keyMatch) {
          const response = await workItemsApi.getByKey(trimmed);
          if (!active) return;
          const item = response.data as { id: string; key?: string; canonical_key?: string; title: string; status?: string };
          setResults([{
            id: item.id,
            entity_id: item.id,
            entity_type: 'work_item',
            title: item.title,
            key: item.canonical_key || item.key,
            status: item.status,
          }]);
        } else if (!projectId) {
          setResults([]);
          setError('先在顶部选择项目，再搜索事项');
        } else {
          const response = await searchApi.quick(trimmed, projectId, 8);
          if (!active) return;
          setResults((response.data || []) as CommandItem[]);
        }
        setSelectedIndex(0);
      } catch (reason) {
        if (active) {
          setResults([]);
          setError(apiError(reason));
        }
      } finally {
        if (active) setLoading(false);
      }
    }, 200);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [isOpen, projectId, query]);

  const selectItem = async (item: CommandItem) => {
    if (item.action === 'quick-create') {
      close();
      onQuickCreate();
      return;
    }
    if (item.action) {
      close();
      navigate(item.action);
      return;
    }
    if (item.entity_type === 'wiki_page') {
      close();
      navigate(`/wiki?page=${item.entity_id}`);
      return;
    }
    if (item.entity_type === 'work_item' || item.entity_type === 'requirement' || item.entity_type === 'issue') {
      try {
        const response = item.key
          ? await workItemsApi.getByKey(item.key)
          : await workItemsApi.get(String(item.entity_id));
        const workItem = response.data as {
          id: string; key?: string; canonical_key?: string; title: string; status?: string; project_id?: string;
        };
        const key = workItem.canonical_key || workItem.key;
        if (!key) throw new Error('事项编号不可用');
        rememberRecentWorkItem(userId, {
          id: workItem.id,
          key,
          title: workItem.title,
          project_id: String(workItem.project_id || projectId),
        });
        close();
        navigate(`/browse/${encodeURIComponent(key)}`);
      } catch (reason) {
        setError(apiError(reason));
      }
      return;
    }
    if (item.entity_type === 'comment') {
      setError('评论搜索结果没有可直接打开的事项链接');
    }
  };

  const displayItems: CommandItem[] = query.trim()
    ? results.map((result) => ({
        ...result,
        id: result.entity_id || result.id,
        label: result.title || result.label,
        icon: entityIcons[result.entity_type || ''] || FileText,
        subtitle: entityLabels[result.entity_type || ''] || result.entity_type,
      }))
    : [
        ...quickActions.map((action) => ({ ...action, subtitle: '快捷操作' })),
        ...recentItems.map((item) => ({
          id: `recent-${item.id}`,
          entity_id: item.id,
          entity_type: 'work_item',
          label: item.title,
          title: item.title,
          key: item.key,
          subtitle: `最近浏览 · ${item.key}`,
          icon: ClipboardList,
        })),
      ];

  const handleKeyDown = (event: ReactKeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setSelectedIndex((index) => Math.min(index + 1, Math.max(displayItems.length - 1, 0)));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setSelectedIndex((index) => Math.max(index - 1, 0));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      const item = displayItems[selectedIndex];
      if (item) void selectItem(item);
    }
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-[15vh]" onClick={close}>
      <div className="absolute inset-0 bg-black/40 backdrop-blur-sm" />
      <section role="dialog" aria-modal="true" aria-label="命令面板" className="relative w-full max-w-lg overflow-hidden rounded-xl border border-gray-200 bg-white shadow-2xl dark:border-gray-700 dark:bg-gray-850" onClick={(event) => event.stopPropagation()}>
        <div className="flex items-center gap-3 border-b border-gray-100 px-4 py-3 dark:border-gray-700">
          <SearchIcon className="h-5 w-5 shrink-0 text-gray-400" />
          <input
            ref={inputRef}
            type="text"
            aria-label="搜索事项或输入事项编号"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="搜索当前项目，或输入 PROJ-123"
            className="flex-1 bg-transparent text-sm outline-none placeholder-gray-400"
          />
          <kbd className="rounded border border-gray-200 bg-gray-100 px-1.5 py-0.5 text-[10px] text-gray-500">ESC</kbd>
        </div>
        <div className="max-h-96 overflow-y-auto py-2">
          {loading && <div role="status" className="px-4 py-3 text-center text-sm text-gray-400">搜索中…</div>}
          {error && <p role="alert" className="px-4 py-3 text-sm text-red-600">{error}</p>}
          {!loading && !error && !query.trim() && (
            <div className="px-3 py-1 text-[11px] font-semibold uppercase tracking-wider text-gray-400">快捷操作</div>
          )}
          {!loading && !error && query.trim() && displayItems.length === 0 && (
            <div className="px-4 py-6 text-center text-sm text-gray-400">未找到匹配事项</div>
          )}
          {displayItems.map((item, index) => {
            const Icon = item.icon || FileText;
            return (
              <div key={item.id || item.entity_id || index}>
                {!query.trim() && recentItems.length > 0 && index === quickActions.length && (
                  <div className="border-t border-gray-100 px-3 pb-1 pt-3 text-[11px] font-semibold uppercase tracking-wider text-gray-400 dark:border-gray-700">最近浏览</div>
                )}
                <button
                  type="button"
                  className={`flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors ${index === selectedIndex ? 'bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-200' : 'text-gray-700 hover:bg-gray-50 dark:text-gray-200 dark:hover:bg-gray-800'}`}
                  onClick={() => void selectItem(item)}
                  onMouseEnter={() => setSelectedIndex(index)}
                >
                  <Icon className="h-4 w-4 shrink-0 opacity-60" />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium">{item.label}</div>
                    {item.subtitle && <div className="text-xs text-gray-400">{item.subtitle}{item.status && <span className="ml-2 rounded bg-gray-100 px-1.5 py-0.5 text-[10px]">{item.status}</span>}</div>}
                  </div>
                </button>
              </div>
            );
          })}
        </div>
        <div className="flex items-center gap-4 border-t border-gray-100 px-4 py-2 text-[11px] text-gray-400 dark:border-gray-700">
          <span><kbd className="rounded border border-gray-200 bg-gray-100 px-1">↑↓</kbd> 导航</span>
          <span><kbd className="rounded border border-gray-200 bg-gray-100 px-1">↵</kbd> 选择</span>
          <span><kbd className="rounded border border-gray-200 bg-gray-100 px-1">esc</kbd> 关闭</span>
        </div>
      </section>
    </div>
  );
}
