/** A21: the workspace reflects real loading/empty/error states — demo items
 * are gone, refresh time only updates on successful fetches, failures keep
 * old data but mark it stale, and cards link to real work items. */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import Workspace from '../../pages/Workspace';
import { workItemsApi, workspaceApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  workItemsApi: {
    list: vi.fn(),
  },
  workspaceApi: {
    summary: vi.fn(),
  },
  requirementsApi: { list: vi.fn() },
}));

const mocked = vi.mocked(workItemsApi);
const mockedWorkspace = vi.mocked(workspaceApi);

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
  mockedWorkspace.summary.mockResolvedValue(response({ as_of: '', categories: {} }) as never);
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


/** A25: actionable queues bind exact backend totals and deep-link entries. */

describe('Workspace actionable queues (A25)', () => {
  it('renders backend totals (not estimates) and deep-links queue entries', async () => {
    mockedWorkspace.summary.mockResolvedValue(response({
      as_of: '2026-09-12T00:00:00',
      categories: {
        to_triage: { total: 57, items: [{ id: 'wi-9', title: '队列事项九' }] },
        to_adopt: { total: 2, items: [{ id: 'd-1', test_type: 'functional' }] },
        to_approve: { total: 0, items: [] },
        failed_runs: { total: 1, items: [{ id: 'r-1', goal: '重构登录', error_code: 'tool_timeout' }] },
      },
    }) as never);
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();

    expect(await screen.findByTestId('workspace-queues')).toBeInTheDocument();
    // Exact backend totals, not counts estimated from the 8 rendered rows.
    expect(screen.getByTestId('queue-total-to_triage')).toHaveTextContent('57');
    expect(screen.getByTestId('queue-total-to_approve')).toHaveTextContent('0');
    // Entries deep-link to their objects.
    expect(screen.getByTestId('queue-item-to_triage-wi-9').getAttribute('href')).toBe('/work-items?focus=wi-9');
    expect(screen.getByTestId('queue-item-to_adopt-d-1').getAttribute('href')).toBe('/test-cases?draft_id=d-1');
    expect(screen.getByTestId('queue-item-failed_runs-r-1').getAttribute('href')).toBe('/ai?run_id=r-1');
  });

  it('a failed summary never fakes queue numbers', async () => {
    mockedWorkspace.summary.mockRejectedValue(new Error('summary down'));
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();

    expect(await screen.findByTestId('workspace-item-wi-1')).toBeInTheDocument();
    expect(screen.queryByTestId('workspace-queues')).not.toBeInTheDocument();
  });
});
