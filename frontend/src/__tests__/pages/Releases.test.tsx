import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AxiosResponse } from 'axios';
import Releases from '../../pages/Releases';
import { projectsApi, releasesApi, workItemsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  projectsApi: { list: vi.fn() },
  releasesApi: { list: vi.fn(), create: vi.fn() },
  workItemsApi: { list: vi.fn() },
}));
const response = <T,>(data: T) => ({ data }) as AxiosResponse<T>;
const api = vi.mocked(releasesApi);

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(projectsApi.list).mockResolvedValue(response([{ id: 'p1', name: '真实项目' }]));
  api.list.mockResolvedValue(response([]));
  vi.mocked(workItemsApi.list).mockResolvedValue(response([]));
});

describe('releases reflect server facts', () => {
  it('retains the form without adding a release when creation fails', async () => {
    api.create.mockRejectedValue({ response: { status: 500 } });
    render(<Releases />);
    await screen.findByRole('option', { name: '真实项目' });
    await userEvent.type(screen.getByPlaceholderText('发布名称'), '待重试发布');
    await userEvent.type(screen.getByPlaceholderText('版本号'), 'v2');
    await userEvent.click(screen.getByRole('button', { name: '新建' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('创建发布未确认');
    expect(screen.getByPlaceholderText('发布名称')).toHaveValue('待重试发布');
    expect(screen.getByPlaceholderText('版本号')).toHaveValue('v2');
    expect(screen.queryByText('待重试发布')).not.toBeInTheDocument();
  });

  it('distinguishes an initial load failure from an empty list and recovers', async () => {
    api.list.mockRejectedValueOnce(new Error('down'));
    render(<Releases />);
    expect(await screen.findByRole('alert')).toHaveTextContent('发布加载失败');
    expect(screen.queryByText('内部试运行版本')).not.toBeInTheDocument();
    expect(screen.queryByText('暂无发布记录')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '刷新' }));
    expect(await screen.findByText('暂无发布记录')).toBeInTheDocument();
  });

  it('distinguishes failed project discovery from an empty project list', async () => {
    vi.mocked(projectsApi.list).mockRejectedValueOnce(new Error('offline')).mockResolvedValue(response([]));
    render(<Releases />);
    expect(await screen.findByRole('alert')).toHaveTextContent('项目加载失败');
    expect(screen.queryByText('暂无可用项目')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '新建' })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: '刷新' }));
    expect(await screen.findByText('暂无可用项目')).toBeInTheDocument();
    expect(api.list).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: '新建' })).toBeDisabled();
  });

  it('marks retained releases stale and does not turn an unknown item count into zero', async () => {
    api.list.mockResolvedValueOnce(response([{ id: 'real-release', name: '真实发布', version: 'v1', status: 'ready' }]));
    render(<Releases />);
    await screen.findByText('真实发布');
    api.list.mockRejectedValueOnce(new Error('offline'));
    vi.mocked(workItemsApi.list).mockRejectedValueOnce(new Error('offline'));
    await userEvent.click(screen.getByRole('button', { name: '刷新' }));
    expect(await screen.findByText(/当前数据已过期/)).toBeInTheDocument();
    expect(await screen.findByText(/完成事项加载失败，数量未知/)).toBeInTheDocument();
    expect(screen.getByText('真实发布')).toBeInTheDocument();
    expect(screen.getByText('可选完成事项').parentElement).toHaveTextContent('—');
  });

  it('submits once while pending and keeps the server release after refresh', async () => {
    const saved = { id: 'saved-id', project_id: 'p1', name: '服务器发布', version: 'v2', status: 'planning' };
    let resolveCreate!: (result: AxiosResponse) => void;
    api.create.mockImplementation(() => new Promise((resolve) => { resolveCreate = resolve; }));
    render(<Releases />);
    await screen.findByText('暂无发布记录');
    await userEvent.type(screen.getByPlaceholderText('发布名称'), '服务器发布');
    await userEvent.type(screen.getByPlaceholderText('版本号'), 'v2');
    await userEvent.dblClick(screen.getByRole('button', { name: '新建' }));
    expect(api.create).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: '创建中…' })).toBeDisabled();
    expect(screen.queryByText('服务器发布')).not.toBeInTheDocument();
    await act(async () => { resolveCreate(response(saved)); });
    expect(await screen.findByText('服务器发布')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('发布名称')).toHaveValue('');
    api.list.mockResolvedValue(response([saved]));
    await userEvent.click(screen.getByRole('button', { name: '刷新' }));
    expect(await screen.findByText('服务器发布')).toBeInTheDocument();
    expect(screen.getAllByText('服务器发布')).toHaveLength(1);
  });

  it('ignores a late response from the previous project', async () => {
    vi.mocked(projectsApi.list).mockResolvedValue(response([{ id: 'p1', name: '旧项目' }, { id: 'p2', name: '新项目' }]));
    let resolveOld!: (result: AxiosResponse) => void;
    api.list.mockImplementationOnce(() => new Promise((resolve) => { resolveOld = resolve; }));
    render(<Releases />);
    await screen.findByRole('option', { name: '新项目' });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '项目' }), 'p2');
    await screen.findByText('暂无发布记录');
    await act(async () => { resolveOld(response([{ id: 'old', name: '旧项目发布', version: 'v1', status: 'ready' }])); });
    expect(screen.queryByText('旧项目发布')).not.toBeInTheDocument();
    expect(screen.getByText('暂无发布记录')).toBeInTheDocument();
  });
});
