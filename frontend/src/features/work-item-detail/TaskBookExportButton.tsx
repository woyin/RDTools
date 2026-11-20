/** Z4-T2: export the work item task book as Markdown and copy it. */

import { useState } from 'react';
import { workItemsApi } from '../../api/client';
import { describeApiError } from '../../lib/apiError';

type Props = {
  item: { id: string; key?: string | null; revision?: number | null };
};

function statusOf(error: unknown): number | undefined {
  return (error as { response?: { status?: number } })?.response?.status;
}

function explain(error: unknown): string {
  const status = statusOf(error);
  if (status === 409) return '导出要求的版本与当前不一致，请刷新后重试';
  if (status === 404) return '事项不存在或不可见';
  return describeApiError(error);
}

export default function TaskBookExportButton({ item }: Props) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  async function load(): Promise<string> {
    const response = await workItemsApi.taskBook(item.id);
    return await (response.data as Blob).text();
  }

  async function run(action: (markdown: string) => void | Promise<void>) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await action(await load());
    } catch (err) {
      setError(explain(err));
    } finally {
      setBusy(false);
    }
  }

  function download(markdown: string) {
    const filename = `${item.key || item.id}-r${item.revision ?? 'unknown'}.md`;
    const url = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown;charset=utf-8' }));
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
    setMessage(`已导出 ${filename}`);
  }

  return (
    <section className="mt-4 space-y-2 text-sm" aria-label="任务书导出">
      {error && <p role="alert" data-testid="task-book-error">{error}</p>}
      {message && <p role="status" data-testid="task-book-status">{message}</p>}
      <div className="flex gap-2">
        <button
          type="button"
          data-testid="task-book-export"
          disabled={busy}
          className="rounded border border-gray-300 dark:border-gray-600 px-2 py-1"
          onClick={() => void run(download)}
        >
          导出任务书
        </button>
        <button
          type="button"
          data-testid="task-book-copy"
          disabled={busy}
          className="rounded border border-gray-300 dark:border-gray-600 px-2 py-1"
          onClick={() => void run(async (markdown) => {
            await navigator.clipboard.writeText(markdown);
            setMessage('任务书已复制到剪贴板');
          })}
        >
          复制
        </button>
      </div>
    </section>
  );
}
