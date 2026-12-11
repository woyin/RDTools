/** JR-W02: the workflow page is scoped to the selected project. As soon as
 * another project is chosen, the previous project's statuses, rules and board
 * mapping must leave the screen until the new project has loaded; a stale board
 * must never stay actionable. The browser E2E race that saved a mapping to the
 * wrong board (PUT answered 4xx, then passed on retry) came from this. */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import Workflows from '../../pages/Workflows';
import { kanbanApi, projectsApi, workflowsApi } from '../../api/client';

function response<T>(data: T): AxiosResponse<T> {
  return { data } as unknown as AxiosResponse<T>;
}

vi.mock('../../api/client', () => ({
  projectsApi: {
    list: vi.fn(),
  },
  workflowsApi: {
    list: vi.fn(),
    listStatuses: vi.fn(),
    graph: vi.fn(),
    create: vi.fn(),
    createStatus: vi.fn(),
    createFromTemplate: vi.fn(),
    update: vi.fn(),
    updateStatus: vi.fn(),
  },
  kanbanApi: {
    listBoards: vi.fn(),
    getBoard: vi.fn(),
    updateColumn: vi.fn(),
  },
}));

vi.mock('../../components/WorkflowGraph', () => ({ default: () => null }));

const mockedProjects = vi.mocked(projectsApi);
const mockedWorkflows = vi.mocked(workflowsApi);
const mockedKanban = vi.mocked(kanbanApi);

const waitingForQA = {
  id: 'status-awaiting-qa',
  project_id: 'project-a',
  key: 'awaiting_qa',
  name: '等待 QA',
  category: 'in_progress',
  position: 0,
  is_system: false,
  is_active: true,
};
const boardA = {
  id: 'board-a',
  name: 'A 看板',
  columns: [{ id: 'column-validation', name: '待验证', status_key: 'in_review', statuses: ['in_review'] }],
};

async function renderProjectA() {
  render(
    <MemoryRouter>
      <Workflows />
    </MemoryRouter>,
  );
  expect(await screen.findByLabelText('映射 等待 QA 到 待验证')).toBeInTheDocument();
  expect(screen.getAllByText('等待 QA').length).toBeGreaterThan(0);
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedProjects.list.mockResolvedValue(response([
    { id: 'project-a', name: '项目 A' },
    { id: 'project-b', name: '项目 B' },
  ]));
  mockedWorkflows.listStatuses.mockImplementation(async (projectId: string) => response(
    projectId === 'project-a' ? [waitingForQA] : [],
  ));
  mockedWorkflows.list.mockResolvedValue(response([]));
  mockedWorkflows.graph.mockResolvedValue(response({}));
  mockedKanban.listBoards.mockImplementation(async (projectId: string) => response(
    projectId === 'project-a' ? [{ id: 'board-a' }] : [],
  ));
  mockedKanban.getBoard.mockResolvedValue(response(boardA));
});

describe('Workflows page stays scoped to the selected project (JR-W02)', () => {
  it('drops the previous project\'s board mapping as soon as another project is selected', async () => {
    await renderProjectA();
    // Project B's board request never settles: the page must not keep project A on screen meanwhile.
    mockedKanban.listBoards.mockImplementation(async (projectId: string) => (
      projectId === 'project-b' ? new Promise(() => {}) : response([])
    ));

    await userEvent.selectOptions(screen.getByLabelText('选择项目'), 'project-b');

    await waitFor(() => expect(screen.queryByLabelText('映射 等待 QA 到 待验证')).not.toBeInTheDocument());
    expect(screen.queryAllByText('等待 QA')).toHaveLength(0);
    expect(screen.getByText('看板加载中...')).toBeInTheDocument();
    expect(mockedKanban.updateColumn).not.toHaveBeenCalled();
  });

  it('shows the mapping of the newly selected project once its board has loaded', async () => {
    await renderProjectA();
    const boardB = {
      id: 'board-b',
      name: 'B 看板',
      columns: [{ id: 'column-b-validation', name: '待验证', status_key: 'in_review', statuses: ['in_review'] }],
    };
    mockedWorkflows.listStatuses.mockResolvedValue(response([
      { ...waitingForQA, id: 'status-b-awaiting-qa', project_id: 'project-b' },
    ]));
    mockedKanban.listBoards.mockResolvedValue(response([{ id: 'board-b' }]));
    mockedKanban.getBoard.mockResolvedValue(response(boardB));

    await userEvent.selectOptions(screen.getByLabelText('选择项目'), 'project-b');

    const mapping = await screen.findByLabelText('映射 等待 QA 到 待验证');
    expect(mapping).not.toBeChecked();
    expect(screen.getByText('B 看板 · 映射预览会即时更新')).toBeInTheDocument();
  });
});
