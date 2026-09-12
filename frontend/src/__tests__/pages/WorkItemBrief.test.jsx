/** R06: the task-brief editor edits scope/constraints/acceptance/repo with
 * version-guarded saves; failures keep local content; missing pre-execution
 * requirements are listed without blocking a save. */

import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

const { workItemsApi, reposApi } = vi.hoisted(() => ({
  workItemsApi: {
    list: vi.fn(),
    intake: vi.fn(),
    previewIntake: vi.fn(),
    updateStatus: vi.fn(),
    update: vi.fn(),
  },
  reposApi: { list: vi.fn() },
}));

vi.mock('../../api/client', () => ({ workItemsApi, reposApi }));
import WorkItems from '../../pages/WorkItems';

const ITEMS = [
  {
    id: 'item-1',
    title: '真实事项',
    type: 'task',
    status: 'needs_triage',
    priority: 'high',
    revision: 3,
    project_id: 'p-1',
    execution_constraints: '',
    target_repository_id: null,
    acceptance_items: [],
  },
];

function renderPage(initialEntries) {
  return render(
    React.createElement(MemoryRouter, { initialEntries }, React.createElement(WorkItems)),
  );
}

function seeded() {
  workItemsApi.list.mockResolvedValue({ data: ITEMS });
  reposApi.list.mockResolvedValue({
    data: [{ id: 'repo-9', name: '主仓库' }],
  });
  workItemsApi.update.mockResolvedValue({
    data: {
      ...ITEMS[0],
      revision: 4,
      execution_constraints: '只改登录模块',
      target_repository_id: 'repo-9',
      acceptance_items: [
        { id: 'acc-1', text: '登录成功跳转首页' },
        { id: 'srv-2', text: '错误提示清晰' },
      ],
    },
  });
}

async function openDetailAndEdit(user) {
  await user.click((await screen.findAllByText('真实事项'))[0]);
  await screen.findByTestId('work-item-brief');
  await user.type(screen.getByTestId('brief-constraints'), '只改登录模块');
  await user.click(screen.getByTestId('brief-add-entry'));
  await user.type(screen.getByLabelText('验收条目 1'), '登录成功跳转首页');
  await user.click(screen.getByTestId('brief-add-entry'));
  await user.type(screen.getByLabelText('验收条目 2'), '错误提示清晰');
  await user.selectOptions(screen.getByTestId('brief-repo'), 'repo-9');
}

describe('WorkItems task-brief editor (R06)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('selectedProjectId', 'p-1');
    seeded();
  });

  it('lists missing pre-execution requirements without blocking a save', async () => {
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click((await screen.findAllByText('真实事项'))[0]);

    expect(await screen.findByTestId('brief-missing')).toHaveTextContent(/目标仓库/);

    await openDetailAndEdit(user);
    await user.click(screen.getByTestId('brief-save'));

    expect(await screen.findByTestId('brief-saved')).toBeInTheDocument();
    expect(workItemsApi.update).toHaveBeenCalledWith('item-1', expect.objectContaining({
      expected_revision: 3,
      execution_constraints: '只改登录模块',
      target_repository_id: 'repo-9',
    }));
    // Receipt drives the new revision state; the missing list shrinks.
    await waitFor(() =>
      expect(screen.queryByTestId('brief-missing')).not.toBeInTheDocument(),
    );
  });

  it('a failed save keeps the local edits visible', async () => {
    workItemsApi.update.mockRejectedValue(new Error('backend down'));
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click((await screen.findAllByText('真实事项'))[0]);

    await openDetailAndEdit(user);
    await user.click(screen.getByTestId('brief-save'));

    expect(await screen.findByTestId('brief-error')).toBeInTheDocument();
    expect(screen.getByTestId('brief-constraints')).toHaveValue('只改登录模块');
  });

  it('a 409 conflict surfaces the reload affordance', async () => {
    workItemsApi.update.mockRejectedValue({ response: { status: 409 } });
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click((await screen.findAllByText('真实事项'))[0]);

    await openDetailAndEdit(user);
    await user.click(screen.getByTestId('brief-save'));

    expect(await screen.findByTestId('brief-conflict')).toBeInTheDocument();
    expect(screen.getByTestId('brief-reload')).toBeInTheDocument();
  });

  it('?focus= opens the item detail directly', async () => {
    const user = userEvent.setup();
    renderPage(['/work-items?focus=item-1']);
    expect(await screen.findByTestId('work-item-brief')).toBeInTheDocument();
  });
});
