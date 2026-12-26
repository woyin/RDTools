import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Processes from '../../pages/Processes';
import { processTemplatesApi, processesApi, projectsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  projectsApi: { list: vi.fn() },
  processesApi: { list: vi.fn(), get: vi.fn(), createFromTemplate: vi.fn() },
  processTemplatesApi: { list: vi.fn() },
}));

const response = (data: unknown) => ({ data }) as never;

const project = { id: 'p-1', name: '真实项目', key: 'REAL' };
const process = {
  id: 'proc-1', project_id: 'p-1', name: '迭代流程', methodology: 'scrum', status: 'active',
  stages: [{ id: 's-1', name: '开发中', stage_type: 'development', sort_order: 10, gate_role: 'admin', exit_criteria: '代码评审通过' }],
};

describe('Processes', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(projectsApi.list).mockResolvedValue(response([project]));
    vi.mocked(processesApi.list).mockResolvedValue(response([process]));
    vi.mocked(processesApi.get).mockResolvedValue(response(process));
    vi.mocked(processTemplatesApi.list).mockResolvedValue(response([{ id: 'tpl-1', name: '企业发布模板', methodology: 'waterfall' }]));
  });

  it('shows an empty state and a load error with retry instead of mock data', async () => {
    vi.mocked(processesApi.list).mockRejectedValueOnce({ response: { status: 403, data: { detail: '没有流程查看权限' } } });
    render(<Processes />);

    expect(await screen.findByRole('alert')).toHaveTextContent('没有流程查看权限');
    expect(screen.queryByText('平台 MVP 瀑布门禁')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findAllByText('迭代流程')).not.toHaveLength(0);
  });

  it('renders the stage gate_role from the real process detail', async () => {
    render(<Processes />);
    expect(await screen.findAllByText('迭代流程')).not.toHaveLength(0);
    expect(await screen.findByText('门禁：管理员及以上')).toBeInTheDocument();
  });

  it('creates from an enterprise process template using template_id only', async () => {
    vi.mocked(processesApi.createFromTemplate).mockResolvedValue(response({ ...process, id: 'proc-2', name: '企业发布流程' }));
    render(<Processes />);
    await screen.findAllByText('迭代流程');

    await userEvent.click(screen.getByRole('button', { name: /使用模板/ }));
    await userEvent.click(await screen.findByRole('button', { name: '企业流程模板' }));
    await userEvent.selectOptions(await screen.findByLabelText('企业流程模板'), 'tpl-1');
    await userEvent.click(screen.getByRole('button', { name: '创建' }));

    await waitFor(() => expect(processesApi.createFromTemplate).toHaveBeenCalledWith({ project_id: 'p-1', template_id: 'tpl-1' }));
    expect(await screen.findAllByText('企业发布流程')).not.toHaveLength(0);
  });

  it('shows the API error inside the modal and does not fake a process row', async () => {
    vi.mocked(processesApi.createFromTemplate).mockRejectedValue({ response: { status: 422, data: { detail: [{ loc: ['body', 'template_id'], msg: '项目模板不存在或已停用' }] } } });
    render(<Processes />);
    await screen.findAllByText('迭代流程');

    await userEvent.click(screen.getByRole('button', { name: /使用模板/ }));
    await userEvent.click(await screen.findByRole('button', { name: '企业流程模板' }));
    await userEvent.selectOptions(await screen.findByLabelText('企业流程模板'), 'tpl-1');
    await userEvent.click(screen.getByRole('button', { name: '创建' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('项目模板不存在或已停用');
    expect(screen.queryByText('Scrum 研发流程')).not.toBeInTheDocument();
  });
});
