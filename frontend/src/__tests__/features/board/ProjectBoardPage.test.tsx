/** JR-U03: project kanban board page tests — rendering, quick filters,
 * swimlanes, WIP over-limit header, and mode badges. Drag interactions are
 * covered by Playwright e2e (jsdom cannot simulate pointer drags). */

import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import ProjectBoardPage from '../../../features/board/ProjectBoardPage';
import { workItemsApi } from '../../../api/client';
import useAuth from '../../../hooks/useAuth';

vi.mock('../../../api/client', () => ({
  workItemsApi: {
    board: vi.fn(),
    transitions: vi.fn(),
    updateStatus: vi.fn(),
    rank: vi.fn(),
  },
}));

vi.mock('../../../hooks/useAuth', () => ({
  default: vi.fn(),
}));

const mockedBoard = vi.mocked(workItemsApi.board);
const mockedUseAuth = vi.mocked(useAuth);

function response<T>(data: T): AxiosResponse<T> {
  return { data } as unknown as AxiosResponse<T>;
}

const COLUMNS = [
  { key: 'todo', label: '待办', statuses: ['needs_triage', 'needs_review', 'ready_for_planning'], wip_limit: 20 },
  { key: 'in_progress', label: '进行中', statuses: ['in_progress'], wip_limit: 10 },
  { key: 'in_review', label: '评审中', statuses: ['needs_validation'], wip_limit: 8 },
  { key: 'done', label: '已完成', statuses: ['done', 'closed'], wip_limit: null },
];

function item(overrides: Record<string, unknown>) {
  return {
    id: overrides.id ?? crypto.randomUUID(),
    key: 'PRJ-1',
    title: '事项',
    type: 'task',
    status: 'needs_triage',
    priority: 'medium',
    story_points: null,
    labels: [],
    owner_id: 'user-1',
    parent_id: null,
    revision: 1,
    updated_at: new Date().toISOString(),
    ...overrides,
  };
}

function boardData(items: unknown[]) {
  return {
    project_id: 'p-1',
    project_key: 'PRJ',
    mode: 'backlog',
    sprint: null,
    columns: COLUMNS,
    items,
    epic_titles: { 'epic-1': '登录 epic' },
    users: { 'user-1': 'alice', 'user-2': 'bob' },
  };
}

