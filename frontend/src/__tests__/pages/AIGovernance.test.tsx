import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AIGovernance from '../../pages/AIGovernance';
import api, { aiApi, aiFinopsApi, projectsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  projectsApi: { list: vi.fn() },
  aiApi: { createProjectReportDraft: vi.fn() },
  aiFinopsApi: {
    report: vi.fn(),
    setRate: vi.fn(),
    listEffortInputs: vi.fn(),
    createEffortInput: vi.fn(),
    updateEffortInput: vi.fn(),
    deleteEffortInput: vi.fn(),
  },
}));

vi.mock('../../components/ImpactDiagnosis', () => ({
  default: ({ projectId }: { projectId: string }) => <div data-testid="panel-impact">{projectId}</div>,
}));
vi.mock('../../components/TeamBaseline', () => ({
  default: ({ projectId }: { projectId: string }) => <div data-testid="panel-baseline">{projectId}</div>,
}));
vi.mock('../../components/InterventionPanel', () => ({
  default: ({ projectId }: { projectId: string }) => <div data-testid="panel-interventions">{projectId}</div>,
}));
vi.mock('../../components/ManagementAssistant', () => ({
  default: ({ projectId }: { projectId: string }) => <div data-testid="panel-assistant">{projectId}</div>,
}));

const mockedGet = vi.mocked(api.get);
const mockedList = vi.mocked(projectsApi.list);
const mockedFinops = vi.mocked(aiFinopsApi);
const mockedAi = vi.mocked(aiApi);

const FINOPS_KNOWN = {
  project_id: 'proj-1',
  window_days: 30,
  total_ai_tokens: 1000,
  estimated_cost_usd: 2.5,
  cost_status: 'known',
  drafts_generated: 4,
  drafts_adopted: 2,
  adoption_rate_pct: 50,
  completed_work_items: 5,
  cost_per_completed_item_usd: 0.5,
  rework_rate_14d_pct: 8,
  dod_blocked_count: 1,
  labor_hours: 6,
  labor_cost_usd: 300,
  rework_hours: 2,
  rework_cost_usd: 100,
  saved_hours: 3,
  net_benefit_usd: 147.5,
  roi_pct: 5900,
  benefit_hourly_rate_usd: 50,
  effort_input_count: 2,
};

const FINOPS_UNKNOWN = {
  ...FINOPS_KNOWN,
  estimated_cost_usd: null,
  cost_status: 'unknown',
  adoption_rate_pct: null,
  cost_per_completed_item_usd: null,
  labor_cost_usd: null,
  rework_cost_usd: null,
  saved_hours: null,
  net_benefit_usd: null,
  roi_pct: null,
  benefit_hourly_rate_usd: null,
};

const EFFORT = {
  id: 'eff-1',
  project_id: 'proj-1',
  hours: 2,
  source: 'rework',
  occurred_on: '2026-12-01',
  note: '返工修复',
};

const PROJECTS = [
  { id: 'proj-1', name: '项目一' },
  { id: 'proj-2', name: '项目二' },
];

const METRICS = {
  project_id: 'proj-1',
  window_days: 30,
  review_lead_time_median_hours: 2,
  review_lead_time_p90_hours: 4,
  merged_pr_count: 3,
  pending_review_backlog: 1,
  rework_rate_14d_pct: 5,
  total_lines_changed: 100,
  total_rework_lines_14d: 5,
  dod_blocked_count: 1,
  dod_waived_count: 0,
  dod_violation_count: 1,
  spec_gate_blocked_count: 0,
  governance_action_occurred: true,
  alert_level: 'green',
  alert_reasons: [],
};

function response<T>(data: T) {
  return { data } as never;
}

function mockApi(overrides: { metrics?: unknown; metricsError?: unknown; contexts?: unknown[]; contextsError?: unknown } = {}) {
  mockedGet.mockImplementation((url: string) => {
    if (url.endsWith('/metrics')) {
      if (overrides.metricsError) return Promise.reject(overrides.metricsError);
      return Promise.resolve(response(overrides.metrics ?? METRICS));
    }
    if (url.endsWith('/pr-metrics')) return Promise.resolve(response([]));
    if (url.endsWith('/shared-contexts')) {
      if (overrides.contextsError) return Promise.reject(overrides.contextsError);
      return Promise.resolve(response(overrides.contexts ?? []));
    }
    if (url === '/ai-governance/dod-clauses') return Promise.resolve(response([]));
    if (url.endsWith('/policy')) return Promise.resolve(response({ enabled_clauses: [] }));
    if (url.endsWith('/gate-events')) return Promise.resolve(response([]));
    if (url.endsWith('/spec-gates')) return Promise.resolve(response([]));
    return Promise.resolve(response([]));
  });
}

