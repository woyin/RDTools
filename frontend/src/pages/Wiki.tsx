import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import {
  BookOpen,
  ChevronDown,
  ChevronRight,
  Edit3,
  FileText,
  History,
  Loader2,
  Plus,
  Save,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import api from '../api/client';
import MarkdownView from '../components/MarkdownView';

type Project = { id: string; name: string; key?: string };

type WikiSpace = {
  id: string;
  project_id: string;
  name: string;
  description?: string | null;
  icon?: string | null;
  created_at?: string;
  updated_at?: string;
};

type WikiPage = {
  id: string;
  space_id: string;
  parent_id?: string | null;
  title: string;
  content?: string | null;
  author_name?: string | null;
  sort_order?: number;
  created_at?: string;
  updated_at?: string;
  children?: WikiPage[];
};

type WikiVersion = {
  id: string;
  page_id?: string;
  content?: string | null;
  version_number: number;
  edited_by?: string;
  editor_name?: string | null;
  edit_summary?: string | null;
  created_at?: string;
};

type WikiComment = {
  id: string;
  page_id?: string;
  author_id?: string;
  author_name?: string | null;
  content: string;
  parent_id?: string | null;
  created_at?: string;
};

type SearchHit = {
  page_id: string;
  title: string;
  space_name?: string;
  snippet?: string;
  updated_at?: string;
};

type PageMode = 'view' | 'edit';

function normalizeList<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[];
  if (data && typeof data === 'object') {
    const record = data as Record<string, unknown>;
    for (const key of ['items', 'data', 'results']) {
      if (Array.isArray(record[key])) return record[key] as T[];
    }
  }
  return [];
}

function extractDetail(data: unknown): string | null {
  if (typeof data === 'string') return data;
  if (Array.isArray(data)) {
    for (const item of data) {
      const detail = extractDetail(item);
      if (detail) return detail;
    }
    return null;
  }
  if (data && typeof data === 'object') {
    const record = data as Record<string, unknown>;
    if (typeof record.msg === 'string') return record.msg;
    if ('detail' in record) return extractDetail(record.detail);
  }
  return null;
}

function getErrorMessage(error: unknown): string {
  const maybe = error as {
    response?: { status?: number; data?: unknown };
    message?: string;
  } | null;
  const detail = extractDetail(maybe?.response?.data);
  if (detail) return detail;
  if (maybe?.response?.status) return `请求失败（HTTP ${maybe.response.status}）`;
  if (typeof maybe?.message === 'string' && maybe.message) return maybe.message;
  return '网络请求失败';
}

function formatDate(value?: string | null): string {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function flattenPages(nodes: WikiPage[], depth = 0): Array<{ id: string; label: string }> {
  const out: Array<{ id: string; label: string }> = [];
  for (const node of nodes) {
    out.push({ id: node.id, label: `${'　'.repeat(depth)}${node.title || '未命名页面'}` });
    if (node.children && node.children.length > 0) {
      out.push(...flattenPages(node.children, depth + 1));
    }
  }
  return out;
}

function linkifyIssueKeys(root: HTMLElement) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const targets: Text[] = [];
  let current = walker.nextNode();
  while (current) {
    const textNode = current as Text;
    const parent = textNode.parentElement;
    const value = textNode.nodeValue ?? '';
    if (parent && !parent.closest('a, code, pre') && /#[A-Z]/.test(value)) {
      targets.push(textNode);
    }
    current = walker.nextNode();
  }
  const pattern = /(?<![A-Za-z0-9_#])#([A-Z][A-Z0-9]*-\d+)\b/g;
  for (const node of targets) {
    const value = node.nodeValue ?? '';
    const fragment = document.createDocumentFragment();
    let lastIndex = 0;
    pattern.lastIndex = 0;
    let match = pattern.exec(value);
    while (match) {
      const key = match[1];
      const start = match.index;
      if (start > lastIndex) {
        fragment.appendChild(document.createTextNode(value.slice(lastIndex, start)));
      }
      const anchor = document.createElement('a');
      anchor.href = `/browse/${key}`;
      anchor.textContent = `#${key}`;
      anchor.className = 'font-medium text-blue-600 hover:underline dark:text-blue-400';
      anchor.dataset.issueKey = key;
      fragment.appendChild(anchor);
      lastIndex = start + match[0].length;
      match = pattern.exec(value);
    }
    if (lastIndex === 0) continue;
    if (lastIndex < value.length) {
      fragment.appendChild(document.createTextNode(value.slice(lastIndex)));
    }
    node.parentNode?.replaceChild(fragment, node);
  }
}

function WikiMarkdown({ content, className }: { content: string; className?: string }) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (containerRef.current) linkifyIssueKeys(containerRef.current);
  }, [content]);
  return (
    <div ref={containerRef} className={className}>
      <MarkdownView key={content} content={content} />
    </div>
  );
}

