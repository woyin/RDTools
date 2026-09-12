/** A21: the workspace reflects real loading/empty/error states — demo items
 * are gone, refresh time only updates on successful fetches, failures keep
 * old data but mark it stale, and cards link to real work items. */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import Workspace from '../../pages/Workspace';
import { workItemsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  workItemsApi: {
    list: vi.fn(),
  },
  requirementsApi: { list: vi.fn() },
}));

const mocked = vi.mocked(workItemsApi);

function response<T>(data: T): AxiosResponse<T> {
  return { data } as unknown as AxiosResponse<T>;
}

function renderPage() {
  return render(
    <MemoryRouter>
      <Workspace />
    </MemoryRouter>,
  );
}

const REAL_ITEMS = [
  { id: 'wi-1', title: '真实事项一', type: 'requirement', status: 'needs_triage', priority: 'high' },
  { id: 'wi-2', title: '真实事项二', type: 'bug', status: 'in_progress', priority: 'critical' },
];

beforeEach(() => {
  vi.clearAllMocks();
});

describe('Workspace real data states (A21)', () => {
  it('shows real items with links instead of demo items', async () => {
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();

    await waitFor(() => expect(screen.getByTestId('workspace-item-wi-1')).toBeInTheDocument());
    expect(screen.queryByText('整理本周客户反馈')).not.toBeInTheDocument();
    const link = screen.getByTestId('workspace-item-wi-1');
    expect(link.getAttribute('href')).toBe('/work-items?focus=wi-1');
  });

  it('shows an error with retry when the first load fails', async () => {
    mocked.list.mockRejectedValueOnce(new Error('down'));
    renderPage();

    expect(await screen.findByTestId('workspace-error')).toBeInTheDocument();

    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    await userEvent.click(screen.getAllByTestId('workspace-retry')[0]);
    expect(await screen.findByTestId('workspace-item-wi-2')).toBeInTheDocument();
    expect(screen.queryByTestId('workspace-error')).not.toBeInTheDocument();
  });

  it('shows an empty state (not fake items) when the project is empty', async () => {
    mocked.list.mockResolvedValue(response([]));
    renderPage();

    expect(await screen.findByText('暂无待办事项')).toBeInTheDocument();
    expect(screen.queryByText('整理本周客户反馈')).not.toBeInTheDocument();
  });

  it('marks old data stale when a refresh fails, keeping the data visible', async () => {
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();
    await waitFor(() => expect(screen.getByTestId('workspace-item-wi-1')).toBeInTheDocument());
    expect(screen.queryByTestId('workspace-stale')).not.toBeInTheDocument();

    mocked.list.mockRejectedValueOnce(new Error('refresh failed'));
    await userEvent.click(screen.getAllByTestId('workspace-retry')[0]);

    expect(await screen.findByTestId('workspace-stale')).toBeInTheDocument();
    // Data stays on screen, explicitly marked stale.
    expect(screen.getByTestId('workspace-item-wi-1')).toBeInTheDocument();
  });
});
