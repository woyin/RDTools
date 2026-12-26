/** A21: the workspace reflects real loading/empty/error states — demo items
 * are gone, refresh time only updates on successful fetches, failures keep
 * old data but mark it stale, and cards link to real work items. */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import Workspace from '../../pages/Workspace';
import { workItemsApi, workspaceApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  workItemsApi: {
    list: vi.fn(),
  },
  workspaceApi: {
    summary: vi.fn(),
    onboarding: vi.fn(),
    updateOnboarding: vi.fn(),
  },
}));

const mocked = vi.mocked(workItemsApi);
const mockedWorkspace = vi.mocked(workspaceApi);

function response<T>(data: T): AxiosResponse<T> {
  return { data } as unknown as AxiosResponse<T>;
}

function renderPage() {
  return render(
    <MemoryRouter>
      <Workspace />
    </MemoryRouter>,
  );
}

const REAL_ITEMS = [
  { id: 'wi-1', title: '真实事项一', type: 'requirement', status: 'needs_triage', priority: 'high' },
  { id: 'wi-2', title: '真实事项二', type: 'bug', status: 'in_progress', priority: 'critical' },
];

beforeEach(() => {
  vi.clearAllMocks();
  mockedWorkspace.summary.mockResolvedValue(response({ as_of: '', categories: {} }) as never);
  mockedWorkspace.onboarding.mockResolvedValue(response({ visible: false, steps: [] }) as never);
});

describe('Workspace real data states (A21)', () => {
  it('shows real items with links instead of demo items', async () => {
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();

    await waitFor(() => expect(screen.getByTestId('workspace-item-wi-1')).toBeInTheDocument());
    expect(screen.queryByText('整理本周客户反馈')).not.toBeInTheDocument();
    const link = screen.getByTestId('workspace-item-wi-1');
    expect(link.getAttribute('href')).toBe('/work-items?focus=wi-1');
  });

  it('shows an error with retry when the first load fails', async () => {
    mocked.list.mockRejectedValueOnce(new Error('down'));
    renderPage();

    expect(await screen.findByTestId('workspace-error')).toBeInTheDocument();

    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    await userEvent.click(screen.getAllByTestId('workspace-retry')[0]);
    expect(await screen.findByTestId('workspace-item-wi-2')).toBeInTheDocument();
    expect(screen.queryByTestId('workspace-error')).not.toBeInTheDocument();
  });

  it('shows an empty state (not fake items) when the project is empty', async () => {
    mocked.list.mockResolvedValue(response([]));
    renderPage();

    expect(await screen.findByText('暂无待办事项')).toBeInTheDocument();
    expect(screen.queryByText('整理本周客户反馈')).not.toBeInTheDocument();
  });

  it('marks old data stale when a refresh fails, keeping the data visible', async () => {
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();
    await waitFor(() => expect(screen.getByTestId('workspace-item-wi-1')).toBeInTheDocument());
    expect(screen.queryByTestId('workspace-stale')).not.toBeInTheDocument();

    mocked.list.mockRejectedValueOnce(new Error('refresh failed'));
    await userEvent.click(screen.getAllByTestId('workspace-retry')[0]);

    expect(await screen.findByTestId('workspace-stale')).toBeInTheDocument();
    // Data stays on screen, explicitly marked stale.
    expect(screen.getByTestId('workspace-item-wi-1')).toBeInTheDocument();
  });
});


/** A25: actionable queues bind exact backend totals and deep-link entries. */

