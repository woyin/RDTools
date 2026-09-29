import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const { workItemsApi, searchApi, filtersApi } = vi.hoisted(() => ({
  workItemsApi: {
    intake: vi.fn(),
    list: vi.fn(),
    previewIntake: vi.fn(),
    updateStatus: vi.fn(),
  },
  searchApi: {
    rqlSearch: vi.fn(),
    rqlSuggest: vi.fn(),
    rqlExport: vi.fn(),
  },
  filtersApi: {
    search: vi.fn(),
    save: vi.fn(),
    list: vi.fn(),
    update: vi.fn(),
  },
}));

vi.mock('../../api/client', () => ({ workItemsApi, searchApi, filtersApi }));

import WorkItems from '../../pages/WorkItems';

function searchResult(items) {
  return {
    data: { rql: '', total: items.length, page: 1, page_size: 25, items },
  };
}

const bugRow = {
  id: 'bug-1',
  key: 'POOL-1',
  title: '缺陷事项',
  type: 'bug',
  status: 'needs_triage',
  priority: 'high',
  story_points: null,
  revision: 1,
  updated_at: '2026-09-29T00:00:00Z',
};

describe('WorkItems', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    workItemsApi.list.mockResolvedValue({ data: [] });
    filtersApi.list.mockResolvedValue({ data: [] });
  });

  it('shows a recoverable error instead of fabricated items when loading fails', async () => {
    workItemsApi.list.mockRejectedValue(new Error('network unavailable'));
    const user = userEvent.setup();

    render(React.createElement(MemoryRouter, null, React.createElement(WorkItems)));

    expect(await screen.findByText('无法加载事项，请重试。')).toBeInTheDocument();
    expect(screen.queryByText('客户要求导出发布报告')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));

    await waitFor(() => expect(workItemsApi.list).toHaveBeenCalledTimes(2));
  });

  it('keeps the server state visible when a status update fails', async () => {
    workItemsApi.list.mockResolvedValue({
      data: [{
        id: 'work-item-1',
        title: '真实事项',
        type: 'task',
        status: 'needs_triage',
        priority: 'medium',
        revision: 3,
      }],
    });
    workItemsApi.updateStatus.mockRejectedValue(new Error('network unavailable'));
    const user = userEvent.setup();

    render(React.createElement(MemoryRouter, null, React.createElement(WorkItems)));

    await screen.findAllByText('真实事项');
    await user.click(screen.getByRole('button', { name: '待评审' }));

    expect(await screen.findByText('无法更新事项，请重试。')).toBeInTheDocument();
    expect(workItemsApi.updateStatus).toHaveBeenCalledWith('work-item-1', 'needs_review', 3);
    expect(screen.getByRole('button', { name: '待整理' })).toBeInTheDocument();
  });

  it('JR-U06: ?type=bug lands as an initial RQL query and runs the search', async () => {
    searchApi.rqlSearch.mockResolvedValue(searchResult([bugRow]));

    render(
      React.createElement(
        MemoryRouter,
        { initialEntries: ['/work-items?type=bug'] },
        React.createElement(WorkItems),
      ),
    );

    expect(await screen.findByTestId('result-row-POOL-1')).toBeInTheDocument();
    expect(screen.getByTestId('rql-input')).toHaveValue("type = 'bug'");
    expect(searchApi.rqlSearch).toHaveBeenCalledWith(
      expect.objectContaining({ rql: "type = 'bug'", page: 1 }),
    );
  });
});
