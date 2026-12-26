import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ProcessTemplates from '../../pages/ProcessTemplates';
import { portfoliosApi, processTemplatesApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  processTemplatesApi: { list: vi.fn(), create: vi.fn(), update: vi.fn(), delete: vi.fn() },
  portfoliosApi: { list: vi.fn() },
}));

const response = (data: unknown) => ({ data }) as never;

const systemTemplate = {
  id: 'sys-1', name: '系统 Scrum 模板', description: '系统内置', methodology: 'scrum',
  stages: [{ name: '开发中', stage_type: 'development', gate_role: 'admin' }],
  gate_config: { enforce_on_done: true, enabled_clauses: ['independent_code_review'] },
  version: 1, is_system: true, is_active: true,
};
const customTemplate = {
  id: 'cus-1', name: '团队自定义模板', description: '内部评审流程', methodology: 'hybrid',
  stages: [{ name: '方案设计', stage_type: 'design', gate_role: 'owner' }],
  gate_config: {}, version: 2, is_system: false, is_active: true,
};

describe('ProcessTemplates', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(processTemplatesApi.list).mockResolvedValue(response([systemTemplate, customTemplate]));
    vi.mocked(portfoliosApi.list).mockResolvedValue(response([{ id: 'pf-1', name: '核心组合' }]));
  });

  it('renders an empty state and a load error with retry', async () => {
    vi.mocked(processTemplatesApi.list)
      .mockRejectedValueOnce({ response: { status: 500, data: { detail: '模板服务不可用' } } })
      .mockResolvedValueOnce(response([]));
    render(<ProcessTemplates />);

    expect(await screen.findByRole('alert')).toHaveTextContent('模板服务不可用');
    await userEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText(/暂无企业流程模板/)).toBeInTheDocument();
  });

  it('marks system templates read-only and lets custom templates be edited', async () => {
    render(<ProcessTemplates />);

    expect(await screen.findByText('系统 Scrum 模板')).toBeInTheDocument();
    expect(screen.getByText('系统模板（只读）')).toBeInTheDocument();
    expect(screen.getByText('系统模板不可编辑或删除')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: '编辑' })).toHaveLength(1);
    expect(screen.queryByRole('button', { name: '删除模板 系统 Scrum 模板' })).not.toBeInTheDocument();
  });

  it('creates a template with gate_role and closed gate_config fields', async () => {
    vi.mocked(processTemplatesApi.create).mockResolvedValue(response({ ...customTemplate, id: 'new-1' }));
    render(<ProcessTemplates />);
    await screen.findByText('团队自定义模板');

    await userEvent.click(screen.getByRole('button', { name: '新建模板' }));
    await userEvent.type(screen.getByLabelText('模板名称'), '发布模板');
    await userEvent.type(screen.getByLabelText('阶段 1 名称'), '系统测试');
    await userEvent.selectOptions(screen.getByLabelText('阶段 1 门禁角色'), 'admin');
    await userEvent.click(screen.getByLabelText('独立代码评审'));
    await userEvent.type(screen.getByLabelText('待评审告警阈值'), '3');
    await userEvent.click(screen.getByRole('button', { name: '保存' }));

    await waitFor(() => expect(processTemplatesApi.create).toHaveBeenCalled());
    const payload = vi.mocked(processTemplatesApi.create).mock.calls[0][0] as Record<string, unknown>;
    expect(payload).toMatchObject({
      name: '发布模板',
      methodology: 'scrum',
      stages: [{ name: '系统测试', stage_type: 'custom', gate_role: 'admin' }],
    });
    expect(payload.gate_config).toMatchObject({
      enabled_clauses: ['independent_code_review'],
      enforce_on_done: true,
      max_pending_reviews_warn: 3,
    });
    expect(await screen.findByRole('status')).toHaveTextContent('模板已创建');
  });

  it('shows the 403 error inside the form and keeps the input', async () => {
    vi.mocked(processTemplatesApi.create).mockRejectedValue({ response: { status: 403, data: { detail: '仅平台管理员可操作' } } });
    render(<ProcessTemplates />);
    await screen.findByText('团队自定义模板');
    await userEvent.click(screen.getByRole('button', { name: '新建模板' }));
    await userEvent.type(screen.getByLabelText('模板名称'), '无权限模板');
    await userEvent.type(screen.getByLabelText('阶段 1 名称'), '开发');
    await userEvent.click(screen.getByRole('button', { name: '保存' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('仅平台管理员可操作');
    expect(screen.getByLabelText('模板名称')).toHaveValue('无权限模板');
  });

  it('explains a 409 delete as system template or still-referenced', async () => {
    vi.mocked(processTemplatesApi.delete).mockRejectedValue({ response: { status: 409, data: { detail: '模板被项目流程引用' } } });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<ProcessTemplates />);
    await screen.findByText('团队自定义模板');

    await userEvent.click(screen.getByRole('button', { name: '删除模板 团队自定义模板' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('模板被项目流程引用');
  });

  it('creates a template scoped to a selected portfolio', async () => {
    vi.mocked(processTemplatesApi.create).mockResolvedValue(response({ ...customTemplate, id: 'new-pf' }));
    render(<ProcessTemplates />);
    await screen.findByText('团队自定义模板');

    await userEvent.click(screen.getByRole('button', { name: '新建模板' }));
    await userEvent.type(screen.getByLabelText('模板名称'), '组合模板');
    await userEvent.type(screen.getByLabelText('阶段 1 名称'), '设计');
    await userEvent.selectOptions(screen.getByLabelText('所属组合（可选）'), 'pf-1');
    await userEvent.click(screen.getByRole('button', { name: '保存' }));

    await waitFor(() => expect(processTemplatesApi.create).toHaveBeenCalled());
    const payload = vi.mocked(processTemplatesApi.create).mock.calls[0][0] as Record<string, unknown>;
    expect(payload.portfolio_id).toBe('pf-1');
  });

  it('shows the portfolio badge and clears portfolio_id to null on edit', async () => {
    vi.mocked(processTemplatesApi.list).mockResolvedValue(response([
      systemTemplate,
      { ...customTemplate, portfolio_id: 'pf-1' },
    ]));
    vi.mocked(processTemplatesApi.update).mockResolvedValue(response({ ...customTemplate, portfolio_id: null }));
    render(<ProcessTemplates />);
    await screen.findByText('团队自定义模板');

    expect(screen.getByText('组合：核心组合')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '编辑' }));
    expect(screen.getByLabelText('所属组合（可选）')).toHaveValue('pf-1');
    await userEvent.selectOptions(screen.getByLabelText('所属组合（可选）'), '');
    await userEvent.click(screen.getByRole('button', { name: '保存' }));

    await waitFor(() => expect(processTemplatesApi.update).toHaveBeenCalled());
    const payload = vi.mocked(processTemplatesApi.update).mock.calls[0][1] as Record<string, unknown>;
    expect(payload.portfolio_id).toBeNull();
  });

  it('toggles is_active via update instead of deleting', async () => {
    vi.mocked(processTemplatesApi.update).mockResolvedValue(response({ ...customTemplate, is_active: false }));
    render(<ProcessTemplates />);
    await screen.findByText('团队自定义模板');

    await userEvent.click(screen.getByRole('button', { name: '停用' }));
    await waitFor(() => expect(processTemplatesApi.update).toHaveBeenCalledWith('cus-1', { is_active: false }));
    expect(await screen.findByRole('status')).toHaveTextContent('模板已停用');
  });
});