function renderBoard() {
  return render(
    <MemoryRouter initialEntries={['/projects/PRJ/board']}>
      <Routes>
        <Route path="/projects/:key/board" element={<ProjectBoardPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  mockedUseAuth.mockReturnValue({
    user: { id: 'user-1' },
    loading: false,
    login: vi.fn(),
    logout: vi.fn(),
    refreshUser: vi.fn(),
    roleLabel: '',
    isAuthenticated: true,
  });
});

describe('ProjectBoardPage', () => {
  it('renders columns and cards with key, type, priority and labels', async () => {
    mockedBoard.mockResolvedValue(response(boardData([
      item({ key: 'PRJ-1', title: '登录问题', type: 'bug', priority: 'high', labels: ['backend'] }),
      item({ key: 'PRJ-2', title: '支付流程', status: 'in_progress', story_points: 3 }),
    ])));
    renderBoard();
    expect(await screen.findByTestId('board-card-PRJ-1')).toBeInTheDocument();
    const todoColumn = screen.getByTestId('board-column-todo');
    expect(within(todoColumn).getByText('缺陷')).toBeInTheDocument();
    expect(within(todoColumn).getByText('· 高')).toBeInTheDocument();
    expect(within(todoColumn).getByText('backend')).toBeInTheDocument();
    expect(screen.getByTestId('board-column-header-done')).toHaveTextContent('已完成');
  });

  it('shows backlog mode badge when no active sprint', async () => {
    mockedBoard.mockResolvedValue(response(boardData([])));
    renderBoard();
    expect(await screen.findByTestId('board-mode-backlog')).toBeInTheDocument();
  });

  it('shows sprint mode badge with sprint name', async () => {
    mockedBoard.mockResolvedValue(response({
      ...boardData([]),
      mode: 'sprint',
      sprint: { id: 's-1', name: '迭代 3' },
    }));
    renderBoard();
    expect(await screen.findByTestId('board-mode-sprint')).toHaveTextContent('迭代：迭代 3');
  });

  it('只看我的 filters cards by owner', async () => {
    mockedBoard.mockResolvedValue(response(boardData([
      item({ key: 'PRJ-1', owner_id: 'user-1' }),
      item({ key: 'PRJ-2', owner_id: 'user-2' }),
    ])));
    renderBoard();
    await screen.findByTestId('board-card-PRJ-1');
    expect(screen.getByTestId('board-card-PRJ-2')).toBeInTheDocument();
    await userEvent.click(screen.getByTestId('filter-only-mine'));
    expect(screen.getByTestId('board-card-PRJ-1')).toBeInTheDocument();
    expect(screen.queryByTestId('board-card-PRJ-2')).not.toBeInTheDocument();
  });

  it('label filter keeps only matching cards', async () => {
    mockedBoard.mockResolvedValue(response(boardData([
      item({ key: 'PRJ-1', labels: ['backend'] }),
      item({ key: 'PRJ-2', labels: ['frontend'] }),
    ])));
    renderBoard();
    await screen.findByTestId('board-card-PRJ-1');
    await userEvent.selectOptions(screen.getByTestId('filter-label'), 'frontend');
    expect(screen.queryByTestId('board-card-PRJ-1')).not.toBeInTheDocument();
    expect(screen.getByTestId('board-card-PRJ-2')).toBeInTheDocument();
  });

  it('recently-updated filter hides stale cards', async () => {
    mockedBoard.mockResolvedValue(response(boardData([
      item({ key: 'PRJ-1', updated_at: new Date().toISOString() }),
      item({ key: 'PRJ-2', updated_at: new Date(Date.now() - 30 * 86_400_000).toISOString() }),
    ])));
    renderBoard();
    await screen.findByTestId('board-card-PRJ-1');
    await userEvent.click(screen.getByTestId('filter-recent'));
    expect(screen.getByTestId('board-card-PRJ-1')).toBeInTheDocument();
    expect(screen.queryByTestId('board-card-PRJ-2')).not.toBeInTheDocument();
  });

  it('swimlane by assignee groups cards per lane', async () => {
    mockedBoard.mockResolvedValue(response(boardData([
      item({ key: 'PRJ-1', owner_id: 'user-1' }),
      item({ key: 'PRJ-2', owner_id: 'user-2' }),
      item({ key: 'PRJ-3', owner_id: null }),
    ])));
    renderBoard();
    await screen.findByTestId('board-card-PRJ-1');
    await userEvent.selectOptions(screen.getByTestId('swimlane-select'), 'assignee');
    const todo = screen.getByTestId('board-column-todo');
    expect(within(todo).getByText('alice')).toBeInTheDocument();
    expect(within(todo).getByText('bob')).toBeInTheDocument();
    expect(within(todo).getByText('未分配')).toBeInTheDocument();
  });

  it('swimlane by epic uses epic titles', async () => {
    mockedBoard.mockResolvedValue(response(boardData([
      item({ key: 'PRJ-1', parent_id: 'epic-1' }),
      item({ key: 'PRJ-2', parent_id: null }),
    ])));
    renderBoard();
    await screen.findByTestId('board-card-PRJ-1');
    await userEvent.selectOptions(screen.getByTestId('swimlane-select'), 'epic');
    const todo = screen.getByTestId('board-column-todo');
    expect(within(todo).getByText('登录 epic')).toBeInTheDocument();
    expect(within(todo).getByText('无史诗')).toBeInTheDocument();
  });

  it('WIP over-limit column shows a red advisory header', async () => {
    const many = Array.from({ length: 11 }, (_, i) =>
      item({ key: `PRJ-${i + 1}`, status: 'in_progress' }));
    mockedBoard.mockResolvedValue(response(boardData(many)));
    renderBoard();
    expect(await screen.findByTestId('board-wip-over-in_progress')).toBeInTheDocument();
    const header = screen.getByTestId('board-column-header-in_progress');
    expect(header).toHaveTextContent('11 / 10');
  });

  it('load error shows message and retry', async () => {
    mockedBoard.mockRejectedValue({
      response: { data: { detail: '当前用户不是项目成员' } },
    });
    renderBoard();
    expect(await screen.findByTestId('board-load-error')).toHaveTextContent('当前用户不是项目成员');
  });
});
