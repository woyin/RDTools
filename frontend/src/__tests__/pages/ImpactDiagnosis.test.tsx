import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ImpactDiagnosis from '../../components/ImpactDiagnosis';
import api from '../../api/client';

vi.mock('../../api/client', () => ({
  default: { get: vi.fn() },
}));

const mockedGet = vi.mocked(api.get);

function impactReport(overrides: Record<string, unknown> = {}) {
  const cohort = (name: string, extra: Record<string, unknown> = {}) => ({
    cohort: name,
    pr_sample_size: 4,
    merged_pr_sample_size: 3,
    cycle_time_hours: { median: 10, p90: 20, sample_size: 3 },
    rework_rate_pct: 12.5,
    rework_numerator: 25,
    rework_denominator: 200,
    quality_clean_pr_rate_pct: 66.67,
    quality_clean_pr_count: 2,
    quality_denominator: 3,
    work_item_sample_size: 5,
    work_item_done_sample_size: 3,
    work_item_cycle_time_hours: { median: 30, p90: 50, sample_size: 3 },
    ai_cost_usd: 1.234567,
    ai_cost_sample_count: 2,
    ai_cost_missing_count: 0,
    ...extra,
  });
  return {
    project_id: 'proj-1',
    window_days: 30,
    generated_at: '2026-01-02T03:04:05Z',
    evidence_type: 'observational',
    causal_claim_allowed: false,
    methodology: {
      sample_classification: { pr_cohort: '按 ai_assisted 标记归类' },
      denominators: {
        rework_rate_pct: 'sum(rework_lines_14d) / sum(lines_changed)',
        cycle_time_hours: '已合并 PR 的 merged_at - opened_at',
      },
      missing_data: '无分母或不完整成本返回 null，不记为 0',
      caveat: '观察性关联，不是因果估计',
    },
    cohorts: {
      ai_assisted: cohort('ai_assisted', {
        rework_rate_pct: null,
        rework_numerator: 0,
        rework_denominator: 0,
        ai_cost_usd: null,
        ai_cost_sample_count: 2,
        ai_cost_missing_count: 2,
      }),
      non_ai: cohort('non_ai'),
    },
    comparison: {
      cycle_time_median_hours_delta: -5.5,
      rework_rate_pct_delta: null,
      quality_clean_pr_rate_pct_delta: 0,
      work_item_cycle_median_hours_delta: 2,
      ai_cost_usd_delta: null,
      interpretation: 'observational_association_not_causation',
    },
    unattributed_ai_cost_usd: null,
    unattributed_ai_cost_sample_count: 1,
    unattributed_ai_cost_missing_count: 1,
    ...overrides,
  };
}

function flowResult(overrides: Record<string, unknown> = {}) {
  return {
    project_id: 'proj-1',
    generated_at: '2026-01-02T03:04:05Z',
    limits: { max_work_items: 500, max_history_events: 2000, max_items_per_diagnosis: 20 },
    thresholds: { waiting_warn_days: 3, waiting_crit_days: 7 },
    summary: {
      active_work_items: 12,
      waiting_items: 2,
      backlog_items: 1,
      repeated_transition_items: 1,
      abnormal_rework_items: 0,
      severity: 'warning',
    },
    diagnoses: [
      {
        kind: 'waiting',
        title: '长时间等待',
        severity: 'critical',
        count: 1,
        threshold: { waiting_crit_days: 7 },
        truncated: false,
        recommendation: '推动负责人尽快流转',
        items: [
          {
            id: 'diag-1',
            work_item_id: 'wi-123',
            project_id: 'proj-1',
            title: '支付回调幂等改造',
            status: 'in_progress',
            status_category: 'doing',
            owner_id: null,
            reporter_id: null,
            waiting_days: 9.5,
            transition_count: 2,
            rework_count: 1,
            last_status_changed_at: '2026-01-01T00:00:00Z',
            created_at: '2025-12-20T00:00:00Z',
            updated_at: '2026-01-01T00:00:00Z',
            severity: 'critical',
            reasons: ['等待超过 7 天'],
          },
        ],
      },
    ],
    recommendations: ['优先处理长时间等待事项'],
    ...overrides,
  };
}

