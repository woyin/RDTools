import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const { permissionsApi, projectsApi } = vi.hoisted(() => ({
  permissionsApi: { matrix: vi.fn(), upsert: vi.fn(), update: vi.fn() },
  projectsApi: { list: vi.fn() },
}));

vi.mock('../../api/client', async (original) => ({
  ...await original(),
  permissionsApi,
  projectsApi,
}));
import Permissions from '../../pages/Permissions';

const MATRIX = {
  project_id: 'proj-1',
  roles: ['owner', 'viewer'],
  resources: ['requirements'],
  actions: ['view', 'edit'],
  permissions: [
    { id: 'p-1', project_id: 'proj-1', role: 'owner', resource: 'requirements', action: 'view', allowed: true },
    { id: 'p-2', project_id: 'proj-1', role: 'viewer', resource: 'requirements', action: 'edit', allowed: false },
  ],
};

describe('Permissions matrix', () => {
  it('renders the matrix the API returned', async () => {
    projectsApi.list.mockResolvedValue({ data: [{ id: 'proj-1', name: 'Parity Project', key: 'PAR' }] });
    permissionsApi.matrix.mockResolvedValue({ data: MATRIX });

    render(<Permissions />);

    expect(await screen.findByText('负责人')).toBeInTheDocument();
    expect(screen.getByText('只读')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows an explicit empty state when the user manages no project', async () => {
    vi.clearAllMocks();
    projectsApi.list.mockResolvedValue({ data: [] });

    render(<Permissions />);

    expect(await screen.findByText('没有可管理的项目')).toBeInTheDocument();
    expect(screen.queryByText('加载中…')).toBeNull();
    expect(permissionsApi.matrix).not.toHaveBeenCalled();
  });

  it('reports a 403 instead of showing a placeholder matrix', async () => {
    projectsApi.list.mockResolvedValue({ data: [{ id: 'proj-1', name: 'Parity Project', key: 'PAR' }] });
    permissionsApi.matrix.mockRejectedValue({ response: { status: 403 } });

    render(<Permissions />);

    expect(await screen.findByRole('alert')).toHaveTextContent('权限矩阵加载失败：请求失败（HTTP 403）');
    expect(screen.queryByText('负责人')).toBeNull();
    expect(screen.queryByText('RDTools 平台')).toBeNull();
  });
});
