import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import PortfolioRisks from '../../components/PortfolioRisks';
import api from '../../api/client';

vi.mock('../../api/client', () => ({
  default: {
    get: vi.fn(),
  },
}));

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

function makeReport(overrides: Record<string, unknown> = {}) {
  return {
    generated_at: '2026-01-02T03:04:05Z',
    window_days: 30,
    projects: [
      {
        project_id: 'p-1',
        name: '可见项目',
        key: 'VIS',
        portfolio_id: null,
        wip_total: 2,
        wip_in_progress: 2,
        wip_over_limit_count: 1,
        active_risk_count: 1,
        high_risk_count: 1,
        gate_blocked_count: 1,
        merged_pr_count: 1,
        pending_review_backlog: 1,
      },
    ],
    teams: [
      {
        team_id: 't-1',
        name: '平台团队',
        key: 'PLAT',
        portfolio_id: null,
        project_ids: ['p-1'],
        wip_total: 1,
        wip_over_limit_count: 0,
        active_risk_count: 1,
        gate_blocked_count: 1,
      },
    ],
    wip_bottlenecks: [
      {
        scope: 'project',
        project_id: 'p-1',
        project_name: '可见项目',
        team_id: null,
        team_name: null,
        status: 'in_progress',
        count: 2,
        wip_limit: 1,
        over_limit: true,
        over_by: 1,
        limit_source: 'kanban',
      },
    ],
    risks: [
      {
        id: 'r-1',
        project_id: 'p-1',
        project_name: '可见项目',
        risk_type: 'schedule',
        severity: 'critical',
        title: '排期风险',
        status: 'active',
        suggested_action: '补充评审人力',
        created_at: '2026-01-01T08:00:00Z',
      },
    ],
    gate_blocks: [
      {
        id: 'g-1',
        project_id: 'p-1',
        project_name: '可见项目',
        work_item_id: 'w-1',
        gate_type: 'dod_gate',
        outcome: 'blocked',
        target_status: 'done',
        missing_clauses: ['independent_code_review'],
        reason: '缺少独立评审',
        created_at: '2026-01-01T09:00:00Z',
      },
    ],
    pilot_benefits: [
      {
        project_id: 'p-1',
        project_name: '可见项目',
        merged_pr_count: 1,
        ai_assisted_pr_count: 1,
        ai_assisted_merged_pr_count: 1,
        pending_review_backlog: 1,
        total_lines_changed: 200,
        total_rework_lines_14d: 50,
        rework_rate_14d_pct: 25,
        review_lead_time_median_hours: 8,
        review_lead_time_p90_hours: 12,
        ai_assisted_adoption_pct: 50,
      },
    ],
    summary: {
      visible_project_count: 1,
      visible_team_count: 1,
      wip_total: 2,
      wip_over_limit_count: 1,
      wip_bottleneck_count: 1,
      active_risk_count: 1,
      critical_risk_count: 1,
      high_risk_count: 1,
      gate_blocked_count: 1,
      dod_blocked_count: 1,
      spec_gate_blocked_count: 0,
      gate_waived_count: 0,
      merged_pr_count: 1,
      ai_assisted_pr_count: 1,
      ai_assisted_merged_pr_count: 1,
      pending_review_backlog: 1,
      total_lines_changed: 200,
      total_rework_lines_14d: 50,
      rework_rate_14d_pct: 25,
      review_lead_time_median_hours: 8,
      review_lead_time_p90_hours: 12,
    },
    ...overrides,
  };
}

