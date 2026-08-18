import { useState, useEffect, useRef, useMemo } from 'react';
import DOMPurify from 'dompurify';
import {
  BookOpen, Plus, Search, ChevronRight, ChevronDown, FileText, FolderOpen, FolderClosed,
  Edit3, Save, X, Trash2, Clock, MessageSquare, CornerDownRight, Send,
} from 'lucide-react';
import { wikiApi, projectsApi } from '../api/client';

// ─── Simple Markdown → HTML converter ────────────────────────────────────────
function mdToHtml(md) {
  if (!md) return '';
  // Escape all raw HTML first to prevent stored XSS
  let html = md.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  // Code blocks (``` ... ```)
  html = html.replace(/```(\w*)\n([\s\S]*?)```/g, (_, lang, code) => {
    return `<pre class="bg-gray-100 rounded-lg p-4 overflow-x-auto text-sm my-3 border"><code>${code}</code></pre>`;
  });

  // Inline code
  html = html.replace(/`([^`]+)`/g, '<code class="bg-gray-100 text-indigo-700 px-1.5 py-0.5 rounded text-sm">$1</code>');

  // Headings
  html = html.replace(/^### (.+)$/gm, '<h3 class="text-lg font-semibold mt-5 mb-2 text-gray-800">$1</h3>');
  html = html.replace(/^## (.+)$/gm, '<h2 class="text-xl font-bold mt-6 mb-3 text-gray-800">$1</h2>');
  html = html.replace(/^# (.+)$/gm, '<h1 class="text-2xl font-bold mt-6 mb-4 text-gray-900">$1</h1>');

  // Blockquotes
  html = html.replace(/^> (.+)$/gm, '<blockquote class="border-l-4 border-indigo-300 pl-4 py-1 my-3 text-gray-600 italic">$1</blockquote>');

  // Bold & italic
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');

  // Unordered lists
  html = html.replace(/^- (.+)$/gm, '<li class="ml-4 list-disc">$1</li>');
  html = html.replace(/(<li[^>]*>.*<\/li>\n?)+/g, (match) => `<ul class="my-2 space-y-1">${match}</ul>`);

  // Line breaks (double newline → paragraph break, single → <br>)
  html = html.replace(/\n\n/g, '</p><p class="my-2">');
  html = html.replace(/\n/g, '<br/>');

  return `<p class="my-2">${html}</p>`;
}

// ─── Mock Data ───────────────────────────────────────────────────────────────
const mockProjects = [
  { id: 1, name: 'RDTools 项目' },
  { id: 2, name: '电商平台' },
];

const sampleContent = `# API 设计规范

## 概述

本文档定义了团队 **RESTful API** 的设计标准和最佳实践。

## 命名规范

- 使用 *小写字母* 和连字符
- 资源名称使用复数形式
- 避免嵌套超过两层

> 所有 API 必须经过评审后才能发布

## 示例

\`\`\`json
{
  "id": 1,
  "name": "示例项目",
  "status": "active",
  "created_at": "2024-01-15"
}
\`\`\`

### 请求格式

使用 \`Content-Type: application/json\` 头部。

- GET 请求不应有 body
- POST/PUT 需包含完整资源数据
- PATCH 只需包含变更字段`;

const archContent = `# 系统架构设计

## 技术栈

- **前端**: React 19 + Tailwind CSS 4
- **后端**: Python FastAPI
- **数据库**: PostgreSQL 16

## 部署架构

> 采用容器化部署，使用 Kubernetes 进行编排

\`\`\`yaml
services:
  frontend:
    image: rdtools-frontend:latest
    ports:
      - "3000:80"
  backend:
    image: rdtools-backend:latest
    ports:
      - "8000:8000"
\`\`\`

### 高可用设计

- 应用层：多副本部署，最少 *2* 个实例
- 数据库：主从复制 + 自动故障转移`;

const mockSpaces = [
  { id: 1, name: '产品文档', description: '产品需求与设计文档', project_id: 1 },
  { id: 2, name: '技术文档', description: '技术方案与架构文档', project_id: 1 },
];

