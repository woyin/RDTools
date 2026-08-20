import { X, CornerDownRight } from 'lucide-react';
import type { FormEvent } from 'react';
import type { WikiPage, WikiSpace } from './markdown';

export interface SpaceForm {
  name: string;
  description: string;
}

export interface PageForm {
  title: string;
  space_id: string;
  parent_id: string;
}

export function CreateSpaceModal({ spaceForm, setSpaceForm, onClose, onSubmit }: {
  spaceForm: SpaceForm;
  setSpaceForm: (updater: (prev: SpaceForm) => SpaceForm) => void;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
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

export function CreatePageModal({ pageForm, setPageForm, spaces, pages, onClose, onSubmit }: {
  pageForm: PageForm;
  setPageForm: (updater: (prev: PageForm) => PageForm) => void;
  spaces: WikiSpace[];
  pages: WikiPage[];
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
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
