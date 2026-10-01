import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

const api = vi.hoisted(() => ({
  projectsApi: { list: vi.fn(), aiFeatures: vi.fn() },
  sprintsApi: { list: vi.fn(), addItem: vi.fn() },
  teamsApi: { listUsers: vi.fn() },
  workItemsApi: { list: vi.fn(), create: vi.fn() },
  componentsApi: { list: vi.fn() },
  intakeDraftsApi: { generateBatch: vi.fn(), review: vi.fn(), adoptBatch: vi.fn() },
}));

vi.mock('../../../api/client', () => api);
import QuickCreateDialog from '../../../features/create-work-item/QuickCreateDialog';

const onClose = vi.fn();
const onCreated = vi.fn();
const response = (data: unknown) => ({ data }) as never;

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  api.projectsApi.list.mockResolvedValue(response([{ id: 'project-1', key: 'DEMO', name: 'Demo' }]));
  api.projectsApi.aiFeatures.mockResolvedValue(response({ features: [{ id: 'requirement.create', enabled: true }] }));
  api.teamsApi.listUsers.mockResolvedValue(response([{ id: 'user-1', username: 'alice', full_name: 'Alice' }]));
  api.workItemsApi.list.mockResolvedValue(response([{ id: 'parent-1', key: 'DEMO-1', title: 'Parent', type: 'epic' }]));
  api.sprintsApi.list.mockResolvedValue(response([{ id: 'sprint-1', name: 'Sprint 1', status: 'planning' }]));
  api.componentsApi.list.mockResolvedValue(response([{ id: 'component-1', name: '前端' }]));
  api.workItemsApi.create.mockResolvedValue(response({ id: 'item-2', key: 'DEMO-2', title: 'New item' }));
  api.sprintsApi.addItem.mockResolvedValue(response({}));
  api.intakeDraftsApi.review.mockResolvedValue(response({ id: 'draft-1', revision: 2 }));
  api.intakeDraftsApi.adoptBatch.mockResolvedValue(response([{ id: 'item-3', key: 'DEMO-3', title: 'Updated title' }]));
});

function renderDialog() {
  return render(
    <MemoryRouter>
      <QuickCreateDialog isOpen initialProjectId="project-1" onClose={onClose} onCreated={onCreated} />
    </MemoryRouter>,
  );
}

describe('QuickCreateDialog', () => {
  it('creates from real project options and keeps the dialog open when requested', async () => {
    const user = userEvent.setup();
    renderDialog();

    await screen.findByRole('option', { name: 'Sprint 1' });
    await user.selectOptions(screen.getByLabelText('类型'), 'subtask');
    await user.type(screen.getByLabelText('标题'), 'New item');
    await user.type(screen.getByLabelText('描述'), 'Work details');
    await user.selectOptions(screen.getByLabelText('负责人'), 'user-1');
    await user.selectOptions(screen.getByLabelText('父级事项'), 'parent-1');
    await user.selectOptions(screen.getByLabelText('迭代'), 'sprint-1');
    await user.type(screen.getByLabelText('标签'), 'one, two');
    await user.click(screen.getByLabelText('继续创建'));
    await user.click(screen.getByRole('button', { name: '创建事项' }));

    await waitFor(() => expect(api.workItemsApi.create).toHaveBeenCalledWith({
      project_id: 'project-1',
      title: 'New item',
      description: 'Work details',
      type: 'subtask',
      priority: 'medium',
      owner_id: 'user-1',
      parent_id: 'parent-1',
      labels: ['one', 'two'],
    }));
    expect(api.sprintsApi.addItem).toHaveBeenCalledWith('sprint-1', { work_item_id: 'item-2' });
    expect(onCreated).toHaveBeenCalledWith(
      { id: 'item-2', key: 'DEMO-2', title: 'New item' }, true, undefined,
    );
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByLabelText('标题')).toHaveValue('');
  });

  it('keeps input visible and reports an API error when creation fails', async () => {
    api.workItemsApi.create.mockRejectedValue({ response: { data: { detail: '标题无效' } } });
    const user = userEvent.setup();
    renderDialog();

    await user.type(screen.getByLabelText('标题'), 'Keep this text');
    await user.click(screen.getByRole('button', { name: '创建事项' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('标题无效');
    expect(screen.getByLabelText('标题')).toHaveValue('Keep this text');
    expect(onCreated).not.toHaveBeenCalled();
  });

  it('reviews and atomically adopts selected AI drafts with a matched component', async () => {
    api.intakeDraftsApi.generateBatch.mockResolvedValue(response([{
      id: 'draft-1',
      revision: 1,
      payload: {
        title: 'Suggested title',
        description: 'A grounded description',
        type: 'requirement',
        priority: 'high',
        intent_summary: 'A grounded summary',
        acceptance_criteria: 'Visible result',
        clarification_questions: [],
        scope: [],
        non_goals: [],
        edge_cases: [],
        executable_specs: [],
        labels: ['customer'],
        component_suggestions: ['前端'],
        parent_suggestion: 'Account epic',
      },
    }]));
    const user = userEvent.setup();
    renderDialog();

    await user.click(await screen.findByRole('button', { name: 'AI 填写' }));
    await user.type(screen.getByLabelText('AI 需求文本'), '用户登录支持双因素认证');
    await user.click(screen.getByRole('button', { name: '生成可审阅草稿' }));
    expect(await screen.findByLabelText('草稿 1 标题')).toHaveValue('Suggested title');
    expect(screen.getByText('建议父级：Account epic')).toBeInTheDocument();
    expect(screen.getByLabelText('草稿 1 组件 前端')).toBeChecked();
    expect(api.intakeDraftsApi.adoptBatch).not.toHaveBeenCalled();

    await user.clear(screen.getByLabelText('草稿 1 标题'));
    await user.type(screen.getByLabelText('草稿 1 标题'), 'Updated title');
    await user.click(screen.getByRole('button', { name: '确认创建 1 条事项' }));

    await waitFor(() => expect(api.intakeDraftsApi.review).toHaveBeenCalledWith('draft-1', expect.objectContaining({
      title: 'Updated title',
      component_ids: ['component-1'],
      labels: ['customer'],
      acceptance_criteria: 'Visible result',
    })));
    expect(api.intakeDraftsApi.adoptBatch).toHaveBeenCalledWith({
      items: [{ draft_id: 'draft-1', expected_revision: 2, operation_id: expect.any(String) }],
    });
    expect(api.workItemsApi.create).not.toHaveBeenCalled();
    expect(onCreated).toHaveBeenCalledWith({ id: 'item-3', key: undefined, title: '已原子创建 1 条事项' }, false);
  });
});
