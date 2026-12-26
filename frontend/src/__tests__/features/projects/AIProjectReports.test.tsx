import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AIProjectReports from '../../../features/projects/AIProjectReports';
import { aiApi, sprintsApi } from '../../../api/client';

vi.mock('../../../api/client', () => ({
  aiApi: {
    createProjectReportDraft: vi.fn(),
    getReportDraftTask: vi.fn(),
    cancelReportDraftTask: vi.fn(),
    listProjectReportDrafts: vi.fn(),
    updateProjectReportDraft: vi.fn(),
    decideProjectReportDraft: vi.fn(),
    listProjectReports: vi.fn(),
  },
  sprintsApi: { list: vi.fn() },
}));

const mockedAi = vi.mocked(aiApi);
const mockedSprints = vi.mocked(sprintsApi);

const response = <T,>(data: T) => ({ data }) as never;

const DRAFT_PAYLOAD = {
  report_type: 'weekly',
  date_from: '2026-09-30',
  date_to: '2026-10-06',
  as_of: '2026-10-06',
  metrics: { visible_work_item_count: 16, work_hours: { actual_hours: 0 } },
  narrative: {
    summary: '本报告期 {{period.start}} 至 {{period.end}} 共有 {{metrics.visible_work_item_count}} 个可见事项。',
    highlights: [{ text: '实际工时 {{metrics.work_hours.actual_hours}} 小时。', work_item_ids: [] }],
    risks: [],
    next_steps: [],
    rendered: {
      summary: '本报告期 2026-09-30 至 2026-10-06 共有 16 个可见事项。',
      highlights: [{ text: '实际工时 0 小时。', work_item_ids: [] }],
      risks: [],
      next_steps: [],
    },
    placeholders: {
      'metrics.visible_work_item_count': { value: '16', source: 'management 接口字段 metrics.visible_work_item_count' },
    },
  },
  references: [],
};

const DRAFT = { id: 'draft-1', revision: 1, status: 'pending', payload: DRAFT_PAYLOAD };

beforeEach(() => {
  vi.resetAllMocks();
  mockedSprints.list.mockResolvedValue(response([]));
  mockedAi.listProjectReportDrafts.mockResolvedValue(response([DRAFT]));
  mockedAi.listProjectReports.mockResolvedValue(response([]));
});

