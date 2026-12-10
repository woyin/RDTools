/**
 * 价值实现地图的纯派生逻辑（ADR 0008：契约字段取自生成类型，不手抄服务端契约）。
 *
 * 页面只负责取数与渲染；把「按类型筛选、按查询过滤、按阶段分桶」和标签回退
 * 规则放在这里，便于用简单单测锁定契约（阶段分桶、大小写不敏感搜索）。
 *
 * 这里的类型是展示投影：
 * - 只 Pick 页面实际读取的字段，避免跟随服务端新增字段漂移；
 * - 展示无关的标识字段保持生成契约的必填性，其余字段放宽为可选，以兼容
 *   旧/稀疏响应（重建前的页面同样容忍缺字段，运行时语义未改变）；
 * - 可空字段保留 null，交给 labelFor 统一按“空值不显示”处理。
 */

import type { components } from '../../api/generated/schema';

type ApiStage = components['schemas']['ValueMapStage'];
type ApiNode = components['schemas']['ValueMapNode'];
type ApiSummary = components['schemas']['ValueMapSummary'];
type ApiResponse = components['schemas']['ValueMapResponse'];

type MapStage = Pick<ApiStage, 'key' | 'label'> & Partial<Pick<ApiStage, 'description'>>;

export type MapNode = Pick<ApiNode, 'id' | 'type' | 'title' | 'outcome' | 'stage'> & Partial<Pick<ApiNode,
  | 'progress'
  | 'metrics'
  | 'personas'
  | 'requirement_type'
  | 'item_count'
  | 'realized_count'
  | 'at_risk_count'
  | 'weighted_value'
  | 'ba_type_counts'
  | 'status'
  | 'priority'
  | 'work_item_type'
  | 'risk'
>>;

type MapSummary = Pick<ApiSummary,
  | 'total_items'
  | 'realized_items'
  | 'validation_items'
  | 'at_risk_items'
  | 'average_progress'
  | 'weighted_value'
> & Partial<Pick<ApiSummary, 'realization_rate'>>;

export type ValueMapData = Omit<ApiResponse, 'stages' | 'nodes' | 'summary'> & {
  stages: MapStage[];
  nodes: MapNode[];
  summary: MapSummary;
};

export const priorityLabels: Record<string, string> = { critical: 'P0', high: 'P1', medium: 'P2', low: 'P3' };
export const statusLabels: Record<string, string> = {
  needs_triage: '待整理',
  needs_review: '待评审',
  ready_for_planning: '待计划',
  in_progress: '进行中',
  needs_validation: '待验证',
  done: '已完成',
  closed: '已关闭',
};
export const typeLabels: Record<string, string> = { requirement: '需求', bug: '缺陷', change: '变更', task: '任务', idea: '想法', decision_follow_up: '决策跟进', technical_debt: '技术债' };
export const requirementTypeLabels: Record<string, string> = { business: '业务需求', stakeholder: '干系人需求', solution_functional: '解决方案需求-功能', solution_non_functional: '解决方案需求-非功能', transition: '过渡需求', functional: '解决方案需求-功能', non_functional: '解决方案需求-非功能', constraint: '约束' };
export const stageAccent: Record<string, string> = {
  discover: 'border-slate-200 bg-slate-50',
  plan: 'border-blue-200 bg-blue-50',
  build: 'border-indigo-200 bg-indigo-50',
  validate: 'border-amber-200 bg-amber-50',
  realized: 'border-emerald-200 bg-emerald-50',
};

/** 已知值查表，未知值原样显示，空值（undefined/null/''）不显示。 */
export function labelFor(labels: Record<string, string>, value: string | null | undefined): string | null | undefined {
  return labels[value || ''] || value;
}

export function priorityBadgeClass(priority: string | null | undefined): string {
  if (priority === 'critical') return 'bg-red-100 text-red-700';
  if (priority === 'high') return 'bg-orange-100 text-orange-700';
  return 'bg-gray-100 text-gray-600';
}

/** 侧栏价值目标卡片的数据源。 */
export function outcomeNodesOf(nodes: MapNode[]): MapNode[] {
  return nodes.filter((node) => node.type === 'outcome');
}

/** 事项列：只保留 work_item，并支持按标题或价值目标做不区分大小写的包含匹配。 */
export function filterWorkItemNodes(nodes: MapNode[], query: string): MapNode[] {
  const needle = query.trim().toLowerCase();
  return nodes.filter((node) => node.type === 'work_item' && (
    !needle
    || node.title.toLowerCase().includes(needle)
    || node.outcome.toLowerCase().includes(needle)
  ));
}

/** 按 stage.key 分桶；未知阶段的事项不展示，未在 stages 中声明的阶段不创建列。 */
export function groupNodesByStage(stages: MapStage[], nodes: MapNode[]): Record<string, MapNode[]> {
  const grouped: Record<string, MapNode[]> = Object.fromEntries((stages || []).map((stage) => [stage.key, [] as MapNode[]]));
  for (const node of nodes) {
    grouped[node.stage]?.push(node);
  }
  return grouped;
}
