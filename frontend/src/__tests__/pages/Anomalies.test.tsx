import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { anomaliesApi, projectsApi } = vi.hoisted(() => ({
  anomaliesApi: {
    list: vi.fn(),
    acknowledge: vi.fn(),
    dismiss: vi.fn(),
    getThresholds: vi.fn(),
    putThresholds: vi.fn(),
  },
  projectsApi: { list: vi.fn() },
}));

vi.mock('../../api/client', async (original) => ({
  ...(await original()),
  anomaliesApi,
  projectsApi,
}));

import Anomalies from '../../pages/Anomalies';

const response = (data: unknown) => ({ data }) as never;

const DEFAULT_THRESHOLDS = {
  cycle_time_spike: { sigma: 2 },
  throughput_drop: { pct: -30 },
  wip_overload: { over_limit_count: 1 },
  bottleneck_buildup: { max_stuck: 5 },
  defect_spike: { pct: 50 },
};

const ANOMALY = {
  id: 'anom-1',
  project_id: 'proj-1',
  type: 'cycle_time_spike',
  severity: 'high',
  metric_value: 18.5,
  expected_range: { min: 4, max: 12, mean: 8, sigma: 2 },
  evidence: { latest: 18.5, api_key: 'leaked-key-value', sample_count: 6 },
  ai_status: 'unavailable',
  ai_analysis: '',
  dedupe_key: 'cycle_time_spike:2026-12-24',
  detected_at: '2026-12-24T08:00:00Z',
  acknowledged_at: null,
  dismissed_at: null,
};

