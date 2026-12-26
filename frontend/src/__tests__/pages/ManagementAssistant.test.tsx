import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ManagementAssistant from '../../components/ManagementAssistant';
import api from '../../api/client';

vi.mock('../../api/client', () => ({
  default: { post: vi.fn() },
}));

const mockedPost = vi.mocked(api.post);

function makeResult(overrides: Record<string, unknown> = {}) {
  return {
    project_id: 'proj-1',
    generated_at: '2026-01-02T03:04:05Z',
    question: '项目健康度与风险如何？',
    intent: 'health',
    answer: '项目健康度：当前有 2 项等待事项，整体风险为 warning。',
    read_only: true,
    auto_actions_executed: false,
    time_window: { days: 30, start: '2025-12-03T03:04:05Z', end: '2026-01-02T03:04:05Z' },
    delivery_forecast: {
      status: 'available',
      basis: '按最近 30 天可见完成吞吐估算',
      window_days: 30,
      visible_items_sample: 12,
      active_items: 5,
      completed_in_window: 6,
      sample_size: 6,
      minimum_done_samples: 5,
      daily_throughput: 0.2,
      estimated_days: 25,
      estimated_completion_date: '2026-01-27',
      limitations: [],
    },
    evidence: [
      {
        source: 'flow_diagnosis',
        metric: 'waiting_items',
        value: 2,
        sample_size: 12,
        threshold: 3,
        observed_at: '2026-01-02T03:04:05Z',
        limitation: '仅统计可见事项',
      },
    ],
    limitations: ['本回答为只读分析，不自动执行任何动作。', 'AI 效能为观察性关联，不代表因果效应。'],
    ...overrides,
  };
}

