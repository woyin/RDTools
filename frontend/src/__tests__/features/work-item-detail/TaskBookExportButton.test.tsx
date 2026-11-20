/** Z4-T2: task book export/copy entry. */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const { workItemsApi } = vi.hoisted(() => ({ workItemsApi: { taskBook: vi.fn() } }));
vi.mock('../../../api/client', () => ({ workItemsApi }));

import TaskBookExportButton from '../../../features/work-item-detail/TaskBookExportButton';

const ITEM = { id: 'wi-1', key: 'PROJ-7', revision: 5 };
const MARKDOWN = '# PROJ-7 登录页崩溃\n';
// jsdom's Blob has no text(); the browser Blob returned by the client does.
const markdownBlob = { text: async () => MARKDOWN } as unknown as Blob;

function apiError(status: number) {
  return { response: { status, data: { detail: 'server said no' } } };
}

describe('TaskBookExportButton', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // jsdom does not implement object URLs or anchor navigation.
    URL.createObjectURL = vi.fn(() => 'blob:mock');
    URL.revokeObjectURL = vi.fn();
    HTMLAnchorElement.prototype.click = vi.fn();
    Object.assign(navigator, { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
  });

  it('downloads markdown with key and revision in filename', async () => {
    workItemsApi.taskBook.mockResolvedValue({ data: markdownBlob });
    const anchors: HTMLAnchorElement[] = [];
    const createElement = document.createElement.bind(document);
    const spy = vi.spyOn(document, 'createElement').mockImplementation(((tag: string) => {
      const element = createElement(tag) as HTMLElement;
      if (tag === 'a') anchors.push(element as HTMLAnchorElement);
      return element;
    }) as typeof document.createElement);
    render(<TaskBookExportButton item={ITEM} />);

    await userEvent.click(screen.getByTestId('task-book-export'));

    await waitFor(() => expect(workItemsApi.taskBook).toHaveBeenCalledWith('wi-1'));
    await waitFor(() => expect(anchors.length).toBe(1));
    expect(anchors[0].download).toBe('PROJ-7-r5.md');
    expect(await screen.findByTestId('task-book-status')).toHaveTextContent('PROJ-7-r5.md');
    spy.mockRestore();
  });

  it('copies markdown to clipboard', async () => {
    workItemsApi.taskBook.mockResolvedValue({ data: markdownBlob });
    render(<TaskBookExportButton item={ITEM} />);

    await userEvent.click(screen.getByTestId('task-book-copy'));

    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith(MARKDOWN));
    expect(await screen.findByTestId('task-book-status')).toHaveTextContent('已复制');
  });

  it('shows refresh hint on 409', async () => {
    workItemsApi.taskBook.mockRejectedValue(apiError(409));
    render(<TaskBookExportButton item={ITEM} />);

    await userEvent.click(screen.getByTestId('task-book-export'));

    expect(await screen.findByTestId('task-book-error')).toHaveTextContent('请刷新后重试');
  });

  it('shows not-found on 404', async () => {
    workItemsApi.taskBook.mockRejectedValue(apiError(404));
    render(<TaskBookExportButton item={ITEM} />);

    await userEvent.click(screen.getByTestId('task-book-export'));

    expect(await screen.findByTestId('task-book-error')).toHaveTextContent('事项不存在或不可见');
  });
});
