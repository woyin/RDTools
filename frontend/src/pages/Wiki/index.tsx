import { useState, useEffect, useRef, useMemo, type FormEvent } from 'react';
import DOMPurify from 'dompurify';
import { wikiApi, projectsApi } from '../../api/client';
import {
  mdToHtml, mockProjects, mockSpaces, mockPages, mockVersions, mockComments,
  type WikiPage, type WikiProject, type WikiSpace, type WikiVersion, type WikiComment,
} from './markdown';
import WikiSidebar from './Sidebar';
import PageView, { WikiEmptyState } from './PageView';
import { CreateSpaceModal, CreatePageModal, type SpaceForm, type PageForm } from './Modals';

// ─── Main Component ──────────────────────────────────────────────────────────
export default function Wiki() {
  const [projects, setProjects] = useState<WikiProject[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [spaces, setSpaces] = useState<WikiSpace[]>([]);
  const [pages, setPages] = useState<WikiPage[]>([]);
  const [activePage, setActivePage] = useState<WikiPage | null>(null);
  const [editMode, setEditMode] = useState(false);
  const [editContent, setEditContent] = useState('');
  const [editTitle, setEditTitle] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [expandedSpaces, setExpandedSpaces] = useState<Record<string, boolean>>({});
  const [showCreateSpace, setShowCreateSpace] = useState(false);
  const [showCreatePage, setShowCreatePage] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [versions, setVersions] = useState<WikiVersion[]>([]);
  const [comments, setComments] = useState<WikiComment[]>([]);
  const [newComment, setNewComment] = useState('');
  const [spaceForm, setSpaceForm] = useState<SpaceForm>({ name: '', description: '' });
  const [pageForm, setPageForm] = useState<PageForm>({ title: '', space_id: '', parent_id: '' });
  const initExpandedRef = useRef(false);
  const initPageRef = useRef(false);

  // Memoize the sanitized rendered HTML so we don't re-run the markdown
  // converter + DOMPurify on every keystroke/render (only when content changes).
  const editPreviewHtml = useMemo(
    () => DOMPurify.sanitize(mdToHtml(editContent)),
    [editContent],
  );
  const activePageHtml = useMemo(
    () => DOMPurify.sanitize(mdToHtml(activePage?.content ?? '')),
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
          spaces.map((space) => wikiApi.listPages(String(space.id)).catch(() => null))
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
        const res = await wikiApi.getComments(String(pageId));
        setComments(res.data?.length ? res.data : mockComments.filter((c) => c.page_id === pageId));
      } catch {
        setComments(mockComments.filter((c) => c.page_id === pageId));
      }
    };
    load();
  }, [activePage]);

  const handleSelectPage = (page: WikiPage) => {
    setActivePage(page);
    setEditMode(false);
    setShowHistory(false);
  };

  const handleSelectProject = (id: string) => {
    setSelectedProjectId(id);
    setActivePage(null);
  };

  const handleEdit = () => {
    setEditContent(activePage?.content || '');
    setEditTitle(activePage?.title || '');
    setEditMode(true);
  };

  const handleSave = async () => {
    if (!activePage) return;
    const updated = { ...activePage, title: editTitle, content: editContent };
    try {
      await wikiApi.updatePage(String(activePage.id), { title: editTitle, content: editContent });
    } catch { /* proceed with local update */ }
    setPages((prev) => prev.map((p) => (p.id === activePage.id ? updated : p)));
    setActivePage(updated);
    setEditMode(false);
  };

  const handleCancel = () => setEditMode(false);

  const handleDelete = async () => {
    if (!activePage) return;
    try {
      await wikiApi.deletePage(String(activePage.id));
    } catch { /* proceed locally */ }
    setPages((prev) => prev.filter((p) => p.id !== activePage.id));
    setActivePage(null);
  };

  const handleShowHistory = async () => {
    if (!activePage) return;
    try {
      const res = await wikiApi.getVersions(String(activePage.id));
      setVersions(res.data?.length ? res.data : mockVersions.filter((v) => v.page_id === activePage.id));
    } catch {
      setVersions(mockVersions.filter((v) => v.page_id === activePage.id));
    }
    setShowHistory(!showHistory);
  };

  const handleAddComment = async () => {
    if (!newComment.trim() || !activePage) return;
    const comment: WikiComment = { id: Date.now(), page_id: activePage.id, author: '当前用户', content: newComment, created_at: new Date().toISOString() };
    try {
      const res = await wikiApi.addComment(String(activePage.id), { content: newComment });
      setComments((prev) => [...prev, res.data || comment]);
    } catch {
      setComments((prev) => [...prev, comment]);
    }
    setNewComment('');
  };

  const handleDeleteComment = async (commentId: string | number) => {
    try { await wikiApi.deleteComment(String(commentId)); } catch { /* local */ }
    setComments((prev) => prev.filter((c) => c.id !== commentId));
  };

  const handleCreateSpace = async (e: FormEvent) => {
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

  const handleCreatePage = async (e: FormEvent) => {
    e.preventDefault();
    const data = { title: pageForm.title, space_id: pageForm.space_id, parent_id: pageForm.parent_id || null, content: '' };
    try {
      const res = await wikiApi.createPage(data);
      const newPage: WikiPage = res.data || { ...data, id: Date.now(), updated_at: new Date().toISOString().slice(0, 10) };
      setPages((prev) => [...prev, newPage]);
      setActivePage(newPage);
    } catch {
      const newPage: WikiPage = { ...data, id: Date.now(), updated_at: new Date().toISOString().slice(0, 10) };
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
      if (!selectedProjectId) return;
      const res = await wikiApi.search(searchQuery, selectedProjectId);
      if (res.data?.length) setPages(res.data);
    } catch {
      const filtered = mockPages.filter((p) => p.title.includes(searchQuery) || p.content?.includes(searchQuery));
      setPages(filtered.length ? filtered : mockPages);
    }
  };

  const toggleSpace = (spaceId: string | number) => setExpandedSpaces((prev) => ({ ...prev, [spaceId]: !prev[spaceId] }));

  const handleOpenCreatePage = () => {
    setPageForm({ title: '', space_id: String(spaces[0]?.id ?? ''), parent_id: '' });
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
