/** 价值实现地图纯模型单测：分桶、搜索过滤与标签回退的契约。 */

import { describe, expect, it } from 'vitest';
import {
  filterWorkItemNodes,
  groupNodesByStage,
  labelFor,
  outcomeNodesOf,
  priorityBadgeClass,
  priorityLabels,
  requirementTypeLabels,
} from '../../pages/ValueMap/model';

// Fixture 类型直接取自工作区模型函数的参数，避免模型导出仅供测试使用的类型。
type MapStage = Parameters<typeof groupNodesByStage>[0][number];
type MapNode = Parameters<typeof groupNodesByStage>[1][number];

function node(id: string, overrides: Partial<MapNode> = {}): MapNode {
  return {
    id,
    type: 'work_item',
    title: `事项 ${id}`,
    outcome: '提升自助解决率',
    stage: 'build',
    ...overrides,
  };
}

const stages: MapStage[] = [
  { key: 'discover', label: '发现阶段' },
  { key: 'build', label: '交付阶段' },
];

describe('outcomeNodesOf', () => {
  it('只保留价值目标节点并保持原顺序', () => {
    const nodes = [
      node('a', { type: 'outcome', stage: 'outcome' }),
      node('b'),
      node('c', { type: 'outcome', stage: 'outcome' }),
    ];
    expect(outcomeNodesOf(nodes).map((n) => n.id)).toEqual(['a', 'c']);
    expect(outcomeNodesOf([])).toEqual([]);
  });
});

describe('filterWorkItemNodes', () => {
  const nodes = [
    node('a', { title: '知识库答案推荐', outcome: '提升自助解决率' }),
    node('b', { title: 'FAQ 命中率埋点', outcome: '提升自助解决率' }),
    node('c', { title: '发布回滚脚本', outcome: '降低发布风险' }),
    node('o', { type: 'outcome', stage: 'outcome', title: '提升自助解决率' }),
  ];

  it('空查询返回全部事项（不含价值目标节点）', () => {
    expect(filterWorkItemNodes(nodes, '').map((n) => n.id)).toEqual(['a', 'b', 'c']);
  });

  it('标题匹配不区分大小写并忽略首尾空格', () => {
    expect(filterWorkItemNodes(nodes, '  faq  ').map((n) => n.id)).toEqual(['b']);
  });

  it('也按价值目标匹配', () => {
    expect(filterWorkItemNodes(nodes, '降低发布风险').map((n) => n.id)).toEqual(['c']);

    // 价值目标含混合大小写拉丁字符：标题不匹配，只能靠价值目标命中。
    const mixed = [node('m', { title: '发布回滚脚本', outcome: '降低 Release Risk' })];
    expect(filterWorkItemNodes(mixed, '  release RISK  ').map((n) => n.id)).toEqual(['m']);
  });

  it('不匹配风险、状态等非标题/价值目标字段', () => {
    const withExtras = [node('d', { risk: '缺少核心路径覆盖', status: 'in_progress' })];
    expect(filterWorkItemNodes(withExtras, '核心路径')).toEqual([]);
    expect(filterWorkItemNodes(withExtras, 'in_progress')).toEqual([]);
  });

  it('价值目标按子串匹配（同一目标下的多个事项一起返回）', () => {
    expect(filterWorkItemNodes(nodes, '自助').map((n) => n.id)).toEqual(['a', 'b']);
  });

  it('无匹配返回空数组', () => {
    expect(filterWorkItemNodes(nodes, '不存在')).toEqual([]);
  });
});

describe('groupNodesByStage', () => {
  it('按阶段顺序建立列，并把事项放进自己的阶段（保持相对顺序）', () => {
    const grouped = groupNodesByStage(stages, [node('a', { stage: 'build' }), node('b', { stage: 'discover' }), node('c', { stage: 'build' })]);
    expect(Object.keys(grouped)).toEqual(['discover', 'build']);
    expect(grouped.discover.map((n) => n.id)).toEqual(['b']);
    expect(grouped.build.map((n) => n.id)).toEqual(['a', 'c']);
  });

  it('没有事项的阶段仍保留空列', () => {
    const grouped = groupNodesByStage(stages, []);
    expect(grouped).toEqual({ discover: [], build: [] });
  });

  it('未在 stages 中声明的阶段不创建列，落在未知阶段的事项不展示', () => {
    const grouped = groupNodesByStage(stages, [node('x', { stage: 'archived' })]);
    expect(Object.keys(grouped)).toEqual(['discover', 'build']);
    expect(grouped.discover).toEqual([]);
    expect(grouped.build).toEqual([]);
  });

  it('没有阶段定义时返回空映射', () => {
    expect(groupNodesByStage([], [node('a')])).toEqual({});
  });

  it('阶段键为空字符串时不匹配任何列', () => {
    expect(groupNodesByStage(stages, [node('a', { stage: '' })])).toEqual({ discover: [], build: [] });
  });
});

describe('labelFor / priorityBadgeClass', () => {
  it('已知值用标签，未知值原样显示，缺失值不显示', () => {
    expect(labelFor(priorityLabels, 'medium')).toBe('P2');
    expect(labelFor(priorityLabels, 'weird')).toBe('weird');
    expect(labelFor(priorityLabels, undefined)).toBeUndefined();
    expect(labelFor(priorityLabels, null)).toBeNull();
    expect(labelFor(priorityLabels, '')).toBe('');
  });

  it('需求类型别名共享同一展示标签', () => {
    expect(requirementTypeLabels.functional).toBe(requirementTypeLabels.solution_functional);
    expect(requirementTypeLabels.non_functional).toBe(requirementTypeLabels.solution_non_functional);
    expect(labelFor(requirementTypeLabels, 'transition')).toBe('过渡需求');
  });

  it('优先级徽章：P0/P1 各自配色，其余与缺失值走中性配色', () => {
    expect(priorityBadgeClass('critical')).toBe('bg-red-100 text-red-700');
    expect(priorityBadgeClass('high')).toBe('bg-orange-100 text-orange-700');
    expect(priorityBadgeClass('medium')).toBe('bg-gray-100 text-gray-600');
    expect(priorityBadgeClass(undefined)).toBe('bg-gray-100 text-gray-600');
  });
});