describe('Workspace actionable queues (A25)', () => {
  it('renders backend totals (not estimates) and deep-links queue entries', async () => {
    mockedWorkspace.summary.mockResolvedValue(response({
      as_of: '2026-09-12T00:00:00',
      categories: {
        to_triage: { total: 57, items: [{ id: 'wi-9', title: '队列事项九' }] },
        to_adopt: { total: 2, items: [{ id: 'd-1', test_type: 'functional' }] },
        to_approve: { total: 0, items: [] },
        failed_runs: { total: 1, items: [{ id: 'r-1', goal: '重构登录', error_code: 'tool_timeout' }] },
      },
    }) as never);
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();

    expect(await screen.findByTestId('workspace-queues')).toBeInTheDocument();
    // Exact backend totals, not counts estimated from the 8 rendered rows.
    expect(screen.getByTestId('queue-total-to_triage')).toHaveTextContent('57');
    expect(screen.getByTestId('queue-total-to_approve')).toHaveTextContent('0');
    // Entries deep-link to their objects.
    expect(screen.getByTestId('queue-item-to_triage-wi-9').getAttribute('href')).toBe('/work-items?focus=wi-9');
    expect(screen.getByTestId('queue-item-to_adopt-d-1').getAttribute('href')).toBe('/test-cases?draft_id=d-1');
    expect(screen.getByTestId('queue-item-failed_runs-r-1').getAttribute('href')).toBe('/ai?run_id=r-1');
  });

  it('a failed summary never fakes queue numbers', async () => {
    mockedWorkspace.summary.mockRejectedValue(new Error('summary down'));
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();

    expect(await screen.findByTestId('workspace-item-wi-1')).toBeInTheDocument();
    expect(screen.queryByTestId('workspace-queues')).not.toBeInTheDocument();
    const retry = await screen.findByRole('button', { name: '重新加载队列' });
    mockedWorkspace.summary.mockResolvedValueOnce(response({ as_of: '', categories: {} }) as never);
    await userEvent.click(retry);
    expect(await screen.findByTestId('workspace-queues')).toBeVisible();
    expect(mocked.list).toHaveBeenCalledTimes(1);
  });
});

/** E18ui: unified workbench delivery sections, deep links and legacy fallback. */

