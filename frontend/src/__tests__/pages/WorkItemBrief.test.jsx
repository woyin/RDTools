/** R06: the task-brief editor edits scope/constraints/acceptance/repo with
 * version-guarded saves; failures keep local content; missing pre-execution
 * requirements are listed without blocking a save. */

import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

const { workItemsApi, reposApi, intakeDraftsApi, filtersApi, searchApi, teamsApi, projectsApi } = vi.hoisted(() => ({
  workItemsApi: {
    list: vi.fn(),
    intake: vi.fn(),
    previewIntake: vi.fn(),
    updateStatus: vi.fn(),
    get: vi.fn(),
    transitions: vi.fn(),
    children: vi.fn(),
    links: { list: vi.fn() },
    update: vi.fn(),
  },
  reposApi: { list: vi.fn() },
  filtersApi: { list: vi.fn(), save: vi.fn(), update: vi.fn(), search: vi.fn() },
  searchApi: { rqlSearch: vi.fn(), rqlSuggest: vi.fn(), rqlExport: vi.fn() },
  teamsApi: { listMembers: vi.fn().mockResolvedValue({ data: [] }) },
  projectsApi: { aiFeatures: vi.fn() },
  intakeDraftsApi: {
    create: vi.fn(),
    list: vi.fn(),
    get: vi.fn(),
    review: vi.fn(),
    adopt: vi.fn(),
  },
}));

vi.mock('../../api/client', async (original) => ({
  ...await original(),
  workItemsApi,
  reposApi,
  intakeDraftsApi,
  filtersApi,
  searchApi,
  teamsApi,
  projectsApi,
}));
import WorkItems from '../../pages/WorkItems';

const ITEMS = [
  {
    id: 'item-1',
    title: '真实事项',
    type: 'task',
    status: 'needs_triage',
    priority: 'high',
    revision: 3,
    project_id: 'p-1',
    execution_constraints: '',
    target_repository_id: null,
    acceptance_items: [],
    clarification_questions: [
      { id: 'q-1', question: 'Who is the user?', answer: null, required: true },
    ],
  },
];

function renderPage(initialEntries) {
  return render(
    React.createElement(MemoryRouter, { initialEntries }, React.createElement(WorkItems)),
  );
}

function seeded() {
  workItemsApi.list.mockResolvedValue({ data: ITEMS });
  workItemsApi.get.mockResolvedValue({ data: ITEMS[0] });
  workItemsApi.transitions.mockResolvedValue({ data: { transitions: [] } });
  workItemsApi.children.mockResolvedValue({ data: [] });
  workItemsApi.links.list.mockResolvedValue({ data: [] });
  reposApi.list.mockResolvedValue({
    data: [{ id: 'repo-9', name: '主仓库' }],
  });
  workItemsApi.update.mockResolvedValue({
    data: {
      ...ITEMS[0],
      revision: 4,
      execution_constraints: '只改登录模块',
      target_repository_id: 'repo-9',
      acceptance_items: [
        { id: 'acc-1', text: '登录成功跳转首页' },
        { id: 'srv-2', text: '错误提示清晰' },
      ],
      clarification_questions: [
        { id: 'q-1', question: 'Who is the user?', answer: 'Project owner', required: true },
      ],
    },
  });
}

async function openDetailAndEdit(user) {
  await user.click(await screen.findByTestId('detail-title-input'));
  await screen.findByTestId('work-item-brief');
  await user.type(screen.getByTestId('brief-constraints'), '只改登录模块');
  await user.click(screen.getByTestId('brief-add-entry'));
  await user.type(screen.getByLabelText('验收条目 1'), '登录成功跳转首页');
  await user.click(screen.getByTestId('brief-add-entry'));
  await user.type(screen.getByLabelText('验收条目 2'), '错误提示清晰');
  await user.selectOptions(screen.getByTestId('brief-repo'), 'repo-9');
}

