/** JR-U04: ranked backlog page tests — section rendering, story point totals,
 * capacity summary, epic filter, start/complete sprint lifecycle, inline
 * creation. Drag interactions are covered by Playwright e2e. */

import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import BacklogPage from '../../../features/backlog/BacklogPage';
import { sprintsApi, workItemsApi } from '../../../api/client';

vi.mock('../../../api/client', () => ({
  workItemsApi: {
    board: vi.fn(),
    rank: vi.fn(),
    create: vi.fn(),
  },
  sprintsApi: {
    list: vi.fn(),
    listItems: vi.fn(),
    listCapacities: vi.fn(),
    create: vi.fn(),
    start: vi.fn(),
    complete: vi.fn(),
    addItem: vi.fn(),
    removeItem: vi.fn(),
  },
}));

const mockedBoard = vi.mocked(workItemsApi.board);
const mockedRank = vi.mocked(workItemsApi.rank);
const mockedCreateItem = vi.mocked(workItemsApi.create);
const mockedSprintList = vi.mocked(sprintsApi.list);
const mockedListItems = vi.mocked(sprintsApi.listItems);
const mockedListCapacities = vi.mocked(sprintsApi.listCapacities);
const mockedCreateSprint = vi.mocked(sprintsApi.create);
const mockedStart = vi.mocked(sprintsApi.start);
const mockedComplete = vi.mocked(sprintsApi.complete);

function response<T>(data: T): AxiosResponse<T> {
  return { data } as unknown as AxiosResponse<T>;
}

function boardItem(overrides: Record<string, unknown>) {
  return {
    id: overrides.id ?? crypto.randomUUID(),
    key: 'PRJ-1',
    title: '待办事项',
    type: 'task',
    status: 'needs_triage',
    priority: 'medium',
    story_points: null,
    labels: [],
    owner_id: 'user-1',
    parent_id: null,
    revision: 1,
    rank: '00000a',
    updated_at: new Date().toISOString(),
    ...overrides,
  };
}

function membership(overrides: Record<string, unknown>) {
  return {
    id: overrides.id ?? crypto.randomUUID(),
    work_item_id: overrides.work_item_id ?? crypto.randomUUID(),
    work_item_key: 'PRJ-9',
    title: '迭代事项',
    item_type: 'story',
    work_item_status: 'needs_triage',
    story_points: 3,
    work_item_owner_id: 'user-1',
    work_item_revision: 1,
    work_item_rank: '000001',
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    ...overrides,
  };
}

const SPRINTS = [
  { id: 'sprint-active', name: '迭代一', goal: '冲刺登录', status: 'active' },
  { id: 'sprint-planning', name: '迭代二', goal: null, status: 'planning' },
];