describe('Anomalies page (E28)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('selectedProjectId', 'proj-1');
    projectsApi.list.mockResolvedValue(response([{ id: 'proj-1', name: '支付重构', key: 'PAY' }]));
    anomaliesApi.list.mockResolvedValue(response([ANOMALY]));
    anomaliesApi.getThresholds.mockResolvedValue(response({
      project_id: 'proj-1',
      thresholds: DEFAULT_THRESHOLDS,
    }));
    anomaliesApi.putThresholds.mockResolvedValue(response({
      project_id: 'proj-1',
      thresholds: DEFAULT_THRESHOLDS,
    }));
  });

  it('renders persisted anomalies, the honest AI empty state and masked evidence', async () => {
    render(<Anomalies />);

    const card = await screen.findByTestId('anomaly-card');
    expect(within(card).getByText('周期时间突增')).toBeInTheDocument();
    expect(screen.getByText('严重度：高')).toBeInTheDocument();
    expect(screen.getByText('AI 分析不可用')).toBeInTheDocument();
    expect(screen.getByTestId('anomaly-ai-empty')).toHaveTextContent('暂无 AI 分析结果');
    expect(screen.getByText('18.50')).toBeInTheDocument();

    // Evidence is rendered through the redaction helper: the api_key value never appears.
    expect(screen.getByText(/证据明细/)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain('leaked-key-value');
    expect(document.body.textContent).toContain('***');
    expect(anomaliesApi.list).toHaveBeenCalledWith('proj-1', { days: 30 });
  });

  it('shows an explicit empty state when no project exists', async () => {
    projectsApi.list.mockResolvedValue(response([]));
    render(<Anomalies />);

    expect(await screen.findByText('没有可查看的项目')).toBeInTheDocument();
    expect(anomaliesApi.list).not.toHaveBeenCalled();
  });

  it('acknowledges an anomaly and updates the card from the API response', async () => {
    anomaliesApi.acknowledge.mockResolvedValue(response({
      ...ANOMALY,
      acknowledged_at: '2026-12-24T09:00:00Z',
    }));
    render(<Anomalies />);
    await screen.findByTestId('anomaly-card');

    await userEvent.click(screen.getByRole('button', { name: '确认' }));

    await waitFor(() => expect(anomaliesApi.acknowledge).toHaveBeenCalledWith('proj-1', 'anom-1'));
    expect(await screen.findByRole('status')).toHaveTextContent('异常已确认');
    expect(screen.getByRole('button', { name: '已确认' })).toBeDisabled();
  });

  it('dismisses an anomaly and surfaces a 403 permission error', async () => {
    anomaliesApi.dismiss.mockRejectedValue({ response: { status: 403, data: { detail: '需要 analytics edit 权限' } } });
    render(<Anomalies />);
    await screen.findByTestId('anomaly-card');

    await userEvent.click(screen.getByRole('button', { name: '忽略' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('忽略异常失败：需要 analytics edit 权限');
    expect(screen.getByRole('button', { name: '忽略' })).toBeEnabled();
  });

  it('shows a load error with retry and then the filtered empty state', async () => {
    anomaliesApi.list
      .mockRejectedValueOnce({ response: { status: 403, data: { detail: '需要 analytics view 权限' } } })
      .mockResolvedValueOnce(response([]));
    render(<Anomalies />);

    expect(await screen.findByRole('alert')).toHaveTextContent('需要 analytics view 权限');
    await userEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('当前筛选条件下没有异常记录')).toBeInTheDocument();
  });

  it('passes the chosen filters to the anomalies API', async () => {
    render(<Anomalies />);
    await screen.findByTestId('anomaly-card');

    await userEvent.selectOptions(screen.getByLabelText('统计窗口'), '90');
    await userEvent.selectOptions(screen.getByLabelText('异常类型'), 'defect_spike');
    await userEvent.click(screen.getByLabelText('包含已忽略'));

    await waitFor(() => expect(anomaliesApi.list).toHaveBeenLastCalledWith('proj-1', {
      days: 90,
      type: 'defect_spike',
      include_dismissed: true,
    }));
  });

  it('saves edited thresholds through putThresholds', async () => {
    render(<Anomalies />);
    const sigmaInput = await screen.findByLabelText('周期时间突增 标准差倍数（sigma）');
    expect(sigmaInput).toHaveValue(2);

    await userEvent.clear(sigmaInput);
    await userEvent.type(sigmaInput, '3');
    await userEvent.click(screen.getByRole('button', { name: '保存阈值' }));

    await waitFor(() => expect(anomaliesApi.putThresholds).toHaveBeenCalledWith('proj-1', {
      thresholds: {
        cycle_time_spike: { sigma: 3 },
        throughput_drop: { pct: -30 },
        wip_overload: { over_limit_count: 1 },
        bottleneck_buildup: { max_stuck: 5 },
        defect_spike: { pct: 50 },
      },
    }));
    expect(await screen.findByRole('status')).toHaveTextContent('异常阈值已保存');
  });

  it('rejects non-numeric thresholds before calling the API', async () => {
    render(<Anomalies />);
    const sigmaInput = await screen.findByLabelText('周期时间突增 标准差倍数（sigma）');
    await userEvent.clear(sigmaInput);
    await userEvent.click(screen.getByRole('button', { name: '保存阈值' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('周期时间突增：标准差倍数（sigma） 必须为有效数字');
    expect(anomaliesApi.putThresholds).not.toHaveBeenCalled();
  });

  it('rejects out-of-range and non-integer thresholds before calling the API', async () => {
    render(<Anomalies />);
    const sigmaInput = await screen.findByLabelText('周期时间突增 标准差倍数（sigma）');
    await userEvent.clear(sigmaInput);
    await userEvent.type(sigmaInput, '0');
    await userEvent.click(screen.getByRole('button', { name: '保存阈值' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('周期时间突增：标准差倍数（sigma） 超出合法范围 (0, 10]');

    await userEvent.clear(sigmaInput);
    await userEvent.type(sigmaInput, '2');
    const stuckInput = screen.getByLabelText('瓶颈堆积 最大停滞事项数');
    await userEvent.clear(stuckInput);
    await userEvent.type(stuckInput, '1.5');
    await userEvent.click(screen.getByRole('button', { name: '保存阈值' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('瓶颈堆积：最大停滞事项数 必须为整数');

    const dropInput = screen.getByLabelText('吞吐量下降 变化百分比（%）');
    await userEvent.clear(stuckInput);
    await userEvent.type(stuckInput, '5');
    await userEvent.clear(dropInput);
    await userEvent.type(dropInput, '5');
    await userEvent.click(screen.getByRole('button', { name: '保存阈值' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('吞吐量下降：变化百分比（%） 超出合法范围 [-100, 0)');
    expect(anomaliesApi.putThresholds).not.toHaveBeenCalled();
  });

  it('accepts the documented boundary values', async () => {
    render(<Anomalies />);
    const sigmaInput = await screen.findByLabelText('周期时间突增 标准差倍数（sigma）');
    await userEvent.clear(sigmaInput);
    await userEvent.type(sigmaInput, '10');
    const dropInput = screen.getByLabelText('吞吐量下降 变化百分比（%）');
    await userEvent.clear(dropInput);
    await userEvent.type(dropInput, '-100');
    const stuckInput = screen.getByLabelText('瓶颈堆积 最大停滞事项数');
    await userEvent.clear(stuckInput);
    await userEvent.type(stuckInput, '0');
    await userEvent.click(screen.getByRole('button', { name: '保存阈值' }));

    await waitFor(() => expect(anomaliesApi.putThresholds).toHaveBeenCalledWith('proj-1', {
      thresholds: {
        cycle_time_spike: { sigma: 10 },
        throughput_drop: { pct: -100 },
        wip_overload: { over_limit_count: 1 },
        bottleneck_buildup: { max_stuck: 0 },
        defect_spike: { pct: 50 },
      },
    }));
  });

  it('surfaces a 422 threshold save error and keeps the edited value', async () => {
    anomaliesApi.putThresholds.mockRejectedValue({ response: { status: 422, data: { detail: '未知的异常类型: foo' } } });
    render(<Anomalies />);
    const sigmaInput = await screen.findByLabelText('周期时间突增 标准差倍数（sigma）');
    await userEvent.clear(sigmaInput);
    await userEvent.type(sigmaInput, '4');
    await userEvent.click(screen.getByRole('button', { name: '保存阈值' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('未知的异常类型: foo');
    expect(screen.getByLabelText('周期时间突增 标准差倍数（sigma）')).toHaveValue(4);
  });
});
