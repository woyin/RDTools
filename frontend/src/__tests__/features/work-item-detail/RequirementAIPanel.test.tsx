/** F1: requirement refinement draft comparison — current vs suggested value,
 * local "changed" judgement, stale-source adoption block, and only the checked
 * fields reaching the decision request. */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';

const { workItemsApi, projectsApi, testCasesApi } = vi.hoisted(() => ({
  workItemsApi: {
    ai: {
      createRefinementDraft: vi.fn(),
      reviewRefinementDraft: vi.fn(),
      decideRefinementDraft: vi.fn(),
    },
    draftAdoptionFeedback: vi.fn(),
  },
  projectsApi: { aiFeatures: vi.fn() },
  testCasesApi: { generateDraft: vi.fn() },
}));

vi.mock('../../../api/client', () => ({ workItemsApi, projectsApi, testCasesApi }));
import RequirementAIPanel from '../../../features/work-item-detail/RequirementAIPanel';

const DRAFT = {
  id: 'draft-1',
  revision: 1,
  source_revision: 5,
  payload: {
    original_values: {
      id: 'wi-1',
      revision: 5,
      title: '登录页崩溃',
      description: '步骤见下',
      type: 'bug',
      priority: 'high',
      acceptance_criteria: ['可以登录', '错误提示清楚'],
      risk: null,
      execution_constraints: '',
      clarification_questions: [],
    },
    suggestions: {
      title: { value: '登录页在提交后崩溃', certainty: 'fact', reason: '来自复现步骤' },
      description: { value: '步骤见下', certainty: 'fact', reason: '原文未变' },
      acceptance_criteria: { value: ['可以登录', '错误提示清楚'], certainty: 'assumption', reason: '整理原文' },
      risk: { value: '', certainty: 'assumption', reason: '模型未发现风险' },
    },
    clarification_questions: [],
  },
};

function renderPanel(sourceRevision = 5) {
  return render(
    <MemoryRouter>
      <RequirementAIPanel workItemId="wi-1" projectId="p-1" sourceRevision={sourceRevision} onUpdated={vi.fn()} />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  projectsApi.aiFeatures.mockResolvedValue({ data: { features: [{ id: 'requirement.refine', enabled: true }] } });
  workItemsApi.ai.createRefinementDraft.mockResolvedValue({ data: DRAFT });
  workItemsApi.ai.reviewRefinementDraft.mockResolvedValue({ data: { ...DRAFT, revision: 2 } });
  workItemsApi.ai.decideRefinementDraft.mockResolvedValue({ data: { work_item: { id: 'wi-1', revision: 6 } } });
  workItemsApi.draftAdoptionFeedback.mockResolvedValue({ data: { usefulness: 'useful', reason: null, updated_at: '2026-11-17T00:00:00+00:00' } });
});

describe('RequirementAIPanel refinement comparison', () => {
  it('shows current and suggested values', async () => {
    const user = userEvent.setup();
    renderPanel();
    await user.click(await screen.findByRole('button', { name: '完善需求' }));
    const draft = await screen.findByLabelText('需求完善草稿');

    expect(within(draft).getByTestId('field-current-title')).toHaveTextContent('登录页崩溃');
    expect(within(draft).getByLabelText('标题建议内容')).toHaveValue('登录页在提交后崩溃');
    expect(within(draft).getByTestId('field-current-risk')).toHaveTextContent('（空）');
    expect(within(draft).getByTestId('field-current-acceptance_criteria')).toHaveTextContent('可以登录');
  });

  it('marks unchanged field as unchanged', async () => {
    const user = userEvent.setup();
    renderPanel();
    await user.click(await screen.findByRole('button', { name: '完善需求' }));
    await screen.findByLabelText('需求完善草稿');

    expect(screen.getByTestId('field-change-title')).toHaveTextContent('有变化');
    expect(screen.getByTestId('field-change-description')).toHaveTextContent('无变化');
    expect(screen.getByTestId('field-change-acceptance_criteria')).toHaveTextContent('无变化');
    // null and "" are different values under the frozen rule.
    expect(screen.getByTestId('field-change-risk')).toHaveTextContent('有变化');
    // Only the changed factual suggestion is checked by default.
    expect(screen.getByLabelText('采纳标题')).toBeChecked();
    expect(screen.getByLabelText('采纳描述')).not.toBeChecked();
  });

  it('disables adoption when source revision is stale', async () => {
    const user = userEvent.setup();
    renderPanel(9);
    await user.click(await screen.findByRole('button', { name: '完善需求' }));
    await screen.findByLabelText('需求完善草稿');

    expect(screen.getByRole('alert')).toHaveTextContent('此草稿基于旧版本，已过期');
    expect(screen.getByRole('button', { name: '采纳所选字段' })).toBeDisabled();
  });

  it('sends only checked fields', async () => {
    const user = userEvent.setup();
    renderPanel();
    await user.click(await screen.findByRole('button', { name: '完善需求' }));
    await screen.findByLabelText('需求完善草稿');

    await user.click(screen.getByLabelText('采纳描述'));
    await user.click(screen.getByLabelText('采纳标题'));
    expect(screen.getByLabelText('采纳描述')).toBeChecked();
    expect(screen.getByLabelText('采纳标题')).not.toBeChecked();

    await user.click(screen.getByRole('button', { name: '采纳所选字段' }));

    await waitFor(() => expect(workItemsApi.ai.decideRefinementDraft).toHaveBeenCalledWith('draft-1', expect.objectContaining({
      decision: 'accept',
      selected_fields: ['description'],
      operation_id: expect.any(String),
    })));
  });

  it('offers quality feedback after adoption', async () => {
    const user = userEvent.setup();
    renderPanel();
    await user.click(await screen.findByRole('button', { name: '完善需求' }));
    await screen.findByLabelText('需求完善草稿');
    await user.click(screen.getByRole('button', { name: '采纳所选字段' }));

    const prompt = await screen.findByLabelText('采纳质量反馈');
    await user.click(within(prompt).getByRole('button', { name: '有用' }));
    await user.click(within(prompt).getByRole('button', { name: '提交反馈' }));

    await waitFor(() => expect(workItemsApi.draftAdoptionFeedback).toHaveBeenCalledWith('draft-1', { usefulness: 'useful', reason: null }));
  });
});
