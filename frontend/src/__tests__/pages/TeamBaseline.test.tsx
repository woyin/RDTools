import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import TeamBaseline from '../../components/TeamBaseline';
import api from '../../api/client';

vi.mock('../../api/client', () => ({
  default: { get: vi.fn() },
}));

const emptyMetrics = {
  pr_sample_size: 0,
  merged_pr_sample_size: 0,
  linked_work_item_count: 0,
  cycle_time_hours: null,
  rework_rate_pct: null,
  rework_numerator: 0,
  rework_denominator: 0,
  rework_mature_sample_size: 0,
  immature_rework_sample_size: 0,
  quality_clean_pr_rate_pct: null,
  quality_clean_pr_count: 0,
  quality_denominator: 0,
  ai_adoption_rate_pct: null,
  ai_assisted_pr_count: 0,
  ai_adoption_sample_size: 0,
};

const baseMetrics = {
  pr_sample_size: 2,
  merged_pr_sample_size: 2,
  linked_work_item_count: 1,
  cycle_time_hours: { median: 5, p90: 6, sample_size: 2 },
  rework_rate_pct: 5,
  rework_numerator: 10,
  rework_denominator: 200,
  rework_mature_sample_size: 2,
  immature_rework_sample_size: 0,
  quality_clean_pr_rate_pct: 50,
  quality_clean_pr_count: 1,
  quality_denominator: 2,
  ai_adoption_rate_pct: 50,
  ai_assisted_pr_count: 1,
  ai_adoption_sample_size: 2,
};

const pilotMetrics = {
  ...baseMetrics,
  cycle_time_hours: { median: 6, p90: 7, sample_size: 2 },
  rework_rate_pct: 10,
  rework_numerator: 20,
  rework_denominator: 200,
};

const REPORT = {
  project_id: 'p-1',
  pilot_date: '2026-01-01',
  days: 30,
  generated_at: '2026-01-15T00:00:00Z',
  evidence_type: 'observational',
  causal_claim_allowed: false,
  windows: {
    baseline: { start: '2025-12-02T00:00:00Z', end: '2026-01-01T00:00:00Z', complete: true },
    pilot: { start: '2026-01-01T00:00:00Z', end: '2026-01-31T00:00:00Z', complete: true },
  },
  window_complete: true,
  incomplete_windows: [],
  visibility_complete: true,
  small_sample_threshold: 5,
  warnings: [
    'small_sample:baseline:team=alpha:complexity=small:pr_sample_size=2<min=5',
    'small_sample:pilot:team=alpha:complexity=small:pr_sample_size=2<min=5',
  ],
  methodology: {
    windows: 'UTC half-open windows of equal length days.',
    sample_scope: 'Only pull requests whose opened_at falls in the window.',
    complexity_bands: { small: 'story_points > 0 and <= 2', unestimated: 'story_points is null or <= 0' },
    denominators: { rework_rate_pct: 'sum(rework_lines_14d) / sum(lines_changed)' },
    rework_maturity: 'A merged PR is mature only when merged_at + 14 days <= generated_at.',
    small_sample: 'Any window stratum with pr_sample_size < 5 emits a small_sample warning.',
    missing_data: 'A metric with no denominator is JSON null; missing values are never coerced to zero.',
    visibility: 'Non-admin callers are restricted to visible items.',
    caveat: 'Observational before/after association, not a causal estimate.',
  },
  teams: [
    {
      team_id: 't-1',
      team_key: 'alpha',
      team_name: '阿尔法团队',
      unassigned: false,
      strata: [
        {
          complexity: 'small',
          estimated: true,
          baseline: baseMetrics,
          pilot: pilotMetrics,
          comparison: {
            cycle_time_median_hours_delta: 1,
            cycle_time_p90_hours_delta: 1,
            rework_rate_pct_delta: 5,
            quality_clean_pr_rate_pct_delta: 0,
            ai_adoption_rate_pct_delta: 0,
            pr_sample_size_delta: 0,
            interpretation: 'observational_association_not_causation',
          },
          warnings: [
            'small_sample:baseline:team=alpha:complexity=small:pr_sample_size=2<min=5',
            'small_sample:pilot:team=alpha:complexity=small:pr_sample_size=2<min=5',
          ],
        },
        {
          complexity: 'unestimated',
          estimated: false,
          baseline: emptyMetrics,
          pilot: {
            ...emptyMetrics,
            pr_sample_size: 1,
            merged_pr_sample_size: 1,
            linked_work_item_count: 1,
            cycle_time_hours: { median: 3, p90: 3, sample_size: 1 },
            rework_rate_pct: 0,
            rework_denominator: 50,
            immature_rework_sample_size: 1,
            ai_adoption_rate_pct: 50,
            ai_assisted_pr_count: 1,
            ai_adoption_sample_size: 1,
          },
          comparison: {
            cycle_time_median_hours_delta: null,
            cycle_time_p90_hours_delta: null,
            rework_rate_pct_delta: null,
            quality_clean_pr_rate_pct_delta: null,
            ai_adoption_rate_pct_delta: null,
            pr_sample_size_delta: 1,
            interpretation: 'observational_association_not_causation',
          },
          warnings: [
            'small_sample:baseline:team=alpha:complexity=unestimated:pr_sample_size=0<min=5',
            'small_sample:pilot:team=alpha:complexity=unestimated:pr_sample_size=1<min=5',
          ],
        },
      ],
    },
  ],
};

function mockReport(report: unknown = REPORT) {
  vi.mocked(api.get).mockResolvedValue({ data: report } as never);
}

