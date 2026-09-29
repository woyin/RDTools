/**
 * JR-U02: markdown editor with toolbar, live preview, image paste/drop
 * upload (stored as `![alt](attachment:<id>)`), and `@` mention
 * autocomplete over project members (stored as `@[显示名](user:uuid)`).
 */
import { useEffect, useRef, useState } from 'react';
import { attachmentsApi } from '../api/client';
import MarkdownView from './MarkdownView';

export type EditorMember = { user_id: string; username?: string; full_name?: string };

const SNIPPETS: Array<{ label: string; title: string; wrap: [string, string] | null; block?: string }> = [
  { label: 'H', title: '标题', wrap: null, block: '## ' },
  { label: 'B', title: '加粗', wrap: ['**', '**'] },
  { label: 'I', title: '斜体', wrap: ['*', '*'] },
  { label: '• 列表', title: '列表', wrap: null, block: '- ' },
  { label: '☑ 任务', title: '任务列表', wrap: null, block: '- [ ] ' },
  { label: '</> 代码', title: '代码块', wrap: ['\n```\n', '\n```\n'] },
  { label: '🔗 链接', title: '链接', wrap: ['[', '](https://)'] },
];

const TABLE_SNIPPET = '\n| 列1 | 列2 |\n| --- | --- |\n| 内容 | 内容 |\n';

