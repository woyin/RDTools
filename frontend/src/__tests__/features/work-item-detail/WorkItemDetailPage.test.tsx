/** JR-U01: full-page work item detail — permalink load, alias redirect,
 * CAS saves (409 keeps input), forbidden/not-found states, subtasks/links. */

import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom';

const { workItemsApi, teamsApi, attachmentsApi, commentsApi, activitiesApi, gitIntegrationApi, timeLogsApi, authApi, projectsApi, testCasesApi, componentsApi, versionsApi } = vi.hoisted(() => ({
  workItemsApi: {
    getByKey: vi.fn(),
    get: vi.fn(),
    transitions: vi.fn(),
    children: vi.fn(),
    ai: {
      createTriageDraft: vi.fn(),
      reviewTriageDraft: vi.fn(),
      decideTriageDraft: vi.fn(),
      createRefinementDraft: vi.fn(),
      reviewRefinementDraft: vi.fn(),
      decideRefinementDraft: vi.fn(),
    },
    draftAdoptionFeedback: vi.fn(),
    getDraftAdoptionFeedback: vi.fn(),
    update: vi.fn(),
    create: vi.fn(),
    taskBook: vi.fn(),
    acceptanceEvidence: vi.fn(),
    createAcceptanceEvidence: vi.fn(),
    deleteAcceptanceEvidence: vi.fn(),
    links: { list: vi.fn(), create: vi.fn(), remove: vi.fn() },
  },
  teamsApi: { listUsers: vi.fn() },
  attachmentsApi: { list: vi.fn() },
  commentsApi: { list: vi.fn(), create: vi.fn() },
  activitiesApi: { listEntity: vi.fn() },
  gitIntegrationApi: { workItemLinks: vi.fn() },
  timeLogsApi: { list: vi.fn(), summary: vi.fn(), create: vi.fn(), update: vi.fn(), delete: vi.fn() },
  authApi: { me: vi.fn() },
  projectsApi: { aiFeatures: vi.fn() },
  testCasesApi: { generateDraft: vi.fn() },
  componentsApi: { list: vi.fn(), listWorkItemComponents: vi.fn(), addWorkItemComponent: vi.fn(), removeWorkItemComponent: vi.fn() },
  versionsApi: { list: vi.fn(), listWorkItemVersions: vi.fn(), addWorkItemVersion: vi.fn(), removeWorkItemVersion: vi.fn() },
}));

vi.mock('../../../api/client', () => ({ workItemsApi, teamsApi, attachmentsApi, commentsApi, activitiesApi, gitIntegrationApi, timeLogsApi, authApi, projectsApi, testCasesApi, componentsApi, versionsApi }));
import WorkItemDetailPage from '../../../features/work-item-detail/WorkItemDetailPage';

const ITEM = {
  id: 'wi-1',
  title: '登录页崩溃',
  description: '步骤见下',
  type: 'bug',
  status: 'in_progress',
  priority: 'high',
  revision: 5,
  key: 'PROJ-7',
  canonical_key: 'PROJ-7',
  project_id: 'p-1',
  owner_id: null,
  reporter_id: 'u-9',
  story_points: null,
  original_estimate: null,
  remaining_estimate: null,
  resolution: null,
  labels: ['前端'],
  sprint: null,
};

function LocationProbe() {
  const location = useLocation();
  return (
    <>
      <div data-testid="location">{location.pathname}</div>
      <div data-testid="location-search">{location.search}</div>
    </>
  );
}

function HistoryControls() {
  const navigate = useNavigate();
  return (
    <div>
      <button type="button" data-testid="history-back" onClick={() => navigate(-1)}>后退</button>
      <button type="button" data-testid="history-forward" onClick={() => navigate(1)}>前进</button>
    </div>
  );
}

function renderPage(key = 'PROJ-7', search = '') {
  return render(
    <MemoryRouter initialEntries={[`/browse/${key}${search}`]}>
      <Routes>
        <Route path="/browse/:key" element={<><WorkItemDetailPage /><LocationProbe /><HistoryControls /></>} />
        <Route path="/test-cases" element={<div data-testid="test-cases-route" />} />
      </Routes>
    </MemoryRouter>,
  );
}

async function openSection(name: '编码' | '知识' | 'AI' | '验收') {
  await userEvent.click(await screen.findByRole('button', { name }));
}

