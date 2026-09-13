/** R06: the task-brief editor edits scope/constraints/acceptance/repo with
 * version-guarded saves; failures keep local content; missing pre-execution
 * requirements are listed without blocking a save. */

import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

const { workItemsApi, reposApi, intakeDraftsApi } = vi.hoisted(() => ({
  workItemsApi: {
    list: vi.fn(),
    intake: vi.fn(),
    previewIntake: vi.fn(),
    updateStatus: vi.fn(),
    update: vi.fn(),
  },
  reposApi: { list: vi.fn() },
  intakeDraftsApi: {
    create: vi.fn(),
    list: vi.fn(),
    get: vi.fn(),
    adopt: vi.fn(),
  },
}));

vi.mock('../../api/client', () => ({ workItemsApi, reposApi, intakeDraftsApi }));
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


/** D10: the intake flow persists previews as drafts the user can review,
 * edit, and adopt — raw text kept, refresh-safe, manual creation intact. */
const { mockedIntake } = vi.hoisted(() => ({ mockedIntake: { create: vi.fn(), list: vi.fn(), get: vi.fn(), adopt: vi.fn() } }));

describe('WorkItems persisted intake drafts (D10)', () => {
  const mockedIntake = vi.mocked(intakeDraftsApi);

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('selectedProjectId', 'p-1');
    workItemsApi.list.mockResolvedValue({ data: ITEMS });
    reposApi.list.mockResolvedValue({ data: [] });
    workItemsApi.update.mockResolvedValue({ data: ITEMS[0] });
    workItemsApi.intake.mockResolvedValue({
      data: { work_item: { ...ITEMS[0], id: 'legacy-created', title: 'legacy' } },
    });
    workItemsApi.previewIntake.mockResolvedValue({ data: {} });
    mockedIntake.list.mockResolvedValue({ data: [] });
    mockedIntake.create.mockResolvedValue({
      data: {
        id: 'draft-77',
        kind: 'intake',
        status: 'pending',
        revision: 1,
        payload: {
          title: '深色模式切换',
          description: '支持深浅色主题切换',
          raw_text: '支持深色模式切换',
          type: 'task',
          priority: 'medium',
        },
      },
    });
    mockedIntake.adopt.mockResolvedValue({
      data: { ...ITEMS[0], id: 'created-1', title: '深色模式切换' },
    });
  });

  it('persists the preview as a draft and adopts into a real item', async () => {
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click(screen.getByRole('button', { name: '展开或收起多入口粘贴整理' }));
    await user.type(screen.getByPlaceholderText(/粘贴需求/), '支持深色模式切换');
    await user.click(screen.getByRole('button', { name: 'AI 整理预览' }));
    await user.click(screen.getByRole('button', { name: '确认入池' }));

    await waitFor(() =>
      expect(mockedIntake.create).toHaveBeenCalledWith(expect.objectContaining({
        project_id: 'p-1',
        raw_text: '支持深色模式切换',
      })),
    );
    expect(mockedIntake.adopt).toHaveBeenCalledWith('draft-77', expect.objectContaining({
      expected_revision: 1,
    }));
    // The created item (backend receipt) enters the pool.
    expect(await screen.findAllByText('深色模式切换').then((els) => els.length)).toBeGreaterThan(0);
  });

  it('offers pending intake drafts for resumed review', async () => {
    mockedIntake.list.mockResolvedValue({
      data: [
        {
          id: 'draft-5',
          status: 'pending',
          payload: { title: '未确认草稿', raw_text: '原文内容' },
        },
      ],
    });
    renderPage(['/work-items']);
    expect(await screen.findByTestId('intake-pending')).toBeInTheDocument();
    expect(screen.getByText(/1 份 AI 整理草稿待确认/)).toBeInTheDocument();
  });

  it('shows the intake error but keeps the draft when adoption fails', async () => {
    mockedIntake.adopt.mockRejectedValue(new Error('adopt down'));
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click(screen.getByRole('button', { name: '展开或收起多入口粘贴整理' }));
    await user.type(screen.getByPlaceholderText(/粘贴需求/), '支持深色模式切换');
    await user.click(screen.getByRole('button', { name: 'AI 整理预览' }));
    await user.click(screen.getByRole('button', { name: '确认入池' }));

    expect(await screen.findByTestId('intake-error')).toBeInTheDocument();
    expect(screen.getByTestId('intake-error')).toHaveTextContent('采纳失败，草稿仍保留在待处理列表');
  });
});
