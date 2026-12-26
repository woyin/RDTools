import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import KnowledgeCapture from '../../components/KnowledgeCapture';

const { apiPost } = vi.hoisted(() => ({ apiPost: vi.fn() }));

vi.mock('../../api/client', () => ({
  default: { post: apiPost },
}));

const ITEM = '11111111-1111-4111-8111-111111111111';
const PROJECT = '22222222-2222-4222-8222-222222222222';
const OTHER_PROJECT = '33333333-3333-4333-8333-333333333333';

function makePreview(overrides: Record<string, unknown> = {}) {
  return {
    project_id: PROJECT,
    work_item_id: ITEM,
    source_revision: 4,
    generated_at: '2026-01-01T00:00:00Z',
    mode: 'rules',
    requires_model: false,
    requires_confirmation: true,
    persisted: false,
    redacted: false,
    truncated: false,
    missing: ['acceptance'],
    missing_notes: ['缺少验收标准，请在发布前人工核对'],
    sources: [
      { type: 'work_item', id: ITEM, work_item_id: ITEM, project_id: PROJECT, title: '登录审计改造' },
      { type: 'pull_request', id: 'pr-1', title: 'PR #12 增加审计日志', url: 'https://example.com/pr/12' },
    ],
    drafts: [
      {
        key: `${ITEM}:4`,
        draft_key: `${ITEM}:4`,
        work_item_id: ITEM,
        source_revision: 4,
        title: '事项经验：登录审计改造',
        category: 'domain_rule',
        content: '背景：登录流程缺少审计日志。\n结论：记录登录成功与失败事件。',
        source_url: 'https://example.com/pr/12',
        sources: [
          { type: 'work_item', id: ITEM, work_item_id: ITEM, project_id: PROJECT, title: '登录审计改造' },
          { type: 'pull_request', id: 'pr-1', title: 'PR #12 增加审计日志', url: 'https://example.com/pr/12' },
        ],
        missing: ['acceptance'],
        editable: true,
        redacted: false,
        truncated: false,
      },
    ],
    ...overrides,
  };
}

function renderComponent(workItemId = ITEM, projectId = PROJECT) {
  return render(<KnowledgeCapture workItemId={workItemId} projectId={projectId} />);
}

async function generateAndVerify() {
  const user = userEvent.setup();
  renderComponent();
  await user.click(screen.getByRole('button', { name: '生成知识草稿' }));
  await screen.findByDisplayValue('事项经验：登录审计改造');
  await user.click(screen.getByRole('checkbox', { name: '我已核对本草稿的来源与内容' }));
  await user.click(screen.getByRole('checkbox', { name: /确认发布到项目共享上下文/ }));
  return user;
}