const mockPages = [
  { id: 1, space_id: 1, parent_id: null, title: '产品概述', content: '# 产品概述\n\nRDTools 是一款面向研发团队的 **全流程管控工具**。\n\n## 核心功能\n\n- 项目管理\n- 需求管理\n- 测试管理\n- 迭代管理\n\n> 让研发管理更简单高效', updated_at: '2024-06-01' },
  { id: 2, space_id: 1, parent_id: 1, title: '功能清单', content: '# 功能清单\n\n## 已完成\n\n- 用户认证与授权\n- 项目 CRUD\n- 需求树管理\n\n## 进行中\n\n- Wiki 知识库\n- AI 助手增强\n\n```javascript\n// 示例代码\nconst features = await api.getFeatures();\nconsole.log(features);\n```', updated_at: '2024-06-10' },
  { id: 3, space_id: 1, parent_id: 1, title: '路线图', content: '# 产品路线图\n\n## Q1 2024\n\n- 基础框架搭建\n- 用户管理模块\n\n## Q2 2024\n\n- 需求管理\n- 测试管理\n- **Wiki 知识库**\n\n## Q3 2024\n\n- AI 辅助功能\n- 数据分析看板', updated_at: '2024-06-05' },
  { id: 4, space_id: 2, parent_id: null, title: 'API 设计规范', content: sampleContent, updated_at: '2024-06-12' },
  { id: 5, space_id: 2, parent_id: null, title: '系统架构设计', content: archContent, updated_at: '2024-06-08' },
];

const mockVersions = [
  { id: 1, page_id: 4, version: 3, author: '张三', created_at: '2024-06-12T10:30:00', summary: '添加请求格式说明' },
  { id: 2, page_id: 4, version: 2, author: '李四', created_at: '2024-06-10T14:00:00', summary: '更新命名规范' },
  { id: 3, page_id: 4, version: 1, author: '张三', created_at: '2024-06-01T09:00:00', summary: '初始创建' },
];

const mockComments = [
  { id: 1, page_id: 4, author: '李四', content: '建议补充错误码规范', created_at: '2024-06-11T16:00:00' },
  { id: 2, page_id: 4, author: '王五', content: '分页接口的参数约定也需要加上', created_at: '2024-06-12T09:20:00' },
];