describe('PortfolioRisks', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders real cross-project team, bottleneck, risk, gate and pilot data', async () => {
    vi.mocked(api.get).mockResolvedValue({ data: makeReport() } as never);
    render(<PortfolioRisks />);

    await waitFor(() => {
      expect(screen.getByTestId('summary-visible')).toHaveTextContent('1 项目 / 1 团队');
    });
    expect(api.get).toHaveBeenCalledWith('/ai-governance/portfolio-risks', {
      params: { days: 30, limit: 100 },
      signal: expect.any(AbortSignal),
    });
    expect(screen.getByTestId('teams-section')).toHaveTextContent('平台团队');
    expect(screen.getByTestId('teams-section')).toHaveTextContent('可见项目');
    expect(screen.getByTestId('bottleneck-row')).toHaveTextContent('超限 +1');
    expect(screen.getByTestId('bottleneck-row')).toHaveTextContent('看板列限制');
    expect(screen.getByTestId('risk-row')).toHaveTextContent('排期风险');
    expect(screen.getByTestId('risk-row')).toHaveTextContent('严重');
    expect(screen.getByTestId('gate-row')).toHaveTextContent('DoD 门禁');
    expect(screen.getByTestId('gate-row')).toHaveTextContent('independent_code_review');
    expect(screen.getByTestId('pilot-row')).toHaveTextContent('25%');
    expect(screen.getByTestId('pilot-row')).toHaveTextContent('50%');
    expect(screen.getByTestId('summary-lead')).toHaveTextContent('8 小时 / 12 小时');

    fireEvent.click(screen.getByRole('button', { name: /刷新/ }));
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
  });

  it('shows a clear empty state when no projects or teams are visible', async () => {
    vi.mocked(api.get).mockResolvedValue({
      data: makeReport({
        projects: [],
        teams: [],
        wip_bottlenecks: [],
        risks: [],
        gate_blocks: [],
        pilot_benefits: [],
        summary: {
          ...makeReport().summary,
          visible_project_count: 0,
          visible_team_count: 0,
          wip_total: 0,
          wip_over_limit_count: 0,
          wip_bottleneck_count: 0,
          active_risk_count: 0,
          critical_risk_count: 0,
          high_risk_count: 0,
          gate_blocked_count: 0,
          dod_blocked_count: 0,
          spec_gate_blocked_count: 0,
          gate_waived_count: 0,
          merged_pr_count: 0,
          ai_assisted_pr_count: 0,
          ai_assisted_merged_pr_count: 0,
          pending_review_backlog: 0,
          total_lines_changed: 0,
          total_rework_lines_14d: 0,
          rework_rate_14d_pct: 0,
          review_lead_time_median_hours: 0,
          review_lead_time_p90_hours: 0,
        },
      }),
    } as never);
    render(<PortfolioRisks />);

    await waitFor(() => {
      expect(screen.getByTestId('portfolio-risks-empty')).toBeInTheDocument();
    });
    expect(screen.getByText(/暂无可查看的项目或团队/)).toBeInTheDocument();
    expect(screen.queryByTestId('summary-visible')).not.toBeInTheDocument();
  });

  it('shows API failure instead of fabricated metrics and retries', async () => {
    vi.mocked(api.get)
      .mockRejectedValueOnce(new Error('后端不可用'))
      .mockResolvedValueOnce({ data: makeReport() } as never);
    render(<PortfolioRisks />);

    await waitFor(() => {
      expect(screen.getByTestId('portfolio-risks-error')).toHaveTextContent('后端不可用');
    });
    expect(screen.queryByTestId('summary-visible')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    await waitFor(() => {
      expect(screen.getByTestId('summary-visible')).toHaveTextContent('1 项目 / 1 团队');
    });
  });

  it('isolates stale responses when switching the window', async () => {
    const first = deferred<{ data: ReturnType<typeof makeReport> }>();
    const second = deferred<{ data: ReturnType<typeof makeReport> }>();
    vi.mocked(api.get)
      .mockImplementationOnce(() => first.promise as never)
      .mockImplementationOnce(() => second.promise as never);

    render(<PortfolioRisks />);
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText('统计窗口'), { target: { value: '90' } });
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
    expect(api.get).toHaveBeenLastCalledWith('/ai-governance/portfolio-risks', {
      params: { days: 90, limit: 100 },
      signal: expect.any(AbortSignal),
    });

    await act(async () => {
      second.resolve({
        data: makeReport({
          window_days: 90,
          projects: [{ ...makeReport().projects[0], project_id: 'p-2', name: '新窗口项目' }],
          teams: [{ ...makeReport().teams[0], project_ids: ['p-2'] }],
        }),
      });
    });
    await waitFor(() => expect(screen.getByTestId('projects-section')).toHaveTextContent('新窗口项目'));

    await act(async () => {
      first.resolve({
        data: makeReport({
          projects: [{ ...makeReport().projects[0], project_id: 'p-old', name: '旧窗口项目' }],
        }),
      });
    });
    expect(screen.queryByText('旧窗口项目')).not.toBeInTheDocument();
    expect(screen.getByTestId('projects-section')).toHaveTextContent('新窗口项目');
  });

  it('renders a dash instead of false precision when a ratio has no sample', async () => {
    const report = makeReport();
    report.pilot_benefits[0] = {
      ...report.pilot_benefits[0],
      merged_pr_count: 0,
      ai_assisted_pr_count: 0,
      ai_assisted_merged_pr_count: 0,
      pending_review_backlog: 0,
      total_lines_changed: 0,
      total_rework_lines_14d: 0,
      rework_rate_14d_pct: 0,
      review_lead_time_median_hours: 0,
      review_lead_time_p90_hours: 0,
      ai_assisted_adoption_pct: 0,
    };
    report.summary = {
      ...report.summary,
      merged_pr_count: 0,
      ai_assisted_pr_count: 0,
      ai_assisted_merged_pr_count: 0,
      pending_review_backlog: 0,
      total_lines_changed: 0,
      total_rework_lines_14d: 0,
      rework_rate_14d_pct: 0,
      review_lead_time_median_hours: 0,
      review_lead_time_p90_hours: 0,
    };
    vi.mocked(api.get).mockResolvedValue({ data: report } as never);
    render(<PortfolioRisks />);

    await waitFor(() => expect(screen.getByTestId('summary-rework')).toBeInTheDocument());
    expect(screen.getByTestId('summary-rework')).toHaveTextContent('—');
    expect(screen.getByTestId('summary-lead')).toHaveTextContent('—');
    const pilotRow = screen.getByTestId('pilot-row');
    expect(pilotRow).toHaveTextContent('—');
    expect(pilotRow).not.toHaveTextContent('0%');
  });
});