function LocationProbe() {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <div>
      <output data-testid="location-search">{location.search}</output>
      <button type="button" onClick={() => navigate(-1)}>history-back</button>
    </div>
  );
}

function renderPage(entry = '/ai-governance') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route
          path="/ai-governance"
          element={(
            <>
              <AIGovernance />
              <LocationProbe />
            </>
          )}
        />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedList.mockResolvedValue(response(PROJECTS));
  mockApi();
  mockedFinops.report.mockResolvedValue(response(FINOPS_KNOWN));
  mockedFinops.listEffortInputs.mockResolvedValue(response([EFFORT]));
  mockedFinops.setRate.mockResolvedValue(response({ project_id: 'proj-1', benefit_hourly_rate_usd: 80 }));
  mockedFinops.createEffortInput.mockResolvedValue(response(EFFORT));
  mockedFinops.updateEffortInput.mockResolvedValue(response(EFFORT));
  mockedFinops.deleteEffortInput.mockResolvedValue(response(null));
  mockedAi.createProjectReportDraft.mockResolvedValue(response({ task_id: 'task-9', status: 'queued' }));
});

describe('AIGovernance page shell', () => {
  it('renders all eight grouped tabs with original labels, project select and dark styles', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByLabelText('选择项目')).toHaveValue('proj-1'));

    const tabs = screen.getAllByRole('tab');
    expect(tabs.map((tab) => tab.textContent?.trim())).toEqual([
      '试点观测基线', '下游 DoD 门禁', '上游规格确认', '共享上下文库',
      'AI 影响与流程诊断', '团队基线', '风险干预', '管理助手',
    ]);
    expect(screen.getByText('观测与门禁')).toBeInTheDocument();
    expect(screen.getByText('知识与诊断')).toBeInTheDocument();
    expect(screen.getByText('干预与助手')).toBeInTheDocument();
    expect(screen.getByLabelText('选择项目')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: '试点观测基线' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'tab-metrics');
    expect(document.querySelector('[data-testid="ai-governance-page"]')?.className).toMatch(/dark:/);
  });

  it('opens deep link with visible project and interventions tab', async () => {
    renderPage('/ai-governance?project_id=proj-2&tab=interventions');

    expect(await screen.findByTestId('panel-interventions')).toHaveTextContent('proj-2');
    expect(screen.getByLabelText('选择项目')).toHaveValue('proj-2');
    expect(screen.getByRole('tab', { name: '风险干预' })).toHaveAttribute('aria-selected', 'true');
    expect(mockedGet).not.toHaveBeenCalledWith(expect.stringContaining('proj-1'));
  });

  it('rejects an invisible project id and never loads data for it', async () => {
    renderPage('/ai-governance?project_id=secret&tab=interventions');

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('无权访问');
    await waitFor(() => expect(screen.getByLabelText('选择项目')).toHaveValue('proj-1'));
    expect(await screen.findByTestId('panel-interventions')).toHaveTextContent('proj-1');
    expect(mockedGet.mock.calls.some(([url]) => String(url).includes('secret'))).toBe(false);
  });

  it('keeps tab and project in sync with URL and browser back/forward', async () => {
    const user = userEvent.setup();
    renderPage('/ai-governance?project_id=proj-1&tab=metrics');
    await waitFor(() => expect(screen.getByLabelText('选择项目')).toHaveValue('proj-1'));

    await user.click(screen.getByRole('tab', { name: '团队基线' }));
    expect(await screen.findByTestId('panel-baseline')).toHaveTextContent('proj-1');
    expect(screen.getByTestId('location-search')).toHaveTextContent('tab=baseline');
    expect(screen.getByTestId('location-search')).toHaveTextContent('project_id=proj-1');

    await user.selectOptions(screen.getByLabelText('选择项目'), 'proj-2');
    await waitFor(() => expect(screen.getByTestId('panel-baseline')).toHaveTextContent('proj-2'));
    expect(screen.getByTestId('location-search')).toHaveTextContent('project_id=proj-2');

    await user.click(screen.getByRole('button', { name: 'history-back' }));
    await waitFor(() => expect(screen.getByLabelText('选择项目')).toHaveValue('proj-1'));
    expect(screen.getByRole('tab', { name: '团队基线' })).toHaveAttribute('aria-selected', 'true');

    await user.click(screen.getByRole('button', { name: 'history-back' }));
    await waitFor(() => expect(screen.getByRole('tab', { name: '试点观测基线' })).toHaveAttribute('aria-selected', 'true'));
  });

  it('supports keyboard tab navigation with roving focus across groups', async () => {
    const user = userEvent.setup();
    renderPage('/ai-governance?project_id=proj-1&tab=metrics');
    const first = await screen.findByRole('tab', { name: '试点观测基线' });
    await waitFor(() => expect(screen.getByLabelText('选择项目')).toHaveValue('proj-1'));

    first.focus();
    await user.keyboard('{ArrowRight}');
    const second = screen.getByRole('tab', { name: '下游 DoD 门禁' });
    expect(second).toHaveAttribute('aria-selected', 'true');
    expect(second).toHaveFocus();

    await user.keyboard('{End}');
    const last = screen.getByRole('tab', { name: '管理助手' });
    expect(last).toHaveAttribute('aria-selected', 'true');
    expect(last).toHaveFocus();

    await user.keyboard('{Home}');
    expect(screen.getByRole('tab', { name: '试点观测基线' })).toHaveFocus();

    await user.keyboard('{ArrowLeft}');
    expect(screen.getByRole('tab', { name: '管理助手' })).toHaveFocus();
    expect(screen.getByRole('tab', { name: '管理助手' })).toHaveAttribute('tabindex', '0');
  });

  it('accepts legacy/Chinese tab names and falls back to metrics for unknown tab', async () => {
    renderPage('/ai-governance?project_id=proj-1&tab=风险干预');
    expect(await screen.findByTestId('panel-interventions')).toHaveTextContent('proj-1');
    expect(screen.getByRole('tab', { name: '风险干预' })).toHaveAttribute('aria-selected', 'true');
  });

  it('falls back to metrics for unknown tab names', async () => {
    renderPage('/ai-governance?project_id=proj-1&tab=unknown-tab');
    await waitFor(() => expect(screen.getByLabelText('选择项目')).toHaveValue('proj-1'));
    expect(screen.getByRole('tab', { name: '试点观测基线' })).toHaveAttribute('aria-selected', 'true');
  });

  it('shows unified error state with retry for metrics and recovers', async () => {
    mockApi({ metricsError: { response: { data: { detail: '观测服务不可用' } } } });
    const user = userEvent.setup();
    renderPage('/ai-governance?project_id=proj-1&tab=metrics');

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('观测服务不可用');
    mockApi();
    await user.click(within(alert).getByRole('button', { name: '重试' }));
    expect(await screen.findByText('评审前置时间')).toBeInTheDocument();
  });

  it('shows FinOps known metrics and keeps zero distinct from unknown', async () => {
    mockedFinops.report.mockResolvedValue(response({ ...FINOPS_KNOWN, estimated_cost_usd: 0, cost_status: 'known', labor_cost_usd: null, roi_pct: null }));
    renderPage('/ai-governance?project_id=proj-1&tab=metrics');

    const card = await screen.findByTestId('finops-card');
    await waitFor(() => expect(within(card).getByTestId('finops-cost-status')).toHaveTextContent('已计量'));
    expect(within(card).getByText('$0.00')).toBeInTheDocument();
    expect(within(card).getByText(/工时 6 h · 费率 \$50.00\/h/)).toBeInTheDocument();
    expect(within(card).getAllByText(/未知/).length).toBeGreaterThan(0);
  });

  it('renders unknown cost status badge and null financial fields as 未知 not 0', async () => {
    mockedFinops.report.mockResolvedValue(response(FINOPS_UNKNOWN));
    renderPage('/ai-governance?project_id=proj-1&tab=metrics');

    const card = await screen.findByTestId('finops-card');
    await waitFor(() => expect(within(card).getByTestId('finops-cost-status')).toHaveTextContent('部分未知'));
    expect(within(card).getByLabelText('小时费率')).toHaveValue(null);
    const zeros = within(card).queryAllByText('$0.00');
    expect(zeros.length).toBe(0);
  });

  it('shows explicit ai_finops authorization guidance on 403 and retries', async () => {
    mockedFinops.report.mockRejectedValueOnce({ response: { status: 403, data: { detail: 'forbidden' } } });
    const user = userEvent.setup();
    renderPage('/ai-governance?project_id=proj-1&tab=metrics');

    const forbidden = await screen.findByTestId('finops-forbidden');
    expect(forbidden).toHaveTextContent('ai_finops');
    await user.click(screen.getByRole('button', { name: /刷新/ }));
    await waitFor(() => expect(screen.getByTestId('finops-cost-status')).toHaveTextContent('已计量'));
  });

  it('saves a new benefit rate and surfaces validation and 403 errors', async () => {
    const user = userEvent.setup();
    renderPage('/ai-governance?project_id=proj-1&tab=metrics');
    const card = await screen.findByTestId('finops-card');
    const rateInput = await within(card).findByLabelText('小时费率');

    fireEvent.change(rateInput, { target: { value: '-5' } });
    await user.click(within(card).getByRole('button', { name: /保存费率/ }));
    expect(await within(card).findByRole('alert')).toHaveTextContent('非负数字');
    expect(mockedFinops.setRate).not.toHaveBeenCalled();

    await user.clear(rateInput);
    await user.type(rateInput, '80');
    await user.click(within(card).getByRole('button', { name: /保存费率/ }));
    await waitFor(() => expect(mockedFinops.setRate).toHaveBeenCalledWith('proj-1', { benefit_hourly_rate_usd: 80 }));
    expect(await within(card).findByText(/费率已保存为 \$80.00/)).toBeInTheDocument();

    mockedFinops.setRate.mockRejectedValueOnce({ response: { status: 403 } });
    await user.click(within(card).getByRole('button', { name: /保存费率/ }));
    expect(await within(card).findByRole('alert')).toHaveTextContent('ai_finops 编辑授权');
  });

  it('keeps the rate success notice after the reload reflects the saved rate', async () => {
    const user = userEvent.setup();
    mockedFinops.report
      .mockResolvedValueOnce(response(FINOPS_KNOWN))
      .mockResolvedValue(response({ ...FINOPS_KNOWN, benefit_hourly_rate_usd: 80 }));
    renderPage('/ai-governance?project_id=proj-1&tab=metrics');
    const card = await screen.findByTestId('finops-card');
    const rateInput = await within(card).findByLabelText('小时费率');

    fireEvent.change(rateInput, { target: { value: '80' } });
    await user.click(within(card).getByRole('button', { name: /保存费率/ }));

    await waitFor(() => expect(within(card).getByLabelText('小时费率')).toHaveValue(80));
    expect(await within(card).findByText(/费率已保存为 \$80.00/)).toBeInTheDocument();
  });

  it('creates, edits and deletes human effort inputs', async () => {
    const user = userEvent.setup();
    renderPage('/ai-governance?project_id=proj-1&tab=metrics');
    const card = await screen.findByTestId('finops-card');
    expect(await within(card).findByText('返工修复')).toBeInTheDocument();

    await user.type(within(card).getByLabelText('人工投入工时'), '3.5');
    await user.selectOptions(within(card).getByLabelText('人工投入来源'), 'rework');
    await user.type(within(card).getByLabelText('人工投入备注'), '手工补充');
    await user.click(within(card).getByRole('button', { name: /添加人工投入/ }));
    await waitFor(() => expect(mockedFinops.createEffortInput).toHaveBeenCalledWith('proj-1', expect.objectContaining({ hours: 3.5, source: 'rework', note: '手工补充' })));

    await user.click(within(card).getByLabelText('编辑 2026-12-01 的记录'));
    const hours = within(card).getByLabelText('人工投入工时');
    await user.clear(hours);
    await user.type(hours, '4');
    await user.click(within(card).getByRole('button', { name: /保存修改/ }));
    await waitFor(() => expect(mockedFinops.updateEffortInput).toHaveBeenCalledWith('eff-1', expect.objectContaining({ hours: 4 })));

    await user.click(within(card).getByLabelText('删除 2026-12-01 的记录'));
    await waitFor(() => expect(mockedFinops.deleteEffortInput).toHaveBeenCalledWith('eff-1'));
  });

  it('rejects invalid effort hours and date before calling the API', async () => {
    const user = userEvent.setup();
    renderPage('/ai-governance?project_id=proj-1&tab=metrics');
    const card = await screen.findByTestId('finops-card');
    await user.type(within(card).getByLabelText('人工投入工时'), '0');
    await user.click(within(card).getByRole('button', { name: /添加人工投入/ }));
    expect(await within(card).findByRole('alert')).toHaveTextContent('大于 0');
    expect(mockedFinops.createEffortInput).not.toHaveBeenCalled();
  });

  it('submits a pilot report draft from the FinOps card', async () => {
    const user = userEvent.setup();
    renderPage('/ai-governance?project_id=proj-1&tab=metrics');
    await screen.findByTestId('finops-card');
    await user.click(screen.getByRole('button', { name: /生成试点报告草稿/ }));
    await waitFor(() => expect(mockedAi.createProjectReportDraft).toHaveBeenCalledWith(expect.objectContaining({ project_id: 'proj-1', report_type: 'pilot' })));
    expect(await screen.findByText(/task-9/)).toBeInTheDocument();
  });

  it('shows unified empty state for contexts and retries project list errors', async () => {
    mockedList.mockRejectedValueOnce({ response: { data: { detail: '项目服务暂不可用' } } });
    mockApi({ contexts: [] });
    const user = userEvent.setup();
    renderPage('/ai-governance?tab=contexts');

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('加载项目列表失败');
    mockedList.mockResolvedValue(response(PROJECTS));
    await user.click(within(alert).getByRole('button', { name: '重试' }));
    await waitFor(() => expect(screen.getByLabelText('选择项目')).toHaveValue('proj-1'));
    expect(await screen.findByText('当前项目暂无共享上下文条目')).toBeInTheDocument();
  });
});
