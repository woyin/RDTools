/** 特征测试：价值实现地图的「按阶段分桶 / 搜索过滤 / 价值目标筛选」契约。
 *  这些断言锁定重构前可观察行为，抽取纯模型后必须保持不变。 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import ValueMap from '../../pages/ValueMap';
import { projectsApi, valueMapApi } from '../../api/client';

function response<T>(data: T): AxiosResponse<T> {
  return { data } as unknown as AxiosResponse<T>;
}

vi.mock('../../api/client', () => ({
  projectsApi: { list: vi.fn() },
  valueMapApi: { getProjectMap: vi.fn() },
}));

const mockedProjects = vi.mocked(projectsApi);
const mockedMap = vi.mocked(valueMapApi);

const MAP = {
  project_id: 'demo-project',
  outcome_filter: null,
  stages: [
    { key: 'discover', label: '发现阶段', description: '待整理与评审' },
    { key: 'build', label: '交付阶段', description: '实施中的事项' },
  ],
  nodes: [
    {
      id: 'outcome:自助', type: 'outcome', title: '提升自助解决率', outcome: '提升自助解决率',
      stage: 'outcome', item_count: 2, realized_count: 1, at_risk_count: 1, progress: 50,
      metrics: ['自助解决率'], personas: ['客服主管'], ba_type_counts: { business: 1 },
    },
    {
      id: 'wi-a', type: 'work_item', title: '知识库答案推荐', outcome: '提升自助解决率',
      stage: 'discover', priority: 'high', work_item_type: 'requirement',
      requirement_type: 'solution_functional', status: 'needs_review', progress: 10,
    },
    {
      id: 'wi-b', type: 'work_item', title: 'FAQ 命中率埋点', outcome: '提升自助解决率',
      stage: 'build', priority: 'critical', work_item_type: 'task', status: 'in_progress',
      progress: 60, risk: '缺少核心路径覆盖',
    },
    {
      id: 'wi-c', type: 'work_item', title: '发布回滚脚本', outcome: '降低发布风险',
      stage: 'build', priority: 'medium', work_item_type: 'task', status: 'done', progress: 100,
    },
  ],
  links: [],
  summary: {
    total_items: 3, realized_items: 1, validation_items: 0, at_risk_items: 1,
    average_progress: 56, weighted_value: 4.2, realization_rate: 1 / 3,
  },
  available_outcomes: ['提升自助解决率', '降低发布风险'],
};

function renderPage(search = '') {
  return render(
    <MemoryRouter initialEntries={[`/value-map${search}`]}>
      <ValueMap />
    </MemoryRouter>,
  );
}

function summaryCard(title: string): HTMLElement {
  const label = screen.getByText(title);
  const card = label.closest('div.rounded-xl');
  if (!card) throw new Error(`找不到汇总卡: ${title}`);
  return card as HTMLElement;
}

function stageColumn(label: string): HTMLElement {
  const heading = screen.getByRole('heading', { name: label });
  const column = heading.closest('div.rounded-xl');
  if (!column) throw new Error(`找不到阶段列: ${label}`);
  return column as HTMLElement;
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedProjects.list.mockResolvedValue(response([]));
  mockedMap.getProjectMap.mockResolvedValue(response(MAP));
});

describe('ValueMap 阶段分桶契约', () => {
  it('每个事项只出现在自己的阶段列，列计数与汇总卡取自接口', async () => {
    renderPage();

    // 等接口数据替换内置演示地图（演示数据里没有“发现阶段”）。
    await screen.findByRole('heading', { name: '发现阶段' });

    const discover = within(stageColumn('发现阶段'));
    const build = within(stageColumn('交付阶段'));

    expect(discover.getByText(/知识库答案推荐/)).toBeInTheDocument();
    expect(discover.queryByText(/FAQ 命中率埋点/)).not.toBeInTheDocument();
    expect(build.queryByText(/知识库答案推荐/)).not.toBeInTheDocument();
    expect(build.getByText(/FAQ 命中率埋点/)).toBeInTheDocument();
    expect(build.getByText(/发布回滚脚本/)).toBeInTheDocument();

    // 列头计数：发现阶段 1 条，交付阶段 2 条。
    expect(discover.getByText('1')).toBeInTheDocument();
    expect(build.getByText('2')).toBeInTheDocument();

    // 汇总卡：总量、实现率、平均进度都来自 summary。
    expect(summaryCard('地图事项')).toHaveTextContent('3');
    expect(summaryCard('加权价值')).toHaveTextContent('4.2');
    expect(screen.getByText('33% 实现率')).toBeInTheDocument();
    expect(screen.getByText('56% 平均进度')).toBeInTheDocument();

    // 事项卡片保留已有标签文案与进度。
    expect(build.getByText('缺少核心路径覆盖')).toBeInTheDocument();
    expect(build.getByText('60%')).toBeInTheDocument();
    expect(discover.getByText('10%')).toBeInTheDocument();
  });
});

describe('ValueMap 搜索过滤契约', () => {
  it('按标题匹配：忽略大小写与首尾空格，未命中的阶段列计数为 0', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('heading', { name: '发现阶段' });

    await user.type(screen.getByPlaceholderText('搜索事项或价值目标'), '  faq  ');

    const build = within(stageColumn('交付阶段'));
    expect(build.getByText(/FAQ 命中率埋点/)).toBeInTheDocument();
    expect(build.queryByText(/发布回滚脚本/)).not.toBeInTheDocument();
    expect(within(stageColumn('发现阶段')).getByText('0')).toBeInTheDocument();
  });

  it('按价值目标匹配，并给出无匹配时的空状态', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('heading', { name: '发现阶段' });

    const input = screen.getByPlaceholderText('搜索事项或价值目标');
    await user.type(input, '降低发布风险');

    const build = within(stageColumn('交付阶段'));
    expect(build.getByText(/发布回滚脚本/)).toBeInTheDocument();
    expect(build.queryByText(/FAQ 命中率埋点/)).not.toBeInTheDocument();

    await user.clear(input);
    await user.type(input, '不存在的关键字');
    expect(screen.getByText('还没有可展示的价值地图')).toBeInTheDocument();
  });
});

describe('ValueMap 价值目标筛选契约', () => {
  it('点击价值目标卡片按 outcome 重新查询，再点一次恢复全部', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('heading', { name: '发现阶段' });
    expect(mockedMap.getProjectMap).toHaveBeenCalledWith('demo-project', {});

    const card = screen.getByRole('button', { name: /提升自助解决率/ });
    await user.click(card);
    await waitFor(() => {
      expect(mockedMap.getProjectMap).toHaveBeenLastCalledWith('demo-project', { outcome: '提升自助解决率' });
    });

    await user.click(screen.getByRole('button', { name: /提升自助解决率/ }));
    await waitFor(() => {
      expect(mockedMap.getProjectMap).toHaveBeenLastCalledWith('demo-project', {});
    });
  });

  it('接口失败时按 outcome 过滤内置演示地图（降级分支保留筛选）', async () => {
    mockedMap.getProjectMap.mockRejectedValue(new Error('后端不可用'));
    renderPage('?outcome=降低发布风险');

    await waitFor(() => expect(mockedMap.getProjectMap).toHaveBeenCalledWith('demo-project', { outcome: '降低发布风险' }));
    expect(await screen.findByText(/发布门禁补充冒烟测试/)).toBeInTheDocument();
    expect(screen.queryByText(/知识库答案推荐/)).not.toBeInTheDocument();
  });

  it('接口失败时保留内置演示地图（现有降级契约）', async () => {
    mockedMap.getProjectMap.mockRejectedValue(new Error('后端不可用'));
    renderPage();

    await waitFor(() => expect(mockedMap.getProjectMap).toHaveBeenCalled());
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: '识别价值' })).toBeInTheDocument();
    });
    expect(screen.queryByRole('heading', { name: '发现阶段' })).not.toBeInTheDocument();
  });
});

describe('ValueMap 降级与边界', () => {
  it('summary 缺少 realization_rate 时按 0% 展示（兼容旧响应）', async () => {
    mockedMap.getProjectMap.mockResolvedValue(response({
      ...MAP,
      summary: {
        total_items: 3, realized_items: 1, validation_items: 0,
        at_risk_items: 1, average_progress: 56, weighted_value: 4.2,
      },
    }));
    renderPage();
    await screen.findByRole('heading', { name: '发现阶段' });

    expect(screen.getByText('0% 实现率')).toBeInTheDocument();
  });

  it('未知阶段键使用中性描边（阶段样式回退）', async () => {
    mockedMap.getProjectMap.mockResolvedValue(response({
      ...MAP,
      stages: [...MAP.stages, { key: 'archived', label: '归档阶段', description: '历史事项' }],
      nodes: [
        ...MAP.nodes,
        { id: 'wi-d', type: 'work_item', title: '历史遗留清理', outcome: '降低发布风险', stage: 'archived', priority: 'low', work_item_type: 'task', status: 'closed', progress: 100 },
      ],
    }));
    renderPage();
    await screen.findByRole('heading', { name: '归档阶段' });

    const column = stageColumn('归档阶段');
    expect(column.className).toContain('border-gray-200 bg-gray-50');
    expect(within(column).getByText(/历史遗留清理/)).toBeInTheDocument();
  });

  it('没有价值目标节点时侧栏显示空状态，阶段列照常渲染', async () => {
    mockedMap.getProjectMap.mockResolvedValue(response({
      ...MAP,
      nodes: MAP.nodes.filter((node) => node.type === 'work_item'),
      available_outcomes: [],
    }));
    renderPage();
    await screen.findByRole('heading', { name: '发现阶段' });

    expect(screen.getByText('还没有可展示的价值地图')).toBeInTheDocument();
    expect(within(stageColumn('交付阶段')).getByText('2')).toBeInTheDocument();
  });
});

describe('ValueMap 项目列表降级', () => {
  it('项目列表失败时保留内置演示项目并继续渲染地图', async () => {
    mockedProjects.list.mockRejectedValue(new Error('项目接口不可用'));
    renderPage();
    await screen.findByRole('heading', { name: '发现阶段' });

    expect(screen.getAllByRole('combobox')[0]).toHaveValue('demo-project');
    expect(mockedMap.getProjectMap).toHaveBeenCalledWith('demo-project', {});
    expect(screen.getByText(/FAQ 命中率埋点/)).toBeInTheDocument();
  });
});

describe('ValueMap 项目切换', () => {
  it('项目列表加载后选中第一个项目并查询对应地图', async () => {
    mockedProjects.list.mockResolvedValue(response([{ id: 'p-1', name: '项目一' }, { id: 'p-2', name: '项目二' }]));
    renderPage();

    await waitFor(() => expect(mockedMap.getProjectMap).toHaveBeenCalledWith('p-1', {}));
    expect(screen.getAllByRole('combobox')[0]).toHaveValue('p-1');
  });

  it('切换项目后按新项目重新查询', async () => {
    const user = userEvent.setup();
    mockedProjects.list.mockResolvedValue(response([{ id: 'p-1', name: '项目一' }, { id: 'p-2', name: '项目二' }]));
    renderPage();
    await waitFor(() => expect(mockedMap.getProjectMap).toHaveBeenCalledWith('p-1', {}));

    await user.selectOptions(screen.getAllByRole('combobox')[0], 'p-2');
    await waitFor(() => expect(mockedMap.getProjectMap).toHaveBeenLastCalledWith('p-2', {}));
  });
});