// ─── Page Tree Node ──────────────────────────────────────────────────────────
function PageTreeNode({ page, pages, level, activePageId, onSelect }) {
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

// ─── Main Component ──────────────────────────────────────────────────────────
export default function Wiki() {
  const [projects, setProjects] = useState(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState(null);
  const [spaces, setSpaces] = useState([]);
  const [pages, setPages] = useState([]);
  const [activePage, setActivePage] = useState(null);
  const [editMode, setEditMode] = useState(false);
  const [editContent, setEditContent] = useState('');
  const [editTitle, setEditTitle] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [expandedSpaces, setExpandedSpaces] = useState({});
  const [showCreateSpace, setShowCreateSpace] = useState(false);
  const [showCreatePage, setShowCreatePage] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [versions, setVersions] = useState([]);
  const [comments, setComments] = useState([]);
  const [newComment, setNewComment] = useState('');
  const [spaceForm, setSpaceForm] = useState({ name: '', description: '' });
  const [pageForm, setPageForm] = useState({ title: '', space_id: '', parent_id: '' });
  const initExpandedRef = useRef(false);
  const initPageRef = useRef(false);

  // Memoize the sanitized rendered HTML so we don't re-run the markdown
  // converter + DOMPurify on every keystroke/render (only when content changes).
  const editPreviewHtml = useMemo(
    () => DOMPurify.sanitize(mdToHtml(editContent)),
    [editContent],
  );
  const activePageHtml = useMemo(
    () => DOMPurify.sanitize(mdToHtml(activePage?.content)),
    [activePage?.content],
  );

  // Load projects
  useEffect(() => {
    const load = async () => {
      try {
        const res = await projectsApi.list();
        if (res.data?.length) {
          setProjects(res.data);
          setSelectedProjectId((current) => current || res.data[0].id);
        }
      } catch { /* use mock */ }
    };
    load();
  }, []);

  // Load spaces when project changes
  useEffect(() => {
    if (!selectedProjectId) return;
    const load = async () => {
      try {
        const res = await wikiApi.listSpaces(selectedProjectId);
        setSpaces(res.data?.length ? res.data : mockSpaces);
      } catch {
        setSpaces(mockSpaces);
      }
    };
    load();
  }, [selectedProjectId]);

  useEffect(() => {
    initExpandedRef.current = false;
    initPageRef.current = false;
  }, [spaces]);

  // Load all pages for current spaces
  useEffect(() => {
    if (!spaces.length) return;
    const load = async () => {
      try {
        // Fetch all spaces' pages in parallel rather than sequentially.
        const responses = await Promise.all(
          spaces.map((space) => wikiApi.listPages(space.id).catch(() => null))
        );
        const allPages = responses.flatMap((res) => (res?.data?.length ? res.data : []));
        setPages(allPages.length ? allPages : mockPages);
      } catch {
        setPages(mockPages);
      }
    };
    load();
  }, [spaces]);

  // expand all spaces by default
  useEffect(() => {
    if (!spaces.length || initExpandedRef.current) return;
    initExpandedRef.current = true;
    setExpandedSpaces((prev) => {
      const exp = { ...prev };
      spaces.forEach((s) => { if (!(s.id in exp)) exp[s.id] = true; });
      return exp;
    });
  }, [spaces]);

  // Select first page on load
  useEffect(() => {
    if (!pages.length || initPageRef.current) return;
    initPageRef.current = true;
    setActivePage(pages[0]);
  }, [pages]);

  // Load comments when page changes
  useEffect(() => {
    if (!activePage) return;
    const pageId = activePage.id;
    const load = async () => {
      try {
        const res = await wikiApi.getComments(pageId);
        setComments(res.data?.length ? res.data : mockComments.filter((c) => c.page_id === pageId));
      } catch {
        setComments(mockComments.filter((c) => c.page_id === pageId));
      }
    };
    load();
  }, [activePage]);

  const handleSelectPage = (page) => {
    setActivePage(page);
    setEditMode(false);
    setShowHistory(false);
  };

  const handleSelectProject = (id) => {
    setSelectedProjectId(id);
    setActivePage(null);
  };

  const handleEdit = () => {
    setEditContent(activePage.content || '');
    setEditTitle(activePage.title);
    setEditMode(true);
  };

  const handleSave = async () => {
    const updated = { ...activePage, title: editTitle, content: editContent };
    try {
      await wikiApi.updatePage(activePage.id, { title: editTitle, content: editContent });
    } catch { /* proceed with local update */ }
    setPages((prev) => prev.map((p) => (p.id === activePage.id ? updated : p)));
    setActivePage(updated);
    setEditMode(false);
  };

  const handleCancel = () => setEditMode(false);

  const handleDelete = async () => {
    if (!activePage) return;
    try {
      await wikiApi.deletePage(activePage.id);
    } catch { /* proceed locally */ }
    setPages((prev) => prev.filter((p) => p.id !== activePage.id));
    setActivePage(null);
  };

  const handleShowHistory = async () => {
    if (!activePage) return;
    try {
      const res = await wikiApi.getVersions(activePage.id);
      setVersions(res.data?.length ? res.data : mockVersions.filter((v) => v.page_id === activePage.id));
    } catch {
      setVersions(mockVersions.filter((v) => v.page_id === activePage.id));
    }
    setShowHistory(!showHistory);
  };

  const handleAddComment = async () => {
    if (!newComment.trim() || !activePage) return;
    const comment = { id: Date.now(), page_id: activePage.id, author: '当前用户', content: newComment, created_at: new Date().toISOString() };
    try {
      const res = await wikiApi.addComment(activePage.id, { content: newComment });
      setComments((prev) => [...prev, res.data || comment]);
    } catch {
      setComments((prev) => [...prev, comment]);
    }
    setNewComment('');
  };

  const handleDeleteComment = async (commentId) => {
    try { await wikiApi.deleteComment(commentId); } catch { /* local */ }
    setComments((prev) => prev.filter((c) => c.id !== commentId));
  };

  const handleCreateSpace = async (e) => {
    e.preventDefault();
    const data = { ...spaceForm, project_id: selectedProjectId };
    try {
      const res = await wikiApi.createSpace(data);
      setSpaces((prev) => [...prev, res.data || { ...data, id: Date.now() }]);
    } catch {
      setSpaces((prev) => [...prev, { ...data, id: Date.now() }]);
    }
    setSpaceForm({ name: '', description: '' });
    setShowCreateSpace(false);
  };

  const handleCreatePage = async (e) => {
    e.preventDefault();
    const data = { title: pageForm.title, space_id: pageForm.space_id, parent_id: pageForm.parent_id || null, content: '' };
    try {
      const res = await wikiApi.createPage(data);
      const newPage = res.data || { ...data, id: Date.now(), updated_at: new Date().toISOString().slice(0, 10) };
      setPages((prev) => [...prev, newPage]);
      setActivePage(newPage);
    } catch {
      const newPage = { ...data, id: Date.now(), updated_at: new Date().toISOString().slice(0, 10) };
      setPages((prev) => [...prev, newPage]);
      setActivePage(newPage);
    }
    setPageForm({ title: '', space_id: '', parent_id: '' });
    setShowCreatePage(false);
    setEditMode(true);
    setEditContent('');
    setEditTitle(pageForm.title);
  };

  const handleSearch = async () => {
    if (!searchQuery.trim()) {
      // reload all
      setPages(mockPages);
      return;
    }
    try {
      const res = await wikiApi.search(searchQuery, selectedProjectId);
      if (res.data?.length) setPages(res.data);
    } catch {
      const filtered = mockPages.filter((p) => p.title.includes(searchQuery) || p.content?.includes(searchQuery));
      setPages(filtered.length ? filtered : mockPages);
    }
  };

  const toggleSpace = (spaceId) => setExpandedSpaces((prev) => ({ ...prev, [spaceId]: !prev[spaceId] }));

  const handleOpenCreatePage = () => {
    setPageForm({ title: '', space_id: spaces[0]?.id || '', parent_id: '' });
    setShowCreatePage(true);
  };

  const activeSpace = activePage ? spaces.find((s) => s.id === activePage.space_id) : null;

  return (
    <div className="flex h-[calc(100vh-7rem)] -m-6 bg-white rounded-xl border border-gray-200 overflow-hidden">
      <WikiSidebar
        projects={projects}
        selectedProjectId={selectedProjectId}
        onSelectProject={handleSelectProject}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        onSearch={handleSearch}
        onCreateSpace={() => setShowCreateSpace(true)}
        onCreatePage={handleOpenCreatePage}
        spaces={spaces}
        pages={pages}
        expandedSpaces={expandedSpaces}
        onToggleSpace={toggleSpace}
        activePageId={activePage?.id}
        onSelectPage={handleSelectPage}
      />
      {activePage ? (
        <PageView
          activePage={activePage}
          activeSpace={activeSpace}
          editMode={editMode}
          editTitle={editTitle}
          setEditTitle={setEditTitle}
          editContent={editContent}
          setEditContent={setEditContent}
          editPreviewHtml={editPreviewHtml}
          activePageHtml={activePageHtml}
          showHistory={showHistory}
          setShowHistory={setShowHistory}
          versions={versions}
          comments={comments}
          newComment={newComment}
          setNewComment={setNewComment}
          onSave={handleSave}
          onCancelEdit={handleCancel}
          onEdit={handleEdit}
          onShowHistory={handleShowHistory}
          onDeletePage={handleDelete}
          onAddComment={handleAddComment}
          onDeleteComment={handleDeleteComment}
        />
      ) : (
        <WikiEmptyState />
      )}
      {showCreateSpace && (
        <CreateSpaceModal
          spaceForm={spaceForm}
          setSpaceForm={setSpaceForm}
          onClose={() => setShowCreateSpace(false)}
          onSubmit={handleCreateSpace}
        />
      )}
      {showCreatePage && (
        <CreatePageModal
          pageForm={pageForm}
          setPageForm={setPageForm}
          spaces={spaces}
          pages={pages}
          onClose={() => setShowCreatePage(false)}
          onSubmit={handleCreatePage}
        />
      )}
    </div>
  );
}

// ─── Sidebar ─────────────────────────────────────────────────────────────────
function WikiSidebar({
  projects, selectedProjectId, onSelectProject, searchQuery, onSearchChange, onSearch,
  onCreateSpace, onCreatePage, spaces, pages, expandedSpaces, onToggleSpace,
  activePageId, onSelectPage,
}) {
  return (
    <aside className="w-64 border-r border-gray-200 flex flex-col bg-gray-50 shrink-0">
      <div className="p-3 border-b border-gray-200">
        <select
          value={selectedProjectId}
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

// ─── Main Content Area ───────────────────────────────────────────────────────
function PageView({
  activePage, activeSpace, editMode, editTitle, setEditTitle, editContent, setEditContent,
  editPreviewHtml, activePageHtml, showHistory, setShowHistory, versions, comments,
  newComment, setNewComment, onSave, onCancelEdit, onEdit, onShowHistory, onDeletePage,
  onAddComment, onDeleteComment,
}) {
  return (
    <div className="flex-1 flex flex-col overflow-hidden">
      <WikiToolbar
        activePage={activePage}
        activeSpace={activeSpace}
        editMode={editMode}
        showHistory={showHistory}
        onSave={onSave}
        onCancelEdit={onCancelEdit}
        onEdit={onEdit}
        onShowHistory={onShowHistory}
        onDeletePage={onDeletePage}
      />
      <div className="flex-1 overflow-y-auto">
        <div className="flex h-full">
          <div className={`flex-1 flex flex-col ${showHistory ? 'border-r border-gray-200' : ''}`}>
            {editMode ? (
              <Editor
                editTitle={editTitle}
                setEditTitle={setEditTitle}
                editContent={editContent}
                setEditContent={setEditContent}
                editPreviewHtml={editPreviewHtml}
              />
            ) : (
              <PageReadView
                activePage={activePage}
                activePageHtml={activePageHtml}
                comments={comments}
                newComment={newComment}
                setNewComment={setNewComment}
                onAddComment={onAddComment}
                onDeleteComment={onDeleteComment}
              />
            )}
          </div>
          {showHistory && <HistoryPanel versions={versions} onClose={() => setShowHistory(false)} />}
        </div>
      </div>
    </div>
  );
}

function WikiToolbar({ activePage, activeSpace, editMode, showHistory, onSave, onCancelEdit, onEdit, onShowHistory, onDeletePage }) {
  return (
    <div className="flex items-center justify-between px-6 py-3 border-b border-gray-200 bg-white shrink-0">
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <BookOpen className="w-4 h-4" />
        {activeSpace && (
          <>
            <span className="hover:text-indigo-600 cursor-pointer">{activeSpace.name}</span>
            <ChevronRight className="w-3.5 h-3.5" />
          </>
        )}
        <span className="text-gray-800 font-medium">{activePage.title}</span>
      </div>
      <div className="flex items-center gap-2">
        {editMode ? (
          <>
            <button onClick={onSave} className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition-colors">
              <Save className="w-4 h-4" /> 保存
            </button>
            <button onClick={onCancelEdit} className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium text-gray-600 bg-gray-100 hover:bg-gray-200 rounded-lg transition-colors">
              <X className="w-4 h-4" /> 取消
            </button>
          </>
        ) : (
          <>
            <button onClick={onEdit} className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium text-indigo-600 bg-indigo-50 hover:bg-indigo-100 rounded-lg transition-colors">
              <Edit3 className="w-4 h-4" /> 编辑
            </button>
            <button onClick={onShowHistory} className={`flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-lg transition-colors ${showHistory ? 'text-white bg-indigo-600' : 'text-gray-600 bg-gray-100 hover:bg-gray-200'}`}>
              <Clock className="w-4 h-4" /> 历史
            </button>
            <button onClick={onDeletePage} className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium text-red-600 bg-red-50 hover:bg-red-100 rounded-lg transition-colors">
              <Trash2 className="w-4 h-4" />
            </button>
          </>
        )}
      </div>
    </div>
  );
}

function Editor({ editTitle, setEditTitle, editContent, setEditContent, editPreviewHtml }) {
  return (
    <div className="flex flex-1 overflow-hidden">
      <div className="flex-1 flex flex-col border-r border-gray-200">
        <div className="px-6 pt-5 pb-2">
          <input
            type="text"
            value={editTitle}
            onChange={(e) => setEditTitle(e.target.value)}
            className="w-full text-2xl font-bold text-gray-900 outline-none border-b-2 border-transparent focus:border-indigo-500 pb-2 bg-transparent"
            placeholder="页面标题"
          />
        </div>
        <textarea
          value={editContent}
          onChange={(e) => setEditContent(e.target.value)}
          className="flex-1 px-6 py-3 text-sm font-mono text-gray-800 outline-none resize-none bg-gray-50"
          placeholder="输入 Markdown 内容..."
        />
      </div>
      <div className="flex-1 overflow-y-auto px-8 py-5">
        <h1 className="text-2xl font-bold text-gray-900 mb-4 pb-2 border-b border-gray-200">{editTitle || '无标题'}</h1>
        <div className="prose max-w-none text-gray-700 leading-relaxed" dangerouslySetInnerHTML={{ __html: editPreviewHtml }} />
      </div>
    </div>
  );
}

function PageReadView({ activePage, activePageHtml, comments, newComment, setNewComment, onAddComment, onDeleteComment }) {
  return (
    <div className="px-8 py-6 overflow-y-auto">
      <div className="max-w-4xl">
        <h1 className="text-2xl font-bold text-gray-900 mb-1">{activePage.title}</h1>
        <p className="text-xs text-gray-400 mb-6">最后更新: {activePage.updated_at}</p>
        <div className="prose max-w-none text-gray-700 leading-relaxed" dangerouslySetInnerHTML={{ __html: activePageHtml }} />
        <CommentsSection
          comments={comments}
          newComment={newComment}
          setNewComment={setNewComment}
          onAddComment={onAddComment}
          onDeleteComment={onDeleteComment}
        />
      </div>
    </div>
  );
}

function CommentsSection({ comments, newComment, setNewComment, onAddComment, onDeleteComment }) {
  return (
    <div className="mt-12 pt-6 border-t border-gray-200">
      <h3 className="flex items-center gap-2 text-base font-semibold text-gray-800 mb-4">
        <MessageSquare className="w-5 h-5 text-indigo-500" />
        评论 ({comments.length})
      </h3>
      <div className="space-y-3 mb-4">
        {comments.map((c) => (
          <div key={c.id} className="flex gap-3 p-3 bg-gray-50 rounded-lg group">
            <div className="w-8 h-8 rounded-full bg-indigo-100 flex items-center justify-center shrink-0">
              <span className="text-xs font-medium text-indigo-600">{c.author?.[0]}</span>
            </div>
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2 mb-1">
                <span className="text-sm font-medium text-gray-800">{c.author}</span>
                <span className="text-xs text-gray-400">{new Date(c.created_at).toLocaleString('zh-CN')}</span>
              </div>
              <p className="text-sm text-gray-600">{c.content}</p>
            </div>
            <button onClick={() => onDeleteComment(c.id)} className="opacity-0 group-hover:opacity-100 p-1 text-gray-400 hover:text-red-500 transition-all">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        ))}
        {comments.length === 0 && <p className="text-sm text-gray-400 py-2">暂无评论</p>}
      </div>
      <div className="flex gap-2">
        <input
          type="text"
          value={newComment}
          onChange={(e) => setNewComment(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && onAddComment()}
          placeholder="添加评论..."
          className="flex-1 px-3 py-2 text-sm border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
        />
        <button onClick={onAddComment} className="flex items-center gap-1.5 px-4 py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition-colors">
          <Send className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}

function HistoryPanel({ versions, onClose }) {
  return (
    <div className="w-72 overflow-y-auto bg-gray-50 p-4 shrink-0">
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-sm font-semibold text-gray-800">版本历史</h3>
        <button onClick={onClose} className="p-1 hover:bg-gray-200 rounded">
          <X className="w-4 h-4 text-gray-400" />
        </button>
      </div>
      <div className="space-y-2">
        {versions.map((v) => (
          <div key={v.id} className="p-3 bg-white rounded-lg border border-gray-200 hover:border-indigo-300 cursor-pointer transition-colors">
            <div className="flex items-center justify-between mb-1">
              <span className="text-xs font-medium text-indigo-600">v{v.version}</span>
              <span className="text-xs text-gray-400">{new Date(v.created_at).toLocaleDateString('zh-CN')}</span>
            </div>
            <p className="text-sm text-gray-700">{v.summary}</p>
            <p className="text-xs text-gray-400 mt-1">{v.author}</p>
          </div>
        ))}
        {versions.length === 0 && <p className="text-sm text-gray-400 text-center py-4">暂无历史版本</p>}
      </div>
    </div>
  );
}

function WikiEmptyState() {
  return (
    <div className="flex-1 flex flex-col items-center justify-center text-gray-400">
      <BookOpen className="w-16 h-16 mb-4 opacity-30" />
      <p className="text-lg font-medium">选择或创建一个页面</p>
      <p className="text-sm mt-1">从左侧空间树中选择一个页面开始浏览</p>
    </div>
  );
}

// ─── Modals ──────────────────────────────────────────────────────────────────
function CreateSpaceModal({ spaceForm, setSpaceForm, onClose, onSubmit }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-md p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-900">新建空间</h3>
          <button onClick={onClose} className="p-1 hover:bg-gray-100 rounded-lg"><X className="w-5 h-5 text-gray-400" /></button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">空间名称</label>
            <input
              type="text"
              required
              value={spaceForm.name}
              onChange={(e) => setSpaceForm((f) => ({ ...f, name: e.target.value }))}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
              placeholder="例如：产品文档"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">描述</label>
            <textarea
              value={spaceForm.description}
              onChange={(e) => setSpaceForm((f) => ({ ...f, description: e.target.value }))}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
              rows={3}
              placeholder="空间描述（可选）"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm font-medium text-gray-600 bg-gray-100 hover:bg-gray-200 rounded-lg transition-colors">
              取消
            </button>
            <button type="submit" className="px-4 py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition-colors">
              创建
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function CreatePageModal({ pageForm, setPageForm, spaces, pages, onClose, onSubmit }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-md p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-900">新建页面</h3>
          <button onClick={onClose} className="p-1 hover:bg-gray-100 rounded-lg"><X className="w-5 h-5 text-gray-400" /></button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">页面标题</label>
            <input
              type="text"
              required
              value={pageForm.title}
              onChange={(e) => setPageForm((f) => ({ ...f, title: e.target.value }))}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
              placeholder="页面标题"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">所属空间</label>
            <select
              required
              value={pageForm.space_id}
              onChange={(e) => setPageForm((f) => ({ ...f, space_id: e.target.value }))}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
            >
              <option value="">选择空间</option>
              {spaces.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">父页面（可选）</label>
            <select
              value={pageForm.parent_id}
              onChange={(e) => setPageForm((f) => ({ ...f, parent_id: e.target.value }))}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
            >
              <option value="">无（顶级页面）</option>
              {pages
                .filter((p) => String(p.space_id) === String(pageForm.space_id))
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    <CornerDownRight className="w-3 h-3" /> {p.title}
                  </option>
                ))}
            </select>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm font-medium text-gray-600 bg-gray-100 hover:bg-gray-200 rounded-lg transition-colors">
              取消
            </button>
            <button type="submit" className="px-4 py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition-colors">
              创建
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
