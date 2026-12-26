import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AIAssistant from '../../pages/AIAssistant';
import ProjectDetail from '../../pages/ProjectDetail';
import Sprints from '../../pages/Sprints';
import { aiApi, projectsApi, sprintsApi, teamsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  aiApi: {
    chat: vi.fn(),
    suggestSchedule: vi.fn(),
  },
  projectsApi: {
    list: vi.fn(),
    get: vi.fn(),
    starterTemplates: vi.fn(),
  },
  workItemsApi: { list: vi.fn() },
  testCasesApi: { list: vi.fn() },
  sprintsApi: {
    list: vi.fn(),
    listItems: vi.fn(),
    create: vi.fn(),
    updateItem: vi.fn(),
    applyScheduleSuggestion: vi.fn(),
    getScheduleSuggestion: vi.fn(),
    listCapacities: vi.fn(),
    upsertCapacity: vi.fn(),
  },
  teamsApi: { listMembers: vi.fn(), listUsers: vi.fn() },
}));

const mockedAi = vi.mocked(aiApi);
const mockedProjects = vi.mocked(projectsApi);
const mockedSprints = vi.mocked(sprintsApi);

function response<T>(data: T) {
  return { data } as never;
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  mockedProjects.list.mockResolvedValue(response([]));
  mockedProjects.starterTemplates.mockResolvedValue(response({ eligible: false, templates: [] }));
  vi.mocked(teamsApi.listMembers).mockResolvedValue(response([]));
  vi.mocked(teamsApi.listUsers).mockResolvedValue(response([]));
});

describe('core pages use persisted data and expose failures', () => {
  it('keeps AI input after a service error and does not show sample requirements', async () => {
    localStorage.setItem('selectedProjectId', 'project-1');
    mockedProjects.list.mockResolvedValue(response([{ id: 'project-1', name: '真实项目' }]));
    const { workItemsApi } = await import('../../api/client');
    vi.mocked(workItemsApi.list).mockResolvedValue(response([]));
    mockedAi.chat.mockRejectedValue({
      response: { status: 503, data: { detail: 'AI 服务暂不可用' } },
    });
    const user = userEvent.setup();
    render(<AIAssistant />);

    expect(await screen.findByText(/RDTools 项目助手/)).toBeInTheDocument();
    expect(screen.queryByText('用户注册功能')).not.toBeInTheDocument();
    expect(screen.queryByText('智能客服系统')).not.toBeInTheDocument();

    const input = screen.getByPlaceholderText('输入需求、测试场景或流程问题...');
    await user.type(input, '保留这段输入并重试{Enter}');

    expect(await screen.findByRole('alert')).toHaveTextContent('AI 服务暂不可用');
    expect(input).toHaveValue('保留这段输入并重试');
    expect(screen.queryByText(/## 需求澄清分析|预估总工时/)).not.toBeInTheDocument();
  });

  it('shows empty project sections for actual empty API results', async () => {
    mockedProjects.get.mockResolvedValue(response({
      id: 'project-1',
      name: '真实空项目',
      key: 'EMPTY',
      status: 'active',
      description: '',
      owner_id: 'user-1',
      created_at: '2026-10-01T00:00:00Z',
      updated_at: '2026-10-01T00:00:00Z',
    }));
    const { workItemsApi, testCasesApi } = await import('../../api/client');
    vi.mocked(workItemsApi.list).mockResolvedValue(response([]));
    vi.mocked(testCasesApi.list).mockResolvedValue(response([]));
    mockedSprints.list.mockResolvedValue(response([]));

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/projects/project-1']}>
        <Routes><Route path="/projects/:id" element={<ProjectDetail />} /></Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByRole('heading', { name: '真实空项目' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '需求' }));
    expect(screen.getByText('该项目暂无需求事项')).toBeInTheDocument();
    expect(screen.queryByText('用户登录功能优化')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '测试' }));
    expect(screen.getByText('该项目暂无测试用例')).toBeInTheDocument();
  });

  it('does not insert a sprint when saving fails', async () => {
    localStorage.setItem('selectedProjectId', 'project-1');
    mockedSprints.list.mockResolvedValue(response([]));
    mockedSprints.listItems.mockResolvedValue(response([]));
    mockedSprints.listCapacities.mockResolvedValue(response([]));
    mockedSprints.create.mockRejectedValue({
      response: { status: 503, data: { detail: '迭代服务暂不可用' } },
    });
    const user = userEvent.setup();
    render(<MemoryRouter><Sprints /></MemoryRouter>);

    await user.click(await screen.findByRole('button', { name: '创建第一个迭代' }));
    const name = screen.getByLabelText('迭代名称 *');
    await user.type(name, '不应保存的迭代');
    await user.click(screen.getByRole('button', { name: '创建' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('迭代服务暂不可用');
    expect(name).toHaveValue('不应保存的迭代');
    expect(screen.getByRole('heading', { name: '新建迭代' })).toBeInTheDocument();
    await waitFor(() => expect(mockedSprints.create).toHaveBeenCalledWith(expect.objectContaining({ project_id: 'project-1' })));
    expect(screen.queryByText('不应保存的迭代', { selector: 'h3' })).not.toBeInTheDocument();
  });
});
