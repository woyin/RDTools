/** F4: post-adoption quality feedback prompt — useful/not useful, optional
 * reason capped at 200 chars, fixed privacy hint, no duplicate submits. */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import AdoptionFeedbackPrompt from '../../../features/work-item-detail/AdoptionFeedbackPrompt';

describe('AdoptionFeedbackPrompt', () => {
  it('records useful feedback', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<AdoptionFeedbackPrompt onSubmit={onSubmit} />);

    await user.click(screen.getByRole('button', { name: '有用' }));
    await user.type(screen.getByLabelText('反馈原因'), '建议字段准确');
    await user.click(screen.getByRole('button', { name: '提交反馈' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ usefulness: 'useful', reason: '建议字段准确' }));
    expect(await screen.findByRole('status')).toHaveTextContent('已记录反馈');
  });

  it('caps reason at 200 chars', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<AdoptionFeedbackPrompt onSubmit={onSubmit} />);

    const reason = screen.getByLabelText('反馈原因');
    await user.click(reason);
    await user.paste('x'.repeat(250));

    expect((reason as HTMLTextAreaElement).value).toHaveLength(200);
    expect(reason).toHaveAttribute('maxlength', '200');

    await user.click(screen.getByRole('button', { name: '没用' }));
    await user.click(screen.getByRole('button', { name: '提交反馈' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ usefulness: 'not_useful', reason: 'x'.repeat(200) }));
  });

  it('shows privacy hint', () => {
    render(<AdoptionFeedbackPrompt onSubmit={vi.fn()} />);
    expect(screen.getByText('请不要粘贴客户数据、凭据或个人信息。')).toBeInTheDocument();
  });

  it('disables while submitting', async () => {
    let release: () => void = () => {};
    const onSubmit = vi.fn(() => new Promise<void>((resolve) => { release = resolve; }));
    const user = userEvent.setup();
    render(<AdoptionFeedbackPrompt onSubmit={onSubmit} />);

    await user.click(screen.getByRole('button', { name: '有用' }));
    await user.click(screen.getByRole('button', { name: '提交反馈' }));

    await waitFor(() => expect(screen.getByRole('button', { name: '提交反馈' })).toBeDisabled());
    expect(screen.getByRole('button', { name: '有用' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: '提交反馈' }));
    expect(onSubmit).toHaveBeenCalledTimes(1);

    release();
    await waitFor(() => expect(screen.getByRole('status')).toBeInTheDocument());
  });
});
