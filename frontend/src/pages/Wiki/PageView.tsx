import {
  BookOpen, ChevronRight, Save, X, Edit3, Clock, Trash2, MessageSquare, Send,
} from 'lucide-react';
import type { WikiComment, WikiPage, WikiSpace, WikiVersion } from './markdown';

// ─── Main Content Area ───────────────────────────────────────────────────────
export default function PageView({
  activePage, activeSpace, editMode, editTitle, setEditTitle, editContent, setEditContent,
  editPreviewHtml, activePageHtml, showHistory, setShowHistory, versions, comments,
  newComment, setNewComment, onSave, onCancelEdit, onEdit, onShowHistory, onDeletePage,
  onAddComment, onDeleteComment,
}: {
  activePage: WikiPage;
  activeSpace?: WikiSpace | null;
  editMode: boolean;
  editTitle: string;
  setEditTitle: (value: string) => void;
  editContent: string;
  setEditContent: (value: string) => void;
  editPreviewHtml: string;
  activePageHtml: string;
  showHistory: boolean;
  setShowHistory: (value: boolean) => void;
  versions: WikiVersion[];
  comments: WikiComment[];
  newComment: string;
  setNewComment: (value: string) => void;
  onSave: () => void;
  onCancelEdit: () => void;
  onEdit: () => void;
  onShowHistory: () => void;
  onDeletePage: () => void;
  onAddComment: () => void;
  onDeleteComment: (commentId: string | number) => void;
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

function WikiToolbar({ activePage, activeSpace, editMode, showHistory, onSave, onCancelEdit, onEdit, onShowHistory, onDeletePage }: {
  activePage: WikiPage;
  activeSpace?: WikiSpace | null;
  editMode: boolean;
  showHistory: boolean;
  onSave: () => void;
  onCancelEdit: () => void;
  onEdit: () => void;
  onShowHistory: () => void;
  onDeletePage: () => void;
}) {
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

function Editor({ editTitle, setEditTitle, editContent, setEditContent, editPreviewHtml }: {
  editTitle: string;
  setEditTitle: (value: string) => void;
  editContent: string;
  setEditContent: (value: string) => void;
  editPreviewHtml: string;
}) {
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

function PageReadView({ activePage, activePageHtml, comments, newComment, setNewComment, onAddComment, onDeleteComment }: {
  activePage: WikiPage;
  activePageHtml: string;
  comments: WikiComment[];
  newComment: string;
  setNewComment: (value: string) => void;
  onAddComment: () => void;
  onDeleteComment: (commentId: string | number) => void;
}) {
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

function CommentsSection({ comments, newComment, setNewComment, onAddComment, onDeleteComment }: {
  comments: WikiComment[];
  newComment: string;
  setNewComment: (value: string) => void;
  onAddComment: () => void;
  onDeleteComment: (commentId: string | number) => void;
}) {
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

function HistoryPanel({ versions, onClose }: {
  versions: WikiVersion[];
  onClose: () => void;
}) {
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

export function WikiEmptyState() {
  return (
    <div className="flex-1 flex flex-col items-center justify-center text-gray-400">
      <BookOpen className="w-16 h-16 mb-4 opacity-30" />
      <p className="text-lg font-medium">选择或创建一个页面</p>
      <p className="text-sm mt-1">从左侧空间树中选择一个页面开始浏览</p>
    </div>
  );
}