describe('WorkItems task-brief editor (R06)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    projectsApi.aiFeatures.mockResolvedValue({ data: { features: [] } });
    localStorage.setItem('selectedProjectId', 'p-1');
    seeded();
  });

  it('lists missing pre-execution requirements without blocking a save', async () => {
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click(await screen.findByTestId('detail-title-input'));

    expect(await screen.findByTestId('brief-missing')).toHaveTextContent(/目标仓库/);

    await openDetailAndEdit(user);
    await user.click(screen.getByTestId('brief-save'));

    expect(await screen.findByTestId('brief-saved')).toBeInTheDocument();
    expect(workItemsApi.update).toHaveBeenCalledWith('item-1', expect.objectContaining({
      expected_revision: 3,
      execution_constraints: '只改登录模块',
      target_repository_id: 'repo-9',
    }));
    // Receipt drives the new revision state; the missing list shrinks.
    await waitFor(() =>
      expect(screen.queryByTestId('brief-missing')).not.toBeInTheDocument(),
    );
  });

  it('a failed save keeps the local edits visible', async () => {
    workItemsApi.update.mockRejectedValue(new Error('backend down'));
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click(await screen.findByTestId('detail-title-input'));

    await openDetailAndEdit(user);
    await user.click(screen.getByTestId('brief-save'));

    expect(await screen.findByTestId('brief-error')).toBeInTheDocument();
    expect(screen.getByTestId('brief-constraints')).toHaveValue('只改登录模块');
  });

  it('shows required unanswered questions and saves their answers with the brief', async () => {
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click(await screen.findByTestId('detail-title-input'));

    expect(await screen.findByTestId('brief-clarification-blockers')).toHaveTextContent('Who is the user?');
    await user.type(screen.getByLabelText('回答：Who is the user?'), 'Project owner');
    await user.click(screen.getByTestId('brief-save'));

    expect(await screen.findByTestId('brief-saved')).toBeInTheDocument();
    expect(workItemsApi.update).toHaveBeenCalledWith('item-1', expect.objectContaining({
      clarification_questions: [
        { id: 'q-1', question: 'Who is the user?', answer: 'Project owner', required: true },
      ],
    }));
    await waitFor(() => expect(screen.queryByTestId('brief-clarification-blockers')).not.toBeInTheDocument());
  });

  it('a 409 conflict surfaces the reload affordance', async () => {
    workItemsApi.update.mockRejectedValue({ response: { status: 409 } });
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click(await screen.findByTestId('detail-title-input'));

    await openDetailAndEdit(user);
    await user.click(screen.getByTestId('brief-save'));

    expect(await screen.findByTestId('brief-conflict')).toBeInTheDocument();
    expect(screen.getByTestId('brief-reload')).toBeInTheDocument();
  });

  it('?focus= opens the item detail directly', async () => {
    renderPage(['/work-items?focus=item-1']);
    expect(await screen.findByTestId('work-item-brief')).toBeInTheDocument();
  });
});


/** D10: the intake flow persists previews as drafts the user can review,
 * edit, and adopt — raw text kept, refresh-safe, manual creation intact. */