function PageTree({
  nodes,
  selectedPageId,
  collapsedIds,
  onToggle,
  onSelect,
}: {
  nodes: WikiPage[];
  selectedPageId: string | null;
  collapsedIds: Set<string>;
  onToggle: (id: string) => void;
  onSelect: (id: string) => void;
}) {
  return (
    <ul className="space-y-0.5">
      {nodes.map((node) => (
        <PageTreeNode
          key={node.id}
          node={node}
          selectedPageId={selectedPageId}
          collapsedIds={collapsedIds}
          onToggle={onToggle}
          onSelect={onSelect}
        />
      ))}
    </ul>
  );
}

function PageTreeNode({
  node,
  selectedPageId,
  collapsedIds,
  onToggle,
  onSelect,
}: {
  node: WikiPage;
  selectedPageId: string | null;
  collapsedIds: Set<string>;
  onToggle: (id: string) => void;
  onSelect: (id: string) => void;
}) {
  const children = node.children ?? [];
  const hasChildren = children.length > 0;
  const collapsed = collapsedIds.has(node.id);
  const active = selectedPageId === node.id;
  return (
    <li>
      <div
        className={`flex items-center gap-0.5 rounded-md px-1 py-1 text-sm ${
          active
            ? 'bg-blue-50 text-blue-700 dark:bg-blue-900/40 dark:text-blue-200'
            : 'text-gray-700 hover:bg-gray-100 dark:text-gray-200 dark:hover:bg-gray-700'
        }`}
      >
        {hasChildren ? (
          <button
            type="button"
            onClick={() => onToggle(node.id)}
            aria-label={collapsed ? '展开子页面' : '折叠子页面'}
            className="rounded p-0.5 text-gray-400 hover:bg-gray-200 dark:hover:bg-gray-600"
          >
            {collapsed ? <ChevronRight className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          </button>
        ) : (
          <span className="h-4 w-4 shrink-0" />
        )}
        <button
          type="button"
          onClick={() => onSelect(node.id)}
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
          title={node.title}
        >
          <FileText className="h-3.5 w-3.5 shrink-0 text-gray-400" />
          <span className="truncate">{node.title || '未命名页面'}</span>
        </button>
      </div>
      {hasChildren && !collapsed ? (
        <div className="ml-3 border-l border-gray-200 pl-1 dark:border-gray-700">
          <PageTree
            nodes={children}
            selectedPageId={selectedPageId}
            collapsedIds={collapsedIds}
            onToggle={onToggle}
            onSelect={onSelect}
          />
        </div>
      ) : null}
    </li>
  );
}

function SearchResults({
  searched,
  loading,
  error,
  results,
  onSelect,
}: {
  searched: boolean;
  loading: boolean;
  error: string | null;
  results: SearchHit[];
  onSelect: (hit: SearchHit) => void;
}) {
  if (loading) {
    return (
      <div className="flex items-center gap-2 py-2 text-xs text-gray-500 dark:text-gray-400">
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
        搜索中...
      </div>
    );
  }
  if (error) {
    return (
      <p role="alert" className="rounded-md bg-red-50 px-2 py-1.5 text-xs text-red-700">
        {error}
      </p>
    );
  }
  if (!searched) return null;
  if (results.length === 0) {
    return <p className="py-1 text-xs text-gray-500 dark:text-gray-400">未找到匹配页面</p>;
  }
  return (
    <div className="max-h-56 space-y-1 overflow-y-auto rounded-lg border border-gray-200 bg-gray-50 p-1.5 dark:border-gray-700 dark:bg-gray-900/40">
      {results.map((hit) => (
        <button
          key={hit.page_id}
          type="button"
          onClick={() => onSelect(hit)}
          className="block w-full rounded-md px-2 py-1.5 text-left hover:bg-white dark:hover:bg-gray-700"
        >
          <span className="block truncate text-xs font-medium text-gray-800 dark:text-gray-100">
            {hit.title || '未命名页面'}
          </span>
          <span className="block truncate text-[11px] text-gray-500 dark:text-gray-400">
            {hit.space_name ? `${hit.space_name} · ` : ''}
            {hit.snippet || ''}
          </span>
        </button>
      ))}
    </div>
  );
}

function WikiSidebar({
  projects,
  projectId,
  onProjectChange,
  spaces,
  selectedSpaceId,
  onSelectSpace,
  onCreateSpaceClick,
  onDeleteSpace,
  searchQuery,
  onSearchQueryChange,
  onSearch,
  searchLoading,
  searchResults,
  searchError,
  searched,
  onSelectSearchHit,
  tree,
  treeLoading,
  selectedPageId,
  onSelectPage,
  onCreatePageClick,
  collapsedIds,
  onToggleNode,
}: {
  projects: Project[];
  projectId: string;
  onProjectChange: (id: string) => void;
  spaces: WikiSpace[];
  selectedSpaceId: string;
  onSelectSpace: (id: string) => void;
  onCreateSpaceClick: () => void;
  onDeleteSpace: (space: WikiSpace) => void;
  searchQuery: string;
  onSearchQueryChange: (value: string) => void;
  onSearch: () => void;
  searchLoading: boolean;
  searchResults: SearchHit[];
  searchError: string | null;
  searched: boolean;
  onSelectSearchHit: (hit: SearchHit) => void;
  tree: WikiPage[];
  treeLoading: boolean;
  selectedPageId: string | null;
  onSelectPage: (id: string) => void;
  onCreatePageClick: () => void;
  collapsedIds: Set<string>;
  onToggleNode: (id: string) => void;
}) {
  const selectedSpace = spaces.find((space) => space.id === selectedSpaceId) ?? null;
  const handleSearchSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    onSearch();
  };
  return (
    <aside className="w-full shrink-0 rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-gray-700 dark:bg-gray-800 lg:w-80">
      <div className="mb-4 flex items-center gap-2">
        <BookOpen className="h-5 w-5 text-blue-600" />
        <h1 className="text-lg font-semibold text-gray-900 dark:text-gray-100">知识库 Wiki</h1>
      </div>

      <div className="space-y-3">
        <div>
          <label htmlFor="wiki-project" className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400">
            项目
          </label>
          <select
            id="wiki-project"
            value={projectId}
            onChange={(event) => onProjectChange(event.target.value)}
            className="w-full rounded-lg border border-gray-300 bg-white px-2.5 py-1.5 text-sm text-gray-800 outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
          >
            {projects.length === 0 ? (
              <option value="">暂无项目</option>
            ) : (
              projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.name}
                  {project.key ? ` (${project.key})` : ''}
                </option>
              ))
            )}
          </select>
        </div>

        <div>
          <label htmlFor="wiki-space" className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400">
            空间
          </label>
          <div className="flex items-center gap-1">
            <select
              id="wiki-space"
              value={selectedSpaceId}
              onChange={(event) => onSelectSpace(event.target.value)}
              disabled={spaces.length === 0}
              className="min-w-0 flex-1 rounded-lg border border-gray-300 bg-white px-2.5 py-1.5 text-sm text-gray-800 outline-none focus:border-blue-500 disabled:opacity-60 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
            >
              {spaces.length === 0 ? (
                <option value="">暂无空间</option>
              ) : (
                spaces.map((space) => (
                  <option key={space.id} value={space.id}>
                    {space.icon ? `${space.icon} ` : ''}
                    {space.name}
                  </option>
                ))
              )}
            </select>
            <button
              type="button"
              onClick={onCreateSpaceClick}
              title="新建空间"
              aria-label="新建空间"
              className="rounded-lg border border-gray-300 p-1.5 text-gray-600 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-300 dark:hover:bg-gray-700"
            >
              <Plus className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => {
                if (selectedSpace) onDeleteSpace(selectedSpace);
              }}
              disabled={!selectedSpace}
              title="删除空间"
              aria-label="删除空间"
              className="rounded-lg border border-gray-300 p-1.5 text-gray-600 hover:bg-red-50 hover:text-red-600 disabled:opacity-40 dark:border-gray-600 dark:text-gray-300 dark:hover:bg-red-900/30"
            >
              <Trash2 className="h-4 w-4" />
            </button>
          </div>
        </div>

        <form onSubmit={handleSearchSubmit} className="flex gap-1">
          <div className="relative min-w-0 flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-gray-400" />
            <input
              value={searchQuery}
              onChange={(event) => onSearchQueryChange(event.target.value)}
              placeholder="搜索页面..."
              aria-label="搜索 Wiki 页面"
              className="w-full rounded-lg border border-gray-300 bg-white py-1.5 pl-8 pr-2 text-sm text-gray-800 outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
            />
          </div>
          <button
            type="submit"
            disabled={searchLoading || !searchQuery.trim()}
            className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {searchLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : '搜索'}
          </button>
        </form>

        <SearchResults
          searched={searched}
          loading={searchLoading}
          error={searchError}
          results={searchResults}
          onSelect={onSelectSearchHit}
        />

        <div className="border-t border-gray-200 pt-3 dark:border-gray-700">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-400">
              页面
            </span>
            <button
              type="button"
              onClick={onCreatePageClick}
              disabled={!selectedSpaceId}
              className="inline-flex items-center gap-1 rounded-md bg-blue-600 px-2 py-1 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
              新建页面
            </button>
          </div>
          {treeLoading ? (
            <div className="flex items-center gap-2 py-2 text-xs text-gray-500 dark:text-gray-400">
              <Loader2 className="h-4 w-4 animate-spin" />
              加载页面...
            </div>
          ) : tree.length === 0 ? (
            <p className="py-2 text-xs text-gray-500 dark:text-gray-400">暂无页面，点击「新建页面」开始。</p>
          ) : (
            <div className="max-h-[45vh] overflow-y-auto pr-1">
              <PageTree
                nodes={tree}
                selectedPageId={selectedPageId}
                collapsedIds={collapsedIds}
                onToggle={onToggleNode}
                onSelect={onSelectPage}
              />
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}

function PageView({
  page,
  onEdit,
  onOpenVersions,
  onDelete,
}: {
  page: WikiPage;
  onEdit: () => void;
  onOpenVersions: () => void;
  onDelete: () => void;
}) {
  return (
    <article className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-gray-700 dark:bg-gray-800">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="break-words text-2xl font-bold text-gray-900 dark:text-gray-100">
            {page.title || '未命名页面'}
          </h2>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
            {page.author_name ? `作者：${page.author_name}` : ''}
            {page.author_name && page.updated_at ? ' · ' : ''}
            {page.updated_at ? `更新于 ${formatDate(page.updated_at)}` : ''}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={onEdit}
            className="inline-flex items-center gap-1 rounded-lg border border-gray-300 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
          >
            <Edit3 className="h-3.5 w-3.5" />
            编辑
          </button>
          <button
            type="button"
            onClick={onOpenVersions}
            className="inline-flex items-center gap-1 rounded-lg border border-gray-300 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
          >
            <History className="h-3.5 w-3.5" />
            版本历史
          </button>
          <button
            type="button"
            onClick={onDelete}
            className="inline-flex items-center gap-1 rounded-lg border border-red-200 px-2.5 py-1.5 text-xs font-medium text-red-600 hover:bg-red-50 dark:border-red-800 dark:text-red-300 dark:hover:bg-red-900/30"
          >
            <Trash2 className="h-3.5 w-3.5" />
            删除
          </button>
        </div>
      </div>
      <div className="border-t border-gray-100 pt-4 dark:border-gray-700">
        <WikiMarkdown
          content={page.content ?? ''}
          className="text-sm leading-7 text-gray-700 dark:text-gray-200"
        />
      </div>
    </article>
  );
}

function PageEditor({
  title,
  content,
  editSummary,
  saving,
  error,
  onTitleChange,
  onContentChange,
  onEditSummaryChange,
  onSave,
  onCancel,
}: {
  title: string;
  content: string;
  editSummary: string;
  saving: boolean;
  error: string | null;
  onTitleChange: (value: string) => void;
  onContentChange: (value: string) => void;
  onEditSummaryChange: (value: string) => void;
  onSave: () => void;
  onCancel: () => void;
}) {
  return (
    <article className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-gray-700 dark:bg-gray-800">
      <div className="space-y-4">
        <div>
          <label htmlFor="wiki-page-title" className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400">
            页面标题
          </label>
          <input
            id="wiki-page-title"
            value={title}
            onChange={(event) => onTitleChange(event.target.value)}
            placeholder="请输入页面标题"
            className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
          />
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <div>
            <label
              htmlFor="wiki-page-content"
              className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400"
            >
              内容（Markdown）
            </label>
            <textarea
              id="wiki-page-content"
              value={content}
              onChange={(event) => onContentChange(event.target.value)}
              rows={18}
              placeholder="支持 Markdown，使用 #PROJ-123 引用工作项"
              className="w-full resize-y rounded-lg border border-gray-300 bg-white px-3 py-2 font-mono text-sm leading-6 text-gray-900 outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
            />
          </div>
          <div>
            <span className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400">实时预览</span>
            <div className="min-h-[18rem] overflow-auto rounded-lg border border-gray-200 bg-gray-50 p-3 dark:border-gray-700 dark:bg-gray-900/40">
              {content.trim() ? (
                <WikiMarkdown
                  content={content}
                  className="text-sm leading-7 text-gray-700 dark:text-gray-200"
                />
              ) : (
                <p className="text-sm text-gray-400">暂无内容预览</p>
              )}
            </div>
          </div>
        </div>

        {error ? (
          <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center gap-2">
          <input
            value={editSummary}
            onChange={(event) => onEditSummaryChange(event.target.value)}
            placeholder="编辑摘要（可选）"
            aria-label="编辑摘要"
            className="min-w-[12rem] flex-1 rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-800 outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
          />
          <button
            type="button"
            onClick={onSave}
            disabled={saving}
            className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            {saving ? '保存中...' : '保存'}
          </button>
          <button
            type="button"
            onClick={onCancel}
            disabled={saving}
            className="inline-flex items-center gap-1 rounded-lg border border-gray-300 px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-100 disabled:opacity-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
          >
            取消
          </button>
        </div>
      </div>
    </article>
  );
}

function CommentSection({ pageId }: { pageId: string }) {
  const [comments, setComments] = useState<WikiComment[]>([]);
  const [loading, setLoading] = useState(true);
  const [content, setContent] = useState('');
  const [posting, setPosting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    api
      .get(`/wiki/pages/${pageId}/comments`)
      .then((response) => {
        if (active) setComments(normalizeList<WikiComment>(response.data));
      })
      .catch((reason: unknown) => {
        if (active) setError(`评论加载失败：${getErrorMessage(reason)}`);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [pageId]);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = content.trim();
    if (!text) return;
    setPosting(true);
    setError(null);
    try {
      const response = await api.post<WikiComment>(`/wiki/pages/${pageId}/comments`, { content: text });
      setComments((previous) => [...previous, response.data]);
      setContent('');
    } catch (reason) {
      setError(`评论发布失败：${getErrorMessage(reason)}`);
    } finally {
      setPosting(false);
    }
  };

  const handleDelete = async (commentId: string) => {
    if (!window.confirm('确定删除这条评论吗？')) return;
    setError(null);
    try {
      await api.delete(`/wiki/comments/${commentId}`);
      setComments((previous) => previous.filter((comment) => comment.id !== commentId));
    } catch (reason) {
      setError(`删除评论失败：${getErrorMessage(reason)}`);
    }
  };

  return (
    <section className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-gray-700 dark:bg-gray-800">
      <div className="mb-4 flex items-center gap-2">
        <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">评论</h3>
        <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-500 dark:bg-gray-700 dark:text-gray-300">
          {comments.length}
        </span>
      </div>

      {error ? (
        <p role="alert" className="mb-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
          {error}
        </p>
      ) : null}

      {loading ? (
        <div className="flex items-center gap-2 py-3 text-sm text-gray-500 dark:text-gray-400">
          <Loader2 className="h-4 w-4 animate-spin" />
          加载评论...
        </div>
      ) : comments.length === 0 ? (
        <p className="py-3 text-sm text-gray-500 dark:text-gray-400">暂无评论，来说两句吧。</p>
      ) : (
        <ul className="space-y-3">
          {comments.map((comment) => (
            <li
              key={comment.id}
              className="rounded-lg border border-gray-100 bg-gray-50 p-3 dark:border-gray-700 dark:bg-gray-900/40"
            >
              <div className="mb-1 flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-gray-700 dark:text-gray-200">
                  {comment.author_name || '未知用户'}
                  <span className="ml-2 font-normal text-gray-400">{formatDate(comment.created_at)}</span>
                </span>
                <button
                  type="button"
                  onClick={() => {
                    void handleDelete(comment.id);
                  }}
                  title="删除评论"
                  aria-label="删除评论"
                  className="rounded p-1 text-gray-400 hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-900/30"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
              <p className="whitespace-pre-wrap text-sm text-gray-700 dark:text-gray-200">{comment.content}</p>
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={handleSubmit} className="mt-4 space-y-2">
        <textarea
          value={content}
          onChange={(event) => setContent(event.target.value)}
          rows={3}
          placeholder="写下你的评论..."
          aria-label="评论内容"
          className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
        />
        {posting ? (
          <div className="flex items-center gap-1 text-xs text-gray-500 dark:text-gray-400">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            发布中...
          </div>
        ) : null}
        <button
          type="submit"
          disabled={posting || !content.trim()}
          className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {posting ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
          发表评论
        </button>
      </form>
    </section>
  );
}

function VersionDrawer({
  pageId,
  open,
  onClose,
  onApplyVersion,
}: {
  pageId: string;
  open: boolean;
  onClose: () => void;
  onApplyVersion: (content: string) => void;
}) {
  const [versions, setVersions] = useState<WikiVersion[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<WikiVersion | null>(null);

  useEffect(() => {
    if (!open) return;
    let active = true;
    setLoading(true);
    setError(null);
    setSelected(null);
    api
      .get(`/wiki/pages/${pageId}/versions`)
      .then((response) => {
        if (active) setVersions(normalizeList<WikiVersion>(response.data));
      })
      .catch((reason: unknown) => {
        if (active) {
          setVersions([]);
          setError(getErrorMessage(reason));
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [pageId, open]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/30"
      role="dialog"
      aria-modal="true"
      aria-label="版本历史"
      onClick={onClose}
    >
      <div
        className="flex h-full w-full max-w-xl flex-col bg-white shadow-xl dark:bg-gray-800"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-gray-200 px-4 py-3 dark:border-gray-700">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-blue-600" />
            <h2 className="text-base font-semibold text-gray-900 dark:text-gray-100">版本历史</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭版本历史"
            className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-gray-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {loading ? (
            <div className="flex items-center gap-2 py-3 text-sm text-gray-500 dark:text-gray-400">
              <Loader2 className="h-4 w-4 animate-spin" />
              加载版本...
            </div>
          ) : error ? (
            <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              {error}
            </p>
          ) : versions.length === 0 ? (
            <p className="py-3 text-sm text-gray-500 dark:text-gray-400">暂无历史版本</p>
          ) : (
            versions.map((version) => (
              <div
                key={version.id}
                className={`rounded-lg border p-3 ${
                  selected?.id === version.id
                    ? 'border-blue-500 bg-blue-50 dark:border-blue-400 dark:bg-blue-900/30'
                    : 'border-gray-200 dark:border-gray-700'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <span className="text-sm font-semibold text-gray-800 dark:text-gray-100">
                      v{version.version_number}
                    </span>
                    <span className="ml-2 text-xs text-gray-500 dark:text-gray-400">
                      {version.editor_name || '未知编辑者'}
                      {version.created_at ? ` · ${formatDate(version.created_at)}` : ''}
                    </span>
                    {version.edit_summary ? (
                      <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{version.edit_summary}</p>
                    ) : null}
                  </div>
                  <div className="flex shrink-0 gap-1">
                    <button
                      type="button"
                      onClick={() => setSelected(version)}
                      className="rounded-md border border-gray-300 px-2 py-1 text-xs text-gray-700 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
                    >
                      查看
                    </button>
                    <button
                      type="button"
                      onClick={() => onApplyVersion(version.content ?? '')}
                      className="rounded-md bg-blue-600 px-2 py-1 text-xs font-medium text-white hover:bg-blue-700"
                    >
                      载入编辑
                    </button>
                  </div>
                </div>
                {selected?.id === version.id ? (
                  <div className="mt-3 border-t border-gray-200 pt-3 dark:border-gray-700">
                    <WikiMarkdown
                      content={version.content ?? ''}
                      className="text-sm leading-7 text-gray-700 dark:text-gray-200"
                    />
                  </div>
                ) : null}
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}

function ModalShell({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={onClose}
    >
      <div
        className="w-full max-w-md rounded-xl bg-white p-5 shadow-xl dark:bg-gray-800"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-base font-semibold text-gray-900 dark:text-gray-100">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭"
            className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-gray-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

function SpaceModal({
  onClose,
  onSubmit,
}: {
  onClose: () => void;
  onSubmit: (values: { name: string; description: string; icon: string }) => Promise<void>;
}) {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [icon, setIcon] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!name.trim()) {
      setError('请输入空间名称');
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await onSubmit({ name: name.trim(), description: description.trim(), icon: icon.trim() });
      onClose();
    } catch (reason) {
      setError(getErrorMessage(reason));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <ModalShell title="新建 Wiki 空间" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-3">
        <div>
          <label htmlFor="wiki-space-name" className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400">
            空间名称
          </label>
          <input
            id="wiki-space-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="例如：研发规范"
            className="w-full rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-900 outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
          />
        </div>
        <div>
          <label htmlFor="wiki-space-desc" className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400">
            描述
          </label>
          <textarea
            id="wiki-space-desc"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            rows={3}
            placeholder="可选"
            className="w-full rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-900 outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
          />
        </div>
        <div>
          <label htmlFor="wiki-space-icon" className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400">
            图标
          </label>
          <input
            id="wiki-space-icon"
            value={icon}
            onChange={(event) => setIcon(event.target.value)}
            placeholder="可选，例如 📘"
            className="w-full rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-900 outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
          />
        </div>
        {error ? (
          <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </p>
        ) : null}
        <div className="flex justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
            创建
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

function PageModal({
  onClose,
  onSubmit,
  parentOptions,
}: {
  onClose: () => void;
  onSubmit: (values: { title: string; parentId: string }) => Promise<void>;
  parentOptions: Array<{ id: string; label: string }>;
}) {
  const [title, setTitle] = useState('');
  const [parentId, setParentId] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!title.trim()) {
      setError('请输入页面标题');
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await onSubmit({ title: title.trim(), parentId });
      onClose();
    } catch (reason) {
      setError(getErrorMessage(reason));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <ModalShell title="新建 Wiki 页面" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-3">
        <div>
          <label htmlFor="wiki-page-new-title" className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400">
            页面标题
          </label>
          <input
            id="wiki-page-new-title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="请输入页面标题"
            className="w-full rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-900 outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
          />
        </div>
        <div>
          <label htmlFor="wiki-page-parent" className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400">
            上级页面
          </label>
          <select
            id="wiki-page-parent"
            value={parentId}
            onChange={(event) => setParentId(event.target.value)}
            className="w-full rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-900 outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
          >
            <option value="">（无，作为根页面）</option>
            {parentOptions.map((option) => (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
        {error ? (
          <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </p>
        ) : null}
        <div className="flex justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
            创建
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

export default function Wiki() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState('');
  const [spaces, setSpaces] = useState<WikiSpace[]>([]);
  const [selectedSpaceId, setSelectedSpaceId] = useState('');
  const [spacesNonce, setSpacesNonce] = useState(0);

  const [tree, setTree] = useState<WikiPage[]>([]);
  const [treeLoading, setTreeLoading] = useState(false);
  const [treeNonce, setTreeNonce] = useState(0);
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(() => new Set());

  const [selectedPage, setSelectedPage] = useState<WikiPage | null>(null);
  const [pageLoading, setPageLoading] = useState(false);
  const [mode, setMode] = useState<PageMode>('view');
  const [draftTitle, setDraftTitle] = useState('');
  const [draftContent, setDraftContent] = useState('');
  const [editSummary, setEditSummary] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [versionsOpen, setVersionsOpen] = useState(false);

  const [searchQuery, setSearchQuery] = useState('');
  const [searched, setSearched] = useState(false);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchResults, setSearchResults] = useState<SearchHit[]>([]);
  const [searchError, setSearchError] = useState<string | null>(null);

  const [spaceModalOpen, setSpaceModalOpen] = useState(false);
  const [pageModalOpen, setPageModalOpen] = useState(false);

  useEffect(() => {
    let active = true;
    api
      .get('/projects')
      .then((response) => {
        if (!active) return;
        const list = normalizeList<Project>(response.data);
        setProjects(list);
        setProjectId((previous) => previous || list[0]?.id || '');
      })
      .catch((reason: unknown) => {
        if (active) setError(`项目加载失败：${getErrorMessage(reason)}`);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!projectId) {
      setSpaces([]);
      setSelectedSpaceId('');
      return;
    }
    let active = true;
    api
      .get('/wiki/spaces', { params: { project_id: projectId } })
      .then((response) => {
        if (!active) return;
        const list = normalizeList<WikiSpace>(response.data);
        setSpaces(list);
        setSelectedSpaceId((previous) => (previous && list.some((space) => space.id === previous) ? previous : list[0]?.id ?? ''));
      })
      .catch((reason: unknown) => {
        if (active) {
          setSpaces([]);
          setSelectedSpaceId('');
          setError(`空间加载失败：${getErrorMessage(reason)}`);
        }
      });
    return () => {
      active = false;
    };
  }, [projectId, spacesNonce]);

  useEffect(() => {
    if (!selectedSpaceId) {
      setTree([]);
      return;
    }
    let active = true;
    setTreeLoading(true);
    api
      .get('/wiki/pages/tree', { params: { space_id: selectedSpaceId } })
      .then((response) => {
        if (active) setTree(normalizeList<WikiPage>(response.data));
      })
      .catch((reason: unknown) => {
        if (active) {
          setTree([]);
          setError(`页面树加载失败：${getErrorMessage(reason)}`);
        }
      })
      .finally(() => {
        if (active) setTreeLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedSpaceId, treeNonce]);

  const openPage = async (pageId: string) => {
    setPageLoading(true);
    setError(null);
    try {
      const response = await api.get<WikiPage>(`/wiki/pages/${pageId}`);
      const page = response.data;
      setSelectedPage(page);
      setDraftTitle(page.title);
      setDraftContent(page.content ?? '');
      setEditSummary('');
      setSaveError(null);
      setMode('view');
      if (page.space_id && page.space_id !== selectedSpaceId) setSelectedSpaceId(page.space_id);
    } catch (reason) {
      setError(`页面加载失败：${getErrorMessage(reason)}`);
    } finally {
      setPageLoading(false);
    }
  };

  const handleSelectPage = (pageId: string) => {
    void openPage(pageId);
  };

  const handleSelectSpace = (spaceId: string) => {
    setSelectedSpaceId(spaceId);
    setSelectedPage(null);
    setVersionsOpen(false);
    setMode('view');
    setSaveError(null);
  };

  const handleProjectChange = (nextProjectId: string) => {
    setProjectId(nextProjectId);
    setSelectedPage(null);
    setSelectedSpaceId('');
    setSpaces([]);
    setTree([]);
    setSearchQuery('');
    setSearched(false);
    setSearchResults([]);
    setSearchError(null);
    setError(null);
  };

  const handleSearch = async () => {
    const q = searchQuery.trim();
    if (!projectId || !q) return;
    setSearchLoading(true);
    setSearchError(null);
    try {
      const response = await api.get('/wiki/search', { params: { project_id: projectId, q } });
      setSearchResults(normalizeList<SearchHit>(response.data));
      setSearched(true);
    } catch (reason) {
      setSearchResults([]);
      setSearched(true);
      setSearchError(getErrorMessage(reason));
    } finally {
      setSearchLoading(false);
    }
  };

  const handleSelectSearchHit = (hit: SearchHit) => {
    void openPage(hit.page_id);
  };

  const handleCreateSpace = async (values: { name: string; description: string; icon: string }) => {
    if (!projectId) throw new Error('请先选择项目');
    const response = await api.post<WikiSpace>('/wiki/spaces', {
      project_id: projectId,
      name: values.name,
      description: values.description || null,
      icon: values.icon || null,
    });
    const created = response.data;
    setSpacesNonce((value) => value + 1);
    if (created?.id) {
      setSelectedSpaceId(created.id);
      setSelectedPage(null);
    }
  };

  const handleDeleteSpace = async (space: WikiSpace) => {
    if (!window.confirm(`确定删除空间「${space.name}」及其全部页面吗？`)) return;
    setError(null);
    try {
      await api.delete(`/wiki/spaces/${space.id}`);
      if (selectedSpaceId === space.id) {
        setSelectedPage(null);
        setSelectedSpaceId('');
      }
      setSpacesNonce((value) => value + 1);
    } catch (reason) {
      setError(`删除空间失败：${getErrorMessage(reason)}`);
    }
  };

  const handleCreatePage = async (values: { title: string; parentId: string }) => {
    if (!selectedSpaceId) throw new Error('请先选择 Wiki 空间');
    const payload: Record<string, unknown> = {
      space_id: selectedSpaceId,
      title: values.title,
      content: '',
    };
    if (values.parentId) payload.parent_id = values.parentId;
    const response = await api.post<WikiPage>('/wiki/pages', payload);
    const created = response.data;
    setTreeNonce((value) => value + 1);
    setSelectedPage(created);
    setDraftTitle(created.title);
    setDraftContent(created.content ?? '');
    setEditSummary('');
    setSaveError(null);
    setMode('edit');
  };

  const handleDeletePage = async () => {
    if (!selectedPage) return;
    if (!window.confirm(`确定删除页面「${selectedPage.title}」吗？`)) return;
    setError(null);
    try {
      await api.delete(`/wiki/pages/${selectedPage.id}`);
      setSelectedPage(null);
      setVersionsOpen(false);
      setTreeNonce((value) => value + 1);
    } catch (reason) {
      setError(`删除页面失败：${getErrorMessage(reason)}`);
    }
  };

  const handleSave = async () => {
    if (!selectedPage) return;
    setSaving(true);
    setSaveError(null);
    try {
      const response = await api.put<WikiPage>(`/wiki/pages/${selectedPage.id}`, {
        title: draftTitle.trim() || '未命名页面',
        content: draftContent,
        edit_summary: editSummary.trim() || undefined,
      });
      const updated = response.data;
      setSelectedPage(updated);
      setDraftTitle(updated.title);
      setDraftContent(updated.content ?? '');
      setEditSummary('');
      setMode('view');
      setTreeNonce((value) => value + 1);
    } catch (reason) {
      setSaveError(getErrorMessage(reason));
    } finally {
      setSaving(false);
    }
  };

  const handleCancelEdit = () => {
    if (selectedPage) {
      setDraftTitle(selectedPage.title);
      setDraftContent(selectedPage.content ?? '');
    }
    setEditSummary('');
    setSaveError(null);
    setMode('view');
  };

  const handleApplyVersion = (content: string) => {
    setDraftContent(content);
    setSaveError(null);
    setMode('edit');
    setVersionsOpen(false);
  };

  const toggleNode = (id: string) => {
    setCollapsedIds((previous) => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const parentOptions = flattenPages(tree);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold text-gray-800 dark:text-gray-100">知识库 Wiki</h1>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">空间、页面树、版本历史与评论协作</p>
      </div>

      {error ? (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => setError(null)}
            aria-label="关闭错误提示"
            className="rounded p-0.5 hover:bg-red-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      ) : null}

      <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
        <WikiSidebar
          projects={projects}
          projectId={projectId}
          onProjectChange={handleProjectChange}
          spaces={spaces}
          selectedSpaceId={selectedSpaceId}
          onSelectSpace={handleSelectSpace}
          onCreateSpaceClick={() => setSpaceModalOpen(true)}
          onDeleteSpace={(space) => {
            void handleDeleteSpace(space);
          }}
          searchQuery={searchQuery}
          onSearchQueryChange={setSearchQuery}
          onSearch={() => {
            void handleSearch();
          }}
          searchLoading={searchLoading}
          searchResults={searchResults}
          searchError={searchError}
          searched={searched}
          onSelectSearchHit={handleSelectSearchHit}
          tree={tree}
          treeLoading={treeLoading}
          selectedPageId={selectedPage?.id ?? null}
          onSelectPage={handleSelectPage}
          onCreatePageClick={() => setPageModalOpen(true)}
          collapsedIds={collapsedIds}
          onToggleNode={toggleNode}
        />

        <main className="min-w-0 flex-1 space-y-4">
          {pageLoading ? (
            <div className="flex items-center gap-2 rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-500 shadow-sm dark:border-gray-700 dark:bg-gray-800 dark:text-gray-400">
              <Loader2 className="h-4 w-4 animate-spin" />
              页面加载中...
            </div>
          ) : selectedPage ? (
            <>
              {mode === 'edit' ? (
                <PageEditor
                  title={draftTitle}
                  content={draftContent}
                  editSummary={editSummary}
                  saving={saving}
                  error={saveError}
                  onTitleChange={setDraftTitle}
                  onContentChange={setDraftContent}
                  onEditSummaryChange={setEditSummary}
                  onSave={() => {
                    void handleSave();
                  }}
                  onCancel={handleCancelEdit}
                />
              ) : (
                <PageView
                  page={selectedPage}
                  onEdit={() => {
                    setDraftTitle(selectedPage.title);
                    setDraftContent(selectedPage.content ?? '');
                    setEditSummary('');
                    setSaveError(null);
                    setMode('edit');
                  }}
                  onOpenVersions={() => setVersionsOpen(true)}
                  onDelete={() => {
                    void handleDeletePage();
                  }}
                />
              )}
              <CommentSection pageId={selectedPage.id} key={selectedPage.id} />
            </>
          ) : (
            <section className="flex min-h-[20rem] flex-col items-center justify-center rounded-xl border border-dashed border-gray-300 bg-white p-8 text-center dark:border-gray-600 dark:bg-gray-800">
              <FileText className="mb-3 h-10 w-10 text-gray-300 dark:text-gray-600" />
              <p className="text-sm text-gray-500 dark:text-gray-400">
                {selectedSpaceId
                  ? '从左侧选择一个页面，或新建页面开始编写知识库'
                  : '请先在左侧创建或选择一个 Wiki 空间'}
              </p>
            </section>
          )}
        </main>
      </div>

      {spaceModalOpen ? (
        <SpaceModal onClose={() => setSpaceModalOpen(false)} onSubmit={handleCreateSpace} />
      ) : null}
      {pageModalOpen ? (
        <PageModal onClose={() => setPageModalOpen(false)} onSubmit={handleCreatePage} parentOptions={parentOptions} />
      ) : null}
      {selectedPage ? (
        <VersionDrawer
          pageId={selectedPage.id}
          open={versionsOpen}
          onClose={() => setVersionsOpen(false)}
          onApplyVersion={handleApplyVersion}
        />
      ) : null}
    </div>
  );
}
