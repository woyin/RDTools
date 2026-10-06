import { act, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';import AIProjectReports from '../../../features/projects/AIProjectReports';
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
});
