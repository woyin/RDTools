/** D13 & T05: Sprints page tests — AI schedule suggestion review and adoption,
 * mixed-team capacity overview display, and independent reviewer assignment.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import Sprints from '../../pages/Sprints';
import { sprintsApi, aiApi, teamsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  sprintsApi: {
    list: vi.fn(),
    listItems: vi.fn(),
    create: vi.fn(),
    updateItem: vi.fn(),
    applyScheduleSuggestion: vi.fn(),
    getScheduleSuggestion: vi.fn(),
    scheduleAdoptionFeedback: vi.fn(),
    getScheduleAdoptionFeedback: vi.fn(),
    listCapacities: vi.fn(),
    upsertCapacity: vi.fn(),
  },
  aiApi: {
    suggestSchedule: vi.fn(),
  },
  teamsApi: {
    listUsers: vi.fn(),
    listMembers: vi.fn(),
  },
}));

const mockedSprints = vi.mocked(sprintsApi);
const mockedAi = vi.mocked(aiApi);
const mockedTeams = vi.mocked(teamsApi);

function response<T>(data: T): AxiosResponse<T> {
  return { data } as unknown as AxiosResponse<T>;
}

const SAMPLE_SPRINTS = [
  {
    id: 'sprint-1',
    name: 'Sprint 1 - 核心功能',
    status: '进行中',
    start_date: '2026-09-01',
    end_date: '2026-09-14',
    goal: '交付排期与执行能力',
    items: [
      {
        id: 'item-101',
        title: '已有排期任务',
        status: '进行中',
        assignee: '张工',
        type: '需求',
        reviewer_id: null,
      },
    ],
  },
];

const SAMPLE_CAPACITIES = [
  {
    id: 'cap-1',
    project_id: 'proj-123',
    user_id: 'user-human-1',
    capacity_kind: 'human',
    available_hours_per_day: 7.5,
    capacity_share: 1,
    max_review_slots: 3,
    revision: 1,
  },
  {
    id: 'cap-2',
    project_id: 'proj-123',
    user_id: 'user-agent-1',
    capacity_kind: 'agent',
    max_concurrency: 4,
    token_budget: 150000,
    revision: 1,
  },
];

const SAMPLE_USERS = [
  {
    id: 'user-human-1',
    username: 'li',
    full_name: '李工程师',
    user_kind: 'human',
    role: 'member',
  },
  {
    id: 'user-agent-1',
    username: 'claude-agent',
    full_name: 'Claude Code Agent',
    user_kind: 'agent',
    role: 'member',
  },
];

const SAMPLE_SUGGESTION_RESPONSE = {
  suggestion_id: 'sug-999',
  suggestion: {
    assignments: [
      {
        item_id: 'wi-1',
        title: '用户身份验证模块',
        assignee_id: 'user-human-1',
        assignee_name: '李工程师',
        assignee_kind: 'human',
        item_type: 'task',
        reason: '领域知识最熟悉',
      },
      {
        item_id: 'wi-2',
        title: '单元测试补齐与自动化',
        assignee_id: 'user-agent-1',
        assignee_name: 'Claude Code Agent',
        assignee_kind: 'agent',
        item_type: 'task',
        reason: '高重复性编码工作',
      },
    ],
    candidate_versions: {
      'wi-1': 3,
      'wi-2': 1,
    },
    risks: ['Claude Code Agent 当前处于高并发阶段，需注意排队'],
  },
};

/** The backend persists the verified plan under the plan key (schedule_drafts.py). */
const SAMPLE_PLAN_SUGGESTION_RESPONSE = {
  suggestion_id: 'sug-plan',
  suggestion: {
    plan: {
      assignments: SAMPLE_SUGGESTION_RESPONSE.suggestion.assignments,
      candidate_versions: SAMPLE_SUGGESTION_RESPONSE.suggestion.candidate_versions,
      risks: SAMPLE_SUGGESTION_RESPONSE.suggestion.risks,
    },
    candidate_versions: {},
    current_sprint_items: [],
    generation: { mode: 'stub', model: null },
  },
};

