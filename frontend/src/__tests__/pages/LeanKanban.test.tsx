import { render, screen, waitFor, act, fireEvent } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import LeanKanban from '../../pages/LeanKanban';
import api, { projectsApi } from '../../api/client';
import { useProjectStream, type ProjectStreamEvent } from '../../hooks/useProjectStream';
import type { AxiosRequestConfig } from 'axios';

vi.mock('../../api/client', () => ({
  default: { get: vi.fn(), post: vi.fn() },
  projectsApi: { list: vi.fn() },
}));

vi.mock('../../hooks/useProjectStream', () => ({
  useProjectStream: vi.fn(),
}));

const mockGet = vi.mocked(api.get);
const mockPost = vi.mocked(api.post);
const mockProjects = vi.mocked(projectsApi);
const mockStream = vi.mocked(useProjectStream);

const columns = [
  { id: 'c1', name: '待办', status_key: 'backlog', statuses: ['todo', 'triage'] },
  { id: 'c2', name: '进行中', status_key: 'doing' },
];

function boardData(projectTitle: string) {
  return {
    columns,
    swimlanes: [],
    items: [{ id: 'wi-1', title: projectTitle, status: 'todo', priority: 'high' }],
  };
}

let onEvent: ((event: ProjectStreamEvent) => void) | null = null;

function setupStream() {
  onEvent = null;
  mockStream.mockImplementation((_projectId, options) => {
    onEvent = options.onEvent;
  });
}

function emit(event: Partial<ProjectStreamEvent>) {
  act(() => {
    onEvent?.({
      id: 'e1',
      type: 'work_item',
      action: 'updated',
      entity_type: 'work_item',
      entity_id: 'wi-1',
      entity_title: 'x',
      project_id: 'p1',
      user_id: 'u2',
      created_at: null,
      ...event,
    });
  });
}

function respondBoard(projectId: string, title: string) {
  mockGet.mockImplementation((url: string) => {
    if (url === '/kanban/boards')
      return Promise.resolve({ data: [{ id: `b-${projectId}`, name: `看板${projectId}` }] });
    if (url === `/kanban/boards/b-${projectId}`) return Promise.resolve({ data: boardData(title) });
    if (url === `/kanban/boards/b-${projectId}/metrics`)
      return Promise.resolve({ data: { throughput_items: 1 } });
    return Promise.reject(new Error(`unexpected ${url}`));
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  setupStream();
  mockProjects.list.mockResolvedValue({ data: [{ id: 'p1', name: '项目一' }] } as never);
  respondBoard('p1', '卡片一');
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('LeanKanban', () => {
  it('coalesces burst work_item events into one board and metrics refresh', async () => {
    render(<LeanKanban />);
    expect(await screen.findByText('卡片一')).toBeTruthy();
    await waitFor(() => expect(mockGet).toHaveBeenCalledWith('/kanban/boards/b-p1/metrics'));
    const boardCalls = mockGet.mock.calls.filter((c) => c[0] === '/kanban/boards/b-p1').length;
    const metricCalls = mockGet.mock.calls.filter((c) => c[0] === '/kanban/boards/b-p1/metrics').length;

    emit({ id: 'e1' });
    emit({ id: 'e2' });
    emit({ id: 'e3' });

    await waitFor(
      () => {
        expect(mockGet.mock.calls.filter((c) => c[0] === '/kanban/boards/b-p1').length).toBe(boardCalls + 1);
      },
      { timeout: 1500 },
    );
    await waitFor(() => {
      expect(mockGet.mock.calls.filter((c) => c[0] === '/kanban/boards/b-p1/metrics').length).toBe(
        metricCalls + 1,
      );
    });
    expect(mockGet.mock.calls.filter((c) => c[0] === '/kanban/boards/b-p1').length).toBe(boardCalls + 1);
  });

  it('ignores stale board responses after switching projects', async () => {
    mockProjects.list.mockResolvedValue({
      data: [
        { id: 'p1', name: '项目一' },
        { id: 'p2', name: '项目二' },
      ],
    } as never);
    let resolveOld: (v: unknown) => void = () => {};
    const oldBoard = new Promise((resolve) => {
      resolveOld = resolve;
    });
    mockGet.mockImplementation((url: string, config?: AxiosRequestConfig) => {
      if (url === '/kanban/boards') {
        const pid = config?.params?.project_id;
        return Promise.resolve({ data: [{ id: `b-${pid}`, name: `看板${pid}` }] });
      }
      if (url === '/kanban/boards/b-p1') return oldBoard as never;
      if (url === '/kanban/boards/b-p1/metrics') return Promise.resolve({ data: {} });
      if (url === '/kanban/boards/b-p2') return Promise.resolve({ data: boardData('新项目卡片') });
      if (url === '/kanban/boards/b-p2/metrics') return Promise.resolve({ data: {} });
      return Promise.reject(new Error(url));
    });

    render(<LeanKanban />);
    await waitFor(() => expect(mockGet).toHaveBeenCalledWith('/kanban/boards/b-p1'));
    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: 'p2' } });
    expect(await screen.findByText('新项目卡片')).toBeTruthy();

    await act(async () => {
      resolveOld({ data: boardData('过时卡片') });
    });
    expect(screen.queryByText('过时卡片')).toBeNull();
    expect(screen.getByText('新项目卡片')).toBeTruthy();
  });

  it('opens admission dialog on 409 gate error without retrying', async () => {
    mockPost.mockRejectedValue({
      response: { status: 409, data: { code: 'wip_limit', detail: 'WIP 已达上限', missing_clauses: [] } },
    });
    render(<LeanKanban />);
    expect(await screen.findByText('卡片一')).toBeTruthy();

    const cardTitle = screen.getByText('卡片一');
    const menuButton = cardTitle.closest('div')!.parentElement!.querySelector('button')!;
    fireEvent.click(menuButton);
    fireEvent.click(screen.getByText('移至 进行中'));

    const dialog = await screen.findByRole('dialog');
    expect(dialog.textContent).toContain('WIP 已达上限');
    expect(mockPost).toHaveBeenCalledTimes(1);
    expect(mockPost).toHaveBeenCalledWith('/kanban/boards/b-p1/move', {
      work_item_id: 'wi-1',
      to_column: 'doing',
    });
  });
});
