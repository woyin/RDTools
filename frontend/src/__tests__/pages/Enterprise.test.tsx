import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { organizationsApi, portfoliosApi, scimGroupMappingsApi } = vi.hoisted(() => ({
  organizationsApi: { list: vi.fn(), create: vi.fn(), bindPortfolio: vi.fn(), setIsolation: vi.fn() },
  portfoliosApi: { list: vi.fn() },
  scimGroupMappingsApi: { list: vi.fn(), create: vi.fn(), remove: vi.fn() },
}));

vi.mock('../../hooks/useAuth', () => ({
  default: () => ({ user: { role: 'admin' } }),
}));

vi.mock('../../api/client', async (original) => ({
  ...await original(),
  organizationsApi,
  portfoliosApi,
  scimGroupMappingsApi,
}));
import Enterprise from '../../pages/Enterprise';

const ORG = {
  id: 'org-1',
  slug: 'acme',
  name: 'Acme 研发',
  isolation_mode: 'portfolio_logical',
  scim_enabled: true,
  created_at: '2026-12-01T08:00:00Z',
};

describe('Enterprise organizations page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    portfoliosApi.list.mockResolvedValue({ data: [{ id: 'pf-1', name: '核心组合' }] });
    scimGroupMappingsApi.list.mockResolvedValue({ data: { items: [] } });
  });

  it('renders organizations with isolation mode and read-only SCIM status, never a token field', async () => {
    organizationsApi.list.mockResolvedValue({ data: [ORG] });

    render(<Enterprise />);

    expect((await screen.findAllByText('Acme 研发')).length).toBeGreaterThan(0);
    expect(screen.getByText('组合逻辑隔离（portfolio_logical）')).toBeInTheDocument();
    expect(screen.getByTestId('scim-status')).toHaveTextContent('SCIM 同步已启用');
    expect(screen.getByText(/令牌仅在服务端配置/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '审计日志' })).toHaveAttribute('href', '/audit-logs');
    expect(screen.queryByPlaceholderText(/令牌|token/i)).toBeNull();
    expect(screen.queryByRole('textbox', { name: /令牌|token/i })).toBeNull();
    expect(screen.queryByPlaceholderText(/输入.*令牌/)).toBeNull();
  });

  it('shows SCIM sync as disabled when the organization has not enabled it', async () => {
    organizationsApi.list.mockResolvedValue({ data: [{ ...ORG, id: 'org-2', slug: 'beta', name: 'Beta 研发', scim_enabled: false }] });

    render(<Enterprise />);

    expect((await screen.findAllByText('Beta 研发')).length).toBeGreaterThan(0);
    expect(screen.getByTestId('scim-status')).toHaveTextContent('SCIM 同步未启用');
  });

  it('creates an organization and reloads the list', async () => {
    organizationsApi.list.mockResolvedValueOnce({ data: [] }).mockResolvedValue({ data: [ORG] });
    organizationsApi.create.mockResolvedValue({ data: ORG });
    const user = userEvent.setup();

    render(<Enterprise />);
    expect(await screen.findByText('还没有组织')).toBeInTheDocument();

    await user.type(screen.getByLabelText('标识（slug）'), 'acme');
    await user.type(screen.getByLabelText('名称'), 'Acme 研发');
    await user.selectOptions(screen.getByLabelText('隔离模式'), 'strict');
    await user.click(screen.getByRole('button', { name: '创建组织' }));

    await waitFor(() => expect(organizationsApi.create).toHaveBeenCalledWith({
      slug: 'acme',
      name: 'Acme 研发',
      isolation_mode: 'strict',
      scim_enabled: false,
    }));
    expect(await screen.findByText('组织 Acme 研发 已创建')).toBeInTheDocument();
    expect(organizationsApi.list).toHaveBeenCalledTimes(2);
  });

  it('surfaces a duplicate-slug 409 error from create', async () => {
    organizationsApi.list.mockResolvedValue({ data: [ORG] });
    organizationsApi.create.mockRejectedValue({ response: { status: 409, data: { detail: '组织标识已存在' } } });
    const user = userEvent.setup();

    render(<Enterprise />);
    await screen.findAllByText('Acme 研发');
    await user.type(screen.getByLabelText('标识（slug）'), 'acme');
    await user.type(screen.getByLabelText('名称'), '重复组织');
    await user.click(screen.getByRole('button', { name: '创建组织' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('创建组织失败：组织标识已存在');
  });

  it('switches isolation mode and reports failure without faking success', async () => {
    organizationsApi.list.mockResolvedValue({ data: [ORG] });
    organizationsApi.setIsolation.mockResolvedValue({ data: { ...ORG, isolation_mode: 'strict' } });
    const user = userEvent.setup();

    render(<Enterprise />);
    await screen.findAllByText('Acme 研发');
    await user.click(screen.getByRole('button', { name: '启用行级组织隔离' }));

    await waitFor(() => expect(organizationsApi.setIsolation).toHaveBeenCalledWith('org-1', { isolation_mode: 'strict' }));
    expect(await screen.findByText(/已切换为行级组织隔离/)).toBeInTheDocument();

    organizationsApi.setIsolation.mockRejectedValue({ response: { status: 403, data: { detail: '仅管理员可操作' } } });
    await user.click(await screen.findByRole('button', { name: '启用行级组织隔离' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('切换 Acme 研发 的隔离模式失败：仅管理员可操作');
  });

  it('binds a portfolio to an organization', async () => {
    organizationsApi.list.mockResolvedValue({ data: [ORG] });
    organizationsApi.bindPortfolio.mockResolvedValue({ data: { status: 'bound', organization_id: 'org-1', portfolio_id: 'pf-1' } });
    const user = userEvent.setup();

    render(<Enterprise />);
    await screen.findAllByText('Acme 研发');
    await waitFor(() => expect(screen.getByRole('option', { name: '核心组合' })).toBeInTheDocument());
    await user.selectOptions(screen.getByLabelText('为 Acme 研发 选择组合'), 'pf-1');
    await user.click(screen.getByRole('button', { name: '绑定' }));

    await waitFor(() => expect(organizationsApi.bindPortfolio).toHaveBeenCalledWith('org-1', 'pf-1'));
    expect(await screen.findByText('已将组合绑定到组织 Acme 研发')).toBeInTheDocument();
  });

  it('shows a retryable error when the organization list fails', async () => {
    organizationsApi.list
      .mockRejectedValueOnce({ response: { status: 403, data: { detail: '仅管理员可查看组织' } } })
      .mockResolvedValueOnce({ data: [ORG] });
    const user = userEvent.setup();

    render(<Enterprise />);
    expect(await screen.findByRole('alert')).toHaveTextContent('组织列表加载失败：仅管理员可查看组织');

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect((await screen.findAllByText('Acme 研发')).length).toBeGreaterThan(0);
  });
});
