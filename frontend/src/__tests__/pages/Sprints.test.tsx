/** D13: Sprints page tests — AI schedule suggestion preview,
 * human vs agent executor tags, conflict handling, and atomic adoption.
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import Sprints from '../../pages/Sprints';
import { sprintsApi, aiApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  sprintsApi: {
    list: vi.fn(),
    create: vi.fn(),
    applyScheduleSuggestion: vi.fn(),
    getScheduleSuggestion: vi.fn(),
  },
  aiApi: {
    suggestSchedule: vi.fn(),
  },
}));

const mockedSprints = vi.mocked(sprintsApi);
const mockedAi = vi.mocked(aiApi);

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
      { id: 'item-101', title: '已有排期任务', status: '进行中', assignee: '张工', type: '需求' },
    ],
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
});

describe('Sprints page schedule suggestion review and adoption (D13)', () => {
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
