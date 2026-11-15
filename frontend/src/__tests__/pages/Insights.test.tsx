import { render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const { insightsApi } = vi.hoisted(() => ({ insightsApi: { delivery: vi.fn() } }));

vi.mock('../../api/client', async (original) => ({
  ...await original(),
  insightsApi,
}));
import Insights from '../../pages/Insights';

const STATS = {
  backlog_count: 4,
  in_progress_count: 2,
  done_count: 9,
  validation_pending_count: 1,
  validation_failure_count: 0,
  release_risk_count: 3,
};

describe('Insights delivery stats', () => {
  it('shows the API counts and no AI tabs the backend cannot serve', async () => {
    insightsApi.delivery.mockResolvedValue({ data: STATS });

    render(<Insights />);

    expect(await screen.findByText('4')).toBeInTheDocument();
    expect(screen.getByText('9')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '健康评分' })).toBeNull();
    expect(screen.queryByRole('button', { name: '风险扫描' })).toBeNull();
    expect(screen.queryByRole('button', { name: '跨域洞察' })).toBeNull();
    expect(screen.queryByRole('button', { name: '趋势分析' })).toBeNull();
  });

  it('reports the failure instead of inventing numbers', async () => {
    insightsApi.delivery.mockRejectedValue({ response: { status: 403 } });

    render(<Insights />);

    expect(await screen.findByRole('alert')).toHaveTextContent('交付统计加载失败：请求失败（HTTP 403）');
    expect(screen.queryByText('积压事项')).toBeNull();
    for (const fake of ['8', '5', '12', '3', '2']) {
      expect(screen.queryByText(fake)).toBeNull();
    }
  });

  it('keeps the failure visible when the request itself throws', async () => {
    insightsApi.delivery.mockRejectedValue(new Error('网络请求失败'));

    render(<Insights />);

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('交付统计加载失败：网络请求失败');
    });
  });
});
