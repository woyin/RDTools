import { useState } from 'react';
import {
  Plus, Search, ChevronRight, ChevronDown, FileText, FolderOpen, FolderClosed,
} from 'lucide-react';
import type { WikiPage, WikiProject, WikiSpace } from './markdown';

// ─── Page Tree Node ──────────────────────────────────────────────────────────
export function PageTreeNode({ page, pages, level, activePageId, onSelect }: {
  page: WikiPage;
  pages: WikiPage[];
  level: number;
  activePageId?: string | number | null;
  onSelect: (page: WikiPage) => void;
}) {
  const [expanded, setExpanded] = useState(true);
  const children = pages.filter((p) => p.parent_id === page.id);
  const hasChildren = children.length > 0;
  const isActive = activePageId === page.id;

  return (
    <div>
      <div
        className={`flex items-center gap-1.5 py-1.5 px-2 rounded-md cursor-pointer text-sm transition-colors ${
          isActive ? 'bg-indigo-100 text-indigo-700 font-medium' : 'text-gray-700 hover:bg-gray-100'
        }`}
        style={{ paddingLeft: `${level * 16 + 8}px` }}
        onClick={() => onSelect(page)}
      >
        {hasChildren ? (
          <button onClick={(e) => { e.stopPropagation(); setExpanded(!expanded); }} className="p-0.5 hover:bg-gray-200 rounded">
            {expanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
          </button>
        ) : (
          <span className="w-4.5" />
        )}
        <FileText className="w-3.5 h-3.5 shrink-0 opacity-60" />
        <span className="truncate">{page.title}</span>
      </div>
      {expanded && children.map((child) => (
        <PageTreeNode key={child.id} page={child} pages={pages} level={level + 1} activePageId={activePageId} onSelect={onSelect} />
      ))}
    </div>
  );
}

// ─── Sidebar ─────────────────────────────────────────────────────────────────
export default function WikiSidebar({
  projects, selectedProjectId, onSelectProject, searchQuery, onSearchChange, onSearch,
  onCreateSpace, onCreatePage, spaces, pages, expandedSpaces, onToggleSpace,
  activePageId, onSelectPage,
}: {
  projects: WikiProject[];
  selectedProjectId?: string | number | null;
  onSelectProject: (id: string) => void;
  searchQuery: string;
  onSearchChange: (value: string) => void;
  onSearch: () => void;
  onCreateSpace: () => void;
  onCreatePage: () => void;
  spaces: WikiSpace[];
  pages: WikiPage[];
  expandedSpaces: Record<string, boolean>;
  onToggleSpace: (spaceId: string | number) => void;
  activePageId?: string | number | null;
  onSelectPage: (page: WikiPage) => void;
}) {
  return (
    <aside className="w-64 border-r border-gray-200 flex flex-col bg-gray-50 shrink-0">
      <div className="p-3 border-b border-gray-200">
        <select
          value={selectedProjectId ?? ''}
          onChange={(e) => onSelectProject(e.target.value)}
          className="w-full px-3 py-2 text-sm border border-gray-300 rounded-lg bg-white focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
        >
          {projects.map((p) => (
            <option key={p.id} value={p.id}>{p.name}</option>
          ))}
        </select>
      </div>

      <div className="p-3 border-b border-gray-200">
        <div className="relative">
          <Search className="absolute left-2.5 top-2.5 w-4 h-4 text-gray-400" />
          <input
            type="text"
            placeholder="搜索页面..."
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && onSearch()}
            className="w-full pl-8 pr-3 py-2 text-sm border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
          />
        </div>
      </div>

      <div className="p-3 border-b border-gray-200 flex gap-2">
        <button
          onClick={onCreateSpace}
          className="flex-1 flex items-center justify-center gap-1.5 px-3 py-1.5 text-xs font-medium text-indigo-600 bg-indigo-50 hover:bg-indigo-100 rounded-lg transition-colors"
        >
          <Plus className="w-3.5 h-3.5" /> 新空间
        </button>
        <button
          onClick={onCreatePage}
          className="flex-1 flex items-center justify-center gap-1.5 px-3 py-1.5 text-xs font-medium text-indigo-600 bg-indigo-50 hover:bg-indigo-100 rounded-lg transition-colors"
        >
          <Plus className="w-3.5 h-3.5" /> 新页面
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-2">
        {spaces.map((space) => {
          const spacePages = pages.filter((p) => p.space_id === space.id && !p.parent_id);
          const isExpanded = expandedSpaces[space.id];
          return (
            <div key={space.id} className="mb-1">
              <button
                onClick={() => onToggleSpace(space.id)}
                className="w-full flex items-center gap-2 px-2 py-2 text-sm font-semibold text-gray-700 hover:bg-gray-200 rounded-lg transition-colors"
              >
                {isExpanded ? <FolderOpen className="w-4 h-4 text-indigo-500" /> : <FolderClosed className="w-4 h-4 text-gray-400" />}
                {isExpanded ? <ChevronDown className="w-3.5 h-3.5 text-gray-400" /> : <ChevronRight className="w-3.5 h-3.5 text-gray-400" />}
                <span className="truncate">{space.name}</span>
              </button>
              {isExpanded && (
                <div className="ml-1">
                  {spacePages.length === 0 && (
                    <p className="text-xs text-gray-400 pl-8 py-1">暂无页面</p>
                  )}
                  {spacePages.map((page) => (
                    <PageTreeNode key={page.id} page={page} pages={pages} level={1} activePageId={activePageId} onSelect={onSelectPage} />
                  ))}
                </div>
              )}
            </div>
          );
        })}
        {spaces.length === 0 && (
          <p className="text-sm text-gray-400 text-center py-8">暂无空间</p>
        )}
      </div>
    </aside>
  );
}