function renderPage() {
  localStorage.setItem('selectedProjectId', 'proj-123');
  return render(
    <MemoryRouter>
      <Sprints />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedSprints.list.mockResolvedValue(response(SAMPLE_SPRINTS));
  mockedSprints.listItems.mockResolvedValue(response([
    {
      id: 'item-101',
      work_item_id: 'wi-101',
      title: '已有排期任务',
      status: 'in_progress',
      work_item_status: 'in_progress',
      item_type: 'requirement',
      assignee_id: null,
      work_item_owner_id: 'user-human-1',
      reviewer_id: null,
    },
  ]));
  mockedSprints.listCapacities.mockResolvedValue(response(SAMPLE_CAPACITIES as never));
  mockedTeams.listUsers.mockResolvedValue(response(SAMPLE_USERS as never));
  mockedTeams.listMembers.mockResolvedValue(response([
    { id: 'member-1', project_id: 'proj-123', user_id: 'user-human-1', role: 'member', username: 'li', full_name: '李工程师', user_kind: 'human' },
    { id: 'member-2', project_id: 'proj-123', user_id: 'user-agent-1', role: 'member', username: 'claude-agent', full_name: 'Claude Code Agent', user_kind: 'agent' },
  ] as never));
});

describe('Sprints page schedule suggestion review and adoption (D13 & T05)', () => {
  it('opens suggestion drawer and displays human vs agent executor tags and versions', async () => {
    mockedAi.suggestSchedule.mockResolvedValue(response(SAMPLE_SUGGESTION_RESPONSE));
    const user = userEvent.setup();
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Sprint 1 - 核心功能')).toBeInTheDocument();
    });

    const triggerBtn = screen.getByRole('button', { name: /AI 排期建议/ });
    await user.click(triggerBtn);

    await waitFor(() => {
      expect(screen.getByTestId('schedule-suggestion-drawer')).toBeInTheDocument();
      expect(mockedAi.suggestSchedule).toHaveBeenCalledWith({
        project_id: 'proj-123',
        sprint_id: 'sprint-1',
      });
      // Verify item titles and badges
      expect(screen.getByText('用户身份验证模块')).toBeInTheDocument();
      expect(screen.getByText('单元测试补齐与自动化')).toBeInTheDocument();
      expect(screen.getByText('Human')).toBeInTheDocument();
      expect(screen.getByText('Agent')).toBeInTheDocument();
      expect(screen.getByText('v3')).toBeInTheDocument();
      expect(screen.getByText('v1')).toBeInTheDocument();
      expect(screen.getByText(/高并发阶段/)).toBeInTheDocument();
    });
  });

  it('renders mixed-team capacity overview bar with human and agent separation (T05)', async () => {
    renderPage();
    await waitFor(() => {
      expect(screen.getByTestId('capacity-overview-bar')).toBeInTheDocument();
      expect(screen.getByText(/项目人类可用工时/)).toBeInTheDocument();
      expect(screen.getByText('7.5h')).toBeInTheDocument();
      expect(screen.getByText('3')).toBeInTheDocument(); // review slots
      expect(screen.getByText(/Agent 并发上限/)).toBeInTheDocument();
      expect(screen.getByText('4')).toBeInTheDocument(); // concurrency
      expect(screen.getByText('150k')).toBeInTheDocument(); // token budget
    });
  });

  it('allows selecting human members as independent reviewer and calls updateItem (T05)', async () => {
    mockedSprints.updateItem.mockResolvedValue(response({ id: 'item-101' }));
    const user = userEvent.setup();
    renderPage();

    await waitFor(() => screen.getByText('Sprint 1 - 核心功能'));
    // Click sprint item to expand items
    await user.click(screen.getByText('Sprint 1 - 核心功能'));

    await waitFor(() => screen.getByText('已有排期任务'));

    const reviewerSelect = screen.getByLabelText('评审人-item-101');
    expect(reviewerSelect).toBeInTheDocument();

    // Ensure human member李工程师 is an option, but Claude Code Agent is NOT an option (agents cannot review)
    expect(within(reviewerSelect).getByRole('option', { name: '李工程师' })).toBeInTheDocument();
    expect(within(reviewerSelect).queryByRole('option', { name: 'Claude Code Agent' })).not.toBeInTheDocument();

    await user.selectOptions(reviewerSelect, 'user-human-1');

    await waitFor(() => {
      expect(mockedSprints.updateItem).toHaveBeenCalledWith(
        'sprint-1',
        'item-101',
        { reviewer_id: 'user-human-1' },
      );
    });
  });

  it('assigns and clears an executor without changing the work item owner', async () => {
    mockedSprints.updateItem.mockResolvedValue(response({ id: 'item-101' }));
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByText('Sprint 1 - 核心功能'));
    const executorSelect = await screen.findByLabelText('执行者-item-101');
    expect(within(executorSelect).getByRole('option', { name: '李工程师' })).toBeInTheDocument();
    expect(within(executorSelect).getByRole('option', { name: /Claude Code Agent（Agent）/ })).toBeInTheDocument();

    await user.selectOptions(executorSelect, 'user-agent-1');
    await waitFor(() => expect(mockedSprints.updateItem).toHaveBeenLastCalledWith(
      'sprint-1', 'item-101', { assignee_id: 'user-agent-1' },
    ));

    await user.selectOptions(executorSelect, '');
    await waitFor(() => expect(mockedSprints.updateItem).toHaveBeenLastCalledWith(
      'sprint-1', 'item-101', { assignee_id: null },
    ));
  });

  it('atomically adopts schedule suggestion and refreshes sprint items on success', async () => {
    mockedAi.suggestSchedule.mockResolvedValue(response(SAMPLE_SUGGESTION_RESPONSE));
    mockedSprints.applyScheduleSuggestion.mockResolvedValue(response({ success: true, count: 2 }));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('button', { name: /AI 排期建议/ }));
    await waitFor(() => screen.getByRole('button', { name: /原子采纳排期/ }));

    await user.click(screen.getByRole('button', { name: /原子采纳排期/ }));

    await waitFor(() => {
      expect(mockedSprints.applyScheduleSuggestion).toHaveBeenCalledWith(
        'sprint-1',
        'sug-999',
        expect.objectContaining({
          assignments: expect.any(Array),
        }),
      );
      expect(screen.getByTestId('adopt-success-banner')).toBeInTheDocument();
      expect(screen.getByText('排期方案已成功原子采纳并生效！')).toBeInTheDocument();
    });
  });

  it('handles 409 conflict when work item revision drifted and shows refresh affordance', async () => {
    mockedAi.suggestSchedule.mockResolvedValue(response(SAMPLE_SUGGESTION_RESPONSE));
    mockedSprints.applyScheduleSuggestion.mockRejectedValue({
      response: {
        status: 409,
        data: { detail: '事项已被其他人更新，建议基于旧版本，请重新获取建议' },
      },
    });
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('button', { name: /AI 排期建议/ }));
    await waitFor(() => screen.getByRole('button', { name: /原子采纳排期/ }));

    await user.click(screen.getByRole('button', { name: /原子采纳排期/ }));

    await waitFor(() => {
      expect(screen.getByText('事项版本冲突')).toBeInTheDocument();
      expect(screen.getByText(/事项已被其他人更新/)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /刷新并重新获取建议/ })).toBeInTheDocument();
    });

    // Does not show success
    expect(screen.queryByTestId('adopt-success-banner')).not.toBeInTheDocument();
  });
});