export default function MarkdownEditor({ value, onChange, placeholder, members = [], entityType, entityId, rows = 4, testId }: {
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  members?: EditorMember[];
  entityType?: string;
  entityId?: string;
  rows?: number;
  testId?: string;
}) {
  const [previewing, setPreviewing] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [mentionQuery, setMentionQuery] = useState<string | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  // Close the mention popup once the @query is gone from the text.
  useEffect(() => {
    if (mentionQuery === null) return;
    const pos = textareaRef.current?.selectionStart ?? value.length;
    const before = value.slice(0, pos);
    const match = before.match(/@([^\s@]*)$/);
    if (!match) setMentionQuery(null);
    else if (match[1] !== mentionQuery) setMentionQuery(match[1]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  const insertAtCursor = (text: string, selection?: [number, number]) => {
    const el = textareaRef.current;
    if (!el) { onChange(value + text); return; }
    const start = el.selectionStart;
    const end = el.selectionEnd;
    const next = value.slice(0, start) + text + value.slice(end);
    onChange(next);
    requestAnimationFrame(() => {
      const caret = start + (selection ? selection[0] : text.length);
      el.focus();
      el.setSelectionRange(caret, start + (selection ? selection[1] : text.length));
    });
  };

  const applySnippet = (snippet: (typeof SNIPPETS)[number]) => {
    const el = textareaRef.current;
    const selected = el ? value.slice(el.selectionStart, el.selectionEnd) : '';
    if (snippet.wrap) {
      const [open, close] = snippet.wrap;
      insertAtCursor(open + (selected || '文本') + close,
        selected ? [open.length, open.length + selected.length] : undefined);
    } else if (snippet.block !== undefined) {
      const block: string = snippet.block;
      const elPos = el?.selectionStart ?? value.length;
      const lineStart = value.lastIndexOf('\n', elPos - 1) + 1;
      const next = value.slice(0, lineStart) + block + value.slice(lineStart);
      onChange(next);
      requestAnimationFrame(() => {
        textareaRef.current?.focus();
        textareaRef.current?.setSelectionRange(elPos + block.length, elPos + block.length);
      });
    }
  };

  const uploadImage = async (file: File) => {
    if (!entityType || !entityId) return;
    setUploading(true);
    try {
      const form = new FormData();
      form.append('file', file);
      form.append('entity_type', entityType);
      form.append('entity_id', entityId);
      const res = await attachmentsApi.upload(form);
      const attachment = res.data as { id: string; filename: string };
      insertAtCursor(`\n![${attachment.filename}](attachment:${attachment.id})\n`);
    } catch {
      /* upload failure keeps the text untouched */
    } finally {
      setUploading(false);
    }
  };

  const onPaste = (event: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const file = Array.from(event.clipboardData.files).find((f) => f.type.startsWith('image/'));
    if (file) {
      event.preventDefault();
      void uploadImage(file);
    }
  };

  const onDrop = (event: React.DragEvent<HTMLTextAreaElement>) => {
    const file = Array.from(event.dataTransfer.files).find((f) => f.type.startsWith('image/'));
    if (file) {
      event.preventDefault();
      void uploadImage(file);
    }
  };

  const trackMention = () => {
    const el = textareaRef.current;
    if (!el) return;
    const before = value.slice(0, el.selectionStart);
    const match = before.match(/@([^\s@]*)$/);
    setMentionQuery(match ? match[1] : null);
  };

  const mentionMatches = mentionQuery === null ? [] : members.filter((m) => {
    const label = m.full_name || m.username || m.user_id;
    return label.toLowerCase().includes(mentionQuery.toLowerCase());
  }).slice(0, 6);

  const pickMention = (member: EditorMember) => {
    const el = textareaRef.current;
    const pos = el?.selectionStart ?? value.length;
    const before = value.slice(0, pos);
    const at = before.lastIndexOf('@');
    const label = member.full_name || member.username || member.user_id.slice(0, 8);
    const token = `@[${label}](user:${member.user_id}) `;
    const next = value.slice(0, at) + token + value.slice(pos);
    onChange(next);
    setMentionQuery(null);
    requestAnimationFrame(() => {
      textareaRef.current?.focus();
      const caret = at + token.length;
      textareaRef.current?.setSelectionRange(caret, caret);
    });
  };

  const input = 'w-full rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-2 py-1 text-sm text-gray-800 dark:text-gray-100 font-mono';

  return (
    <div className="markdown-editor" data-testid={testId}>
      <div className="flex items-center gap-1 mb-1 text-xs">
        {SNIPPETS.map((snippet) => (
          <button
            key={snippet.label}
            type="button"
            title={snippet.title}
            onClick={() => applySnippet(snippet)}
            className="px-1.5 py-0.5 rounded border border-gray-200 dark:border-gray-600 text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700"
            data-testid={`md-${snippet.title}`}
          >
            {snippet.label}
          </button>
        ))}
        <button
          type="button"
          title="表格"
          onClick={() => insertAtCursor(TABLE_SNIPPET)}
          className="px-1.5 py-0.5 rounded border border-gray-200 dark:border-gray-600 text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700"
          data-testid="md-表格"
        >
          表格
        </button>
        <button
          type="button"
          onClick={() => setPreviewing((prev) => !prev)}
          className="ml-auto px-2 py-0.5 rounded border border-blue-300 text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-900/30"
          data-testid="md-preview-toggle"
        >
          {previewing ? '编辑' : '预览'}
        </button>
      </div>

      {previewing ? (
        <MarkdownView content={value} testId={`${testId ?? 'md'}-preview`} className="min-h-[2rem] rounded border border-gray-200 dark:border-gray-600 p-2" />
      ) : (
        <div className="relative">
          <textarea
            ref={textareaRef}
            value={value}
            rows={rows}
            placeholder={placeholder}
            onChange={(e) => onChange(e.target.value)}
            onKeyUp={trackMention}
            onClick={trackMention}
            onPaste={onPaste}
            onDrop={onDrop}
            className={input}
            data-testid={`${testId ?? 'md'}-textarea`}
          />
          {uploading && (
            <div className="absolute right-2 top-2 text-xs text-gray-500" data-testid="md-uploading">图片上传中…</div>
          )}
          {mentionMatches.length > 0 && (
            <ul className="absolute z-10 mt-1 w-56 rounded border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 shadow" data-testid="md-mention-list">
              {mentionMatches.map((member) => (
                <li key={member.user_id}>
                  <button
                    type="button"
                    onClick={() => pickMention(member)}
                    className="w-full px-2 py-1 text-left text-sm text-gray-800 dark:text-gray-100 hover:bg-blue-50 dark:hover:bg-blue-900/30"
                    data-testid="md-mention-option"
                  >
                    @{member.full_name || member.username || member.user_id.slice(0, 8)}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