describe('KnowledgeCapture', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('starts empty and generates an on-demand preview with sources and missing notes', async () => {
    apiPost.mockResolvedValue({ data: makePreview() });
    const user = userEvent.setup();
    renderComponent();

    expect(screen.getByText('尚未生成知识草稿。生成操作不会写入共享上下文。')).toBeInTheDocument();
    expect(apiPost).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: '生成知识草稿' }));

    expect(await screen.findByDisplayValue('事项经验：登录审计改造')).toBeInTheDocument();
    expect(apiPost).toHaveBeenCalledWith(
      `/ai-governance/projects/${PROJECT}/knowledge/preview`,
      { work_item_id: ITEM },
    );
    expect(screen.getByText('来源核对（共 2 条）')).toBeInTheDocument();
    expect(screen.getByText('登录审计改造')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '查看来源' })).toHaveAttribute('href', 'https://example.com/pr/12');
    expect(screen.getByText('缺少验收标准，请在发布前人工核对')).toBeInTheDocument();
    expect(screen.getByText(/规则提取（未调用模型）/)).toBeInTheDocument();
  });

  it('requires source verification and explicit confirmation, publishes edits once, and blocks repeats', async () => {
    apiPost.mockResolvedValueOnce({ data: makePreview() }).mockResolvedValueOnce({
      data: {
        project_id: PROJECT,
        work_item_id: ITEM,
        source_revision: 4,
        count: 1,
        published: [{ id: 'ctx-1', title: '登录审计经验', category: 'domain_rule', version: 1 }],
      },
    });
    const user = userEvent.setup();
    renderComponent();

    await user.click(screen.getByRole('button', { name: '生成知识草稿' }));
    await screen.findByDisplayValue('事项经验：登录审计改造');

    const publishButton = screen.getByRole('button', { name: '确认发布' });
    expect(publishButton).toBeDisabled();

    await user.click(screen.getByRole('checkbox', { name: '我已核对本草稿的来源与内容' }));
    await user.click(screen.getByRole('checkbox', { name: /确认发布到项目共享上下文/ }));

    const titleInput = screen.getByLabelText('知识标题');
    await user.clear(titleInput);
    await user.type(titleInput, '登录审计经验');
    const contentInput = screen.getByLabelText('知识内容');
    await user.clear(contentInput);
    await user.type(contentInput, '人工修订后的知识内容');

    expect(publishButton).toBeEnabled();
    await user.click(publishButton);

    await waitFor(() => {
      expect(screen.getByText('已发布 1 条知识到项目共享上下文。')).toBeInTheDocument();
    });
    expect(apiPost).toHaveBeenLastCalledWith(
      `/ai-governance/projects/${PROJECT}/knowledge/publish`,
      {
        work_item_id: ITEM,
        confirm: true,
        expected_revision: 4,
        drafts: [
          {
            work_item_id: ITEM,
            title: '登录审计经验',
            category: 'domain_rule',
            content: '人工修订后的知识内容',
            source_url: 'https://example.com/pr/12',
            source_revision: 4,
            sources: [
              { type: 'work_item', id: ITEM, work_item_id: ITEM, project_id: PROJECT, title: '登录审计改造' },
              { type: 'pull_request', id: 'pr-1', title: 'PR #12 增加审计日志', url: 'https://example.com/pr/12' },
            ],
          },
        ],
      },
    );
    expect(screen.getByRole('button', { name: '确认发布' })).toBeDisabled();
    expect(apiPost).toHaveBeenCalledTimes(2);
  });

  it('handles stale source revisions and allows regenerating the draft', async () => {
    apiPost
      .mockResolvedValueOnce({ data: makePreview() })
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: '源事项版本已过期，请重新预览后再发布' } } })
      .mockResolvedValueOnce({ data: makePreview({ source_revision: 5, drafts: [{ ...makePreview().drafts[0], source_revision: 5, key: `${ITEM}:5` }] }) });
    const user = await generateAndVerify();

    await user.click(screen.getByRole('button', { name: '确认发布' }));

    expect(await screen.findByText('源事项版本已过期，请重新生成草稿后再发布。')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '确认发布' })).toBeDisabled();
    expect(screen.getByText('源事项已变更，请点击“重新生成草稿”获取最新版本。')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重新生成草稿' }));
    expect(await screen.findByText('源事项版本：5')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: '我已核对本草稿的来源与内容' })).not.toBeChecked();
  });

  it('surfaces duplicate publication conflicts without allowing resubmission', async () => {
    apiPost
      .mockResolvedValueOnce({ data: makePreview() })
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: '相同知识条目已发布' } } });
    const user = await generateAndVerify();

    await user.click(screen.getByRole('button', { name: '确认发布' }));

    expect(await screen.findByText('相同知识条目已发布')).toBeInTheDocument();
    expect(screen.getByText('相同知识条目已存在，已阻止重复发布。')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '确认发布' })).toBeDisabled();
  });

  it('resets state on project switch and ignores late responses from the previous project', async () => {
    let resolveOld: (value: unknown) => void = () => {};
    const oldPromise = new Promise((resolve) => { resolveOld = resolve; });
    apiPost
      .mockReturnValueOnce(oldPromise)
      .mockResolvedValueOnce({ data: makePreview({ project_id: OTHER_PROJECT, drafts: [{ ...makePreview().drafts[0], title: '另一项目的知识草稿' }] }) });
    const user = userEvent.setup();
    const { rerender } = renderComponent();

    await user.click(screen.getByRole('button', { name: '生成知识草稿' }));
    expect(screen.getByText('正在生成知识草稿…')).toBeInTheDocument();

    rerender(<KnowledgeCapture workItemId="item-b" projectId={OTHER_PROJECT} />);
    expect(screen.getByText('尚未生成知识草稿。生成操作不会写入共享上下文。')).toBeInTheDocument();

    resolveOld({ data: makePreview() });
    await waitFor(() => {
      expect(screen.queryByDisplayValue('事项经验：登录审计改造')).not.toBeInTheDocument();
    });
    expect(screen.getByText('尚未生成知识草稿。生成操作不会写入共享上下文。')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '生成知识草稿' }));
    expect(await screen.findByDisplayValue('另一项目的知识草稿')).toBeInTheDocument();
    expect(apiPost).toHaveBeenLastCalledWith(
      `/ai-governance/projects/${OTHER_PROJECT}/knowledge/preview`,
      { work_item_id: 'item-b' },
    );
  });

  it('shows preview errors and retries successfully', async () => {
    apiPost
      .mockRejectedValueOnce({ response: { status: 500, data: { detail: '生成服务暂不可用' } } })
      .mockResolvedValueOnce({ data: makePreview() });
    const user = userEvent.setup();
    renderComponent();

    await user.click(screen.getByRole('button', { name: '生成知识草稿' }));
    expect(await screen.findByText('生成服务暂不可用')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByDisplayValue('事项经验：登录审计改造')).toBeInTheDocument();
  });
});
