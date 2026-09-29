import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const { workItemsApi } = vi.hoisted(() => ({
  workItemsApi: {
    intake: vi.fn(),
    list: vi.fn(),
    previewIntake: vi.fn(),
    updateStatus: vi.fn(),
  },
}));

vi.mock('../../api/client', () => ({ workItemsApi }));

import WorkItems from '../../pages/WorkItems';

describe('WorkItems', () => {
  beforeEach(() => {
    vi.clearAllMocks();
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

  it('JR-M06: honors the ?type=bug defect filter the /issues redirect lands with', async () => {
    workItemsApi.list.mockResolvedValue({
      data: [
        { id: 'bug-1', title: '缺陷事项', type: 'bug', status: 'needs_triage', priority: 'high', revision: 1 },
        { id: 'task-1', title: '普通任务', type: 'task', status: 'needs_triage', priority: 'medium', revision: 1 },
      ],
    });

    render(
      React.createElement(
        MemoryRouter,
        { initialEntries: ['/work-items?type=bug'] },
        React.createElement(WorkItems),
      ),
    );

    await screen.findAllByText('缺陷事项');
    expect(screen.queryByText('普通任务')).not.toBeInTheDocument();
    const typeSelect = screen.getByDisplayValue('Bug');
    expect(typeSelect).toBeInTheDocument();
  });
});