describe('AI project report review', () => {
  it('shows the server-rendered narrative and the metric behind every number', async () => {
    render(<AIProjectReports projectId="p1" />);

    expect(await screen.findByRole('button', { name: /周报 · 2026-09-30 · 草稿/ })).toBeInTheDocument();
    await act(async () => {
      screen.getByRole('button', { name: /周报 · 2026-09-30 · 草稿/ }).click();
    });

    // R8-R01: the reviewer reads rendered text, never a raw placeholder.
    const rendered = await screen.findByText('本报告期 2026-09-30 至 2026-10-06 共有 16 个可见事项。');
    expect(rendered).toBeInTheDocument();
    expect(rendered.textContent).not.toContain('{{');
    expect(screen.getByText('实际工时 0 小时。')).toBeInTheDocument();

    // ...and can see which management metric produced each number.
    expect(screen.getAllByText('{{metrics.visible_work_item_count}}').length).toBeGreaterThan(0);
    expect(screen.getByText('management 接口字段 metrics.visible_work_item_count')).toBeInTheDocument();
  });

  it('surfaces the real validation reason instead of an HTTP status', async () => {
    vi.useFakeTimers();
    try {
      mockedAi.createProjectReportDraft.mockResolvedValue(response({ task_id: 'task-1', status: 'queued' }));
      mockedAi.getReportDraftTask.mockResolvedValue(response({
        task_id: 'task-1',
        status: 'failed',
        draft_id: null,
        error_code: 'ai_invalid_project_report_narrative',
        error_detail: 'AI 报告生成失败（生成内容包含未经核实的数字，已拒绝）',
        attempt_count: 2,
        attempts: [
          { attempt: 1, reason: '生成内容包含未经核实的数字，已拒绝', outcome: 'rejected' },
          { attempt: 2, reason: '生成内容包含未经核实的数字，已拒绝', outcome: 'rejected' },
        ],
      }));

      render(<AIProjectReports projectId="p1" />);
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      expect(screen.getByRole('button', { name: '生成草稿' })).toBeInTheDocument();
      await act(async () => {
        screen.getByRole('button', { name: '生成草稿' }).click();
        await vi.advanceTimersByTimeAsync(0);
      });
      await act(async () => { await vi.advanceTimersByTimeAsync(2100); });

      const alert = screen.getByRole('alert');
      expect(alert).toHaveTextContent('未经核实的数字');
      expect(alert).toHaveTextContent('已自动重试 1 次');
      expect(alert).not.toHaveTextContent('HTTP 502');
    } finally {
      vi.useRealTimers();
    }
  });

  it('offers the pilot report type and submits a 30-day window without sprint_id', async () => {
    const user = userEvent.setup();
    mockedAi.createProjectReportDraft.mockResolvedValue(response({ task_id: 'task-pilot', status: 'queued' }));
    render(<AIProjectReports projectId="p1" />);

    const select = await screen.findByLabelText('报告类型');
    await user.selectOptions(select, 'pilot');
    expect(screen.getByText(/试点报告默认最近 30 天/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '生成草稿' }));

    expect(mockedAi.createProjectReportDraft).toHaveBeenCalledTimes(1);
    const body = mockedAi.createProjectReportDraft.mock.calls[0][0] as Record<string, unknown>;
    expect(body.report_type).toBe('pilot');
    expect(body.sprint_id).toBeUndefined();
    expect(typeof body.date_from).toBe('string');
    expect(typeof body.date_to).toBe('string');
    const from = new Date(String(body.date_from));
    const to = new Date(String(body.date_to));
    expect(Math.round((to.getTime() - from.getTime()) / 86_400_000)).toBe(29);
  });

  it('renders the finops segment with null fields as 未知 and hides it without authorization', async () => {
    const pilotDraft = {
      id: 'draft-pilot',
      revision: 1,
      status: 'pending',
      payload: {
        ...DRAFT_PAYLOAD,
        report_type: 'pilot',
        metrics: {
          visible_work_item_count: 3,
          work_hours: { actual_hours: 1 },
          finops: {
            window_days: 30,
            total_ai_tokens: 500,
            estimated_cost_usd: null,
            cost_status: 'unknown',
            drafts_generated: 1,
            drafts_adopted: 1,
            adoption_rate_pct: 100,
            completed_work_items: 2,
            cost_per_completed_item_usd: null,
            labor_hours: 4,
            labor_cost_usd: null,
            rework_hours: 0,
            rework_cost_usd: null,
            saved_hours: null,
            net_benefit_usd: null,
            roi_pct: null,
            benefit_hourly_rate_usd: null,
          },
        },
      },
    };
    mockedAi.listProjectReportDrafts.mockResolvedValue(response([pilotDraft]));
    const user = userEvent.setup();
    render(<AIProjectReports projectId="p1" />);

    await user.click(await screen.findByRole('button', { name: /试点报告 · 2026-09-30 · 草稿/ }));
    const block = await screen.findByTestId('report-finops');
    expect(block).toHaveTextContent('部分未知');
    expect(block).toHaveTextContent('AI 成本估算：未知');
    expect(block).toHaveTextContent('人工成本：未知');
    expect(block).toHaveTextContent('返工工时：0.00 h');
    expect(block).toHaveTextContent('ROI：未知');
    expect(block).not.toHaveTextContent('$0.00');
  });

  it('explains that the finops segment is hidden when the viewer lacks ai_finops', async () => {
    const hiddenDraft = {
      id: 'draft-hidden',
      revision: 1,
      status: 'pending',
      payload: {
        ...DRAFT_PAYLOAD,
        report_type: 'pilot',
        metrics: { visible_work_item_count: 3, work_hours: { actual_hours: 1 } },
      },
    };
    mockedAi.listProjectReportDrafts.mockResolvedValue(response([hiddenDraft]));
    const user = userEvent.setup();
    render(<AIProjectReports projectId="p1" />);

    await user.click(await screen.findByRole('button', { name: /试点报告 · 2026-09-30 · 草稿/ }));
    expect(await screen.findByText(/未获得 ai_finops 查看授权/)).toBeInTheDocument();
    expect(screen.queryByTestId('report-finops')).not.toBeInTheDocument();
  });

  it('blocks a weekly window longer than 7 days before calling the API', async () => {
    const user = userEvent.setup();
    render(<AIProjectReports projectId="p1" />);
    await user.selectOptions(await screen.findByLabelText('报告类型'), 'weekly');
    const from = screen.getByLabelText('开始日期') as HTMLInputElement;
    const to = screen.getByLabelText('结束日期') as HTMLInputElement;
    expect(Math.round((Date.parse(to.value) - Date.parse(from.value)) / 86_400_000)).toBe(6);
    await user.clear(from);
    await user.type(from, '2026-01-01');
    await user.clear(to);
    await user.type(to, '2026-01-20');
    await user.click(screen.getByRole('button', { name: '生成草稿' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('周报日期区间最多 7 天');
    expect(mockedAi.createProjectReportDraft).not.toHaveBeenCalled();
  });

  it('blocks a pilot window longer than 366 days before calling the API', async () => {
    const user = userEvent.setup();
    render(<AIProjectReports projectId="p1" />);
    await user.selectOptions(await screen.findByLabelText('报告类型'), 'pilot');
    const from = screen.getByLabelText('开始日期') as HTMLInputElement;
    const to = screen.getByLabelText('结束日期') as HTMLInputElement;
    await user.clear(from);
    await user.type(from, '2024-01-01');
    await user.clear(to);
    await user.type(to, '2026-01-01');
    await user.click(screen.getByRole('button', { name: '生成草稿' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('试点报告日期区间最长 366 天');
    expect(mockedAi.createProjectReportDraft).not.toHaveBeenCalled();
  });
});