describe('Sprints page F5 per-entry schedule adoption', () => {
  it('renders assignments from plan.assignments', async () => {
    mockedAi.suggestSchedule.mockResolvedValue(response(SAMPLE_PLAN_SUGGESTION_RESPONSE));
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /AI 排期建议/ }));

    await waitFor(() => {
      expect(screen.getByTestId('suggested-item-wi-1')).toBeInTheDocument();
      expect(screen.getByTestId('suggested-item-wi-2')).toBeInTheDocument();
      expect(screen.getByText('用户身份验证模块')).toBeInTheDocument();
      expect(screen.getByText('v3')).toBeInTheDocument();
    });
  });

  it('submits only checked entries with operation_id', async () => {
    mockedAi.suggestSchedule.mockResolvedValue(response(SAMPLE_PLAN_SUGGESTION_RESPONSE));
    mockedSprints.applyScheduleSuggestion.mockResolvedValue(response({ created: [], updated: [], receipt_id: 'r-1' }));
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /AI 排期建议/ }));
    await screen.findByTestId('suggested-item-wi-1');

    // Everything starts checked; uncheck the agent item.
    expect(screen.getByLabelText('选择建议 用户身份验证模块')).toBeChecked();
    await user.click(screen.getByLabelText('选择建议 单元测试补齐与自动化'));
    await user.click(screen.getByRole('button', { name: /原子采纳排期/ }));

    await waitFor(() => expect(mockedSprints.applyScheduleSuggestion).toHaveBeenCalledWith(
      'sprint-1',
      'sug-plan',
      {
        operation_id: expect.any(String),
        assignments: [{ item_id: 'wi-1', assignee_id: 'user-human-1', replace_existing: false }],
      },
    ));
  });

  it('lets user change assignee', async () => {
    mockedAi.suggestSchedule.mockResolvedValue(response(SAMPLE_PLAN_SUGGESTION_RESPONSE));
    mockedSprints.applyScheduleSuggestion.mockResolvedValue(response({ created: [], updated: [], receipt_id: 'r-1' }));
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /AI 排期建议/ }));
    await screen.findByTestId('suggested-item-wi-1');

    const select = screen.getByLabelText('执行者建议 用户身份验证模块');
    expect(within(select).getByRole('option', { name: /Claude Code Agent（Agent）/ })).toBeInTheDocument();
    await user.selectOptions(select, 'user-agent-1');
    await user.click(screen.getByRole('button', { name: /原子采纳排期/ }));

    await waitFor(() => expect(mockedSprints.applyScheduleSuggestion).toHaveBeenCalledWith(
      'sprint-1',
      'sug-plan',
      expect.objectContaining({
        assignments: [
          { item_id: 'wi-1', assignee_id: 'user-agent-1', replace_existing: true },
          { item_id: 'wi-2', assignee_id: 'user-agent-1', replace_existing: false },
        ],
      }),
    ));
  });

  it('keeps edits after atomic failure', async () => {
    mockedAi.suggestSchedule.mockResolvedValue(response(SAMPLE_PLAN_SUGGESTION_RESPONSE));
    mockedSprints.applyScheduleSuggestion.mockRejectedValue({
      response: { status: 422, data: { detail: '执行者必须是该项目成员' } },
    });
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /AI 排期建议/ }));
    await screen.findByTestId('suggested-item-wi-1');

    await user.click(screen.getByLabelText('选择建议 单元测试补齐与自动化'));
    await user.selectOptions(screen.getByLabelText('执行者建议 用户身份验证模块'), 'user-agent-1');
    await user.click(screen.getByRole('button', { name: /原子采纳排期/ }));

    await waitFor(() => expect(screen.getByText(/整份未生效/)).toBeInTheDocument());
    expect(screen.getByLabelText('选择建议 用户身份验证模块')).toBeChecked();
    expect(screen.getByLabelText('选择建议 单元测试补齐与自动化')).not.toBeChecked();
    expect(screen.getByLabelText('执行者建议 用户身份验证模块')).toHaveValue('user-agent-1');
    expect(screen.queryByTestId('adopt-success-banner')).not.toBeInTheDocument();
  });

  it('records quality feedback after adoption', async () => {
    mockedAi.suggestSchedule.mockResolvedValue(response(SAMPLE_PLAN_SUGGESTION_RESPONSE));
    mockedSprints.applyScheduleSuggestion.mockResolvedValue(response({ created: [], updated: [], receipt_id: 'r-1' }));
    mockedSprints.scheduleAdoptionFeedback.mockResolvedValue(response({ usefulness: 'not_useful', reason: null, updated_at: '2026-11-17T00:00:00+00:00' }));
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /AI 排期建议/ }));
    await screen.findByTestId('suggested-item-wi-1');
    await user.click(screen.getByRole('button', { name: /原子采纳排期/ }));

    const prompt = await screen.findByLabelText('采纳质量反馈');
    await user.click(within(prompt).getByRole('button', { name: '没用' }));
    await user.click(within(prompt).getByRole('button', { name: '提交反馈' }));

    await waitFor(() => expect(mockedSprints.scheduleAdoptionFeedback).toHaveBeenCalledWith(
      'sprint-1',
      'sug-plan',
      { usefulness: 'not_useful', reason: null },
    ));
  });
});
