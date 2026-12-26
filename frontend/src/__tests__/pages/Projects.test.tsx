import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Projects from '../../pages/Projects';
import { projectTemplatesApi, projectsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  projectsApi: { list: vi.fn(), create: vi.fn() },
  projectTemplatesApi: { list: vi.fn() },
}));

const response = (data: unknown) => ({ data }) as never;

describe('Projects', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(projectsApi.list).mockResolvedValue(response([{ id: 'p-1', name: '真实项目', key: 'REAL', status: 'active' }]));
    vi.mocked(projectTemplatesApi.list).mockResolvedValue(response([{ id: 'tpl-1', name: '标准模板' }]));
  });

  it('shows only real projects and an empty state, never mock names', async () => {
    render(<MemoryRouter><Projects /></MemoryRouter>);
    expect(await screen.findByText('真实项目')).toBeInTheDocument();
    for (const fake of ['智能客服系统', '数据分析平台', 'IoT监控系统']) {
      expect(screen.queryByText(fake)).not.toBeInTheDocument();
    }
    vi.mocked(projectsApi.list).mockResolvedValue(response([]));
    render(<MemoryRouter><Projects /></MemoryRouter>);
    expect(await screen.findByText(/暂无项目/)).toBeInTheDocument();
  });

  it('surfaces a load failure with retry instead of falling back to mock data', async () => {
    vi.mocked(projectsApi.list)
      .mockRejectedValueOnce({ response: { status: 403, data: { detail: '没有项目访问权限' } } })
      .mockResolvedValue(response([{ id: 'p-1', name: '真实项目', key: 'REAL', status: 'active' }]));
    render(<MemoryRouter><Projects /></MemoryRouter>);

    expect(await screen.findByRole('alert')).toHaveTextContent('没有项目访问权限');
    expect(screen.queryByText('智能客服系统')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /重试/ }));
    expect(await screen.findByText('真实项目')).toBeInTheDocument();
  });

  it('sends template_id when creating from the modal and keeps the form on error', async () => {
    vi.mocked(projectsApi.create).mockRejectedValue({ response: { status: 422, data: { detail: [{ loc: ['body', 'template_id'], msg: '项目模板不存在或已停用' }] } } });
    render(<MemoryRouter><Projects /></MemoryRouter>);
    await screen.findByText('真实项目');

    await userEvent.click(screen.getByRole('button', { name: /新建项目/ }));
    await userEvent.type(screen.getByLabelText('项目名称'), '模板项目');
    await userEvent.selectOptions(await screen.findByLabelText('项目模板（可选）'), 'tpl-1');
    await userEvent.click(screen.getByRole('button', { name: '创建' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('项目模板不存在或已停用');
    expect(projectsApi.create).toHaveBeenCalledWith({
      name: '模板项目', key: '', description: '', status: 'active', template_id: 'tpl-1',
    });
    expect(screen.queryByText('模板项目')).not.toBeInTheDocument();
  });

  it('offers a link to the project wizard', async () => {
    render(<MemoryRouter><Projects /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: /初始化向导/ })).toBeInTheDocument();
  });
});
