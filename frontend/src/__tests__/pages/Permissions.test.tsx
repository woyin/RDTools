import { render, screen, waitFor } from '@testing-library/react';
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

  it('labels the E27 resources and warns that ai_finops is explicit-only', async () => {
    projectsApi.list.mockResolvedValue({ data: [{ id: 'proj-1', name: 'Parity Project', key: 'PAR' }] });
    permissionsApi.matrix.mockResolvedValue({
      data: {
        project_id: 'proj-1',
        roles: ['owner'],
        resources: ['ai_finops', 'process_templates', 'team_norms'],
        actions: ['view'],
        permissions: [
          { id: 'p-1', project_id: 'proj-1', role: 'owner', resource: 'ai_finops', action: 'view', allowed: false },
        ],
      },
    });

    render(<Permissions />);

    expect(await screen.findByText(/ai_finops 为显式授权资源/)).toBeInTheDocument();
    expect(screen.getByText(/默认矩阵不授予任何人（包括项目负责人）/)).toBeInTheDocument();
    expect(screen.getByText(/企业流程模板/)).toBeInTheDocument();
    expect(screen.getByText(/团队规范/)).toBeInTheDocument();
    expect(screen.getByText('显式授权')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '查看权限变更审计' })).toHaveAttribute('href', '/audit-logs?action=permission.update');
  });

  it('surfaces a toggle failure and reverts the optimistic cell', async () => {
    projectsApi.list.mockResolvedValue({ data: [{ id: 'proj-1', name: 'Parity Project', key: 'PAR' }] });
    permissionsApi.matrix.mockResolvedValue({
      data: {
        project_id: 'proj-1',
        roles: ['owner'],
        resources: ['ai_finops'],
        actions: ['view'],
        permissions: [
          { id: 'p1', project_id: 'proj-1', role: 'owner', resource: 'ai_finops', action: 'view', allowed: false },
        ],
      },
    });
    permissionsApi.update.mockRejectedValue({ response: { status: 403, data: { detail: '仅项目管理员可修改权限' } } });

    const { container } = render(<Permissions />);
    const cell = await screen.findByTitle(/AI 财务（显式授权） 查看/);
    const user = (await import('@testing-library/user-event')).default.setup();
    await user.click(cell);

    expect(await screen.findByRole('alert')).toHaveTextContent('权限保存失败：仅项目管理员可修改权限');
    await waitFor(() => expect(permissionsApi.update).toHaveBeenCalledWith('p1', { allowed: true }));
    expect(container.querySelector('.lucide-x')).not.toBeNull();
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
