import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { managementReportsApi } from '../../../api/client';
import ManagementReports from '../../../features/projects/ManagementReports';

vi.mock('../../../api/client', () => ({
  managementReportsApi: { get: vi.fn(), exportCsv: vi.fn() },
}));

const response = <T,>(data: T) => ({ data });

beforeEach(() => {
  vi.resetAllMocks();
});

describe('project management reports', () => {
  it('shows server totals and distinguishes hours from story points', async () => {
    vi.mocked(managementReportsApi.get).mockResolvedValue(response({
      project_id: 'p1', date_from: '2026-09-28', date_to: '2026-09-30', as_of: '2026-09-30',
      visible_work_item_count: 2, visibility_complete: true,
      work_hours: {
        original_estimate_hours: 12, remaining_estimate_hours: 5, actual_hours: 2.5,
        unestimated_original_count: 0, unestimated_remaining_count: 0, unplanned_item_count: 0,
        daily_actual: [{ logged_date: '2026-09-29', hours: 2.5, log_count: 2 }],
        actual_by_person: [{ user_id: 'u1', user_name: 'Lee', hours: 2.5, log_count: 2 }],
      },
      workload: {
        members: [{
          user_id: 'u1', user_name: 'Lee', capacity_share: 0.5, capacity_hours: 4,
          planned_hours: 5, story_points: 3, overloaded: true, load_complete: true,
          visibility_complete: true, unknown_estimate_count: 0, unplanned_work_item_count: 0,
          overdue_work_item_count: 0, review_slots_used: 0, review_slots_capacity: null,
          review_slots_unplanned_count: 0,
        }],
        unassigned_work_item_count: 0, agent_work_item_count: 0, visibility_complete: true,
      },
      overdue_items: [], blocked_items: [], milestones: [],
      defects: {
        total: 1, by_type: { bug: 1 }, by_severity: { critical: 1 }, by_resolution: { fixed: 1 },
        by_status_category: { done: 1 }, by_priority: { high: 1 },
      },
      warnings: ['工时历史仅由实际工时记录按登记日期汇总。'],
    }) as never);

    render(<ManagementReports projectId="p1" />);

    expect(await screen.findByText('12 小时')).toBeInTheDocument();
    expect(screen.getAllByText('5 小时')).toHaveLength(2);
    expect(screen.getAllByText('2.5 小时')).toHaveLength(2);
    expect(screen.getByText('3')).toBeInTheDocument();
    expect(screen.getByText('超负荷')).toBeInTheDocument();
    expect(screen.getByText('critical')).toBeInTheDocument();
    expect(screen.getByText('fixed')).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('工时历史仅由实际工时记录');
    expect(managementReportsApi.get).toHaveBeenCalledWith('p1', expect.objectContaining({
      date_from: expect.any(String), date_to: expect.any(String), as_of: expect.any(String),
    }));
  });

  it('shows API errors without turning failed data into zero totals', async () => {
    vi.mocked(managementReportsApi.get).mockRejectedValue(new Error('offline'));
    render(<ManagementReports projectId="p1" />);

    expect(await screen.findByRole('alert')).toHaveTextContent('项目管理报表加载失败');
    expect(screen.queryByText('原始估算')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '导出 CSV' })).toBeDisabled();
  });
});
