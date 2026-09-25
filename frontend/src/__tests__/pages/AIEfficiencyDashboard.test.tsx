/** F05 (R34): AI efficiency dashboard renders real API data only. */

import { render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import AIEfficiencyDashboard from '../../pages/Metrics/AIEfficiencyDashboard';
import { metricsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  metricsApi: {
    aiEfficiency: vi.fn(),
    dora: vi.fn(),
  },
}));

const SUMMARY = {
  autonomy_rate: { metric: 'autonomy_rate', value: 0.75, numerator: 3, denominator: 4 },
  first_pass_rate: { metric: 'first_pass_rate', value: 0.5, numerator: 2, denominator: 4 },
  human_bottleneck_ratio: {
    metric: 'human_bottleneck_ratio',
    value: 0.5,
    waiting_seconds: 5 * 3600,
    total_seconds: 10 * 3600,
    sample_size: 1,
  },
};

function setProject() {
  localStorage.setItem('selectedProjectId', 'p-1');
}

describe('AIEfficiencyDashboard (F05)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setProject();
  });

  it('renders autonomy, first-pass and bottleneck from the real API contract', async () => {
    vi.mocked(metricsApi.aiEfficiency).mockResolvedValue({ data: SUMMARY } as never);
    vi.mocked(metricsApi.dora).mockResolvedValue({
      data: { lead_time_for_changes: { display_value: '2 天' } },
    } as never);

    render(<AIEfficiencyDashboard />);

    await waitFor(() => {
      expect(screen.getByTestId('autonomy-rate')).toHaveTextContent('75.0%');
    });
    expect(screen.getByTestId('first-pass-rate')).toHaveTextContent('50.0%');
    expect(screen.getByTestId('bottleneck-ratio')).toHaveTextContent('50.0%');
    // Breakdown subtext comes from real numerator/denominator.
    expect(screen.getByText(/3 \/ 4 个交付由 Agent 全程完成/)).toBeInTheDocument();
    expect(screen.getByText(/变更前置时间 2 天/)).toBeInTheDocument();
    expect(metricsApi.aiEfficiency).toHaveBeenCalledWith('p-1', 90);
  });

  it('shows an error state with retry when no project is selected', async () => {
    localStorage.removeItem('selectedProjectId');
    render(<AIEfficiencyDashboard />);

    await waitFor(() => {
      expect(screen.getByTestId('ai-efficiency-error')).toBeInTheDocument();
    });
    expect(screen.getByText(/请先在项目页面选择一个项目/)).toBeInTheDocument();
    expect(metricsApi.aiEfficiency).not.toHaveBeenCalled();
  });

  it('shows API failure instead of fabricating numbers', async () => {
    vi.mocked(metricsApi.aiEfficiency).mockRejectedValue(new Error('后端不可用'));
    render(<AIEfficiencyDashboard />);

    await waitFor(() => {
      expect(screen.getByTestId('ai-efficiency-error')).toBeInTheDocument();
    });
    expect(screen.getByText(/后端不可用/)).toBeInTheDocument();
    expect(screen.queryByTestId('autonomy-rate')).not.toBeInTheDocument();
  });

  it('shows an empty-data notice when nothing completed in the window', async () => {
    vi.mocked(metricsApi.aiEfficiency).mockResolvedValue({
      data: {
        autonomy_rate: { metric: 'autonomy_rate', value: 0, numerator: 0, denominator: 0 },
        first_pass_rate: { metric: 'first_pass_rate', value: 0, numerator: 0, denominator: 0 },
        human_bottleneck_ratio: {
          metric: 'human_bottleneck_ratio',
          value: 0,
          waiting_seconds: 0,
          total_seconds: 0,
          sample_size: 0,
        },
      },
    } as never);
    vi.mocked(metricsApi.dora).mockResolvedValue({ data: {} } as never);

    render(<AIEfficiencyDashboard />);
    await waitFor(() => {
      expect(screen.getByText(/暂无已完成事项/)).toBeInTheDocument();
    });
  });
});
