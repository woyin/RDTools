import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MyWorkPage from '../../../features/my-work/MyWorkPage';
import { projectsApi, searchApi } from '../../../api/client';

vi.mock('../../../api/client', () => ({
  searchApi: { rqlSearch: vi.fn() },
  projectsApi: { list: vi.fn() },
}));
vi.mock('../../../features/work-item-brief/useWorkItemBrief', () => ({
  useWorkItemBrief: () => ({ load: vi.fn().mockResolvedValue(undefined) }),
}));
vi.mock('../../../features/work-item-detail/WorkItemDetailPage', () => ({
  WorkItemDetail: () => <div data-testid="detail-stub">详情</div>,
}));
vi.mock('../../../features/work-item-brief/BriefEditor', () => ({
  BriefEditor: () => <div data-testid="brief-stub" />,
}));

const mockedSearch = vi.mocked(searchApi);
const mockedProjects = vi.mocked(projectsApi);

function response<T>(data: T) {
  return { data } as never;
}

interface FixtureItem {
  id: string;
  canonical_key: string;
  title: string;
  status: string;
  priority: string;
  due_date: string | null;
  project_id: string;
}

// Return fixture items by which group query hits. The overdue query uses the
// frontend isOverdue presentation boundary (due strictly before today), so
// fixture dates are expressed relative to "now" and stay valid over time.
function dayOffset(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${d.getFullYear()}-${m}-${day}`;
}

const overdueItem: FixtureItem = {
  id: 'i-overdue', canonical_key: 'ALPHA-1', title: '逾期事项', status: 'needs_triage',
  priority: 'high', due_date: dayOffset(-1), project_id: 'p1',
};
const weekItem: FixtureItem = {
  id: 'i-week', canonical_key: 'ALPHA-2', title: '本周到期', status: 'needs_triage',
  priority: 'medium', due_date: dayOffset(3), project_id: 'p2',
};
const progressItem: FixtureItem = {
  id: 'i-progress', canonical_key: 'ALPHA-3', title: '进行中事项', status: 'in_progress',
  priority: 'low', due_date: null, project_id: 'p1',
};
const todoItem: FixtureItem = {
  id: 'i-todo', canonical_key: 'ALPHA-4', title: '待开始事项', status: 'needs_triage',
  priority: 'medium', due_date: null, project_id: 'p1',
};
const reportedItem: FixtureItem = {
  id: 'i-reported', canonical_key: 'BETA-1', title: '我报告的他人事项', status: 'needs_triage',
  priority: 'medium', due_date: null, project_id: 'p2',
};
const unassignedItem: FixtureItem = {
  id: 'i-unassigned', canonical_key: 'BETA-2', title: '我报告的未分配事项', status: 'needs_triage',
  priority: 'medium', due_date: null, project_id: 'p2',
};

function seedSearchResults(items: FixtureItem[]) {
  mockedSearch.rqlSearch.mockImplementation(async (body: { rql: string }) => {
    const rql = body.rql;
    let hits: FixtureItem[] = [];
    if (rql.includes('due < startOfDay()')) hits = [overdueItem];
    else if (rql.includes('due >= startOfDay()')) hits = [weekItem, overdueItem]; // 重叠：验证去重
    else if (rql.includes('statusCategory = in_progress')) hits = [progressItem];
    else if (rql.includes('statusCategory = todo')) hits = [todoItem];
    else if (rql.includes('assignee != currentUser()')) hits = [reportedItem];
    else if (rql.includes('assignee IS EMPTY')) hits = [unassignedItem];
    return response({ rql, total: hits.length, page: 1, page_size: 100, items: hits });
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  mockedProjects.list.mockResolvedValue(response([
    { id: 'p1', key: 'ALPHA', name: '项目甲' },
    { id: 'p2', key: 'BETA', name: '项目乙' },
  ]));
});

describe('MyWorkPage（我的工作）', () => {
  it('跨项目分组展示五个分组、数量与项目名', async () => {
    seedSearchResults([]);
    render(<MyWorkPage />);

    await waitFor(() => {
      expect(screen.getByTestId('group-count-overdue')).toHaveTextContent('1');
    });
    expect(screen.getByTestId('group-count-dueThisWeek')).toHaveTextContent('1');
    expect(screen.getByTestId('group-count-inProgress')).toHaveTextContent('1');
    expect(screen.getByTestId('group-count-todo')).toHaveTextContent('1');
    expect(screen.getByTestId('group-count-reportedByMe')).toHaveTextContent('2');

    // 逾期与本周重叠的事项只出现在已逾期组。
    expect(screen.getByTestId('my-work-row-ALPHA-1')).toBeInTheDocument();
    expect(screen.queryByTestId('my-work-row-ALPHA-2')).toBeInTheDocument();
    // 项目列显示项目名（多个事项属于项目乙）。
    expect(screen.getAllByText('项目乙').length).toBeGreaterThanOrEqual(1);
  });

  it('逾期事项的截止日期显示为红色', async () => {
    seedSearchResults([]);
    render(<MyWorkPage />);
    const overdueRow = await screen.findByTestId('my-work-row-ALPHA-1');
    const dateCell = overdueRow.lastElementChild as HTMLElement;
    expect(dateCell.className).toContain('text-red-600');
    // 本周到期事项不是红色。
    const weekRow = screen.getByTestId('my-work-row-ALPHA-2');
    const weekDateCell = weekRow.lastElementChild as HTMLElement;
    expect(weekDateCell.className).not.toContain('text-red-600');
  });

  it('点击事项打开共用详情侧栏', async () => {
    seedSearchResults([]);
    render(<MyWorkPage />);
    await screen.findByTestId('my-work-row-ALPHA-1');
    expect(screen.queryByTestId('detail-stub')).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId('my-work-row-ALPHA-1'));
    expect(screen.getByTestId('detail-stub')).toBeInTheDocument();
  });

  it('全部为空时显示空状态', async () => {
    mockedSearch.rqlSearch.mockResolvedValue(response({ rql: 'x', total: 0, page: 1, page_size: 100, items: [] }));
    render(<MyWorkPage />);
    expect(await screen.findByText('没有进行中的工作')).toBeInTheDocument();
    expect(screen.queryByTestId('group-overdue')).not.toBeInTheDocument();
  });

  it('页面重新获得焦点时刷新数据', async () => {
    seedSearchResults([]);
    render(<MyWorkPage />);
    await screen.findByTestId('my-work-row-ALPHA-1');
    const callsBefore = mockedSearch.rqlSearch.mock.calls.length;
    window.dispatchEvent(new Event('focus'));
    await waitFor(() => {
      expect(mockedSearch.rqlSearch.mock.calls.length).toBeGreaterThan(callsBefore);
    });
  });

  it('查询失败时显示错误提示而不是崩溃', async () => {
    mockedSearch.rqlSearch.mockRejectedValue({ response: { status: 500, data: { detail: '搜索服务暂不可用' } } });
    render(<MyWorkPage />);
    expect(await screen.findByRole('alert')).toHaveTextContent('搜索服务暂不可用');
    // 出错时不渲染分组列表，也不误报空状态。
    expect(screen.queryByTestId('group-overdue')).not.toBeInTheDocument();
    expect(screen.queryByText('没有进行中的工作')).not.toBeInTheDocument();
  });
});
