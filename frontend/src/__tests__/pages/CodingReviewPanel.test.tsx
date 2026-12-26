import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import CodingReviewPanel from '../../components/CodingReviewPanel';

const { apiPost } = vi.hoisted(() => ({ apiPost: vi.fn() }));

vi.mock('../../api/client', () => ({
  default: { post: apiPost },
}));

const RESULT = {
  work_item_id: 'item-1',
  project_id: 'p-1',
  generated_at: '2026-01-01T00:00:00Z',
  advisory_only: true,
  dod_written: false,
  diff_sha256: 'abc123def456',
  redacted: true,
  context_truncated: false,
  context_redacted: true,
  summary: '整体实现覆盖主要验收条件，存在一处硬编码风险',
  requirement_coverage: [
    { requirement: '返回结构化评审', status: 'partial', evidence: '仅实现部分字段', notes: '缺少测试' },
  ],
  code_risks: [
    { severity: 'high', title: '硬编码密码', description: '代码包含敏感凭据', file: 'x.go', recommendation: '改为环境变量' },
  ],
  test_gaps: [
    { severity: 'medium', title: '缺少登录测试', description: '未覆盖失败路径', suggested_test: 'TestLoginFails' },
  ],
};

describe('CodingReviewPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('does not call the API on render or without explicit confirmation', async () => {
    const user = userEvent.setup();
    render(<CodingReviewPanel workItemId="item-1" />);

    expect(apiPost).not.toHaveBeenCalled();
    expect(screen.getByTestId('coding-review-submit')).toBeDisabled();
    expect(screen.getByText(/关联 Wiki 和交付证据.*移除密钥/)).toBeInTheDocument();
    expect(screen.getByText(/不能保证完全清除/)).toBeInTheDocument();

    fireEvent.change(screen.getByTestId('coding-review-diff'), { target: { value: '+func login() {}' } });
    expect(screen.getByTestId('coding-review-submit')).toBeDisabled();
    expect(apiPost).not.toHaveBeenCalled();

    await user.click(screen.getByTestId('coding-review-confirm'));
    expect(screen.getByTestId('coding-review-submit')).toBeEnabled();
    expect(apiPost).not.toHaveBeenCalled();
  });

  it('posts diff only after confirmation and renders all structured sections', async () => {
    apiPost.mockResolvedValue({ data: RESULT });
    const user = userEvent.setup();
    render(<CodingReviewPanel workItemId="item-1" />);

    fireEvent.change(screen.getByTestId('coding-review-diff'), { target: { value: '+func login() {}' } });
    await user.click(screen.getByTestId('coding-review-confirm'));
    await user.click(screen.getByTestId('coding-review-submit'));

    await waitFor(() => expect(apiPost).toHaveBeenCalledWith(
      '/ai-governance/work-items/item-1/coding-review',
      { diff: '+func login() {}' },
    ));
    expect(apiPost).toHaveBeenCalledTimes(1);

    expect(await screen.findByTestId('coding-review-result')).toBeInTheDocument();
    expect(screen.getByTestId('coding-review-advisory')).toHaveTextContent('仅供参考');
    expect(screen.getByTestId('coding-review-advisory')).toHaveTextContent('不会写入 DoD');
    expect(screen.getByTestId('coding-review-redaction')).toHaveTextContent('已脱敏');
    expect(screen.getByTestId('coding-review-redaction')).toHaveTextContent('事项上下文已脱敏');
    expect(screen.getByTestId('coding-review-summary')).toHaveTextContent('整体实现覆盖主要验收条件');
    expect(screen.getByTestId('coding-review-coverage')).toHaveTextContent('返回结构化评审');
    expect(screen.getByTestId('coding-review-coverage')).toHaveTextContent('部分覆盖');
    expect(screen.getByTestId('coding-review-risks')).toHaveTextContent('硬编码密码');
    expect(screen.getByTestId('coding-review-risks')).toHaveTextContent('改为环境变量');
    expect(screen.getByTestId('coding-review-gaps')).toHaveTextContent('缺少登录测试');
    expect(screen.getByTestId('coding-review-gaps')).toHaveTextContent('TestLoginFails');
    expect(document.body.textContent).not.toContain('{"work_item_id"');
    expect(screen.queryByText(/写入 DoD 检查/)).not.toBeInTheDocument();
  });

  it('shows empty section states and unredacted notice', async () => {
    apiPost.mockResolvedValue({
      data: { ...RESULT, redacted: false, context_redacted: false, requirement_coverage: [], code_risks: [], test_gaps: [] },
    });
    const user = userEvent.setup();
    render(<CodingReviewPanel workItemId="item-1" />);

    fireEvent.change(screen.getByTestId('coding-review-diff'), { target: { value: '+x' } });
    await user.click(screen.getByTestId('coding-review-confirm'));
    await user.click(screen.getByTestId('coding-review-submit'));

    expect(await screen.findByTestId('coding-review-result')).toBeInTheDocument();
    expect(screen.getByTestId('coding-review-redaction')).toHaveTextContent('未检测到需脱敏内容');
    expect(screen.getByText('模型未返回需求覆盖条目')).toBeInTheDocument();
    expect(screen.getByText('模型未发现代码风险')).toBeInTheDocument();
    expect(screen.getByText('模型未发现测试缺口')).toBeInTheDocument();
  });

  it('shows API errors and allows retry', async () => {
    apiPost.mockRejectedValueOnce({
      response: { data: { code: 'ai_budget_exceeded', message: '月度 AI 预算已用尽' } },
    });
    const user = userEvent.setup();
    render(<CodingReviewPanel workItemId="item-1" />);

    fireEvent.change(screen.getByTestId('coding-review-diff'), { target: { value: '+x' } });
    await user.click(screen.getByTestId('coding-review-confirm'));
    await user.click(screen.getByTestId('coding-review-submit'));

    expect(await screen.findByTestId('coding-review-error')).toHaveTextContent('月度 AI 预算已用尽（ai_budget_exceeded）');
    expect(screen.getByTestId('coding-review-submit')).toBeEnabled();

    apiPost.mockResolvedValueOnce({ data: RESULT });
    await user.click(screen.getByTestId('coding-review-submit'));
    expect(await screen.findByTestId('coding-review-result')).toBeInTheDocument();
    expect(screen.queryByTestId('coding-review-error')).not.toBeInTheDocument();
  });

  it('validates empty and oversized diff without sending', async () => {
    const user = userEvent.setup();
    render(<CodingReviewPanel workItemId="item-1" />);

    const textarea = screen.getByTestId('coding-review-diff');
    await user.click(screen.getByTestId('coding-review-confirm'));
    await user.click(screen.getByTestId('coding-review-submit'));
    expect(apiPost).not.toHaveBeenCalled();
    expect(screen.getByText('请先粘贴 diff')).toBeInTheDocument();

    await user.clear(textarea);
    await user.click(textarea);
    await user.paste('a'.repeat(32001));
    expect(screen.getByTestId('coding-review-submit')).toBeDisabled();
    expect(screen.getByText(/超过最大长度限制/)).toBeInTheDocument();
    expect(apiPost).not.toHaveBeenCalled();
  });

  it('resets confirmation when diff changes', async () => {
    const user = userEvent.setup();
    render(<CodingReviewPanel workItemId="item-1" />);
    const textarea = screen.getByTestId('coding-review-diff');
    fireEvent.change(textarea, { target: { value: '+x' } });
    await user.click(screen.getByTestId('coding-review-confirm'));
    expect(screen.getByTestId('coding-review-confirm')).toBeChecked();
    fireEvent.change(textarea, { target: { value: '+xy' } });
    expect(screen.getByTestId('coding-review-confirm')).not.toBeChecked();
    expect(screen.getByTestId('coding-review-submit')).toBeDisabled();
  });

  it('isolates state on item switch and ignores stale responses', async () => {
    let resolveOld: (value: unknown) => void = () => undefined;
    const oldPromise = new Promise((resolve) => { resolveOld = resolve; });
    apiPost.mockImplementation((url: string) => {
      if (url.includes('/item-1/')) return oldPromise;
      if (url.includes('/item-2/')) return Promise.resolve({ data: { ...RESULT, work_item_id: 'item-2', summary: '新事项评审结果' } });
      return Promise.reject(new Error('unexpected url'));
    });
    const user = userEvent.setup();
    const { rerender } = render(<CodingReviewPanel workItemId="item-1" />);

    fireEvent.change(screen.getByTestId('coding-review-diff'), { target: { value: '+old' } });
    await user.click(screen.getByTestId('coding-review-confirm'));
    await user.click(screen.getByTestId('coding-review-submit'));
    expect(screen.getByTestId('coding-review-loading')).toBeInTheDocument();

    rerender(<CodingReviewPanel workItemId="item-2" />);
    expect(screen.getByTestId('coding-review-diff')).toHaveValue('');
    expect(screen.getByTestId('coding-review-confirm')).not.toBeChecked();
    expect(screen.queryByTestId('coding-review-loading')).not.toBeInTheDocument();
    expect(screen.getByText(/尚未发起评审/)).toBeInTheDocument();

    await act(async () => {
      resolveOld({ data: { ...RESULT, summary: '旧事项评审结果' } });
      await Promise.resolve();
    });
    expect(screen.queryByText('旧事项评审结果')).not.toBeInTheDocument();
    expect(screen.getByText(/尚未发起评审/)).toBeInTheDocument();

    fireEvent.change(screen.getByTestId('coding-review-diff'), { target: { value: '+new' } });
    await user.click(screen.getByTestId('coding-review-confirm'));
    await user.click(screen.getByTestId('coding-review-submit'));

    expect(await screen.findByText('新事项评审结果')).toBeInTheDocument();
    expect(apiPost).toHaveBeenLastCalledWith(
      '/ai-governance/work-items/item-2/coding-review',
      { diff: '+new' },
    );
  });
});