function seedHappyPath(overrides: Record<string, unknown> = {}) {
  componentsApi.list.mockResolvedValue({ data: [{ id: 'component-1', name: '登录模块' }] });
  componentsApi.listWorkItemComponents.mockResolvedValue({ data: [] });
  versionsApi.list.mockResolvedValue({ data: [{ id: 'version-1', name: 'v1.0' }] });
  versionsApi.listWorkItemVersions.mockResolvedValue({ data: [] });
  workItemsApi.getByKey.mockResolvedValue({ data: { ...ITEM, ...overrides } });
  workItemsApi.transitions.mockResolvedValue({
    data: { work_item_id: ITEM.id, current_status: 'in_progress', current_category: 'active', transitions: [{ to_status: 'needs_validation', to_category: 'review', source: 'workflow' }] },
  });
  workItemsApi.children.mockResolvedValue({ data: [] });
  workItemsApi.links.list.mockResolvedValue({ data: [] });
  attachmentsApi.list.mockResolvedValue({ data: [] });
  commentsApi.list.mockResolvedValue({ data: [] });
  activitiesApi.listEntity.mockResolvedValue({ data: [{ id: 'a-1', action: '创建了事项', created_at: '2026-09-28T10:00:00Z' }] });
  gitIntegrationApi.workItemLinks.mockResolvedValue({ data: { links: [] } });
  teamsApi.listUsers.mockResolvedValue({ data: [{ id: 'u-9', username: 'alice', user_kind: 'human' }] });
  timeLogsApi.list.mockResolvedValue({ data: [] });
  timeLogsApi.summary.mockResolvedValue({ data: { total_hours: 0, entry_count: 0, by_activity: {} } });
  timeLogsApi.create.mockResolvedValue({ data: {} });
  timeLogsApi.update.mockResolvedValue({ data: {} });
  timeLogsApi.delete.mockResolvedValue({ data: {} });
  authApi.me.mockResolvedValue({ data: { id: 'u-9', role: 'developer' } });
  workItemsApi.taskBook.mockResolvedValue({ data: { text: async () => '# PROJ-7 登录页崩溃\n' } });
  workItemsApi.acceptanceEvidence.mockResolvedValue({
    data: {
      work_item_revision: 5,
      items: [],
      summary: {
        conclusion: 'unknown',
        self_reported: true,
        current_count: 0,
        stale_count: 0,
        kinds_present: [],
        missing_kinds: ['pull_request', 'commit', 'test_result', 'human_conclusion'],
        conflicts: [],
      },
    },
  });
  projectsApi.aiFeatures.mockResolvedValue({ data: { features: [] } });
}