function mockRoutes(options: { impact?: unknown; flow?: unknown } = {}) {
  mockedGet.mockImplementation((url: string) => {
    if (url.endsWith('/coding-impact')) {
      return Promise.resolve({ data: options.impact ?? impactReport() });
    }
    if (url.endsWith('/flow-diagnosis')) {
      return Promise.resolve({ data: options.flow ?? flowResult() });
    }
    return Promise.reject(new Error(`unexpected url ${url}`));
  });
}

function renderComponent(projectId = 'proj-1') {
  return render(
    <MemoryRouter>
      <ImpactDiagnosis projectId={projectId} />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('ImpactDiagnosis', () => {
  it('renders coding-impact table with denominators, missing values and observational caveat', async () => {
    mockRoutes();
    renderComponent();

    const table = await screen.findByTestId('impact-table');
    expect(within(table).getByText('14 天返工率（%）')).toBeInTheDocument();
    expect(within(table).getByText('返工/变更 25 / 200 行')).toBeInTheDocument();
    expect(within(table).getAllByText('无返工 2 / 3 个已合并 PR').length).toBeGreaterThanOrEqual(1);
    expect(within(table).getAllByText('样本 n=3').length).toBeGreaterThanOrEqual(1);
    // null values must render as 缺值, never fabricated zeros
    const missingCells = within(table).getAllByText('缺值');
    expect(missingCells.length).toBeGreaterThanOrEqual(2);
    expect(within(table).getAllByText('缺值（任一侧无数据）').length).toBeGreaterThanOrEqual(2);
    expect(within(table).getByText('样本 2 条 · 缺值 2 条')).toBeInTheDocument();

    const caveat = screen.getByTestId('impact-caveat');
    expect(caveat).toHaveTextContent('观察性对比，不允许因果结论');
    expect(caveat).toHaveTextContent('观察性关联，不是因果估计');
    expect(screen.getByText('口径、分母与缺值说明')).toBeInTheDocument();
    expect(screen.getByText(/sum\(rework_lines_14d\)/)).toBeInTheDocument();
    expect(screen.getByText('无分母或不完整成本返回 null，不记为 0')).toBeInTheDocument();

    const calls = mockedGet.mock.calls.map(([url]) => url);
    expect(calls).toContain('/ai-governance/projects/proj-1/coding-impact');
    expect(calls).toContain('/ai-governance/projects/proj-1/flow-diagnosis');
  });

  it('renders locatable flow-diagnosis items with links and limits', async () => {
    mockRoutes();
    renderComponent();

    const link = await screen.findByRole('link', { name: '支付回调幂等改造' });
    expect(link).toHaveAttribute('href', '/work-items?focus=wi-123');
    expect(screen.getByText('wi-123')).toBeInTheDocument();
    expect(screen.getByText('长时间等待（命中 1 项）')).toBeInTheDocument();
    expect(screen.getByText('9.5 天')).toBeInTheDocument();
    expect(screen.getByText('等待超过 7 天')).toBeInTheDocument();
    expect(screen.getByText(/推动负责人尽快流转/)).toBeInTheDocument();
    expect(screen.getByText(/查询上限：工作项 500/)).toBeInTheDocument();
    expect(screen.getByText(/优先处理长时间等待事项/)).toBeInTheDocument();
  });

  it('shows empty state when flow diagnosis has no categories', async () => {
    mockRoutes({ flow: flowResult({ diagnoses: [], recommendations: [] }) });
    renderComponent();
    expect(await screen.findByText('当前项目暂无流程诊断分类数据')).toBeInTheDocument();
  });

  it('shows error states for failed requests without hiding the other section', async () => {
    mockedGet.mockImplementation((url: string) => {
      if (url.endsWith('/coding-impact')) {
        return Promise.reject({ response: { data: { detail: '项目无权访问' } } });
      }
      return Promise.resolve({ data: flowResult() });
    });
    renderComponent();

    expect(await screen.findByRole('alert')).toHaveTextContent('项目无权访问');
    expect(await screen.findByRole('link', { name: '支付回调幂等改造' })).toBeInTheDocument();
  });

  it('shows both error messages when both requests fail', async () => {
    mockedGet.mockRejectedValue({ response: { data: { error: '服务暂不可用' } } });
    renderComponent();
    await waitFor(() => {
      expect(screen.getAllByRole('alert')).toHaveLength(2);
    });
    expect(screen.getAllByRole('alert')[0]).toHaveTextContent('服务暂不可用');
  });

  it('refreshes both datasets when clicking 刷新', async () => {
    mockRoutes();
    const user = userEvent.setup();
    renderComponent();
    await screen.findByTestId('impact-table');
    expect(mockedGet).toHaveBeenCalledTimes(2);

    mockRoutes({
      flow: flowResult({
        summary: {
          active_work_items: 13,
          waiting_items: 3,
          backlog_items: 1,
          repeated_transition_items: 1,
          abnormal_rework_items: 0,
          severity: 'warning',
        },
      }),
    });
    await user.click(screen.getByRole('button', { name: /刷新/ }));
    await waitFor(() => {
      expect(mockedGet).toHaveBeenCalledTimes(4);
    });
    expect(await screen.findByText('13')).toBeInTheDocument();
  });

  it('isolates stale responses when project changes', async () => {
    let resolveOldImpact: (value: unknown) => void = () => {};
    let resolveOldFlow: (value: unknown) => void = () => {};
    const oldImpact = new Promise((resolve) => { resolveOldImpact = resolve; });
    const oldFlow = new Promise((resolve) => { resolveOldFlow = resolve; });

    mockedGet.mockImplementation((url: string) => {
      if (url.includes('/projects/proj-1/')) {
        return url.endsWith('/coding-impact') ? oldImpact : oldFlow;
      }
      if (url.endsWith('/coding-impact')) {
        return Promise.resolve({
          data: impactReport({
            project_id: 'proj-2',
            cohorts: {
              ai_assisted: impactReport().cohorts.ai_assisted,
              non_ai: impactReport().cohorts.non_ai,
            },
            methodology: {
              ...impactReport().methodology,
              caveat: '新项目 caveat',
            },
          }),
        });
      }
      return Promise.resolve({
        data: flowResult({
          project_id: 'proj-2',
          diagnoses: [
            {
              kind: 'backlog',
              title: '新项目积压',
              severity: 'warning',
              count: 1,
              threshold: {},
              truncated: false,
              recommendation: '',
              items: [],
            },
          ],
        }),
      });
    });

    const { rerender } = render(
      <MemoryRouter>
        <ImpactDiagnosis projectId="proj-1" />
      </MemoryRouter>,
    );
    rerender(
      <MemoryRouter>
        <ImpactDiagnosis projectId="proj-2" />
      </MemoryRouter>,
    );

    expect(await screen.findByText('新项目 caveat')).toBeInTheDocument();
    expect(screen.getByText('新项目积压（命中 1 项）')).toBeInTheDocument();

    // Old project responses arrive late and must be discarded.
    resolveOldImpact({ data: impactReport({ methodology: { ...impactReport().methodology, caveat: '旧项目 caveat' } }) });
    resolveOldFlow({ data: flowResult({ diagnoses: [] }) });

    await waitFor(() => {
      expect(screen.queryByText('旧项目 caveat')).not.toBeInTheDocument();
    });
    expect(screen.getByText('新项目 caveat')).toBeInTheDocument();
    expect(screen.getByText('新项目积压（命中 1 项）')).toBeInTheDocument();
  });
});
