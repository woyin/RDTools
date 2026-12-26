import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';

const { auditLogsApi } = vi.hoisted(() => ({
  auditLogsApi: { list: vi.fn(), get: vi.fn() },
}));

vi.mock('../../api/client', async (original) => ({
  ...await original(),
  auditLogsApi,
}));
import AuditLogs from '../../pages/AuditLogs';

const ROW = {
  id: 'log-1',
  user_id: '11111111-1111-1111-1111-111111111111',
  action: 'permission.update',
  entity_type: 'role_permission',
  entity_id: 'perm-1',
  changes: JSON.stringify({ role: 'member', resource: 'ai_finops', allowed: true }),
  ip_address: '10.0.0.8',
  user_agent: 'vitest',
  created_at: '2026-12-24T10:00:00Z',
};

function renderPage(entry = '/audit-logs') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <AuditLogs />
    </MemoryRouter>,
  );
}

describe('AuditLogs page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders audit rows with action label, expandable changes and paging params', async () => {
    auditLogsApi.list.mockResolvedValue({ data: [ROW] });

    renderPage();

    expect(await screen.findByText('role_permission')).toBeInTheDocument();
    expect(screen.getAllByText('权限变更').length).toBeGreaterThan(0);
    expect(auditLogsApi.list).toHaveBeenCalledWith({ limit: 100, offset: 0 });

    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: '展开变更' }));
    expect(screen.getByRole('button', { name: '收起变更' })).toBeInTheDocument();
    expect(screen.getByText(/"resource": "ai_finops"/)).toBeInTheDocument();
  });

  it('uses the action query parameter and sends filters to the API', async () => {
    auditLogsApi.list.mockResolvedValue({ data: [ROW] });

    renderPage('/audit-logs?action=permission.update');

    await waitFor(() => expect(auditLogsApi.list).toHaveBeenCalledWith({
      limit: 100,
      offset: 0,
      action: 'permission.update',
    }));
    expect(screen.getByLabelText('动作（action）')).toHaveValue('permission.update');
  });

  it('applies quick presets and date/entity filters', async () => {
    auditLogsApi.list.mockResolvedValue({ data: [] });
    const user = userEvent.setup();

    renderPage();
    await screen.findByText('没有匹配的审计记录');

    await user.type(screen.getByLabelText('实体类型'), 'organization');
    await user.type(screen.getByLabelText('开始日期'), '2026-12-01');
    await user.type(screen.getByLabelText('结束日期'), '2026-12-24');
    await user.click(screen.getByRole('button', { name: '权限变更' }));

    await waitFor(() => expect(auditLogsApi.list).toHaveBeenLastCalledWith({
      limit: 100,
      offset: 0,
      action: 'permission.update',
      entity_type: 'organization',
      date_from: '2026-12-01',
      date_to: '2026-12-24T23:59:59',
    }));
  });

  it('submits exact organization and SCIM action values from the quick presets', async () => {
    auditLogsApi.list.mockResolvedValue({ data: [] });
    const user = userEvent.setup();

    renderPage();
    await screen.findByText('没有匹配的审计记录');

    await user.click(screen.getByRole('button', { name: '创建组织' }));
    await waitFor(() => expect(auditLogsApi.list).toHaveBeenLastCalledWith({
      limit: 100,
      offset: 0,
      action: 'organization.create',
    }));

    await user.click(screen.getByRole('button', { name: '隔离模式变更' }));
    await waitFor(() => expect(auditLogsApi.list).toHaveBeenLastCalledWith({
      limit: 100,
      offset: 0,
      action: 'organization.isolation_update',
    }));

    await user.click(screen.getByRole('button', { name: 'SCIM 建号' }));
    await waitFor(() => expect(auditLogsApi.list).toHaveBeenLastCalledWith({
      limit: 100,
      offset: 0,
      action: 'scim.user.provision',
    }));

    await user.click(screen.getByRole('button', { name: 'SCIM 停用' }));
    await waitFor(() => expect(auditLogsApi.list).toHaveBeenLastCalledWith({
      limit: 100,
      offset: 0,
      action: 'scim.user.disable',
    }));
  });

  it('labels real SCIM provision and OAuth login actions', async () => {
    auditLogsApi.list.mockResolvedValue({
      data: [
        { ...ROW, id: 'log-2', action: 'scim.user.provision' },
        { ...ROW, id: 'log-3', action: 'oauth.login' },
      ],
    });

    renderPage();

    expect(await screen.findByText('SCIM 创建用户')).toBeInTheDocument();
    expect(screen.getByText('OAuth 登录')).toBeInTheDocument();
  });

  it('rejects an action prefix before calling the API', async () => {
    auditLogsApi.list.mockResolvedValue({ data: [] });
    const user = userEvent.setup();

    renderPage();
    await screen.findByText('没有匹配的审计记录');
    auditLogsApi.list.mockClear();

    await user.type(screen.getByLabelText('动作（action）'), 'scim.user.');
    await user.click(screen.getByRole('button', { name: '查询' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('后端按完整值精确匹配，不支持前缀');
    expect(auditLogsApi.list).not.toHaveBeenCalled();
  });

  it('rejects a malformed user_id before calling the API', async () => {
    auditLogsApi.list.mockResolvedValue({ data: [] });
    const user = userEvent.setup();

    renderPage();
    await screen.findByText('没有匹配的审计记录');
    auditLogsApi.list.mockClear();

    await user.type(screen.getByLabelText('用户 ID（UUID）'), 'not-a-uuid');
    await user.click(screen.getByRole('button', { name: '查询' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('用户 ID 必须为有效 UUID');
    expect(auditLogsApi.list).not.toHaveBeenCalled();
  });

  it('shows a 403 error and retries the same query', async () => {
    auditLogsApi.list
      .mockRejectedValueOnce({ response: { status: 403, data: { detail: '仅管理员可查看审计日志' } } })
      .mockResolvedValueOnce({ data: [ROW] });
    const user = userEvent.setup();

    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('审计日志加载失败：仅管理员可查看审计日志');

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('role_permission')).toBeInTheDocument();
    expect(auditLogsApi.list).toHaveBeenCalledTimes(2);
  });
});