describe('Workspace delivery focus (E18ui)', () => {
  const FULL_CATEGORIES = {
    to_triage: { total: 1, items: [{ id: 'wi-1', title: '真实事项一' }] },
    to_validate: { total: 0, items: [] },
    owned: { total: 1, items: [{ id: 'wi-2', title: '真实事项二' }] },
    to_adopt: { total: 0, items: [] },
    to_approve: { total: 2, items: [{ id: 'ap-1', title: '待审批发布' }] },
    failed_runs: { total: 0, items: [] },
  };

  it('shows risks, coding runs and evidence with exact deep links and no prompt leak', async () => {
    mockedWorkspace.summary.mockResolvedValue(response({
      as_of: '2026-09-12T00:00:00',
      categories: FULL_CATEGORIES,
      delivery: {
        risks: {
          total: 2,
          items: [
            { id: 'risk-1', project_id: 'p-1', title: '流程阻塞风险', status: 'open', severity: 'high', work_item_id: 'wi-1', work_item_key: 'PROJ-1', risk_type: 'flow_intervention_waiting' },
            { id: 'risk-2', project_id: 'p-1', title: '未关联风险', status: 'open', severity: 'medium', risk_type: 'flow_intervention_stalled' },
            { id: 'risk-other', project_id: 'p-1', title: '非流程风险', status: 'open', risk_type: 'security_scan' },
          ],
        },
        runs: {
          total: 2,
          items: [
            { id: 'run-1', project_id: 'p-1', title: '编码运行甲', status: 'failed', work_item_id: 'wi-1', work_item_key: 'PROJ-1', prompt: 'TOP_SECRET_PROMPT' },
            { id: 'run-2', project_id: 'p-1', title: '编码运行乙', status: 'running', work_item_id: 'wi-2' },
          ],
        },
        evidence: {
          total: 2,
          items: [
            { id: 'ev-1', project_id: 'p-1', title: '交付证据甲', status: 'needs_validation', work_item_id: 'wi-2', work_item_key: 'PROJ-2', evidence_count: 3 },
            { id: 'ev-2', project_id: 'p-1', title: '交付证据乙', status: 'needs_validation', evidence_count: 0 },
          ],
        },
      },
    }) as never);
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();

    expect(await screen.findByTestId('workspace-delivery')).toBeInTheDocument();
    expect(screen.getByTestId('delivery-total-risks')).toHaveTextContent('2');
    expect(screen.getByTestId('delivery-total-runs')).toHaveTextContent('2');
    expect(screen.getByTestId('delivery-total-evidence')).toHaveTextContent('2');

    // Risks deep-link to the project interventions tab.
    expect(screen.getByTestId('delivery-item-risks-risk-1').getAttribute('href'))
      .toBe('/ai-governance?project_id=p-1&tab=interventions');
    expect(screen.getByTestId('delivery-item-risks-risk-2').getAttribute('href'))
      .toBe('/ai-governance?project_id=p-1&tab=interventions');
    expect(screen.queryByTestId('delivery-item-risks-risk-other')).not.toBeInTheDocument();

    // Runs/evidence prefer the canonical work item key, then focus fallback.
    expect(screen.getByTestId('delivery-item-runs-run-1').getAttribute('href'))
      .toBe('/browse/PROJ-1?section=coding');
    expect(screen.getByTestId('delivery-item-runs-run-2').getAttribute('href'))
      .toBe('/work-items?focus=wi-2');
    expect(screen.getByTestId('delivery-item-evidence-ev-1').getAttribute('href'))
      .toBe('/browse/PROJ-2?section=coding');
    expect(screen.getByText('交付证据乙')).toBeInTheDocument();
    expect(screen.queryByTestId('delivery-item-evidence-ev-2')).not.toBeInTheDocument();
    expect(screen.getByTestId('delivery-evidence-count-ev-1')).toHaveTextContent('3');

    // Prompts are never rendered.
    expect(screen.queryByText('TOP_SECRET_PROMPT')).not.toBeInTheDocument();
    // All six original queues remain available.
    for (const key of Object.keys(FULL_CATEGORIES)) {
      expect(screen.getByTestId(`queue-total-${key}`)).toBeInTheDocument();
    }
  });

  it('renders empty delivery groups with explicit empty text', async () => {
    mockedWorkspace.summary.mockResolvedValue(response({
      as_of: '',
      categories: FULL_CATEGORIES,
      delivery: {
        risks: { total: 0, items: [] },
        runs: { total: 0, items: [] },
        evidence: { total: 0, items: [] },
      },
    }) as never);
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();

    expect(await screen.findByTestId('workspace-delivery')).toBeInTheDocument();
    expect(screen.getByTestId('delivery-empty-risks')).toBeInTheDocument();
    expect(screen.getByTestId('delivery-empty-runs')).toBeInTheDocument();
    expect(screen.getByTestId('delivery-empty-evidence')).toBeInTheDocument();
  });

  it('remains compatible with legacy summaries without delivery', async () => {
    mockedWorkspace.summary.mockResolvedValue(response({
      as_of: '2026-09-12T00:00:00',
      categories: FULL_CATEGORIES,
    }) as never);
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();

    expect(await screen.findByTestId('workspace-queues')).toBeInTheDocument();
    expect(screen.getByTestId('queue-total-to_approve')).toHaveTextContent('2');
    expect(screen.queryByTestId('workspace-delivery')).not.toBeInTheDocument();
    expect(screen.getByTestId('workspace-item-wi-1')).toBeInTheDocument();
  });

  it('only links flow-intervention risks with a project and falls back to unlinked rows', async () => {
    mockedWorkspace.summary.mockResolvedValue(response({
      as_of: '',
      categories: FULL_CATEGORIES,
      delivery: {
        risks: {
          total: 2,
          items: [
            { id: 'risk-flow', project_id: 'p-1', title: '流程风险', status: 'open', risk_type: 'flow_intervention' },
            { id: 'risk-untyped', project_id: 'p-1', title: '无类型风险', status: 'open' },
            { id: 'risk-no-project', project_id: '', title: '无项目风险', status: 'open', risk_type: 'flow_intervention' },
          ],
        },
        runs: { total: 1, items: [{ id: 'run-no-target', project_id: 'p-1', title: '无目标运行', status: 'failed' }] },
        evidence: { total: 1, items: [{ id: 'ev-no-target', project_id: 'p-1', title: '无目标证据', status: 'needs_validation' }] },
      },
    }) as never);
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();

    expect(await screen.findByTestId('workspace-delivery')).toBeInTheDocument();
    expect(screen.getByTestId('delivery-item-risks-risk-flow').getAttribute('href'))
      .toBe('/ai-governance?project_id=p-1&tab=interventions');
    // Missing/unknown risk_type is not treated as a flow intervention.
    expect(screen.queryByTestId('delivery-item-risks-risk-untyped')).not.toBeInTheDocument();
    expect(screen.queryByTestId('delivery-row-risks-risk-untyped')).not.toBeInTheDocument();
    // No project_id or work item target means no broken link.
    expect(screen.queryByTestId('delivery-item-risks-risk-no-project')).not.toBeInTheDocument();
    expect(screen.getByTestId('delivery-row-risks-risk-no-project')).toBeInTheDocument();
    expect(screen.queryByTestId('delivery-item-runs-run-no-target')).not.toBeInTheDocument();
    expect(screen.getByTestId('delivery-row-runs-run-no-target')).toBeInTheDocument();
    expect(screen.queryByTestId('delivery-item-evidence-ev-no-target')).not.toBeInTheDocument();
    expect(screen.getByTestId('delivery-row-evidence-ev-no-target')).toBeInTheDocument();
  });
});

