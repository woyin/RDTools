import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ProjectWorkload from '../../../features/projects/ProjectWorkload';
import { projectsApi, sprintsApi, teamsApi } from '../../../api/client';

vi.mock('../../../api/client', () => ({
  projectsApi: { get: vi.fn(), update: vi.fn(), workload: vi.fn() },
  sprintsApi: { listCapacities: vi.fn(), upsertCapacity: vi.fn() },
  teamsApi: { listUsers: vi.fn() },
}));

const mockedProjects = vi.mocked(projectsApi);
const mockedSprints = vi.mocked(sprintsApi);
const mockedTeams = vi.mocked(teamsApi);

function response<T>(data: T) {
  return { data } as never;
}

const WORKLOAD = {
  project_id: 'project-1',
  date_from: '2026-10-01',
  date_to: '2026-10-14',
  as_of: '2026-10-01',
  working_days: [0, 1, 2, 3, 4],
  visibility_complete: true,
  unassigned_work_item_count: 1,
  agent_work_item_count: 1,
  members: [{
    user_id: 'user-1',
    user_name: 'Alice',
    capacity_share: 0.5,
    capacity_hours: 20,
    planned_hours: 24,
    story_points: 5,
    overloaded: true,
    load_complete: true,
    visibility_complete: true,
    unknown_estimate_count: 0,
    unplanned_work_item_count: 0,
    overdue_work_item_count: 0,
    review_slots_used: 1,
    review_slots_capacity: 2,
    review_slots_unplanned_count: 0,
  }],
};

beforeEach(() => {
  // The page derives its default window from "today"; freeze only Date so the
  // fixtures stay stable across month boundaries, while waitFor keeps real
  // timers. 2026-10-30 is later than the fixture window and earlier than the
  // date the refresh test selects.
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date('2026-10-30T12:00:00Z'));
  vi.clearAllMocks();
  mockedProjects.get.mockResolvedValue(response({ working_days: [0, 1, 2, 3, 4], block_on_dependencies: false }));
  mockedProjects.workload.mockResolvedValue(response(WORKLOAD));
  mockedProjects.update.mockResolvedValue(response({ working_days: [0, 1, 2, 3, 4, 5] }));
  mockedTeams.listUsers.mockResolvedValue(response([
    { id: 'user-1', username: 'alice', full_name: 'Alice', role: 'member', user_kind: 'human' },
    { id: 'agent-1', username: 'agent', full_name: 'Agent', role: 'member', user_kind: 'agent' },
  ]));
  mockedSprints.listCapacities.mockResolvedValue(response([{
    id: 'capacity-1',
    project_id: 'project-1',
    sprint_id: null,
    user_id: 'user-1',
    capacity_kind: 'human',
    available_hours_per_day: 8,
    capacity_share: 0.5,
    unavailable_dates: ['2026-10-02'],
    max_review_slots: 2,
    revision: 3,
  }]));
  mockedSprints.upsertCapacity.mockResolvedValue(response({ revision: 4 }));
});

afterEach(() => {
  vi.useRealTimers();
});

