import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

const { ganttApi, projectsApi, workItemsApi } = vi.hoisted(() => ({
  ganttApi: { getMigrationReport: vi.fn() },
  projectsApi: { timeline: vi.fn(), createMilestone: vi.fn() },
  workItemsApi: { update: vi.fn() },
}));

vi.mock('../../../api/client', () => ({ ganttApi, projectsApi, workItemsApi }));
import ProjectTimeline from '../../../features/projects/ProjectTimeline';

const TIMELINE = {
  project_id: 'project-1',
  undated_item_count: 0,
  milestones: [{ id: 'milestone-1', name: 'Beta', status: 'open', due_date: '2026-10-20T00:00:00' }],
  dependencies: [{
    id: 'link-1', source_id: 'item-1', target_id: 'item-2',
    source_title: '前置', target_title: '后置',
  }],
  items: [{
    id: 'item-1', key: 'PROJ-1', title: '前置', type: 'task', status: 'in_progress',
    status_category: 'in_progress', revision: 4, owner_name: 'Alice',
    start_date: '2026-10-01', due_date: '2026-10-04', milestone_id: null,
  }, {
    id: 'item-2', key: 'PROJ-2', title: '后置', type: 'task', status: 'needs_triage',
    status_category: 'todo', revision: 2, parent_key: 'PROJ-1', parent_title: '前置',
    start_date: '2026-10-05', due_date: '2026-10-10', milestone_id: 'milestone-1',
  }],
};

function renderTimeline() {
  return render(
    <MemoryRouter>
      <ProjectTimeline projectId="project-1" />
    </MemoryRouter>,
  );
}

describe('ProjectTimeline', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    projectsApi.timeline.mockResolvedValue({ data: TIMELINE });
    ganttApi.getMigrationReport.mockResolvedValue({ data: {
      tasks: {
        total: 1, mapped: 0, mapped_with_notes: 0, unmapped: 1,
        items: [{ legacy_id: 'old-task-1', title: '旧汇总', mapping_status: 'unmapped', notes: '缺少目标事项' }],
      },
      dependencies: { total: 0, projected: 0, compatibility_only: 0, items: [] },
    } });
    projectsApi.createMilestone.mockResolvedValue({ data: {} });
    workItemsApi.update.mockResolvedValue({ data: {
      id: 'item-2', revision: 3, start_date: '2026-10-06',
      due_date: '2026-10-11', milestone_id: 'milestone-1',
    } });
  });

  it('shows canonical owners, hierarchy, milestones and dependency direction', async () => {
    renderTimeline();
    expect(await screen.findByTestId('timeline-item-PROJ-1')).toHaveTextContent('Alice');
    expect(screen.getByTestId('timeline-item-PROJ-2')).toHaveTextContent('上级：PROJ-1 前置');
    expect(screen.getByTestId('project-timeline')).toHaveTextContent('Beta');
    expect(screen.getByTestId('timeline-dependency-link-1')).toHaveTextContent('前置阻塞 →后置');
    expect(await screen.findByText('旧汇总')).toBeInTheDocument();
    expect(screen.getByText('缺少目标事项')).toBeInTheDocument();
  });

  it('saves dates and milestone through the WorkItem revision', async () => {
    const user = userEvent.setup();
    renderTimeline();

    const start = await screen.findByLabelText('PROJ-2 开始日期');
    await user.clear(start);
    await user.type(start, '2026-10-06');
    const due = screen.getByLabelText('PROJ-2 截止日期');
    await user.clear(due);
    await user.type(due, '2026-10-11');
    await user.click(within(screen.getByTestId('timeline-item-PROJ-2')).getByRole('button', { name: '保存' }));

    await waitFor(() => expect(workItemsApi.update).toHaveBeenCalledWith('item-2', {
      start_date: '2026-10-06',
      due_date: '2026-10-11',
      milestone_id: 'milestone-1',
      expected_revision: 2,
    }));
    expect(await screen.findByText('PROJ-2 的计划已保存')).toBeInTheDocument();
  });
});
