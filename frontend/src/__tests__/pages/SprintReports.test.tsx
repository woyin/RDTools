import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { aiApi, projectsApi, sprintReportsApi, sprintsApi } from '../../api/client';
import SprintReports from '../../pages/SprintReports';

vi.mock('../../api/client', () => ({
  aiApi: {
    listProjectReportDrafts: vi.fn(),
    listProjectReports: vi.fn(),
  },
  projectsApi: { list: vi.fn() },
  sprintsApi: { list: vi.fn() },
  sprintReportsApi: {
    burndown: vi.fn(),
    burnup: vi.fn(),
    velocity: vi.fn(),
    cumulativeFlow: vi.fn(),
  },
}));

vi.mock('../../components/charts/BurndownChart', () => ({
  default: ({ data }: { data: unknown }) => <pre data-testid="burndown-chart">{JSON.stringify(data)}</pre>,
}));
vi.mock('../../components/charts/BurnupChart', () => ({
  default: ({ data }: { data: unknown }) => <pre data-testid="burnup-chart">{JSON.stringify(data)}</pre>,
}));
vi.mock('../../components/charts/VelocityChart', () => ({
  default: ({ data }: { data: unknown }) => <pre data-testid="velocity-chart">{JSON.stringify(data)}</pre>,
}));
vi.mock('../../components/charts/CumulativeFlowChart', () => ({
  default: ({ data }: { data: unknown }) => <pre data-testid="flow-chart">{JSON.stringify(data)}</pre>,
}));
vi.mock('../../features/projects/ManagementReports', () => ({
  default: () => <div data-testid="management-reports" />,
}));

const response = <T,>(data: T) => ({ data });

beforeEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, '', '/sprint-reports?project_id=p1&sprint_id=s2');
  vi.mocked(aiApi.listProjectReportDrafts).mockResolvedValue(response([]) as never);
  vi.mocked(aiApi.listProjectReports).mockResolvedValue(response([]) as never);
  vi.mocked(projectsApi.list).mockResolvedValue(response([{ id: 'p1', name: '研发项目', key: 'RD' }]) as never);
  vi.mocked(sprintsApi.list).mockResolvedValue(response([
    { id: 's1', name: '第一迭代' },
    { id: 's2', name: '当前迭代' },
  ]) as never);
  vi.mocked(sprintReportsApi.burndown).mockResolvedValue(response({
    ideal_line: [{ date: '2026-09-28', points: 10 }],
    actual_line: [{ date: '2026-09-28', points: 8, unknown_story_points_count: 1 }],
    scope_change_line: [{
      date: '2026-09-29', added_items: 1, added_points: 4, added_unknown_story_points_count: 0,
      removed_items: 0, removed_points: 0, removed_unknown_story_points_count: 0,
      estimate_adjustment_points: 0, unknown_estimate_adjustment_count: 0, net_scope_points: 4,
    }],
    history_warning: '有 1 项缺少故事点估算',
  }) as never);
  vi.mocked(sprintReportsApi.burnup).mockResolvedValue(response({ scope_line: [], completed_line: [], scope_change_line: [], history_warning: null }) as never);
  vi.mocked(sprintReportsApi.cumulativeFlow).mockResolvedValue(response({ data_points: [], history_warning: null }) as never);
  vi.mocked(sprintReportsApi.velocity).mockResolvedValue(response({ sprints: [], average_velocity: null, history_warning: null }) as never);
});

afterEach(() => {
  window.history.replaceState(null, '', '/');
});

describe('sprint reports use persisted project history', () => {
  it('honors the selected project and sprint, shows scope changes and chart warnings', async () => {
    render(<SprintReports />);

    expect(await screen.findAllByText('当前迭代')).toHaveLength(2);
    // Sprint selection renders before its report-loading effect has run.
    // Wait for report data rather than treating the selected label as loaded.
    expect(await screen.findByText('有 1 项缺少故事点估算')).toBeInTheDocument();
    expect(sprintsApi.list).toHaveBeenCalledWith('p1');
    expect(sprintReportsApi.burndown).toHaveBeenCalledWith('s2');
    expect(sprintReportsApi.burnup).toHaveBeenCalledWith('s2');
    expect(sprintReportsApi.cumulativeFlow).toHaveBeenCalledWith('s2');
    expect(sprintReportsApi.velocity).toHaveBeenCalledWith('p1');
    expect(screen.getByTestId('burndown-chart')).toHaveTextContent('"ideal":10,"actual":8');
    expect(screen.getByText('范围变化（相邻快照对账）')).toBeInTheDocument();
  });

  it('shows a real empty state when a project has no sprints', async () => {
    vi.mocked(sprintsApi.list).mockResolvedValue(response([]) as never);
    render(<SprintReports />);

    expect(await screen.findByText('该项目暂无迭代，报告数据不可用。')).toBeInTheDocument();
    expect(sprintReportsApi.burndown).not.toHaveBeenCalled();
    expect(screen.queryByText('Sprint 1')).not.toBeInTheDocument();
  });

  it('keeps the global project selection in sync with the report scope', async () => {
    vi.mocked(projectsApi.list).mockResolvedValue(response([
      { id: 'p1', name: '研发项目', key: 'RD' },
      { id: 'p2', name: '交付项目', key: 'DL' },
    ]) as never);
    render(<SprintReports />);

    await screen.findByRole('option', { name: '当前迭代' });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '项目' }), 'p2');

    await waitFor(() => expect(sprintsApi.list).toHaveBeenLastCalledWith('p2'));
    expect(localStorage.getItem('selectedProjectId')).toBe('p2');
    expect(new URLSearchParams(window.location.search).get('project_id')).toBe('p2');
    expect(new URLSearchParams(window.location.search).has('sprint_id')).toBe(false);
  });
});
