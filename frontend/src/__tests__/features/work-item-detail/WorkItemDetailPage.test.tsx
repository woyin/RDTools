/** JR-U01: full-page work item detail — permalink load, alias redirect,
 * CAS saves (409 keeps input), forbidden/not-found states, subtasks/links. */

import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';

const { workItemsApi, teamsApi, attachmentsApi, commentsApi, activitiesApi } = vi.hoisted(() => ({
  workItemsApi: {
    getByKey: vi.fn(),
    get: vi.fn(),
    transitions: vi.fn(),
    children: vi.fn(),
    update: vi.fn(),
    create: vi.fn(),
    links: { list: vi.fn(), create: vi.fn(), remove: vi.fn() },
  },
  teamsApi: { listMembers: vi.fn() },
  attachmentsApi: { list: vi.fn() },
  commentsApi: { list: vi.fn(), create: vi.fn() },
  activitiesApi: { listEntity: vi.fn() },
}));

vi.mock('../../../api/client', () => ({ workItemsApi, teamsApi, attachmentsApi, commentsApi, activitiesApi }));
import WorkItemDetailPage from '../../../features/work-item-detail/WorkItemDetailPage';

const ITEM = {
  id: 'wi-1',
  title: '登录页崩溃',
  description: '步骤见下',
  type: 'bug',
  status: 'in_progress',
  priority: 'high',
  revision: 5,
  key: 'PROJ-7',
  canonical_key: 'PROJ-7',
  project_id: 'p-1',
  owner_id: null,
  reporter_id: 'u-9',
  story_points: null,
  resolution: null,
  labels: ['前端'],
  sprint: null,
};

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.pathname}</div>;
}

function renderPage(key = 'PROJ-7') {
  return render(
    <MemoryRouter initialEntries={[`/browse/${key}`]}>
      <Routes>
        <Route path="/browse/:key" element={<><WorkItemDetailPage /><LocationProbe /></>} />
      </Routes>
    </MemoryRouter>,
  );
}

function seedHappyPath(overrides: Record<string, unknown> = {}) {
  workItemsApi.getByKey.mockResolvedValue({ data: { ...ITEM, ...overrides } });
  workItemsApi.transitions.mockResolvedValue({
    data: { work_item_id: ITEM.id, current_status: 'in_progress', current_category: 'active', transitions: [{ to_status: 'needs_validation', to_category: 'review', source: 'workflow' }] },
  });
  workItemsApi.children.mockResolvedValue({ data: [] });
  workItemsApi.links.list.mockResolvedValue({ data: [] });
  attachmentsApi.list.mockResolvedValue({ data: [] });
  commentsApi.list.mockResolvedValue({ data: [] });
  activitiesApi.listEntity.mockResolvedValue({ data: [{ id: 'a-1', action: '创建了事项', created_at: '2026-09-28T10:00:00Z' }] });
  teamsApi.listMembers.mockResolvedValue({ data: [{ user_id: 'u-9', username: 'alice' }] });
}