/** Late responses from superseded requests must never overwrite newer data. */
describe('Workspace onboarding (UX01)', () => {
  it('shows the three-step guide and persists skip with a reopen path', async () => {
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    mockedWorkspace.onboarding.mockResolvedValue(response({
      visible: true,
      steps: [
        { key: 'project', done: false },
        { key: 'members', done: false },
        { key: 'work_items', done: false },
      ],
    }) as never);
    mockedWorkspace.updateOnboarding.mockResolvedValue(response({
      visible: false,
      steps: [
        { key: 'project', done: false },
        { key: 'members', done: false },
        { key: 'work_items', done: false },
      ],
    }) as never);
    renderPage();

    expect(await screen.findByTestId('workspace-onboarding')).toBeInTheDocument();
    expect(screen.getByTestId('onboarding-step-link-project').getAttribute('href')).toBe('/projects');
    expect(screen.getByTestId('onboarding-step-link-members').getAttribute('href')).toBe('/team');
    expect(screen.getByTestId('onboarding-step-link-work_items').getAttribute('href')).toBe('/work-items');
    await userEvent.click(screen.getByTestId('onboarding-skip'));
    expect(await screen.findByTestId('onboarding-reopen')).toBeInTheDocument();
    expect(mockedWorkspace.updateOnboarding).toHaveBeenCalledWith({ visible: false });
  });
});

describe('Workspace late response protection', () => {
  it('ignores an older list response that resolves after a newer refresh', async () => {
    let resolveFirst!: (value: AxiosResponse<unknown>) => void;
    const first = new Promise<AxiosResponse<unknown>>((resolve) => { resolveFirst = resolve; });
    mocked.list.mockReturnValueOnce(first as never);
    mocked.list.mockResolvedValueOnce(response(REAL_ITEMS));
    renderPage();

    await userEvent.click(screen.getAllByTestId('workspace-retry')[0]);
    expect(await screen.findByTestId('workspace-item-wi-1')).toBeInTheDocument();

    resolveFirst(response([{ id: 'stale-1', title: '迟到旧数据', type: 'bug', status: 'needs_triage', priority: 'low' }]));
    await waitFor(() => expect(screen.getByTestId('workspace-item-wi-1')).toBeInTheDocument());
    expect(screen.queryByTestId('workspace-item-stale-1')).not.toBeInTheDocument();
  });

  it('ignores an older list failure after a newer success', async () => {
    let rejectFirst!: (reason: Error) => void;
    const first = new Promise<AxiosResponse<unknown>>((_, reject) => { rejectFirst = reject; });
    mocked.list.mockReturnValueOnce(first as never);
    mocked.list.mockResolvedValueOnce(response(REAL_ITEMS));
    renderPage();

    await userEvent.click(screen.getAllByTestId('workspace-retry')[0]);
    expect(await screen.findByTestId('workspace-item-wi-1')).toBeInTheDocument();

    rejectFirst(new Error('late failure'));
    await waitFor(() => expect(screen.getByTestId('workspace-item-wi-1')).toBeInTheDocument());
    expect(screen.queryByTestId('workspace-stale')).not.toBeInTheDocument();
    expect(screen.queryByTestId('workspace-error')).not.toBeInTheDocument();
  });

  it('ignores an older summary response that resolves after a newer retry', async () => {
    let resolveFirst!: (value: AxiosResponse<unknown>) => void;
    const first = new Promise<AxiosResponse<unknown>>((resolve) => { resolveFirst = resolve; });
    mockedWorkspace.summary.mockReturnValueOnce(first as never);
    mockedWorkspace.summary.mockResolvedValueOnce(response({
      as_of: '',
      categories: { to_triage: { total: 7, items: [{ id: 'wi-9', title: '新队列' }] } },
    }) as never);
    mocked.list.mockResolvedValue(response(REAL_ITEMS));
    renderPage();

    await userEvent.click(screen.getAllByTestId('workspace-retry')[0]);
    expect(await screen.findByTestId('queue-total-to_triage')).toHaveTextContent('7');

    resolveFirst(response({
      as_of: '',
      categories: { to_triage: { total: 99, items: [{ id: 'old-1', title: '旧队列' }] } },
    }));
    await waitFor(() => expect(screen.getByTestId('queue-total-to_triage')).toHaveTextContent('7'));
    expect(screen.queryByTestId('queue-item-to_triage-old-1')).not.toBeInTheDocument();
  });
});