describe('WorkItemDetailPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    seedHappyPath();
  });

  it('sends critical for the urgent priority and shows structured save failures', async () => {
    workItemsApi.update.mockRejectedValue({ response: { status: 422, data: { detail: [{ loc: ['body', 'priority'], msg: 'Invalid priority' }] } } });
    renderPage();
    await screen.findByTestId('detail-priority-select');
    await userEvent.selectOptions(screen.getByTestId('detail-priority-select'), 'critical');
    await waitFor(() => expect(workItemsApi.update).toHaveBeenCalledWith('wi-1', { priority: 'critical', expected_revision: 5 }));
    expect(await screen.findByTestId('detail-save-error')).toHaveTextContent('Invalid priority');
  });

  it('shows the parent key even with children and allows editing the parent', async () => {
    seedHappyPath({ parent_id: 'epic-1' });
    workItemsApi.get.mockResolvedValue({ data: { id: 'epic-1', key: 'PROJ-1', title: '登录史诗', type: 'epic', project_id: 'p-1' } });
    workItemsApi.children.mockResolvedValue({ data: [{ ...ITEM, id: 'child-1', key: 'PROJ-8' }] });
    renderPage();
    expect(await screen.findByTestId('detail-parent-link')).toHaveTextContent('PROJ-1 登录史诗');
    expect(screen.getByTestId('detail-parent-input')).toBeInTheDocument();
  });

  it('adds and removes real component and fix-version associations', async () => {
    componentsApi.addWorkItemComponent.mockResolvedValue({ data: { component_id: 'component-1', component_name: '登录模块' } });
    versionsApi.addWorkItemVersion.mockResolvedValue({ data: { id: 'link-1', version_id: 'version-1', version_name: 'v1.0', version_type: 'fix' } });
    renderPage();
    await screen.findByTestId('detail-component-select');
    await waitFor(() => expect(screen.getByRole('option', { name: '登录模块' })).toBeInTheDocument());
    await userEvent.selectOptions(screen.getByTestId('detail-component-select'), 'component-1');
    expect(await screen.findByRole('button', { name: '移除组件 登录模块' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '移除组件 登录模块' }));
    expect(componentsApi.removeWorkItemComponent).toHaveBeenCalledWith('wi-1', 'component-1');
    await userEvent.selectOptions(screen.getByTestId('detail-fix-version-select'), 'version-1');
    expect(versionsApi.addWorkItemVersion).toHaveBeenCalledWith('wi-1', { version_id: 'version-1', version_type: 'fix' });
    await userEvent.click(await screen.findByRole('button', { name: '移除修复版本 v1.0' }));
    expect(versionsApi.removeWorkItemVersion).toHaveBeenCalledWith('wi-1', 'link-1');
  });

  it('renders task book export button', async () => {
    renderPage();
    await openSection('验收');
    expect(await screen.findByTestId('task-book-export')).toHaveTextContent('导出任务书');
  });

  it('renders acceptance evidence panel', async () => {
    renderPage();
    await openSection('验收');
    expect(await screen.findByTestId('evidence-conclusion')).toHaveTextContent('未知');
  });

  it('loads by key and renders header, fields and history', async () => {
    renderPage();
    expect(await screen.findByTestId('work-item-detail-page')).toBeInTheDocument();
    expect(screen.getByTestId('detail-key')).toHaveTextContent('PROJ-7');
    expect(screen.getByTestId('detail-title-input')).toHaveValue('登录页崩溃');
    expect(screen.getByTestId('detail-activity')).toHaveTextContent('创建了事项');
    expect(workItemsApi.getByKey).toHaveBeenCalledWith('PROJ-7');
  });

  it('shows persisted Git commit, branch and pull request links', async () => {
    gitIntegrationApi.workItemLinks.mockResolvedValue({ data: { links: [
      { id: 'git-1', link_type: 'commit', external_id: 'abc123', title: 'Implement login', branch: 'feature/PROJ-7-login', integration_name: 'GitHub', provider: 'github', url: 'https://github.com/org/repo/commit/abc123', author: 'alice' },
    ] } });
    renderPage();
    expect(await screen.findByTestId('detail-git-links')).toHaveTextContent('Implement login');
    expect(screen.getByTestId('detail-git-links').querySelector('a')).toHaveAttribute('href', 'https://github.com/org/repo/commit/abc123');
  });

  it('includes the project owner in the human owner picker while excluding agents', async () => {
    teamsApi.listUsers.mockResolvedValue({ data: [
      { id: 'owner-1', username: 'owner', full_name: '项目负责人', user_kind: 'human' },
      { id: 'agent-1', username: 'agent', full_name: '自动化 Agent', user_kind: 'agent' },
    ] });
    renderPage();
    const ownerPicker = await screen.findByTestId('detail-assignee-select');
    expect(within(ownerPicker).getByRole('option', { name: '项目负责人' })).toBeInTheDocument();
    expect(within(ownerPicker).queryByRole('option', { name: '自动化 Agent' })).not.toBeInTheDocument();
  });

  it('redirects an alias key to the canonical key', async () => {
    seedHappyPath({ canonical_key: 'PROJ-10' });
    renderPage('proj-7');
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/browse/PROJ-10'));
    expect(workItemsApi.getByKey).toHaveBeenCalledWith('proj-7');
  });

  it('shows forbidden and not-found states', async () => {
    workItemsApi.getByKey.mockRejectedValue({ response: { status: 403 } });
    const { unmount } = renderPage('PROJ-7');
    expect(await screen.findByTestId('detail-forbidden')).toBeInTheDocument();
    unmount();
    workItemsApi.getByKey.mockRejectedValue({ response: { status: 404 } });
    renderPage('PROJ-99');
    expect(await screen.findByTestId('detail-not-found')).toBeInTheDocument();
  });

  it('saves a status transition with expected_revision (CAS)', async () => {
    workItemsApi.update.mockResolvedValue({ data: { ...ITEM, status: 'needs_validation', revision: 6 } });
    renderPage();
    await screen.findByTestId('work-item-detail-page');
    await userEvent.selectOptions(screen.getByTestId('detail-status-select'), 'needs_validation');
    await waitFor(() => expect(workItemsApi.update).toHaveBeenCalledWith('wi-1', { status: 'needs_validation', expected_revision: 5 }));
    expect(screen.queryByTestId('conflict-banner')).not.toBeInTheDocument();
  });

  it('keeps AI triage recommendations as a draft until explicit confirmation', async () => {
    projectsApi.aiFeatures.mockResolvedValue({ data: { features: [{ id: 'work_item.triage', enabled: true }] } });
    const draft = {
      id: 'draft-1',
      revision: 1,
      source_revision: ITEM.revision,
      payload: {
        suggestions: {
          owner_id: { value: 'u-9', reason: '负责过登录模块' },
          type: { value: 'task', reason: '包含明确交付动作' },
          priority: { value: 'medium', reason: '无紧急影响描述' },
        },
        recommendations: [{ user_id: 'u-9', name: 'alice', score: 90, reason: '负责过登录模块' }],
      },
    };
    workItemsApi.ai.createTriageDraft.mockResolvedValue({ data: draft });
    workItemsApi.ai.reviewTriageDraft.mockResolvedValue({ data: { ...draft, revision: 2 } });
    workItemsApi.ai.decideTriageDraft.mockResolvedValue({ data: { work_item: { ...ITEM, type: 'task', priority: 'medium', revision: 6 } } });
    renderPage();
    await openSection('AI');

    await userEvent.click(await screen.findByRole('button', { name: '生成分诊建议' }));
    expect(await screen.findByLabelText('事项分诊草稿')).toBeInTheDocument();
    expect(workItemsApi.ai.decideTriageDraft).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', { name: '采纳分诊建议' }));
    await waitFor(() => expect(workItemsApi.ai.reviewTriageDraft).toHaveBeenCalledWith('draft-1', {
      expected_revision: 1,
      owner_id: 'u-9',
      type: 'task',
      priority: 'medium',
    }));
    await waitFor(() => expect(workItemsApi.ai.decideTriageDraft).toHaveBeenCalledWith('draft-1', {
      decision: 'accept',
      expected_revision: 2,
      selected_fields: ['owner_id', 'type', 'priority'],
      operation_id: expect.any(String),
    }));
  });

  it('disables triage fields with no candidate and never submits them (R6-T03)', async () => {
    projectsApi.aiFeatures.mockResolvedValue({ data: { features: [{ id: 'work_item.triage', enabled: true }] } });
    const draft = {
      id: 'draft-empty',
      revision: 1,
      source_revision: ITEM.revision,
      payload: {
        // The model suggested a type/priority but the project has no component,
        // label or parent candidates — and no owner recommendation either.
        suggestions: {
          owner_id: { value: null, reason: '' },
          type: { value: 'task', reason: '包含明确交付动作' },
          priority: { value: 'medium', reason: '无紧急影响描述' },
          component_id: { value: null, reason: '' },
          label_ids: { value: [], reason: '' },
          parent_id: { value: null, reason: '' },
        },
        recommendations: [],
        options: { components: [], labels: [], parents: [] },
      },
    };
    workItemsApi.ai.createTriageDraft.mockResolvedValue({ data: draft });
    workItemsApi.ai.reviewTriageDraft.mockResolvedValue({ data: { ...draft, revision: 2 } });
    workItemsApi.ai.decideTriageDraft.mockResolvedValue({ data: { work_item: { ...ITEM, type: 'task', revision: 6 } } });
    renderPage();
    await openSection('AI');

    await userEvent.click(await screen.findByRole('button', { name: '生成分诊建议' }));
    await screen.findByLabelText('事项分诊草稿');

    // No candidate → the checkbox and its input are disabled.
    expect(screen.getByLabelText('采纳责任人')).toBeDisabled();
    expect(screen.getByLabelText('分诊建议责任人')).toBeDisabled();
    expect(screen.getByLabelText('采纳组件')).toBeDisabled();
    expect(screen.getByLabelText('分诊建议组件')).toBeDisabled();
    expect(screen.getByLabelText('采纳标签')).toBeDisabled();
    expect(screen.getByLabelText('采纳父级史诗')).toBeDisabled();
    expect(screen.getByLabelText('分诊建议父级')).toBeDisabled();
    // Only the fields the model actually suggested are adoptable.
    expect(screen.getByLabelText('采纳事项类型')).toBeEnabled();
    expect(screen.getByLabelText('采纳优先级')).toBeEnabled();

    await userEvent.click(screen.getByRole('button', { name: '采纳分诊建议' }));
    // Only the checked (candidate-bearing) fields go to the review request.
    await waitFor(() => expect(workItemsApi.ai.reviewTriageDraft).toHaveBeenCalledWith('draft-empty', {
      expected_revision: 1,
      type: 'task',
      priority: 'medium',
    }));
    const reviewPayload = workItemsApi.ai.reviewTriageDraft.mock.calls[0][1];
    expect(reviewPayload).not.toHaveProperty('component_id');
    expect(reviewPayload).not.toHaveProperty('label_ids');
    expect(reviewPayload).not.toHaveProperty('parent_id');
    expect(reviewPayload).not.toHaveProperty('owner_id');
    await waitFor(() => expect(workItemsApi.ai.decideTriageDraft).toHaveBeenCalledWith('draft-empty', {
      decision: 'accept',
      expected_revision: 2,
      selected_fields: ['type', 'priority'],
      operation_id: expect.any(String),
    }));
  });

  it('submits only the owner when that is the only field the user keeps (R6-T03)', async () => {
    projectsApi.aiFeatures.mockResolvedValue({ data: { features: [{ id: 'work_item.triage', enabled: true }] } });
    const draft = {
      id: 'draft-owner',
      revision: 1,
      source_revision: ITEM.revision,
      payload: {
        suggestions: {
          owner_id: { value: 'u-9', reason: '负责过登录模块' },
          type: { value: 'task', reason: '包含明确交付动作' },
        },
        recommendations: [{ user_id: 'u-9', name: 'alice', score: 90, reason: '负责过登录模块' }],
        options: { components: [], labels: [], parents: [] },
      },
    };
    workItemsApi.ai.createTriageDraft.mockResolvedValue({ data: draft });
    workItemsApi.ai.reviewTriageDraft.mockResolvedValue({ data: { ...draft, revision: 2 } });
    workItemsApi.ai.decideTriageDraft.mockResolvedValue({ data: { work_item: { ...ITEM, owner_id: 'u-9', revision: 6 } } });
    renderPage();
    await openSection('AI');

    await userEvent.click(await screen.findByRole('button', { name: '生成分诊建议' }));
    await screen.findByLabelText('事项分诊草稿');
    // Uncheck the type the model pre-selected: only the owner stays adopted.
    await userEvent.click(screen.getByLabelText('采纳事项类型'));
    expect(screen.getByLabelText('采纳事项类型')).not.toBeChecked();

    await userEvent.click(screen.getByRole('button', { name: '采纳分诊建议' }));
    await waitFor(() => expect(workItemsApi.ai.reviewTriageDraft).toHaveBeenCalledWith('draft-owner', {
      expected_revision: 1,
      owner_id: 'u-9',
    }));
    expect(workItemsApi.ai.reviewTriageDraft.mock.calls[0][1]).not.toHaveProperty('type');
    await waitFor(() => expect(workItemsApi.ai.decideTriageDraft).toHaveBeenCalledWith('draft-owner', {
      decision: 'accept',
      expected_revision: 2,
      selected_fields: ['owner_id'],
      operation_id: expect.any(String),
    }));
  });

  it('starts a test case draft from selected acceptance item ids', async () => {
    seedHappyPath({ acceptance_items: [
      { id: 'ac-1', text: '错误验证码不创建账号' },
      { id: 'ac-2', text: '过期验证码可重新获取' },
    ] });
    projectsApi.aiFeatures.mockResolvedValue({ data: { features: [{ id: 'test.draft', enabled: true }] } });
    testCasesApi.generateDraft.mockResolvedValue({ data: { id: 'test-draft-1' } });
    renderPage();
    await openSection('AI');

    expect(await screen.findByLabelText('纳入验收项 错误验证码不创建账号')).toBeChecked();
    expect(screen.getByLabelText('纳入验收项 过期验证码可重新获取')).toBeChecked();
    await userEvent.click(screen.getByLabelText('纳入验收项 过期验证码可重新获取'));
    await userEvent.click(screen.getByRole('button', { name: '生成测试用例草稿' }));
    await waitFor(() => expect(testCasesApi.generateDraft).toHaveBeenCalledWith({
      work_item_id: 'wi-1',
      acceptance_item_ids: ['ac-1'],
      test_type: 'functional',
    }));
    expect(await screen.findByTestId('test-cases-route')).toBeInTheDocument();
  });

  it('on 409 shows a conflict banner, keeps the edited input and refreshes on demand', async () => {
    workItemsApi.update.mockRejectedValueOnce({ response: { status: 409 } });
    workItemsApi.get.mockResolvedValue({ data: { ...ITEM, revision: 9, title: '被他人改过的标题' } });
    renderPage();
    await screen.findByTestId('work-item-detail-page');
    const title = screen.getByTestId('detail-title-input');
    await userEvent.clear(title);
    await userEvent.type(title, '我的并发修改');
    await userEvent.tab();
    await waitFor(() => expect(screen.getByTestId('conflict-banner')).toBeInTheDocument());
    // Input survived the rejected save.
    expect(screen.getByTestId('detail-title-input')).toHaveValue('我的并发修改');
    // Refresh keeps the input but picks up the new revision.
    await userEvent.click(screen.getByTestId('conflict-refresh'));
    await waitFor(() => expect(workItemsApi.get).toHaveBeenCalledWith('wi-1'));
    expect(screen.getByTestId('detail-title-input')).toHaveValue('我的并发修改');
  });

  it('creates a subtask inline and links another item by key', async () => {
    workItemsApi.create.mockResolvedValue({ data: { id: 'wi-2', title: '子任务甲', key: 'PROJ-8', status: 'needs_triage', type: 'subtask' } });
    workItemsApi.links.create.mockResolvedValue({
      data: { id: 'link-1', link_type: 'blocks', direction: 'outgoing', source: { id: 'wi-1', key: 'PROJ-7', title: '登录页崩溃', status: 'in_progress' }, target: { id: 'wi-3', key: 'PROJ-9', title: '上游事项', status: 'needs_triage' } },
    });
    workItemsApi.getByKey
      .mockResolvedValueOnce({ data: ITEM })
      .mockResolvedValue({ data: { ...ITEM, id: 'wi-3', key: 'PROJ-9', canonical_key: 'PROJ-9' } });
    renderPage();
    await screen.findByTestId('work-item-detail-page');

    await userEvent.type(screen.getByTestId('add-subtask-input'), '子任务甲');
    await userEvent.click(screen.getByTestId('add-subtask-btn'));
    await waitFor(() => expect(workItemsApi.create).toHaveBeenCalledWith({ title: '子任务甲', project_id: 'p-1', parent_id: 'wi-1', type: 'subtask' }));
    expect(await screen.findByText('子任务甲')).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByTestId('link-type-select'), 'blocks');
    await userEvent.type(screen.getByTestId('link-target-input'), 'PROJ-9');
    await userEvent.click(screen.getByTestId('add-link-btn'));
    await waitFor(() => expect(workItemsApi.links.create).toHaveBeenCalledWith('wi-1', { link_type: 'blocks', target_id: 'wi-3' }));
    expect(await screen.findByTestId('remove-link-btn')).toBeInTheDocument();
  });

  it('shows the dependency direction, unresolved blocker risk, and link failures', async () => {
    workItemsApi.links.list.mockResolvedValue({ data: [{
      id: 'incoming-1',
      link_type: 'blocks',
      direction: 'incoming',
      blocker_done: false,
      source: { id: 'wi-3', key: 'PROJ-9', title: '前置事项', status: 'in_progress' },
      target: { id: 'wi-1', key: 'PROJ-7', title: '登录页崩溃', status: 'needs_triage' },
    }] });
    workItemsApi.getByKey.mockResolvedValueOnce({ data: ITEM });
    workItemsApi.links.create.mockRejectedValue(new Error('cycle rejected'));
    renderPage();
    await screen.findByTestId('work-item-detail-page');
    expect(await screen.findByText('被阻塞')).toBeInTheDocument();
    expect(screen.getByText('前置未完成')).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByTestId('link-type-select'), 'blocks');
    await userEvent.type(screen.getByTestId('link-target-input'), 'PROJ-9');
    await userEvent.click(screen.getByTestId('add-link-btn'));
    expect(await screen.findByTestId('link-action-error')).toHaveTextContent('添加关联失败：cycle rejected');
  });

  it('adds a comment', async () => {
    commentsApi.create.mockResolvedValue({ data: { id: 'c-1', content: '修复中', user_name: 'alice', created_at: '2026-09-28T10:00:00Z' } });
    renderPage();
    await screen.findByTestId('work-item-detail-page');
    await userEvent.type(screen.getByTestId('detail-comment-textarea'), '修复中');
    await userEvent.click(screen.getByTestId('add-comment-btn'));
    await waitFor(() => expect(commentsApi.create).toHaveBeenCalledWith('work_item', 'wi-1', { content: '修复中' }));
    expect(await screen.findByText('修复中')).toBeInTheDocument();
  });

  it('shows time totals and records a time log without changing issue state', async () => {
    timeLogsApi.summary.mockResolvedValue({ data: { total_hours: 2.5, entry_count: 1, by_activity: { development: 2.5 } } });
    timeLogsApi.create.mockResolvedValue({ data: { id: 'time-2' } });
    renderPage();
    expect(await screen.findByTestId('detail-time-tracking')).toBeInTheDocument();
    expect(await screen.findByTestId('time-log-total')).toHaveTextContent('2.5 小时');

    await userEvent.type(screen.getByLabelText('登记工时'), '1.25');
    await userEvent.type(screen.getByLabelText('工时说明'), '实现重试');
    await userEvent.click(screen.getByTestId('create-time-log'));

    await waitFor(() => expect(timeLogsApi.create).toHaveBeenCalledWith(expect.objectContaining({
      work_item_id: 'wi-1', hours: 1.25, activity_type: 'development', description: '实现重试',
    })));
    expect(workItemsApi.update).not.toHaveBeenCalled();
    expect(screen.getByTestId('detail-status-select')).toHaveValue('in_progress');
  });

  it('shows the shared admission dialog for 409 gate errors without conflict, keeps draft and retries after close', async () => {
    workItemsApi.update
      .mockRejectedValueOnce({ response: { status: 409, data: { itemId: 'wi-1', code: 'spec_gate', detail: '缺少验收项', missing_clauses: ['clause-1'] } } })
      .mockResolvedValueOnce({ data: { ...ITEM, title: '重试成功', revision: 6 } });
    renderPage();
    await screen.findByTestId('work-item-detail-page');
    const title = screen.getByTestId('detail-title-input');
    await userEvent.clear(title);
    await userEvent.type(title, '我的并发修改');
    await userEvent.tab();
    expect(await screen.findByRole('dialog')).toHaveTextContent('缺少验收项');
    expect(screen.queryByTestId('conflict-banner')).not.toBeInTheDocument();
    expect(screen.getByTestId('detail-title-input')).toHaveValue('我的并发修改');
    expect(workItemsApi.update).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole('button', { name: '关闭' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(workItemsApi.update).toHaveBeenCalledTimes(1);
    await userEvent.clear(screen.getByTestId('detail-title-input'));
    await userEvent.type(screen.getByTestId('detail-title-input'), '重试成功');
    await userEvent.tab();
    await waitFor(() => expect(workItemsApi.update).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('closes the admission dialog when switching to another item', async () => {
    workItemsApi.update.mockRejectedValueOnce({ response: { status: 409, data: { code: 'dod_gate', detail: '缺少完成定义', missing_clauses: [] } } });
    workItemsApi.getByKey
      .mockResolvedValueOnce({ data: ITEM })
      .mockResolvedValue({ data: { ...ITEM, id: 'wi-2', key: 'PROJ-8', canonical_key: 'PROJ-8', title: '另一个事项' } });
    function Nav() {
      const navigate = useNavigate();
      return <button type="button" data-testid="go-other" onClick={() => navigate('/browse/PROJ-8')}>切换</button>;
    }
    render(
      <MemoryRouter initialEntries={['/browse/PROJ-7']}>
        <Routes>
          <Route path="/browse/:key" element={<><WorkItemDetailPage /><Nav /></>} />
        </Routes>
      </MemoryRouter>,
    );
    await screen.findByTestId('work-item-detail-page');
    await userEvent.selectOptions(screen.getByTestId('detail-priority-select'), 'low');
    expect(await screen.findByRole('dialog')).toHaveTextContent('缺少完成定义');
    await userEvent.click(screen.getByTestId('go-other'));
    await waitFor(() => expect(screen.getByTestId('detail-title-input')).toHaveValue('另一个事项'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('keeps primary operations visible and does not mount heavy panels before a section is opened', async () => {
    renderPage();
    await screen.findByTestId('work-item-detail-page');
    expect(screen.getByTestId('detail-title-input')).toHaveValue('登录页崩溃');
    expect(screen.getByTestId('detail-status-select')).toBeInTheDocument();
    expect(screen.getByTestId('detail-comments')).toBeInTheDocument();
    expect(screen.getByTestId('detail-description-textarea')).toBeInTheDocument();
    for (const id of ['coding-brief', 'coding-plan-panel', 'coding-review-diff', 'knowledge-capture', 'detail-ai-placeholder', 'evidence-conclusion', 'task-book-export']) {
      expect(screen.queryByTestId(id)).not.toBeInTheDocument();
    }
    expect(workItemsApi.acceptanceEvidence).not.toHaveBeenCalled();
  });

  it('opens coding panels from the section=coding URL and keeps other heavy panels unloaded', async () => {
    renderPage('PROJ-7', '?section=coding');
    expect(await screen.findByTestId('coding-brief')).toBeInTheDocument();
    expect(screen.getByTestId('coding-plan-panel')).toBeInTheDocument();
    expect(screen.getByTestId('coding-review-diff')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '编码' })).toHaveAttribute('aria-expanded', 'true');
    expect(screen.queryByTestId('knowledge-capture')).not.toBeInTheDocument();
    expect(screen.queryByTestId('detail-ai-placeholder')).not.toBeInTheDocument();
    expect(screen.queryByTestId('evidence-conclusion')).not.toBeInTheDocument();
    expect(screen.queryByTestId('task-book-export')).not.toBeInTheDocument();
    expect(workItemsApi.acceptanceEvidence).not.toHaveBeenCalled();
  });

  it('opens knowledge from the section=knowledge URL without mounting coding or AI panels', async () => {
    renderPage('PROJ-7', '?section=knowledge');
    expect(await screen.findByTestId('knowledge-capture')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '知识' })).toHaveAttribute('aria-expanded', 'true');
    expect(screen.queryByTestId('coding-brief')).not.toBeInTheDocument();
    expect(screen.queryByTestId('detail-ai-placeholder')).not.toBeInTheDocument();
    expect(screen.queryByTestId('evidence-conclusion')).not.toBeInTheDocument();
  });

  it('preserves unsaved input across section switches and browser back/forward', async () => {
    renderPage('PROJ-7', '?section=coding');
    const diff = await screen.findByTestId('coding-review-diff');
    await userEvent.type(diff, '保留这段 diff');
    await userEvent.click(screen.getByRole('button', { name: '知识' }));
    expect(screen.getByTestId('location-search')).toHaveTextContent('?section=knowledge');
    expect(await screen.findByTestId('knowledge-capture')).toBeVisible();
    expect(screen.getByTestId('coding-review-diff')).not.toBeVisible();

    await userEvent.click(screen.getByTestId('history-back'));
    await waitFor(() => expect(screen.getByTestId('location-search')).toHaveTextContent('?section=coding'));
    expect(screen.getByTestId('coding-review-diff')).toBeVisible();
    expect(screen.getByTestId('coding-review-diff')).toHaveValue('保留这段 diff');

    await userEvent.click(screen.getByTestId('history-forward'));
    await waitFor(() => expect(screen.getByTestId('location-search')).toHaveTextContent('?section=knowledge'));
    expect(screen.getByTestId('knowledge-capture')).toBeVisible();
    expect(screen.getByTestId('coding-review-diff')).not.toBeVisible();
  });

  it('supports keyboard toggling and keeps input after collapsing and reopening', async () => {
    renderPage();
    await screen.findByTestId('work-item-detail-page');
    const codingToggle = screen.getByRole('button', { name: '编码' });
    expect(codingToggle).toHaveAttribute('aria-expanded', 'false');
    codingToggle.focus();
    await userEvent.keyboard('{Enter}');
    expect(await screen.findByTestId('coding-brief')).toBeInTheDocument();
    expect(screen.getByTestId('location-search')).toHaveTextContent('?section=coding');
    expect(codingToggle).toHaveAttribute('aria-expanded', 'true');

    await userEvent.type(screen.getByTestId('coding-review-diff'), 'keyboard input');
    codingToggle.focus();
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(screen.getByTestId('location-search').textContent).toBe(''));
    expect(codingToggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('coding-review-diff')).not.toBeVisible();

    codingToggle.focus();
    await userEvent.keyboard('{Enter}');
    expect(screen.getByTestId('coding-review-diff')).toBeVisible();
    expect(screen.getByTestId('coding-review-diff')).toHaveValue('keyboard input');
  });

  it('resets opened sections and drafts when switching to another work item', async () => {
    workItemsApi.getByKey
      .mockResolvedValueOnce({ data: ITEM })
      .mockResolvedValue({ data: { ...ITEM, id: 'wi-2', key: 'PROJ-8', canonical_key: 'PROJ-8', title: '另一个事项' } });
    function SwitchNav() {
      const navigate = useNavigate();
      return (
        <div>
          <button type="button" data-testid="go-other-plain" onClick={() => navigate('/browse/PROJ-8')}>切换无参数</button>
          <button type="button" data-testid="go-other-coding" onClick={() => navigate('/browse/PROJ-8?section=coding')}>切换编码</button>
        </div>
      );
    }
    render(
      <MemoryRouter initialEntries={['/browse/PROJ-7?section=coding']}>
        <Routes>
          <Route path="/browse/:key" element={<><WorkItemDetailPage /><LocationProbe /><SwitchNav /></>} />
        </Routes>
      </MemoryRouter>,
    );
    const diff = await screen.findByTestId('coding-review-diff');
    await userEvent.type(diff, '旧事项输入');
    await userEvent.click(screen.getByTestId('go-other-plain'));
    await waitFor(() => expect(screen.getByTestId('detail-title-input')).toHaveValue('另一个事项'));
    expect(screen.getByTestId('location-search').textContent).toBe('');
    expect(screen.queryByTestId('coding-review-diff')).not.toBeInTheDocument();
    expect(screen.queryByTestId('knowledge-capture')).not.toBeInTheDocument();

    await userEvent.click(screen.getByTestId('go-other-coding'));
    expect(await screen.findByTestId('coding-review-diff')).toHaveValue('');
  });

  it('preserves section and other query params when redirecting an alias key', async () => {
    seedHappyPath({ canonical_key: 'PROJ-10', key: 'PROJ-10' });
    renderPage('proj-7', '?section=coding&from=workspace');
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/browse/PROJ-10'));
    expect(screen.getByTestId('location-search')).toHaveTextContent('?section=coding&from=workspace');
    expect(await screen.findByTestId('coding-brief')).toBeInTheDocument();
  });

  it('does not re-request the work item when switching section groups', async () => {
    renderPage('PROJ-7', '?section=coding');
    await screen.findByTestId('coding-brief');
    expect(workItemsApi.getByKey).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole('button', { name: '知识' }));
    await screen.findByTestId('knowledge-capture');
    await userEvent.click(screen.getByRole('button', { name: 'AI' }));
    await screen.findByTestId('detail-ai-placeholder');
    expect(workItemsApi.getByKey).toHaveBeenCalledTimes(1);
  });
});