describe('TeamBaseline', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders the real API contract with team/complexity strata and limitation disclosures', async () => {
    mockReport();
    render(<TeamBaseline projectId="p-1" />);

    expect(screen.getByLabelText('试点日')).toBeInTheDocument();
    expect(screen.getByLabelText('窗口天数（天）')).toBeInTheDocument();
    expect(await screen.findByText('阿尔法团队')).toBeInTheDocument();
    expect(api.get).toHaveBeenCalledWith(
      '/ai-governance/projects/p-1/team-baseline',
      expect.objectContaining({
        params: expect.objectContaining({ pilot_date: expect.any(String), days: 30 }),
      }),
    );

    expect(screen.getByTestId('team-baseline-caveat')).toHaveTextContent('观察性局限');
    expect(screen.getByTestId('team-baseline-caveat')).toHaveTextContent('因果结论允许：否');
    expect(screen.getByTestId('team-baseline-window-baseline')).toHaveTextContent('窗口完整');
    expect(screen.getByTestId('team-baseline-window-pilot')).toHaveTextContent('窗口完整');
    expect(screen.getByText('5%')).toBeInTheDocument();
    expect(screen.getByText('+5 个百分点')).toBeInTheDocument();
    expect(screen.getAllByText('缺值').length).toBeGreaterThan(0);
    expect(screen.getAllByTestId('team-baseline-small-sample-badge').length).toBeGreaterThan(0);
    expect(screen.getAllByText(/少样本：基线窗口 PR 样本 2 < 阈值 5/).length).toBeGreaterThan(0);
    expect(screen.getByTestId('team-baseline-immature-badge')).toBeInTheDocument();
    expect(screen.getByTestId('team-baseline-immature-note')).toHaveTextContent('尚未满 14 天观察期');
    expect(screen.getByTestId('team-baseline-missing-badge')).toBeInTheDocument();
    expect(screen.getByText('未估算独立分层')).toBeInTheDocument();
  });

  it('validates pilot date and days, then refetches with the chosen window', async () => {
    mockReport();
    render(<TeamBaseline projectId="p-1" />);
    await screen.findByText('阿尔法团队');
    const callsAfterLoad = vi.mocked(api.get).mock.calls.length;

    fireEvent.change(screen.getByLabelText('窗口天数（天）'), { target: { value: '400' } });
    fireEvent.click(screen.getByRole('button', { name: '查询' }));
    expect(screen.getByTestId('team-baseline-form-error')).toHaveTextContent('1-365');
    expect(vi.mocked(api.get).mock.calls.length).toBe(callsAfterLoad);

    fireEvent.change(screen.getByLabelText('试点日'), { target: { value: '2026-01-01' } });
    fireEvent.change(screen.getByLabelText('窗口天数（天）'), { target: { value: '7' } });
    fireEvent.click(screen.getByRole('button', { name: '查询' }));

    await waitFor(() => {
      expect(api.get).toHaveBeenLastCalledWith(
        '/ai-governance/projects/p-1/team-baseline',
        expect.objectContaining({ params: { pilot_date: '2026-01-01', days: 7 } }),
      );
    });
  });

  it('shows an API error and retries without fabricating data', async () => {
    vi.mocked(api.get)
      .mockRejectedValueOnce({ response: { data: { detail: '后端不可用' } } })
      .mockResolvedValueOnce({ data: REPORT } as never);
    render(<TeamBaseline projectId="p-1" />);

    const errorBox = await screen.findByTestId('team-baseline-error');
    expect(errorBox).toHaveTextContent('后端不可用');
    expect(screen.queryByText('阿尔法团队')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /重试/ }));
    expect(await screen.findByText('阿尔法团队')).toBeInTheDocument();
    expect(vi.mocked(api.get)).toHaveBeenCalledTimes(2);
  });

  it('shows an empty state when the window has no team data', async () => {
    mockReport({ ...REPORT, teams: [] });
    render(<TeamBaseline projectId="p-1" />);

    expect(await screen.findByTestId('team-baseline-empty')).toHaveTextContent('暂无团队基线对照数据');
  });

  it('isolates project switches and ignores a stale response from the previous project', async () => {
    let resolveFirst!: (value: unknown) => void;
    let resolveSecond!: (value: unknown) => void;
    const first = new Promise((resolve) => { resolveFirst = resolve; });
    const second = new Promise((resolve) => { resolveSecond = resolve; });
    vi.mocked(api.get).mockImplementation((url: string) => {
      return (url.includes('/p-1/') ? first : second) as never;
    });

    const { rerender } = render(<TeamBaseline projectId="p-1" />);
    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith('/ai-governance/projects/p-1/team-baseline', expect.anything());
    });

    rerender(<TeamBaseline projectId="p-2" />);
    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith('/ai-governance/projects/p-2/team-baseline', expect.anything());
    });

    resolveSecond({
      data: {
        ...REPORT,
        project_id: 'p-2',
        teams: [{ ...REPORT.teams[0], team_key: 'beta', team_name: '贝塔团队', team_id: 't-2' }],
      },
    });
    expect(await screen.findByText('贝塔团队')).toBeInTheDocument();

    resolveFirst({
      data: {
        ...REPORT,
        project_id: 'p-1',
        teams: [{ ...REPORT.teams[0], team_name: '旧项目团队' }],
      },
    });
    await waitFor(() => {
      expect(screen.queryByText('旧项目团队')).not.toBeInTheDocument();
    });
    expect(screen.getByText('贝塔团队')).toBeInTheDocument();
  });

  it('shows a missing-project error without calling the API', async () => {
    render(<TeamBaseline projectId="" />);
    expect(await screen.findByTestId('team-baseline-error')).toHaveTextContent('缺少项目 ID');
    expect(api.get).not.toHaveBeenCalled();
  });
});
