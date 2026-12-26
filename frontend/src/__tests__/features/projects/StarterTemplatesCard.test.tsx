import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import StarterTemplatesCard from '../../../features/projects/StarterTemplatesCard';
import { projectsApi } from '../../../api/client';

vi.mock('../../../api/client', () => ({
  projectsApi: { starterTemplates: vi.fn(), applyStarterTemplate: vi.fn() },
}));

const response = (data: unknown) => ({ data }) as never;

const TEMPLATES = [
  { id: 'tpl-1', name: '标准研发流程', description: '内置研发模板', items: ['7 个工作流状态', '4 个看板列'] },
  { id: 'tpl-2', name: '轻量流程', description: '', items: [] },
];

const ELIGIBLE = { eligible: true, templates: TEMPLATES };

function renderCard() {
  return render(<StarterTemplatesCard projectId="p-1" />);
}

describe('StarterTemplatesCard (UX02)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('stays hidden for non-eligible projects and load failures', async () => {
    vi.mocked(projectsApi.starterTemplates).mockResolvedValue(response({ eligible: false, templates: TEMPLATES }));
    const { unmount } = renderCard();
    await waitFor(() => expect(projectsApi.starterTemplates).toHaveBeenCalledWith('p-1'));
    expect(screen.queryByTestId('starter-templates')).not.toBeInTheDocument();
    unmount();

    vi.mocked(projectsApi.starterTemplates).mockRejectedValue({ response: { status: 403 } });
    renderCard();
    await waitFor(() => expect(projectsApi.starterTemplates).toHaveBeenCalledTimes(2));
    expect(screen.queryByTestId('starter-templates')).not.toBeInTheDocument();
  });

  it('previews items on selection and requires explicit confirmation', async () => {
    vi.mocked(projectsApi.starterTemplates).mockResolvedValue(response(ELIGIBLE));
    renderCard();

    expect(await screen.findByTestId('starter-templates')).toBeInTheDocument();
    expect(screen.queryByTestId('starter-preview')).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId('starter-template-tpl-1'));
    expect(screen.getByTestId('starter-preview')).toHaveTextContent('7 个工作流状态');
    expect(screen.getByTestId('starter-template-tpl-1')).toHaveAttribute('aria-checked', 'true');

    await userEvent.click(screen.getByTestId('starter-apply'));
    expect(screen.getByRole('alertdialog')).toHaveTextContent('确认初始化研发流程？');
    expect(projectsApi.applyStarterTemplate).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: '取消' }));
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
    expect(projectsApi.applyStarterTemplate).not.toHaveBeenCalled();
  });

  it('applies once, refreshes eligibility and reports completion', async () => {
    vi.mocked(projectsApi.starterTemplates)
      .mockResolvedValueOnce(response(ELIGIBLE))
      .mockResolvedValueOnce(response({ eligible: false, templates: [] }));
    vi.mocked(projectsApi.applyStarterTemplate).mockResolvedValue(response({ template_id: 'tpl-1', applied: true }));
    renderCard();

    await userEvent.click(await screen.findByTestId('starter-template-tpl-1'));
    await userEvent.click(screen.getByTestId('starter-apply'));
    await userEvent.click(screen.getByRole('button', { name: '确认初始化' }));

    await waitFor(() => expect(projectsApi.applyStarterTemplate).toHaveBeenCalledWith('p-1', { template_id: 'tpl-1' }));
    expect(await screen.findByTestId('starter-result')).toHaveTextContent('研发流程初始化完成');
    expect(screen.queryByTestId('starter-templates')).not.toBeInTheDocument();
    expect(projectsApi.starterTemplates).toHaveBeenCalledTimes(2);
  });

  it('treats a repeated same-template response as idempotent success', async () => {
    vi.mocked(projectsApi.starterTemplates)
      .mockResolvedValueOnce(response(ELIGIBLE))
      .mockResolvedValueOnce(response({ eligible: false, templates: [] }));
    vi.mocked(projectsApi.applyStarterTemplate).mockResolvedValue(response({ template_id: 'tpl-1', applied: false }));
    renderCard();

    await userEvent.click(await screen.findByTestId('starter-template-tpl-1'));
    await userEvent.click(screen.getByTestId('starter-apply'));
    await userEvent.click(screen.getByRole('button', { name: '确认初始化' }));

    expect(await screen.findByTestId('starter-result')).toHaveTextContent('该模板此前已应用，本次未重复写入。');
    expect(screen.queryByTestId('starter-error')).not.toBeInTheDocument();
  });

  it('keeps the selection and preview when the API returns 409 or 403', async () => {
    vi.mocked(projectsApi.starterTemplates).mockResolvedValue(response(ELIGIBLE));
    vi.mocked(projectsApi.applyStarterTemplate)
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: '项目已有数据，不能初始化' } } })
      .mockRejectedValueOnce({ response: { status: 403, data: { detail: '当前角色没有执行该操作的权限' } } });
    renderCard();

    await userEvent.click(await screen.findByTestId('starter-template-tpl-1'));
    await userEvent.click(screen.getByTestId('starter-apply'));
    await userEvent.click(screen.getByRole('button', { name: '确认初始化' }));
    expect(await screen.findByTestId('starter-error')).toHaveTextContent('初始化失败：项目已有数据，不能初始化');
    expect(screen.getByTestId('starter-preview')).toBeInTheDocument();
    expect(screen.getByTestId('starter-template-tpl-1')).toHaveAttribute('aria-checked', 'true');
    expect(screen.queryByTestId('starter-result')).not.toBeInTheDocument();

    await userEvent.click(screen.getByTestId('starter-apply'));
    await userEvent.click(screen.getByRole('button', { name: '确认初始化' }));
    await waitFor(() => expect(screen.getByTestId('starter-error')).toHaveTextContent('初始化失败：当前角色没有执行该操作的权限'));
    expect(screen.getByTestId('starter-preview')).toBeInTheDocument();
  });

  it('prevents duplicate submissions while the apply request is pending', async () => {
    let resolveApply!: (value: unknown) => void;
    const pending = new Promise((resolve) => { resolveApply = resolve; });
    vi.mocked(projectsApi.starterTemplates)
      .mockResolvedValueOnce(response(ELIGIBLE))
      .mockResolvedValueOnce(response({ eligible: false, templates: [] }));
    vi.mocked(projectsApi.applyStarterTemplate).mockReturnValue(pending as never);
    renderCard();

    await userEvent.click(await screen.findByTestId('starter-template-tpl-1'));
    await userEvent.click(screen.getByTestId('starter-apply'));
    const confirm = screen.getByRole('button', { name: '确认初始化' });
    await userEvent.click(confirm);
    await waitFor(() => expect(screen.getByRole('button', { name: '初始化中…' })).toBeDisabled());
    expect(projectsApi.applyStarterTemplate).toHaveBeenCalledTimes(1);

    resolveApply({ data: { template_id: 'tpl-1', applied: true } });
    expect(await screen.findByTestId('starter-result')).toBeInTheDocument();
    expect(projectsApi.applyStarterTemplate).toHaveBeenCalledTimes(1);
  });

  it('refreshes eligibility and hides the entry after external initialization', async () => {
    vi.mocked(projectsApi.starterTemplates)
      .mockResolvedValueOnce(response(ELIGIBLE))
      .mockResolvedValueOnce(response({ eligible: false, templates: [] }));
    renderCard();

    await screen.findByTestId('starter-templates');
    await userEvent.click(screen.getByTestId('starter-refresh'));
    await waitFor(() => expect(screen.queryByTestId('starter-templates')).not.toBeInTheDocument());
  });
});