describe('WorkItems persisted intake drafts (D10)', () => {
  const mockedIntake = vi.mocked(intakeDraftsApi);

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('selectedProjectId', 'p-1');
    workItemsApi.list.mockResolvedValue({ data: ITEMS });
  workItemsApi.get.mockResolvedValue({ data: ITEMS[0] });
  workItemsApi.transitions.mockResolvedValue({ data: { transitions: [] } });
  workItemsApi.children.mockResolvedValue({ data: [] });
  workItemsApi.links.list.mockResolvedValue({ data: [] });
    reposApi.list.mockResolvedValue({ data: [] });
    workItemsApi.update.mockResolvedValue({ data: ITEMS[0] });
    workItemsApi.intake.mockResolvedValue({
      data: { work_item: { ...ITEMS[0], id: 'legacy-created', title: 'legacy' } },
    });
    workItemsApi.previewIntake.mockResolvedValue({ data: {} });
    mockedIntake.list.mockResolvedValue({ data: [] });
    mockedIntake.create.mockResolvedValue({ data: makeDraft() });
    mockedIntake.get.mockImplementation(async () => ({ data: makeDraft() }));
    mockedIntake.review.mockImplementation(async (_id, payload) => ({
      data: makeReviewedDraft(payload),
    }));
    mockedIntake.adopt.mockResolvedValue({
      data: { ...ITEMS[0], id: 'created-1', title: '深色模式切换' },
    });
  });

  it('creates a persistent PO draft, saves Q&A and rules, then adopts the reviewed version', async () => {
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click(await screen.findByRole('button', { name: '展开或收起多入口粘贴整理' }));
    await user.type(screen.getByPlaceholderText(/粘贴需求/), '支持深色模式切换');
    await user.click(screen.getByRole('button', { name: '生成并审阅 PO 草稿' }));

    await waitFor(() =>
      expect(mockedIntake.create).toHaveBeenCalledWith(expect.objectContaining({
        project_id: 'p-1',
        raw_text: '支持深色模式切换',
      })),
    );
    expect(await screen.findByTestId('intake-draft-review')).toBeInTheDocument();
    expect(screen.getByTestId('intake-draft-origin')).toHaveTextContent('启发式');
    expect(screen.getByTestId('intake-draft-revision')).toHaveTextContent('v1');
    expect(screen.getByTestId('intake-clarification-blockers')).toHaveTextContent('支持哪些角色？');

    await user.type(screen.getByLabelText('回答：支持哪些角色？'), '所有用户');
    await user.click(screen.getByTestId('intake-draft-save'));
    await waitFor(() => expect(mockedIntake.review).toHaveBeenCalledWith('draft-77', expect.objectContaining({
      expected_revision: 1,
      type: 'task',
      priority: 'medium',
      clarification_questions: [
        { id: 'q-1', question: '支持哪些角色？', answer: '所有用户', required: true },
      ],
      executable_specs: [expect.objectContaining({ then_clause: '主题切换成功' })],
    })));
    await waitFor(() => expect(screen.getByTestId('intake-draft-adopt')).toBeEnabled());
    await user.click(screen.getByTestId('intake-draft-adopt'));
    await waitFor(() => expect(mockedIntake.adopt).toHaveBeenCalledWith('draft-77', expect.objectContaining({
      expected_revision: 2,
    })));
    expect(mockedIntake.adopt.mock.calls[0][1]).not.toHaveProperty('title');
    // The shared detail reloads the created receipt through the item API.
    await waitFor(() => expect(workItemsApi.get).toHaveBeenCalledWith('created-1'));
  });

  it('loads the newest persisted revision when resuming a draft', async () => {
    const resumed = makeDraft({ revision: 4 });
    mockedIntake.list.mockResolvedValue({
      data: [
        {
          id: resumed.id,
          revision: resumed.revision,
          status: 'pending',
          payload: resumed.payload,
        },
      ],
    });
    mockedIntake.get.mockResolvedValue({ data: resumed });
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click(await screen.findByTestId('intake-draft-draft-77'));
    expect(await screen.findByTestId('intake-draft-review')).toBeInTheDocument();
    expect(screen.getByTestId('intake-draft-revision')).toHaveTextContent('v4');
    expect(mockedIntake.get).toHaveBeenCalledWith('draft-77');
    await user.type(screen.getByLabelText('回答：支持哪些角色？'), '仅管理员');
    await user.click(screen.getByTestId('intake-draft-save'));
    await waitFor(() => expect(mockedIntake.review).toHaveBeenCalledWith('draft-77', expect.objectContaining({
      expected_revision: 4,
    })));
  });

  it('keeps edits after a 409 and explicitly rebases them on the latest revision', async () => {
    const user = userEvent.setup();
    mockedIntake.review
      .mockRejectedValueOnce({ response: { status: 409 } })
      .mockImplementationOnce(async (_id, payload) => ({ data: makeReviewedDraft(payload) }));
    mockedIntake.get.mockResolvedValueOnce({
      data: makeDraft({ revision: 5, payload: { title: '服务器新标题' } }),
    });
    renderPage(['/work-items']);
    await user.click(await screen.findByRole('button', { name: '展开或收起多入口粘贴整理' }));
    await user.type(screen.getByPlaceholderText(/粘贴需求/), '支持深色模式切换');
    await user.click(screen.getByRole('button', { name: '生成并审阅 PO 草稿' }));
    const title = await screen.findByLabelText('事项标题');
    await user.clear(title);
    await user.type(title, '保留我的本地标题');
    await user.click(screen.getByTestId('intake-draft-save'));

    expect(await screen.findByTestId('intake-draft-conflict')).toBeInTheDocument();
    expect(screen.getByLabelText('事项标题')).toHaveValue('保留我的本地标题');
    await user.click(screen.getByTestId('intake-draft-rebase'));
    expect(await screen.findByTestId('intake-draft-rebased')).toBeInTheDocument();
    expect(screen.getByLabelText('事项标题')).toHaveValue('保留我的本地标题');
    await user.click(screen.getByTestId('intake-draft-save'));
    await waitFor(() => expect(mockedIntake.review).toHaveBeenLastCalledWith('draft-77', expect.objectContaining({
      expected_revision: 5,
      title: '保留我的本地标题',
    })));
  });

  it('keeps a reviewed draft visible when adoption fails', async () => {
    mockedIntake.adopt.mockRejectedValue(new Error('adopt down'));
    const user = userEvent.setup();
    renderPage(['/work-items']);
    await user.click(await screen.findByRole('button', { name: '展开或收起多入口粘贴整理' }));
    await user.type(screen.getByPlaceholderText(/粘贴需求/), '支持深色模式切换');
    await user.click(screen.getByRole('button', { name: '生成并审阅 PO 草稿' }));
    await user.click(await screen.findByTestId('intake-draft-save'));
    await user.click(await screen.findByTestId('intake-draft-adopt'));

    expect(await screen.findByTestId('intake-draft-error')).toHaveTextContent('采纳失败，审阅草稿仍保留');
    expect(screen.getByTestId('intake-draft-review')).toBeInTheDocument();
  });
});

