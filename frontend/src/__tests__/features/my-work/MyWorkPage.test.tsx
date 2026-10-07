import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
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

// Return fixture items by which group query hits. The five RQL queries are
// mutually exclusive (see queries.ts), so the mock — which emulates the
// backend — never returns one fixture for two different queries.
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

function seedSearchResults() {
  mockedSearch.rqlSearch.mockImplementation(async (body: unknown) => {
    const rql = (body as { rql: string }).rql;
    let hits: FixtureItem[] = [];
    if (rql.includes('due < "')) hits = [overdueItem];
    else if (rql.includes('due >= "')) hits = [weekItem];
    else if (rql.includes('statusCategory = in_progress')) hits = [progressItem];
    else if (rql.includes('statusCategory = todo')) hits = [todoItem];
    else hits = [reportedItem, unassignedItem]; // reportedByMe（单条 OR 查询）
    return response({ rql, total: hits.length, page: 1, page_size: 50, items: hits });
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
  function renderPage() {
    // 页面内含 react-router 的 <Link>（查看全部），需要 Router 上下文。
    render(
      <MemoryRouter initialEntries={['/my-work']}>
        <MyWorkPage />
      </MemoryRouter>,
    );
  }

  it('跨项目分组展示五个分组、数量与项目名', async () => {
    seedSearchResults();
    renderPage();

    await waitFor(() => {
      expect(screen.getByTestId('group-count-overdue')).toHaveTextContent('1');
    });
    expect(screen.getByTestId('group-count-dueThisWeek')).toHaveTextContent('1');
    expect(screen.getByTestId('group-count-inProgress')).toHaveTextContent('1');
    expect(screen.getByTestId('group-count-todo')).toHaveTextContent('1');
    expect(screen.getByTestId('group-count-reportedByMe')).toHaveTextContent('2');

    // 各组数量取接口 total；RQL 互斥后逾期事项不会重复出现在本周组。
    expect(screen.getByTestId('my-work-row-ALPHA-1')).toBeInTheDocument();
    expect(screen.queryByTestId('my-work-row-ALPHA-2')).toBeInTheDocument();
    // 项目列显示项目名（多个事项属于项目乙）。
    expect(screen.getAllByText('项目乙').length).toBeGreaterThanOrEqual(1);
    // 请求数量用 page_size: 50（每组最多显示 50 条）。
    expect(mockedSearch.rqlSearch).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, page_size: 50 }),
    );
  });

  it('total 大于显示条数：数量显示 57，只渲染 50 行，并提供查看全部链接', async () => {
    mockedSearch.rqlSearch.mockImplementation(async (body: unknown) => {
      const rql = (body as { rql: string }).rql;
      if (rql.includes('statusCategory = todo')) {
        const hits: FixtureItem[] = Array.from({ length: 57 }, (_, i) => ({
          id: `i-todo-${i}`, canonical_key: `ALPHA-${i + 10}`, title: `待开始 ${i}`, status: 'needs_triage',
          priority: 'low', due_date: null, project_id: 'p1',
        }));
        return response({ rql, total: 57, page: 1, page_size: 50, items: hits.slice(0, 50) });
      }
      return response({ rql, total: 0, page: 1, page_size: 50, items: [] });
    });
    renderPage();

    // 数量以接口 total 为准，而不是已拉取条数。
    expect(await screen.findByTestId('group-count-todo')).toHaveTextContent('57');
    const todoGroup = screen.getByTestId('group-todo');
    expect(todoGroup.querySelectorAll('li')).toHaveLength(50);

    // 超出时显示“共 N 条，查看全部”，链接到带对应 RQL 的事项搜索页。
    const requestedRql = mockedSearch.rqlSearch.mock.calls
      .map((call) => (call[0] as { rql: string }).rql)
      .find((rql) => rql.includes('statusCategory = todo')) as string;
    const more = screen.getByTestId('group-more-todo');
    expect(more).toHaveTextContent('共 57 条，查看全部');
    expect(more).toHaveAttribute('href', `/work-items?q=${encodeURIComponent(requestedRql)}`);

    // 其他组 total 为 0 不渲染，也不出现“查看全部”。
    expect(screen.queryByTestId('group-overdue')).not.toBeInTheDocument();
    expect(screen.queryByTestId('group-more-overdue')).not.toBeInTheDocument();
  });

  it('未超出 50 条的组不显示查看全部入口', async () => {
    seedSearchResults();
    renderPage();
    expect(await screen.findByTestId('my-work-row-ALPHA-1')).toBeInTheDocument();
    for (const id of ['overdue', 'dueThisWeek', 'inProgress', 'todo', 'reportedByMe']) {
      expect(screen.queryByTestId(`group-more-${id}`)).not.toBeInTheDocument();
    }
    // total 等于已显示条数（reportedByMe 为 2）。
    expect(within(screen.getByTestId('group-reportedByMe')).getByTestId('group-count-reportedByMe')).toHaveTextContent('2');
  });

  it('逾期事项的截止日期显示为红色', async () => {
    seedSearchResults();
    renderPage();
    const overdueRow = await screen.findByTestId('my-work-row-ALPHA-1');
    const dateCell = overdueRow.lastElementChild as HTMLElement;
    expect(dateCell.className).toContain('text-red-600');
    // 本周到期事项不是红色。
    const weekRow = screen.getByTestId('my-work-row-ALPHA-2');
    const weekDateCell = weekRow.lastElementChild as HTMLElement;
    expect(weekDateCell.className).not.toContain('text-red-600');
  });

  it('点击事项打开共用详情侧栏', async () => {
    seedSearchResults();
    renderPage();
    await screen.findByTestId('my-work-row-ALPHA-1');
    expect(screen.queryByTestId('detail-stub')).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId('my-work-row-ALPHA-1'));
    expect(screen.getByTestId('detail-stub')).toBeInTheDocument();
  });

  it('全部为空时显示空状态', async () => {
    mockedSearch.rqlSearch.mockResolvedValue(response({ rql: 'x', total: 0, page: 1, page_size: 50, items: [] }));
    renderPage();
    expect(await screen.findByText('没有进行中的工作')).toBeInTheDocument();
    expect(screen.queryByTestId('group-overdue')).not.toBeInTheDocument();
  });

  it('页面重新获得焦点时刷新数据', async () => {
    seedSearchResults();
    renderPage();
    await screen.findByTestId('my-work-row-ALPHA-1');
    const callsBefore = mockedSearch.rqlSearch.mock.calls.length;
    window.dispatchEvent(new Event('focus'));
    await waitFor(() => {
      expect(mockedSearch.rqlSearch.mock.calls.length).toBeGreaterThan(callsBefore);
    });
  });

  it('查询失败时显示错误提示而不是崩溃', async () => {
    mockedSearch.rqlSearch.mockRejectedValue({ response: { status: 500, data: { detail: '搜索服务暂不可用' } } });
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('搜索服务暂不可用');
    // 出错时不渲染分组列表，也不误报空状态。
    expect(screen.queryByTestId('group-overdue')).not.toBeInTheDocument();
    expect(screen.queryByText('没有进行中的工作')).not.toBeInTheDocument();
  });
});