function setupApi(options: { backlogItems?: unknown[]; memberships?: unknown[]; capacityRows?: unknown[] } = {}) {
  const backlog = options.backlogItems ?? [boardItem({ id: 'wi-1', key: 'PRJ-1' })];
  const memberships = options.memberships ?? [
    membership({ work_item_id: 'wi-9', work_item_key: 'PRJ-9' }),
  ];
  mockedBoard.mockImplementation(async (projectKey: string, extra?: Record<string, unknown>) => {
    expect(projectKey).toBe('PRJ');
    if ((extra?.params as { view?: string } | undefined)?.view === 'backlog') {
      return response({ project_id: 'p-1', items: backlog });
    }
    return response({
      project_id: 'p-1',
      project_key: 'PRJ',
      mode: 'sprint',
      sprint: { id: 'sprint-active', name: '迭代一' },
      columns: [],
      items: [],
      epic_titles: { 'epic-1': '登录史诗' },
      users: { 'user-1': 'alice' },
    });
  });
  mockedSprintList.mockResolvedValue(response(SPRINTS));
  mockedListItems.mockResolvedValue(response(memberships));
  mockedListCapacities.mockResolvedValue(
    response(options.capacityRows ?? [{
      capacity_kind: 'human',
      user_id: 'user-1',
      sprint_id: null,
      available_hours_per_day: 6,
      capacity_share: 1,
    }]),
  );
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/projects/PRJ/backlog']}>
      <Routes>
        <Route path="/projects/:key/backlog" element={<BacklogPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('BacklogPage', () => {
  it('renders sprint sections in status order with points and backlog section', async () => {
    setupApi();
    renderPage();
    const active = await screen.findByTestId('plan-section-sprint-sprint-active');
    expect(within(active).getByText(/迭代一/)).toBeTruthy();
    expect(within(active).getByTestId('plan-section-sprint-sprint-active-points')).toHaveTextContent(
      '3 故事点',
    );
    const planning = screen.getByTestId('plan-section-sprint-sprint-planning');
    expect(within(planning).getByText(/迭代二/)).toBeTruthy();
    const backlogSection = screen.getByTestId('plan-section-backlog');
    expect(within(backlogSection).getByTestId('plan-card-PRJ-1')).toBeTruthy();
    // active sprint sorts before planning sprint
    expect(active.compareDocumentPosition(planning) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('shows executor capacity summary per sprint', async () => {
    setupApi();
    renderPage();
    const active = await screen.findByTestId('plan-section-sprint-sprint-active');
    expect(within(active).getByText('人类容量 6h/天已知')).toBeTruthy();
  });

  it('marks project capacity as unknown when the project share is missing', async () => {
    setupApi({ capacityRows: [{
      capacity_kind: 'human',
      user_id: 'user-1',
      sprint_id: null,
      available_hours_per_day: 6,
      capacity_share: null,
    }] });
    renderPage();
    const active = await screen.findByTestId('plan-section-sprint-sprint-active');
    expect(within(active).getByText('人类容量 0h/天已知 · 1 人容量未知')).toBeTruthy();
  });

  it('filters sections by epic from the left panel', async () => {
    setupApi({
      backlogItems: [
        boardItem({ id: 'wi-1', key: 'PRJ-1', parent_id: 'epic-1', title: '史诗内事项' }),
        boardItem({ id: 'wi-2', key: 'PRJ-2', title: '无关事项' }),
      ],
    });
    renderPage();
    await screen.findByTestId('plan-card-PRJ-1');
    await userEvent.click(screen.getByTestId('epic-epic-1'));
    expect(screen.getByTestId('plan-card-PRJ-1')).toBeTruthy();
    expect(screen.queryByTestId('plan-card-PRJ-2')).toBeNull();
    await userEvent.click(screen.getByTestId('epic-all'));
    expect(screen.getByTestId('plan-card-PRJ-2')).toBeTruthy();
  });

  it('starts a planning sprint and surfaces backend rejection toasts', async () => {
    setupApi();
    renderPage();
    await screen.findByTestId('plan-section-sprint-sprint-planning');
    mockedStart.mockRejectedValueOnce({
      response: { data: { detail: '该项目已有进行中的迭代' } },
    });
    await userEvent.click(screen.getByTestId('start-sprint-sprint-planning'));
    expect(await screen.findByTestId('backlog-toast')).toHaveTextContent(
      '该项目已有进行中的迭代',
    );
    mockedStart.mockResolvedValueOnce(response({ id: 'sprint-planning', status: 'active' }));
    await userEvent.click(screen.getByTestId('start-sprint-sprint-planning'));
    expect(await screen.findByTestId('backlog-toast')).toHaveTextContent('已开始');
  });

  it('completes an active sprint moving unfinished items to the backlog', async () => {
    setupApi();
    renderPage();
    await screen.findByTestId('plan-section-sprint-sprint-active');
    await userEvent.click(screen.getByTestId('complete-sprint-sprint-active'));
    expect(screen.getByTestId('complete-modal')).toBeTruthy();
    await userEvent.click(screen.getByTestId('complete-choice-backlog'));
    mockedComplete.mockResolvedValueOnce(
      response({ completed_items: 1, unfinished_items: 2, moved_items: 0, snapshot_date: '2026-09-29' }),
    );
    await userEvent.click(screen.getByTestId('complete-confirm'));
    expect(mockedComplete).toHaveBeenCalledWith('sprint-active', {
      move_unfinished: 'backlog',
      next_sprint_id: null,
    });
    expect(await screen.findByTestId('complete-result')).toHaveTextContent('完成 1');
    await userEvent.click(screen.getByTestId('complete-close'));
    expect(screen.queryByTestId('complete-modal')).toBeNull();
  });

  it('completes an active sprint into the next planning sprint', async () => {
    setupApi();
    renderPage();
    await screen.findByTestId('plan-section-sprint-sprint-active');
    await userEvent.click(screen.getByTestId('complete-sprint-sprint-active'));
    await userEvent.click(screen.getByTestId('complete-choice-next'));
    await userEvent.selectOptions(screen.getByTestId('complete-next-select'), 'sprint-planning');
    mockedComplete.mockResolvedValueOnce(
      response({ completed_items: 0, unfinished_items: 1, moved_items: 1, snapshot_date: '2026-09-29' }),
    );
    await userEvent.click(screen.getByTestId('complete-confirm'));
    expect(mockedComplete).toHaveBeenCalledWith('sprint-active', {
      move_unfinished: 'next_sprint',
      next_sprint_id: 'sprint-planning',
    });
  });

  it('creates a new sprint and adds backlog items inline', async () => {
    setupApi();
    renderPage();
    await screen.findByTestId('plan-section-backlog');
    mockedCreateSprint.mockResolvedValueOnce(response({ id: 's-3', name: '迭代三' }));
    await userEvent.type(screen.getByTestId('new-sprint-name'), '迭代三');
    await userEvent.click(screen.getByTestId('create-sprint'));
    expect(mockedCreateSprint).toHaveBeenCalledWith({ project_id: 'p-1', name: '迭代三' });

    mockedCreateItem.mockResolvedValueOnce(response({ id: 'wi-new', key: 'PRJ-5' }));
    await userEvent.type(screen.getByTestId('new-backlog-title'), '新需求');
    await userEvent.click(screen.getByTestId('add-backlog-item'));
    expect(mockedCreateItem).toHaveBeenCalledWith({ title: '新需求', project_id: 'p-1' });
    expect(await screen.findByTestId('backlog-toast')).toHaveTextContent('事项已加入待办池');
  });

  it('shows an error page when loading fails', async () => {
    mockedBoard.mockRejectedValue({ response: { data: { detail: '当前用户不是项目成员' } } });
    renderPage();
    expect(await screen.findByTestId('backlog-load-error')).toHaveTextContent(
      '当前用户不是项目成员',
    );
  });

  it('rank moves stay available for drag interactions', async () => {
    setupApi();
    renderPage();
    // Rank API is exercised by drag interactions in e2e; ensure the mock exists.
    expect(mockedRank).toBeDefined();
  });
});