function makeDraft(overrides = {}) {
  const base = {
    id: 'draft-77',
    kind: 'intake',
    status: 'pending',
    revision: 1,
    generation_mode: 'heuristic',
    generation_model: null,
    prompt_version: 'po-agent-v2',
    source_ref: null,
    source_revision: null,
    source_hash: null,
    payload: {
      title: '深色模式切换',
      description: '支持深浅色主题切换',
      intent_summary: '在个人偏好里选择主题',
      acceptance_criteria: '切换后立即生效',
      raw_text: '支持深色模式切换',
      type: 'task',
      priority: 'medium',
      degraded: true,
      po_mode: 'heuristic',
      reviewed_revision: null,
      clarification_questions: [
        { id: 'q-1', question: '支持哪些角色？', answer: null, required: true },
      ],
      scope: ['主题开关'],
      non_goals: ['不改造登录流程'],
      edge_cases: ['系统主题变化'],
      executable_specs: [{
        rule_id: 'rule-1',
        given_clause: '用户已登录',
        when_clause: '开启深色模式',
        then_clause: '主题切换成功',
        assertion_type: 'manual_observation',
        assertion_payload: { instructions: '查看页面背景' },
        verification_method: 'manual',
        auto_verifiable: false,
        origin: 'heuristic',
      }],
    },
  };
  return {
    ...base,
    ...overrides,
    payload: { ...base.payload, ...(overrides.payload ?? {}) },
  };
}

function makeReviewedDraft(payload) {
  const revision = payload.expected_revision + 1;
  return {
    ...makeDraft({ revision }),
    payload: { ...makeDraft().payload, ...payload, reviewed_revision: revision },
  };
}
