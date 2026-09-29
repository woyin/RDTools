/** JR-U02: markdown rendering sanitization and mention rendering; the
 * editor's toolbar insertion, mention autocomplete, and image paste upload. */

import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const { attachmentsApi } = vi.hoisted(() => ({
  attachmentsApi: {
    upload: vi.fn(),
    download: vi.fn(),
  },
}));

vi.mock('../../api/client', () => ({ attachmentsApi }));
import MarkdownEditor from '../../components/MarkdownEditor';
import MarkdownView, { renderMarkdown } from '../../components/MarkdownView';

describe('MarkdownView sanitization', () => {
  it('strips script tags, onerror handlers, and javascript: links', () => {
    const html = renderMarkdown([
      'hello <script>alert(1)</script> world',
      '<img src="x" onerror="alert(1)">',
      '[click](javascript:alert(1))',
    ].join('\n'));
    expect(html).not.toContain('<script');
    expect(html).not.toContain('onerror');
    expect(html).not.toContain('javascript:');
  });

  it('renders gfm basics: headings, task lists, code blocks, tables, links', () => {
    const html = renderMarkdown(
      '## 标题\n\n- [ ] 待办\n- [x] 完成\n\n```js\ncode()\n```\n\n| a | b |\n| - | - |\n| 1 | 2 |\n\n[站点](https://example.com)',
    );
    expect(html).toContain('<h2');
    expect(html).toContain('<input'); // gfm task list checkbox
    expect(html).toContain('checked=""'); // [x] done entry
    expect(html).toContain('<code');
    expect(html).toContain('<table');
    expect(html).toContain('href="https://example.com"');
  });

  it('renders mention tokens as user chips without raw user: hrefs', () => {
    const html = renderMarkdown('请看 @[张三](user:1a2b3c4d-0000-0000-0000-000000000000)');
    expect(html).toContain('class="mention"');
    expect(html).toContain('@张三');
    expect(html).not.toContain('href');
  });

  it('keeps live DOM clean for an XSS battery via MarkdownView', () => {
    render(<MarkdownView content={'<script>bad()</script>\n\n<img src=x onerror="bad()">\n\n[x](javascript:bad())'} testId="md-xss" />);
    const view = screen.getByTestId('md-xss');
    expect(view.querySelector('script')).toBeNull();
    expect(view.innerHTML).not.toContain('onerror');
    expect(view.innerHTML).not.toContain('javascript:');
  });

  it('resolves attachment images into authenticated object URLs', async () => {
    const blobUrl = 'blob:mock';
    // jsdom lacks URL.createObjectURL.
    URL.createObjectURL = vi.fn(() => blobUrl);
    URL.revokeObjectURL = vi.fn();
    attachmentsApi.download.mockResolvedValue({ data: new Blob(['img']) });
    render(<MarkdownView content={'![截图](attachment:1a2b3c4d-0000-0000-0000-000000000000)'} testId="md-attach" />);
    await waitFor(() => {
      const img = screen.getByTestId('md-attach').querySelector('img');
      expect(img?.getAttribute('src')).toBe(blobUrl);
    });
    expect(attachmentsApi.download).toHaveBeenCalledWith('1a2b3c4d-0000-0000-0000-000000000000');
  });
});

describe('MarkdownEditor', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('toolbar buttons insert markdown snippets', async () => {
    const onChange = vi.fn();
    const { unmount } = render(<MarkdownEditor value="正文" onChange={onChange} testId="ed" />);
    await userEvent.click(screen.getByTestId('md-加粗'));
    // Cursor defaults to position 0: the snippet lands before the text.
    expect(onChange).toHaveBeenCalledWith('**文本**正文');
    unmount();

    const tableChange = vi.fn();
    render(<MarkdownEditor value="" onChange={tableChange} testId="ed2" />);
    await userEvent.click(screen.getByTestId('md-表格'));
    expect(tableChange).toHaveBeenCalledWith(expect.stringContaining('| 列1 | 列2 |'));
  });

  it('preview toggle renders sanitized markdown instead of the textarea', async () => {
    render(<MarkdownEditor value={'<script>x()</script>\n\n# 标题'} onChange={vi.fn()} testId="ed" />);
    await userEvent.click(screen.getByTestId('md-preview-toggle'));
    const preview = screen.getByTestId('ed-preview');
    expect(preview.querySelector('script')).toBeNull();
    expect(preview.querySelector('h1')).not.toBeNull();
  });

  const MEMBERS = [
    { user_id: 'u-1', full_name: '张三' },
    { user_id: 'u-2', username: 'lisi' },
  ];

  it('@ triggers member autocomplete and inserts the stable mention token', async () => {
    const onChange = vi.fn();
    render(<MarkdownEditor value="hello @" onChange={onChange} members={MEMBERS} testId="ed" />);
    const textarea = screen.getByTestId('ed-textarea') as HTMLTextAreaElement;
    textarea.focus();
    textarea.setSelectionRange(7, 7); // caret right after the @
    fireEvent.keyUp(textarea, { key: '@' });
    const options = await screen.findAllByTestId('md-mention-option');
    expect(options).toHaveLength(2);
    await userEvent.click(options[0]);
    expect(onChange).toHaveBeenCalledWith('hello @[张三](user:u-1) ');
  });

  it('pasting an image uploads it and inserts an attachment image token', async () => {
    attachmentsApi.upload.mockResolvedValue({ data: { id: 'att-1', filename: '截图.png' } });
    const onChange = vi.fn();
    render(<MarkdownEditor value="" onChange={onChange} entityType="work_item" entityId="wi-1" testId="ed" />);
    const textarea = screen.getByTestId('ed-textarea');
    const file = new File(['bits'], '截图.png', { type: 'image/png' });
    const paste = {
      clipboardData: { files: [file] },
      preventDefault: vi.fn(),
    } as unknown as React.ClipboardEvent;
    fireEvent.paste(textarea, paste);
    await waitFor(() => expect(attachmentsApi.upload).toHaveBeenCalled());
    const form = attachmentsApi.upload.mock.calls[0][0] as FormData;
    expect(form.get('entity_type')).toBe('work_item');
    expect(form.get('entity_id')).toBe('wi-1');
    expect(form.get('file')).toBe(file);
    await waitFor(() => expect(onChange).toHaveBeenCalledWith('\n![截图.png](attachment:att-1)\n'));
  });
});
