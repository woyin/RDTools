/**
 * Command Palette (Cmd+K / Ctrl+K) — quick search and navigation.
 */
import { useState, useEffect, useRef, useCallback, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { Search as SearchIcon, ClipboardList, FileText, BookOpen, Bug, Plus, LayoutDashboard, Settings, Zap, Map, type LucideIcon } from 'lucide-react';
import { searchApi } from '../api/client';

type CommandItem = {
  id?: string | number;
  entity_id?: string | number;
  entity_type?: string;
  label?: string;
  title?: string;
  subtitle?: string;
  status?: string;
  icon?: LucideIcon;
  action?: string;
};

const entityIcons: Record<string, LucideIcon> = {
  work_item: ClipboardList,
  requirement: FileText,
  wiki_page: BookOpen,
  issue: Bug,
  comment: FileText,
};

const entityLabels: Record<string, string> = {
  work_item: '工作项',
  requirement: '需求',
  wiki_page: 'Wiki',
  issue: '问题',
  comment: '评论',
};

const quickActions = [
  { id: 'create-wi', label: '创建工作项', icon: Plus, action: '/work-items?create=1' },
  { id: 'go-dashboard', label: '前往仪表盘', icon: LayoutDashboard, action: '/dashboard' },
  { id: 'go-value-map', label: '价值地图', icon: Map, action: '/value-map' },
  { id: 'go-ai', label: 'AI 助手', icon: Zap, action: '/ai' },
  { id: 'go-ai-sdlc', label: 'AI SDLC', icon: Zap, action: '/ai-sdlc' },
  { id: 'go-wiki', label: '知识库', icon: BookOpen, action: '/wiki' },
  { id: 'go-integrations', label: '集成管理', icon: Settings, action: '/integrations' },
];

export default function CommandPalette() {
  const [isOpen, setIsOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<CommandItem[]>([]);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [loading, setLoading] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const navigate = useNavigate();

  const open = useCallback(() => { setIsOpen(true); setQuery(''); setResults([]); setSelectedIndex(0); }, []);
  const close = useCallback(() => { setIsOpen(false); setQuery(''); setResults([]); }, []);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') { e.preventDefault(); if (isOpen) close(); else open(); }
      if (e.key === 'Escape' && isOpen) close();
    };
    document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, [isOpen, open, close]);

  useEffect(() => { if (isOpen && inputRef.current) setTimeout(() => inputRef.current?.focus(), 50); }, [isOpen]);

  useEffect(() => {
    if (!query.trim()) { setResults([]); return; }
    const timer = setTimeout(async () => {
      setLoading(true);
      try {
        const res = await searchApi.quick(query.trim(), 8);
        setResults(res.data);
        setSelectedIndex(0);
      } catch { setResults([]); }
      finally { setLoading(false); }
    }, 200);
    return () => clearTimeout(timer);
  }, [query]);

  const selectItem = (item: CommandItem) => {
    close();
    if (item.action) navigate(item.action);
    else if (item.entity_type === 'work_item') navigate(`/work-items?id=${item.entity_id}`);
    else if (item.entity_type === 'requirement') navigate(`/requirements?id=${item.entity_id}`);
    else if (item.entity_type === 'wiki_page') navigate(`/wiki?page=${item.entity_id}`);
    else if (item.entity_type === 'issue') navigate(`/issues?id=${item.entity_id}`);
  };

  const handleKeyDown = (e: ReactKeyboardEvent<HTMLInputElement>) => {
    const allItems: CommandItem[] = query.trim() ? results : quickActions;
    if (e.key === 'ArrowDown') { e.preventDefault(); setSelectedIndex(i => Math.min(i + 1, allItems.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setSelectedIndex(i => Math.max(i - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); if (allItems[selectedIndex]) selectItem(allItems[selectedIndex]); }
  };

  if (!isOpen) return null;

  const displayItems: CommandItem[] = query.trim()
    ? results.map((r): CommandItem => ({ id: r.entity_id, label: r.title, icon: entityIcons[r.entity_type || ''] || FileText, subtitle: entityLabels[r.entity_type || ''] || r.entity_type, status: r.status, ...r }))
    : quickActions.map((a): CommandItem => ({ ...a, subtitle: '快捷操作' }));

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-[15vh]" onClick={close}>
      <div className="absolute inset-0 bg-black/40 backdrop-blur-sm" />
      <div className="relative w-full max-w-lg bg-white rounded-xl shadow-2xl border border-gray-200 overflow-hidden" onClick={e => e.stopPropagation()}>
        <div className="flex items-center gap-3 px-4 py-3 border-b border-gray-100">
          <SearchIcon className="w-5 h-5 text-gray-400 shrink-0" />
          <input ref={inputRef} type="text" value={query} onChange={e => setQuery(e.target.value)} onKeyDown={handleKeyDown}
            placeholder="搜索工作项、需求、Wiki... 或输入操作" className="flex-1 text-sm bg-transparent outline-none placeholder-gray-400" />
          <kbd className="hidden sm:inline-block px-1.5 py-0.5 text-[10px] font-medium text-gray-400 bg-gray-100 rounded border border-gray-200">ESC</kbd>
        </div>
        <div className="max-h-80 overflow-y-auto py-2">
          {loading && <div className="px-4 py-3 text-sm text-gray-400 text-center">搜索中...</div>}
          {!loading && !query.trim() && <div className="px-3 py-1 text-[11px] font-semibold text-gray-400 uppercase tracking-wider">快捷操作</div>}
          {!loading && query.trim() && displayItems.length === 0 && <div className="px-4 py-6 text-sm text-gray-400 text-center">未找到匹配结果</div>}
          {displayItems.map((item, idx) => {
            const Icon = item.icon || FileText;
            return (
              <button key={item.id || item.entity_id || idx}
                className={`w-full flex items-center gap-3 px-4 py-2.5 text-left transition-colors ${idx === selectedIndex ? 'bg-blue-50 text-blue-700' : 'text-gray-700 hover:bg-gray-50'}`}
                onClick={() => selectItem(item)} onMouseEnter={() => setSelectedIndex(idx)}>
                <Icon className="w-4 h-4 shrink-0 opacity-60" />
                <div className="flex-1 min-w-0">
                  <div className="text-sm font-medium truncate">{item.label}</div>
                  {item.subtitle && <div className="text-xs text-gray-400">{item.subtitle}{item.status && <span className="ml-2 px-1.5 py-0.5 bg-gray-100 rounded text-[10px]">{item.status}</span>}</div>}
                </div>
              </button>
            );
          })}
        </div>
        <div className="flex items-center gap-4 px-4 py-2 border-t border-gray-100 text-[11px] text-gray-400">
          <span><kbd className="px-1 py-0.5 bg-gray-100 rounded border border-gray-200">↑↓</kbd> 导航</span>
          <span><kbd className="px-1 py-0.5 bg-gray-100 rounded border border-gray-200">↵</kbd> 选择</span>
          <span><kbd className="px-1 py-0.5 bg-gray-100 rounded border border-gray-200">esc</kbd> 关闭</span>
        </div>
      </div>
    </div>
  );
}