describe('ManagementAssistant', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders four example questions and empty state', () => {
    render(<ManagementAssistant projectId="proj-1" />);
    expect(screen.getByText('项目健康度与风险如何？')).toBeInTheDocument();
    expect(screen.getByText('项目交付预测如何，多久能完成？')).toBeInTheDocument();
    expect(screen.getByText('当前资源瓶颈和负责人负载怎样？')).toBeInTheDocument();
    expect(screen.getByText('AI 效能和投入产出如何？')).toBeInTheDocument();
    expect(screen.getByTestId('ma-empty')).toBeInTheDocument();
  });

  it('answers locally by default and shows answer, evidence, limitations and forecast', async () => {
    mockedPost.mockResolvedValue({ data: makeResult() } as never);
    const user = userEvent.setup();
    render(<ManagementAssistant projectId="proj-1" />);

    await user.click(screen.getByRole('button', { name: '项目健康度与风险如何？' }));
    await user.click(screen.getByRole('button', { name: /本地回答/ }));

    await waitFor(() => expect(screen.getByTestId('ma-result')).toBeInTheDocument());
    expect(mockedPost).toHaveBeenCalledWith(
      '/ai-governance/projects/proj-1/management-assistant',
      { question: '项目健康度与风险如何？', use_ai: false },
    );
    expect(screen.getByText(/项目健康度：当前有 2 项等待事项/)).toBeInTheDocument();
    expect(within(screen.getByTestId('ma-result')).getByText('本地回答')).toBeInTheDocument();
    expect(screen.getByText('依据')).toBeInTheDocument();
    expect(screen.getByText('waiting_items')).toBeInTheDocument();
    expect(screen.getByText('局限')).toBeInTheDocument();
    expect(screen.getByText('AI 效能为观察性关联，不代表因果效应。')).toBeInTheDocument();
    expect(screen.getByText(/预计约 25 天/)).toBeInTheDocument();
  });

  it('requires explicit confirmation with payload description before sending use_ai true', async () => {
    mockedPost.mockResolvedValue({
      data: makeResult({
        intent: 'delivery',
        answer: '交付预测：预计约 25 天。',
        ai: {
          used: true,
          feature_id: 'management_assistant',
          prompt_version: 'management-assistant.v1',
          model: 'test-model',
          content: 'AI 解读：交付节奏平稳。',
          data_boundary: 'desensitized_aggregates',
        },
      }),
    } as never);
    const user = userEvent.setup();
    render(<ManagementAssistant projectId="proj-1" />);

    await user.click(screen.getByRole('button', { name: '项目交付预测如何，多久能完成？' }));
    await user.click(screen.getByRole('button', { name: /使用 AI 回答/ }));

    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText(/不会发送：事项标题、人员姓名/)).toBeInTheDocument();
    expect(within(dialog).getByText(/你的问题：项目交付预测如何/)).toBeInTheDocument();
    expect(mockedPost).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole('button', { name: '确认发送并获取 AI 回答' }));
    await waitFor(() => expect(screen.getByTestId('ma-result')).toBeInTheDocument());
    expect(mockedPost).toHaveBeenCalledTimes(1);
    expect(mockedPost).toHaveBeenCalledWith(
      '/ai-governance/projects/proj-1/management-assistant',
      { question: '项目交付预测如何，多久能完成？', use_ai: true },
    );
    expect(screen.getByText('AI 辅助回答')).toBeInTheDocument();
    expect(screen.getByText('AI 解读：交付节奏平稳。')).toBeInTheDocument();
  });

  it('does not send when AI confirmation is cancelled', async () => {
    const user = userEvent.setup();
    render(<ManagementAssistant projectId="proj-1" />);
    await user.type(screen.getByLabelText('你的问题'), '当前资源瓶颈和负责人负载怎样？');
    await user.click(screen.getByRole('button', { name: /使用 AI 回答/ }));
    await user.click(screen.getByRole('button', { name: '取消' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockedPost).not.toHaveBeenCalled();
  });

  it('shows validation and API errors', async () => {
    mockedPost.mockRejectedValue({ response: { data: { code: 'AI_BUDGET', message: 'AI 预算不足' } } });
    const user = userEvent.setup();
    render(<ManagementAssistant projectId="proj-1" />);

    await user.click(screen.getByRole('button', { name: /本地回答/ }));
    expect(screen.getByTestId('ma-error')).toHaveTextContent('请输入要咨询的项目管理问题');

    await user.type(screen.getByLabelText('你的问题'), '项目健康度如何？');
    await user.click(screen.getByRole('button', { name: /本地回答/ }));
    await waitFor(() => expect(screen.getByTestId('ma-error')).toHaveTextContent('AI 预算不足（AI_BUDGET）'));
    expect(screen.queryByTestId('ma-result')).not.toBeInTheDocument();
  });

  it('isolates results when project changes and ignores stale responses', async () => {
    let resolveFirst: (value: unknown) => void = () => {};
    mockedPost
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }) as never)
      .mockResolvedValueOnce({ data: makeResult({ project_id: 'proj-2', answer: '第二个项目的回答' }) } as never);
    const user = userEvent.setup();
    const { rerender } = render(<ManagementAssistant projectId="proj-1" />);

    await user.type(screen.getByLabelText('你的问题'), '项目健康度如何？');
    await user.click(screen.getByRole('button', { name: /本地回答/ }));
    expect(mockedPost).toHaveBeenCalledWith(
      '/ai-governance/projects/proj-1/management-assistant',
      expect.objectContaining({ use_ai: false }),
    );

    rerender(<ManagementAssistant projectId="proj-2" />);
    await waitFor(() => expect(screen.getByLabelText('你的问题')).toHaveValue(''));
    expect(screen.getByTestId('ma-empty')).toBeInTheDocument();

    resolveFirst({ data: makeResult({ project_id: 'proj-1', answer: '旧项目的迟到回答' }) });
    await waitFor(() => expect(screen.queryByText('旧项目的迟到回答')).not.toBeInTheDocument());

    await user.type(screen.getByLabelText('你的问题'), '交付预测如何？');
    await user.click(screen.getByRole('button', { name: /本地回答/ }));
    await waitFor(() => expect(screen.getByText('第二个项目的回答')).toBeInTheDocument());
    expect(mockedPost).toHaveBeenLastCalledWith(
      '/ai-governance/projects/proj-2/management-assistant',
      { question: '交付预测如何？', use_ai: false },
    );
  });
});
