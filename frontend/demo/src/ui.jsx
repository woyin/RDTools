import { marked } from 'marked';
import DOMPurify from 'dompurify';
import {
  PRIORITY_COLORS,
  PRIORITY_LABELS,
  STATUS_LABELS,
  TYPE_COLORS,
  TYPE_LABELS,
} from './dataset.js';

marked.setOptions({ gfm: true, breaks: true });

/** 与生产 MarkdownView 相同的库与净化策略（marked + DOMPurify），但不依赖 API 客户端。 */
export function renderMarkdown(content) {
  const html = marked.parse(String(content ?? ''), { async: false });
  return DOMPurify.sanitize(html, { ALLOWED_URI_REGEXP: /^(?:https?|mailto):/i });
}

export function MarkdownPreview({ content, className = '' }) {
  return (
    <div
      className={'markdown-view max-w-none text-sm leading-relaxed text-gray-700 ' + className}
      dangerouslySetInnerHTML={{ __html: renderMarkdown(content) }}
    />
  );
}

export function TypeBadge({ type }) {
  return (
    <span className={'inline-flex items-center rounded px-1.5 py-0.5 text-xs font-medium ' + (TYPE_COLORS[type] || 'bg-gray-100 text-gray-600')}>
      {TYPE_LABELS[type] || type}
    </span>
  );
}

export function PriorityBadge({ priority }) {
  if (!priority) return null;
  return (
    <span className={'inline-flex items-center rounded px-1.5 py-0.5 text-xs font-medium ' + (PRIORITY_COLORS[priority] || 'bg-gray-100 text-gray-600')}>
      {PRIORITY_LABELS[priority] || priority}
    </span>
  );
}

export function StatusBadge({ status }) {
  const styles = {
    todo: 'bg-gray-100 text-gray-700',
    in_progress: 'bg-blue-100 text-blue-700',
    review: 'bg-amber-100 text-amber-800',
    done: 'bg-emerald-100 text-emerald-700',
  };
  return (
    <span className={'inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ' + (styles[status] || 'bg-gray-100 text-gray-600')}>
      {STATUS_LABELS[status] || status}
    </span>
  );
}

export function Avatar({ member }) {
  if (!member) return null;
  return (
    <span
      title={member.name + '（' + member.role + '）'}
      className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-indigo-100 text-xs font-semibold text-indigo-700"
    >
      {member.initials || member.name.slice(-1)}
    </span>
  );
}

export function PageHeader({ title, description, children }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h2 className="text-xl font-semibold text-gray-900">{title}</h2>
        {description && <p className="mt-1 text-sm text-gray-500">{description}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

export function DemoTag({ children = '合成演示' }) {
  return (
    <span className="inline-flex items-center rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">
      {children}
    </span>
  );
}

export function Field({ label, children, hint }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-xs font-medium text-gray-500">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-gray-400">{hint}</span>}
    </label>
  );
}

export const inputClass = 'w-full rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-900 shadow-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200';
export const selectClass = inputClass;
export const btnPrimary = 'inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50';
export const btnGhost = 'inline-flex items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50';
export const btnDanger = 'inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-medium text-red-600 hover:bg-red-50';