describe('WorkItemDetailPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    seedHappyPath();
  });

  it('loads by key and renders header, fields and history', async () => {
    renderPage();
    expect(await screen.findByTestId('work-item-detail-page')).toBeInTheDocument();
    expect(screen.getByTestId('detail-key')).toHaveTextContent('PROJ-7');
    expect(screen.getByTestId('detail-title-input')).toHaveValue('登录页崩溃');
    expect(screen.getByTestId('detail-activity')).toHaveTextContent('创建了事项');
    expect(workItemsApi.getByKey).toHaveBeenCalledWith('PROJ-7');
  });

  it('redirects an alias key to the canonical key', async () => {
    seedHappyPath({ canonical_key: 'PROJ-10' });
    renderPage('proj-7');
    expect(await screen.findByTestId('location')).toHaveTextContent('/browse/PROJ-10');
    expect(workItemsApi.getByKey).toHaveBeenCalledWith('proj-7');
  });

  it('shows forbidden and not-found states', async () => {
    workItemsApi.getByKey.mockRejectedValue({ response: { status: 403 } });
    const { unmount } = renderPage('PROJ-7');
    expect(await screen.findByTestId('detail-forbidden')).toBeInTheDocument();
    unmount();
    workItemsApi.getByKey.mockRejectedValue({ response: { status: 404 } });
    renderPage('PROJ-99');
    expect(await screen.findByTestId('detail-not-found')).toBeInTheDocument();
  });

  it('saves a status transition with expected_revision (CAS)', async () => {
    workItemsApi.update.mockResolvedValue({ data: { ...ITEM, status: 'needs_validation', revision: 6 } });
    renderPage();
    await screen.findByTestId('work-item-detail-page');
    await userEvent.selectOptions(screen.getByTestId('detail-status-select'), 'needs_validation');
    await waitFor(() => expect(workItemsApi.update).toHaveBeenCalledWith('wi-1', { status: 'needs_validation', expected_revision: 5 }));
    expect(screen.queryByTestId('conflict-banner')).not.toBeInTheDocument();
  });

  it('on 409 shows a conflict banner, keeps the edited input and refreshes on demand', async () => {
    workItemsApi.update.mockRejectedValueOnce({ response: { status: 409 } });
    workItemsApi.get.mockResolvedValue({ data: { ...ITEM, revision: 9, title: '被他人改过的标题' } });
    renderPage();
    await screen.findByTestId('work-item-detail-page');
    const title = screen.getByTestId('detail-title-input');
    await userEvent.clear(title);
    await userEvent.type(title, '我的并发修改');
    await userEvent.tab();
    await waitFor(() => expect(screen.getByTestId('conflict-banner')).toBeInTheDocument());
    // Input survived the rejected save.
    expect(screen.getByTestId('detail-title-input')).toHaveValue('我的并发修改');
    // Refresh keeps the input but picks up the new revision.
    await userEvent.click(screen.getByTestId('conflict-refresh'));
    await waitFor(() => expect(workItemsApi.get).toHaveBeenCalledWith('wi-1'));
    expect(screen.getByTestId('detail-title-input')).toHaveValue('我的并发修改');
  });

  it('creates a subtask inline and links another item by key', async () => {
    workItemsApi.create.mockResolvedValue({ data: { id: 'wi-2', title: '子任务甲', key: 'PROJ-8', status: 'needs_triage', type: 'subtask' } });
    workItemsApi.links.create.mockResolvedValue({
      data: { id: 'link-1', link_type: 'blocks', direction: 'outgoing', source: { id: 'wi-1', key: 'PROJ-7', title: '登录页崩溃', status: 'in_progress' }, target: { id: 'wi-3', key: 'PROJ-9', title: '上游事项', status: 'needs_triage' } },
    });
    workItemsApi.getByKey
      .mockResolvedValueOnce({ data: ITEM })
      .mockResolvedValue({ data: { ...ITEM, id: 'wi-3', key: 'PROJ-9', canonical_key: 'PROJ-9' } });
    renderPage();
    await screen.findByTestId('work-item-detail-page');

    await userEvent.type(screen.getByTestId('add-subtask-input'), '子任务甲');
    await userEvent.click(screen.getByTestId('add-subtask-btn'));
    await waitFor(() => expect(workItemsApi.create).toHaveBeenCalledWith({ title: '子任务甲', project_id: 'p-1', parent_id: 'wi-1', type: 'subtask' }));
    expect(await screen.findByText('子任务甲')).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByTestId('link-type-select'), 'blocks');
    await userEvent.type(screen.getByTestId('link-target-input'), 'PROJ-9');
    await userEvent.click(screen.getByTestId('add-link-btn'));
    await waitFor(() => expect(workItemsApi.links.create).toHaveBeenCalledWith('wi-1', { link_type: 'blocks', target_id: 'wi-3' }));
    expect(await screen.findByTestId('remove-link-btn')).toBeInTheDocument();
  });

  it('adds a comment', async () => {
    commentsApi.create.mockResolvedValue({ data: { id: 'c-1', content: '修复中', user_name: 'alice', created_at: '2026-09-28T10:00:00Z' } });
    renderPage();
    await screen.findByTestId('work-item-detail-page');
    await userEvent.type(screen.getByTestId('detail-comment-textarea'), '修复中');
    await userEvent.click(screen.getByTestId('add-comment-btn'));
    await waitFor(() => expect(commentsApi.create).toHaveBeenCalledWith('work_item', 'wi-1', { content: '修复中' }));
    expect(await screen.findByText('修复中')).toBeInTheDocument();
  });
});
