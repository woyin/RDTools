import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ProjectWizard from '../../pages/ProjectWizard';
import { portfoliosApi, projectTemplatesApi, projectsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  projectsApi: { previewTemplate: vi.fn(), create: vi.fn() },
  projectTemplatesApi: { list: vi.fn() },
  portfoliosApi: { list: vi.fn() },
}));

const response = (data: unknown) => ({ data }) as never;

const template = { id: 'tpl-1', name: '标准 Scrum 模板', description: '内置研发模板', template_type: 'scrum', is_system: true };

const preview = {
  template_id: 'tpl-1',
  template_type: 'scrum',
  workflow_statuses: [{ key: 'todo', name: '待整理' }, { key: 'done', name: '已完成' }],
  kanban_columns: [{ name: '待办', wip_limit: 5 }],
  process: { methodology: 'scrum', stages: [{ name: '开发中', stage_type: 'development', gate_role: 'admin', exit_criteria: '代码评审通过' }] },
  gate_policy: { enforce_on_done: true, enabled_clauses: ['independent_code_review'] },
  role_permissions: [{ role: 'member', resource: 'work_items', action: 'edit', allowed: true }],
};

function renderWizard() {
  return render(<MemoryRouter><ProjectWizard /></MemoryRouter>);
}

describe('ProjectWizard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(projectTemplatesApi.list).mockResolvedValue(response([template]));
    vi.mocked(portfoliosApi.list).mockResolvedValue(response([{ id: 'pf-1', name: '核心组合' }]));
  });

  it('shows an empty state instead of fake templates when none exist', async () => {
    vi.mocked(projectTemplatesApi.list).mockResolvedValue(response([]));
    renderWizard();
    expect(await screen.findByText(/暂无可用的项目模板/)).toBeInTheDocument();
    expect(screen.queryByText('智能客服系统')).not.toBeInTheDocument();
  });

  it('surfaces a template load failure and recovers on retry', async () => {
    vi.mocked(projectTemplatesApi.list)
      .mockRejectedValueOnce({ response: { status: 500, data: { detail: '服务暂时不可用' } } })
      .mockResolvedValue(response([template]));
    renderWizard();
    expect(await screen.findByRole('alert')).toHaveTextContent('服务暂时不可用');
    await userEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('标准 Scrum 模板')).toBeInTheDocument();
  });

  it('previews a selected template read-only and renders every section', async () => {
    vi.mocked(projectsApi.previewTemplate).mockResolvedValue(response(preview));
    renderWizard();
    await userEvent.click(await screen.findByRole('button', { name: /标准 Scrum 模板/ }));

    expect(await screen.findByText('模板预览：标准 Scrum 模板')).toBeInTheDocument();
    expect(projectsApi.previewTemplate).toHaveBeenCalledWith({ template_id: 'tpl-1' });
    expect(await screen.findByText('待整理')).toBeInTheDocument();
    expect(screen.getByText('待办')).toBeInTheDocument();
    expect(screen.getByText('门禁角色：管理员及以上')).toBeInTheDocument();
    expect(screen.getByText('完成时强制门禁')).toBeInTheDocument();
    expect(screen.getByText('independent_code_review')).toBeInTheDocument();
    expect(screen.getByText('work_items')).toBeInTheDocument();
  });

  it('keeps the next step disabled when preview fails and recovers on retry', async () => {
    vi.mocked(projectsApi.previewTemplate)
      .mockRejectedValueOnce({ response: { status: 422, data: { detail: [{ loc: ['body', 'template_id'], msg: '项目模板不存在或已停用' }] } } })
      .mockResolvedValue(response(preview));
    renderWizard();
    await userEvent.click(await screen.findByRole('button', { name: /标准 Scrum 模板/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('项目模板不存在或已停用');
    expect(screen.getByRole('button', { name: '下一步' })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: '重试' }));
    await waitFor(() => expect(screen.getByRole('button', { name: '下一步' })).toBeEnabled());
  });

  it('creates the project with template_id and reports template_applied', async () => {
    vi.mocked(projectsApi.previewTemplate).mockResolvedValue(response(preview));
    vi.mocked(projectsApi.create).mockResolvedValue(response({
      id: 'p-1',
      name: '新项目',
      template_applied: { workflow_statuses: [1, 2], kanban_columns: [1], stages: [1], role_permissions: [1] },
    }));
    renderWizard();
    await userEvent.click(await screen.findByRole('button', { name: /标准 Scrum 模板/ }));
    await screen.findByText('待整理');
    await userEvent.click(screen.getByRole('button', { name: '下一步' }));
    await userEvent.type(screen.getByLabelText('项目名称'), '新项目');
    await userEvent.click(screen.getByRole('button', { name: '创建项目' }));

    expect(projectsApi.create).toHaveBeenCalledWith({
      name: '新项目', key: '', description: '', status: 'active', template_id: 'tpl-1',
    });
    expect(await screen.findByText('项目已创建')).toBeInTheDocument();
    expect(screen.getByText('工作流状态：2 个')).toBeInTheDocument();
    expect(screen.getByText('角色权限覆盖：1 条')).toBeInTheDocument();
  });

  it('includes portfolio_id when a portfolio is selected', async () => {
    vi.mocked(projectsApi.previewTemplate).mockResolvedValue(response(preview));
    vi.mocked(projectsApi.create).mockResolvedValue(response({ id: 'p-2', name: '组合项目' }));
    renderWizard();
    await userEvent.click(await screen.findByRole('button', { name: /标准 Scrum 模板/ }));
    await screen.findByText('待整理');
    await userEvent.click(screen.getByRole('button', { name: '下一步' }));
    await userEvent.type(screen.getByLabelText('项目名称'), '组合项目');
    await userEvent.selectOptions(screen.getByLabelText('所属组合（可选）'), 'pf-1');
    await userEvent.click(screen.getByRole('button', { name: '创建项目' }));

    expect(projectsApi.create).toHaveBeenCalledWith({
      name: '组合项目', key: '', description: '', status: 'active', template_id: 'tpl-1', portfolio_id: 'pf-1',
    });
  });

  it('shows the API error and stays on the form when creation is forbidden', async () => {
    vi.mocked(projectsApi.previewTemplate).mockResolvedValue(response(preview));
    vi.mocked(projectsApi.create).mockRejectedValue({ response: { status: 403, data: { detail: '当前角色没有执行该操作的权限' } } });
    renderWizard();
    await userEvent.click(await screen.findByRole('button', { name: /标准 Scrum 模板/ }));
    await screen.findByText('待整理');
    await userEvent.click(screen.getByRole('button', { name: '下一步' }));
    await userEvent.type(screen.getByLabelText('项目名称'), '新项目');
    await userEvent.click(screen.getByRole('button', { name: '创建项目' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('创建项目失败：当前角色没有执行该操作的权限');
    expect(screen.getByLabelText('项目名称')).toHaveValue('新项目');
    expect(screen.queryByText('项目已创建')).not.toBeInTheDocument();
  });
});