describe('ProjectWorkload', () => {
  it('shows date-range load and saves project working days and member capacity', async () => {
    const user = userEvent.setup();
    render(<ProjectWorkload projectId="project-1" />);

    expect(await screen.findByText('24 小时')).toBeInTheDocument();
    expect(screen.getByText('超负荷')).toBeInTheDocument();
    expect(screen.getByText('20 小时')).toBeInTheDocument();
    expect(screen.queryByText('Agent')).not.toBeInTheDocument();

    await user.click(screen.getByLabelText('周六工作日'));
    await user.click(screen.getByLabelText('未完成前置事项时禁止开始或完成'));
    await user.click(screen.getByRole('button', { name: '保存项目规则' }));
    await waitFor(() => expect(mockedProjects.update).toHaveBeenCalledWith(
      'project-1', { working_days: [0, 1, 2, 3, 4, 5], block_on_dependencies: true },
    ));

    await user.clear(screen.getByLabelText('Alice 项目容量份额（%）'));
    await user.type(screen.getByLabelText('Alice 项目容量份额（%）'), '75');
    await user.type(screen.getByLabelText('Alice 添加不可用日期'), '2026-10-05');
    await user.click(screen.getByRole('button', { name: '添加日期' }));
    await user.click(screen.getByRole('button', { name: '保存 Alice 容量' }));

    await waitFor(() => expect(mockedSprints.upsertCapacity).toHaveBeenCalledWith(
      'project-1',
      {
        user_id: 'user-1',
        available_hours_per_day: 8,
        capacity_share: 0.75,
        unavailable_dates: ['2026-10-02', '2026-10-05'],
        max_review_slots: 2,
        expected_revision: 3,
      },
    ));
  });

  it('locks configuration until delayed reads settle and saves the user choice afterward', async () => {
    const user = userEvent.setup();
    let resolveProject!: (value: ReturnType<typeof response>) => void;
    mockedProjects.get.mockImplementationOnce(() => new Promise((resolve) => { resolveProject = resolve; }));
    render(<ProjectWorkload projectId="project-1" />);

    const dependencyRule = screen.getByLabelText('未完成前置事项时禁止开始或完成');
    const saveRules = screen.getByRole('button', { name: '保存项目规则' });
    expect(dependencyRule).toBeDisabled();
    expect(screen.getByLabelText('周六工作日')).toBeDisabled();
    expect(saveRules).toBeDisabled();
    expect(screen.getByLabelText('开始日期')).toBeEnabled();
    await user.click(dependencyRule);
    await user.click(saveRules);
    expect(mockedProjects.update).not.toHaveBeenCalled();

    await act(async () => {
      resolveProject(response({ working_days: [0, 1, 2, 3, 4], block_on_dependencies: false }));
    });
    await waitFor(() => expect(dependencyRule).toBeEnabled());
    expect(screen.getByLabelText('Alice 每日工时')).toBeEnabled();
    await user.click(dependencyRule);
    await user.click(saveRules);
    await waitFor(() => expect(mockedProjects.update).toHaveBeenCalledWith(
      'project-1', { working_days: [0, 1, 2, 3, 4], block_on_dependencies: true },
    ));
  });

  it('locks previously loaded settings and capacity during a date-range refresh', async () => {
    render(<ProjectWorkload projectId="project-1" />);
    const dependencyRule = screen.getByLabelText('未完成前置事项时禁止开始或完成');
    await waitFor(() => expect(dependencyRule).toBeEnabled());
    let resolveProject!: (value: ReturnType<typeof response>) => void;
    mockedProjects.get.mockImplementationOnce(() => new Promise((resolve) => { resolveProject = resolve; }));
    fireEvent.change(screen.getByLabelText('开始日期'), { target: { value: '2026-11-01' } });
    expect(dependencyRule).toBeDisabled();
    expect(screen.getByLabelText('Alice 每日工时')).toBeDisabled();
    expect(screen.getByRole('button', { name: '保存 Alice 容量' })).toBeDisabled();
    expect(screen.getByLabelText('开始日期')).toBeEnabled();
    await act(async () => {
      resolveProject(response({ working_days: [0, 1, 2, 3, 4], block_on_dependencies: true }));
    });
    await waitFor(() => expect(dependencyRule).toBeEnabled());
    expect(dependencyRule).toBeChecked();
    expect(screen.getByLabelText('Alice 每日工时')).toBeEnabled();
  });

  it('locks project rules and member capacity when configuration cannot be loaded', async () => {
    mockedProjects.get.mockRejectedValueOnce(new Error('configuration unavailable'));
    render(<ProjectWorkload projectId="project-1" />);
    expect(await screen.findByRole('alert')).toHaveTextContent('项目设置加载失败');
    expect(screen.getByLabelText('未完成前置事项时禁止开始或完成')).toBeDisabled();
    expect(screen.getByRole('button', { name: '保存项目规则' })).toBeDisabled();
    expect(screen.getByLabelText('Alice 每日工时')).toBeDisabled();
    expect(screen.getByRole('button', { name: '保存 Alice 容量' })).toBeDisabled();
    expect(screen.getByLabelText('开始日期')).toBeEnabled();
  });

  it('warns when the caller cannot see every project work item', async () => {
    mockedProjects.workload.mockResolvedValue(response({
      ...WORKLOAD,
      visibility_complete: false,
      members: [{ ...WORKLOAD.members[0], visibility_complete: false, overloaded: null }],
    }));
    render(<ProjectWorkload projectId="project-1" />);

    expect(await screen.findByRole('alert')).toHaveTextContent('部分事项不可见');
    expect(screen.getByText('无法判断')).toBeInTheDocument();
  });
});
