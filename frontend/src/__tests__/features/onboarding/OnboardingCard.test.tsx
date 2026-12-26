import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import OnboardingCard from '../../../features/onboarding/OnboardingCard';
import { workspaceApi } from '../../../api/client';

vi.mock('../../../api/client', () => ({
  workspaceApi: { onboarding: vi.fn(), updateOnboarding: vi.fn() },
}));

const response = (data: unknown) => ({ data }) as never;

const STEPS = [
  { key: 'project', done: false },
  { key: 'members', done: false },
  { key: 'work_items', done: false },
];

function renderCard() {
  return render(<MemoryRouter><OnboardingCard /></MemoryRouter>);
}

describe('OnboardingCard (UX01)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders three actionable steps with real done state and links', async () => {
    vi.mocked(workspaceApi.onboarding).mockResolvedValue(response({
      visible: true,
      steps: [
        { key: 'project', done: true },
        { key: 'members', done: false },
        { key: 'work_items', done: false },
      ],
    }));
    renderCard();

    expect(await screen.findByTestId('workspace-onboarding')).toBeInTheDocument();
    expect(screen.getByTestId('onboarding-step-done-project')).toHaveTextContent('已完成');
    expect(screen.getByTestId('onboarding-step-link-project').getAttribute('href')).toBe('/projects');
    expect(screen.getByTestId('onboarding-step-link-members').getAttribute('href')).toBe('/team');
    expect(screen.getByTestId('onboarding-step-link-work_items').getAttribute('href')).toBe('/work-items');
    expect(screen.getByTestId('onboarding-step-link-project')).toHaveTextContent('查看');
    expect(screen.getByTestId('onboarding-step-link-members')).toHaveTextContent('添加成员');
    expect(screen.getByTestId('onboarding-step-link-work_items')).toHaveTextContent('创建事项');
    expect(screen.getByText(/已完成 1\/3/)).toBeInTheDocument();
  });

  it('skips with PUT {visible:false} and reopens with PUT {visible:true}', async () => {
    vi.mocked(workspaceApi.onboarding).mockResolvedValue(response({ visible: true, steps: STEPS }));
    vi.mocked(workspaceApi.updateOnboarding)
      .mockResolvedValueOnce(response({ visible: false, steps: STEPS }))
      .mockResolvedValueOnce(response({ visible: true, steps: STEPS }));
    renderCard();

    await userEvent.click(await screen.findByTestId('onboarding-skip'));
    await waitFor(() => expect(workspaceApi.updateOnboarding).toHaveBeenCalledWith({ visible: false }));
    expect(await screen.findByTestId('onboarding-reopen')).toHaveTextContent('使用引导');
    expect(screen.queryByTestId('workspace-onboarding')).not.toBeInTheDocument();

    await userEvent.click(screen.getByTestId('onboarding-reopen'));
    await waitFor(() => expect(workspaceApi.updateOnboarding).toHaveBeenLastCalledWith({ visible: true }));
    expect(await screen.findByTestId('workspace-onboarding')).toBeInTheDocument();
  });

  it('keeps the card hidden for completed or dismissed users and offers reopen', async () => {
    vi.mocked(workspaceApi.onboarding).mockResolvedValue(response({ visible: false, steps: STEPS }));
    renderCard();

    expect(await screen.findByTestId('onboarding-reopen')).toBeInTheDocument();
    expect(screen.queryByTestId('workspace-onboarding')).not.toBeInTheDocument();
  });

  it('renders nothing when onboarding loading fails without blocking the page', async () => {
    vi.mocked(workspaceApi.onboarding).mockRejectedValue(new Error('offline'));
    renderCard();

    await waitFor(() => expect(workspaceApi.onboarding).toHaveBeenCalled());
    expect(screen.queryByTestId('workspace-onboarding')).not.toBeInTheDocument();
    expect(screen.queryByTestId('onboarding-reopen')).not.toBeInTheDocument();
  });

  it('shows a save error and keeps the card when skipping fails', async () => {
    vi.mocked(workspaceApi.onboarding).mockResolvedValue(response({ visible: true, steps: STEPS }));
    vi.mocked(workspaceApi.updateOnboarding).mockRejectedValue({
      response: { status: 500, data: { detail: '保存暂时不可用' } },
    });
    renderCard();

    await userEvent.click(await screen.findByTestId('onboarding-skip'));
    expect(await screen.findByTestId('onboarding-error')).toHaveTextContent('引导状态保存失败：保存暂时不可用');
    expect(screen.getByTestId('workspace-onboarding')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId('onboarding-skip')).toBeEnabled());
  });
});
