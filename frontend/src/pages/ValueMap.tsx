import { createElement, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Filter,
  Flag,
  Gauge,
  Layers3,
  Map,
  Search,
  Sparkles,
  Target,
  type LucideIcon,
} from 'lucide-react';
import { projectsApi, valueMapApi } from '../api/client';

type Project = { id: string; name: string; key?: string };

type MapStage = { key: string; label: string; description?: string };

type MapNode = {
  id: string;
  type: 'outcome' | 'work_item';
  title: string;
  outcome: string;
  stage: string;
  progress?: number;
  metrics?: string[];
  personas?: string[];
  requirement_type?: string;
  // outcome-only fields
  item_count?: number;
  realized_count?: number;
  at_risk_count?: number;
  weighted_value?: number;
  ba_type_counts?: Record<string, number>;
  // work-item-only fields
  status?: string;
  priority?: string;
  work_item_type?: string;
  risk?: string;
};

type ValueMapData = {
  project_id: string;
  outcome_filter: string | null;
  stages: MapStage[];
  nodes: MapNode[];
  links: unknown[];
  summary: {
    total_items: number;
    realized_items: number;
    validation_items: number;
    at_risk_items: number;
    average_progress: number;
    weighted_value: number;
    realization_rate?: number;
  };
  available_outcomes: string[];
};

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];

const mockMap: ValueMapData = {
  project_id: 'demo-project',
  outcome_filter: null,
  stages: [
    { key: 'discover', label: '识别价值', description: '待整理、评审中的想法和问题' },
    { key: 'plan', label: '规划方案', description: '已准备进入计划或排期的事项' },
    { key: 'build', label: '交付中', description: '正在实施的需求、任务和缺陷' },
    { key: 'validate', label: '验证价值', description: '等待验收、测试或业务验证的事项' },
    { key: 'realized', label: '已实现', description: '已完成或关闭，可沉淀价值证据' },
  ],
  nodes: [
    { id: 'outcome:提升客户自助解决率', type: 'outcome', title: '提升客户自助解决率', outcome: '提升客户自助解决率', stage: 'outcome', item_count: 3, realized_count: 1, at_risk_count: 0, weighted_value: 5.4, progress: 62, metrics: ['自助解决率', '人工转接率'], personas: ['客服主管'], ba_type_counts: { business: 1, solution_functional: 2 } },
    { id: 'work-item:1', type: 'work_item', title: '知识库答案推荐', outcome: '提升客户自助解决率', stage: 'build', status: 'in_progress', priority: 'high', work_item_type: 'requirement', progress: 55, metrics: ['自助解决率'], personas: ['客服主管'], requirement_type: 'solution_functional' },
    { id: 'work-item:2', type: 'work_item', title: 'FAQ 命中率埋点', outcome: '提升客户自助解决率', stage: 'validate', status: 'needs_validation', priority: 'medium', work_item_type: 'task', progress: 80, metrics: ['自助解决率'], requirement_type: 'solution_functional' },
    { id: 'work-item:3', type: 'work_item', title: '旧 FAQ 清理', outcome: '提升客户自助解决率', stage: 'realized', status: 'done', priority: 'low', work_item_type: 'task', progress: 100, requirement_type: 'transition' },
    { id: 'outcome:降低发布风险', type: 'outcome', title: '降低发布风险', outcome: '降低发布风险', stage: 'outcome', item_count: 2, realized_count: 0, at_risk_count: 1, weighted_value: 2.2, progress: 35, metrics: ['回滚次数'], personas: ['研发经理'], ba_type_counts: { business: 1, transition: 1 } },
    { id: 'work-item:4', type: 'work_item', title: '发布门禁补充冒烟测试', outcome: '降低发布风险', stage: 'plan', status: 'ready_for_planning', priority: 'critical', work_item_type: 'task', progress: 10, risk: '缺少核心路径覆盖', metrics: ['回滚次数'], requirement_type: 'transition' },
    { id: 'work-item:5', type: 'work_item', title: '失败用例自动归因', outcome: '降低发布风险', stage: 'discover', status: 'needs_review', priority: 'medium', work_item_type: 'idea', progress: 0, requirement_type: 'business' },
  ],
  links: [],
  summary: { total_items: 5, realized_items: 1, validation_items: 1, at_risk_items: 1, average_progress: 49, weighted_value: 7.6, realization_rate: 0.2 },
  available_outcomes: ['提升客户自助解决率', '降低发布风险'],
};

const priorityLabels: Record<string, string> = { critical: 'P0', high: 'P1', medium: 'P2', low: 'P3' };
const statusLabels: Record<string, string> = {
  needs_triage: '待整理',
  needs_review: '待评审',
  ready_for_planning: '待计划',
  in_progress: '进行中',
  needs_validation: '待验证',
  done: '已完成',
  closed: '已关闭',
};
const typeLabels: Record<string, string> = { requirement: '需求', bug: '缺陷', change: '变更', task: '任务', idea: '想法', decision_follow_up: '决策跟进', technical_debt: '技术债' };
const requirementTypeLabels: Record<string, string> = { business: '业务需求', stakeholder: '干系人需求', solution_functional: '解决方案需求-功能', solution_non_functional: '解决方案需求-非功能', transition: '过渡需求', functional: '解决方案需求-功能', non_functional: '解决方案需求-非功能', constraint: '约束' };
const stageAccent: Record<string, string> = {
  discover: 'border-slate-200 bg-slate-50',
  plan: 'border-blue-200 bg-blue-50',
  build: 'border-indigo-200 bg-indigo-50',
  validate: 'border-amber-200 bg-amber-50',
  realized: 'border-emerald-200 bg-emerald-50',
};

function EmptyState() {
  return (
    <div className="bg-white rounded-xl border border-dashed border-gray-300 p-10 text-center">
      <Map className="w-10 h-10 text-gray-300 mx-auto mb-3" />
      <h3 className="font-semibold text-gray-800">还没有可展示的价值地图</h3>
      <p className="mt-2 text-sm text-gray-500 max-w-xl mx-auto">
        在事项标签里添加 <span className="font-mono bg-gray-100 px-1 rounded">value:价值目标</span>、
        <span className="font-mono bg-gray-100 px-1 rounded ml-1">metric:衡量指标</span> 或
        <span className="font-mono bg-gray-100 px-1 rounded ml-1">persona:用户角色</span>，这里会自动聚合成价值实现地图。
      </p>
    </div>
  );
}

function SummaryCard({ title, value, subtitle, Icon: CardIcon, className }: {
  title: string;
  value: number | string;
  subtitle?: string;
  Icon: LucideIcon;
  className: string;
}) {
  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-4">
      <div className="flex items-center gap-2 text-sm text-gray-500">{createElement(CardIcon, { className: `w-4 h-4 ${className}` })}{title}</div>
      <div className="mt-3 text-2xl font-bold text-gray-900">{value}</div>
      {subtitle && <div className="mt-1 text-xs text-gray-400">{subtitle}</div>}
    </div>
  );
}

function OutcomeCard({ outcome, isSelected, onSelect }: {
  outcome: MapNode;
  isSelected: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      onClick={onSelect}
      className={`w-full text-left rounded-xl border p-4 transition-all ${isSelected ? 'border-indigo-300 bg-indigo-50 shadow-sm' : 'border-gray-100 bg-white hover:border-indigo-200 hover:shadow-sm'}`}
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 font-semibold text-gray-900"><Target className="w-4 h-4 text-indigo-500" />{outcome.title}</div>
          <div className="mt-2 flex flex-wrap gap-1">
            {(outcome.metrics || []).slice(0, 3).map((metric) => <span key={metric} className="text-[11px] px-2 py-0.5 rounded-full bg-white text-indigo-600 border border-indigo-100">{metric}</span>)}
            {(outcome.personas || []).slice(0, 2).map((persona) => <span key={persona} className="text-[11px] px-2 py-0.5 rounded-full bg-white text-slate-600 border border-slate-100">{persona}</span>)}
            {Object.entries(outcome.ba_type_counts || {}).map(([type, count]) => <span key={type} className="text-[11px] px-2 py-0.5 rounded-full bg-white text-emerald-700 border border-emerald-100">{requirementTypeLabels[type] || type}×{count}</span>)}
          </div>
        </div>
        <span className="text-xs px-2 py-1 rounded-full bg-gray-100 text-gray-600">{outcome.item_count} 项</span>
      </div>
      <div className="mt-4 grid grid-cols-3 gap-2 text-xs text-gray-500">
        <div><div className="font-semibold text-gray-800">{outcome.progress}%</div><div>平均进度</div></div>
        <div><div className="font-semibold text-emerald-700">{outcome.realized_count}</div><div>已实现</div></div>
        <div><div className="font-semibold text-red-600">{outcome.at_risk_count}</div><div>风险</div></div>
      </div>
      <div className="mt-3 h-1.5 rounded-full bg-gray-100 overflow-hidden">
        <div className="h-full bg-indigo-500" style={{ width: `${Math.min(outcome.progress || 0, 100)}%` }} />
      </div>
    </button>
  );
}

function WorkItemCard({ node }: { node: MapNode }) {
  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm p-3 hover:shadow-md transition-shadow">
      <div className="flex items-start justify-between gap-2">
        <div className="font-medium text-sm text-gray-900 leading-snug">{node.title}</div>
        <span className={`text-[10px] px-1.5 py-0.5 rounded-full ${node.priority === 'critical' ? 'bg-red-100 text-red-700' : node.priority === 'high' ? 'bg-orange-100 text-orange-700' : 'bg-gray-100 text-gray-600'}`}>{priorityLabels[node.priority || ''] || node.priority}</span>
      </div>
      <div className="mt-2 flex flex-wrap gap-1 text-[11px]">
        <span className="px-1.5 py-0.5 rounded bg-gray-100 text-gray-600">{typeLabels[node.work_item_type || ''] || node.work_item_type}</span>
        {node.requirement_type && <span className="px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700">{requirementTypeLabels[node.requirement_type] || node.requirement_type}</span>}
        <span className="px-1.5 py-0.5 rounded bg-gray-100 text-gray-600">{statusLabels[node.status || ''] || node.status}</span>
      </div>
      {node.risk && <div className="mt-2 flex items-start gap-1 text-xs text-red-600"><AlertTriangle className="w-3 h-3 mt-0.5 shrink-0" />{node.risk}</div>}
      <div className="mt-3 flex items-center gap-2">
        <div className="flex-1 h-1.5 rounded-full bg-gray-100 overflow-hidden"><div className="h-full bg-indigo-500" style={{ width: `${Math.min(node.progress || 0, 100)}%` }} /></div>
        <span className="text-[11px] text-gray-500">{node.progress}%</span>
      </div>
    </div>
  );
}

export default function ValueMap() {
  const [searchParams] = useSearchParams();
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(mockProjects[0].id);
  const [mapData, setMapData] = useState<ValueMapData>(mockMap);
  const [selectedOutcome, setSelectedOutcome] = useState(() => searchParams.get('outcome') || '');
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const loadProjects = async () => {
      try {
        const res = await projectsApi.list();
        if (res.data?.length) {
          setProjects(res.data);
          setSelectedProjectId((current) => current === 'demo-project' ? res.data[0].id : current || res.data[0].id);
        }
      } catch {
        setProjects(mockProjects);
      }
    };
    loadProjects();
  }, []);

  useEffect(() => {
    if (!selectedProjectId) return;
    const loadMap = async () => {
      setLoading(true);
      try {
        const res = await valueMapApi.getProjectMap(selectedProjectId, selectedOutcome ? { outcome: selectedOutcome } : {});
        setMapData(res.data);
      } catch {
        setMapData(selectedOutcome ? { ...mockMap, nodes: mockMap.nodes.filter((n) => n.outcome === selectedOutcome || (n.type === 'outcome' && n.title === selectedOutcome)), outcome_filter: selectedOutcome } : mockMap);
      } finally {
        setLoading(false);
      }
    };
    loadMap();
  }, [selectedProjectId, selectedOutcome]);

  const outcomeNodes = useMemo(() => mapData.nodes.filter((node) => node.type === 'outcome'), [mapData]);
  const workItemNodes = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return mapData.nodes.filter((node) => node.type === 'work_item' && (!needle || node.title.toLowerCase().includes(needle) || node.outcome.toLowerCase().includes(needle)));
  }, [mapData, query]);
  const nodesByStage = useMemo(() => {
    const grouped = Object.fromEntries((mapData.stages || []).map((stage) => [stage.key, [] as MapNode[]]));
    workItemNodes.forEach((node) => { if (grouped[node.stage]) grouped[node.stage].push(node); });
    return grouped;
  }, [mapData, workItemNodes]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs font-medium text-indigo-600 mb-1"><Sparkles className="w-4 h-4" />Value Realization Map</div>
          <h1 className="text-xl font-bold text-gray-900">价值实现地图</h1>
          <p className="text-sm text-gray-500 mt-1">把价值目标、衡量指标、用户角色和研发事项连成一张从发现到实现的地图。</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <select value={selectedProjectId || ''} onChange={(e) => setSelectedProjectId(e.target.value)} className="px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none focus:ring-2 focus:ring-indigo-500">
            {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
          </select>
          <select value={selectedOutcome} onChange={(e) => setSelectedOutcome(e.target.value)} className="px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none focus:ring-2 focus:ring-indigo-500">
            <option value="">全部价值目标</option>
            {(mapData.available_outcomes || []).map((outcome) => <option key={outcome} value={outcome}>{outcome}</option>)}
          </select>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-5 gap-4">
        <SummaryCard title="地图事项" value={mapData.summary.total_items} subtitle="纳入当前项目的事项" Icon={Layers3} className="text-indigo-500" />
        <SummaryCard title="已实现" value={mapData.summary.realized_items} subtitle={`${Math.round((mapData.summary.realization_rate || 0) * 100)}% 实现率`} Icon={CheckCircle2} className="text-emerald-500" />
        <SummaryCard title="待验证" value={mapData.summary.validation_items} subtitle="需要业务/测试确认" Icon={Flag} className="text-amber-500" />
        <SummaryCard title="风险事项" value={mapData.summary.at_risk_items} subtitle="P0、逾期或有风险说明" Icon={AlertTriangle} className="text-red-500" />
        <SummaryCard title="加权价值" value={mapData.summary.weighted_value} subtitle={`${mapData.summary.average_progress}% 平均进度`} Icon={Gauge} className="text-blue-500" />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[320px_1fr] gap-6">
        <aside className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold text-gray-900 flex items-center gap-2"><Target className="w-4 h-4 text-indigo-500" />价值目标</h2>
            {loading && <span className="text-xs text-gray-400">加载中...</span>}
          </div>
          {outcomeNodes.length ? outcomeNodes.map((outcome) => (
            <OutcomeCard key={outcome.id} outcome={outcome} isSelected={selectedOutcome === outcome.title} onSelect={() => setSelectedOutcome(selectedOutcome === outcome.title ? '' : outcome.title)} />
          )) : <EmptyState />}
        </aside>

        <section className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
          <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-3 p-4 border-b border-gray-100">
            <div>
              <h2 className="font-semibold text-gray-900 flex items-center gap-2"><Map className="w-4 h-4 text-indigo-500" />实现路径</h2>
              <p className="text-xs text-gray-500 mt-1">按交付阶段展示每个价值目标下的事项流动。</p>
            </div>
            <div className="relative">
              <Search className="w-4 h-4 text-gray-400 absolute left-3 top-2.5" />
              <input value={query} onChange={(e) => setQuery(e.target.value)} className="pl-9 pr-3 py-2 border border-gray-300 rounded-lg outline-none text-sm w-full md:w-72" placeholder="搜索事项或价值目标" />
            </div>
          </div>
          {workItemNodes.length === 0 ? (
            <div className="p-6"><EmptyState /></div>
          ) : (
            <div className="overflow-x-auto p-4">
              <div className="grid gap-3 min-w-[980px]" style={{ gridTemplateColumns: `repeat(${mapData.stages.length}, minmax(180px, 1fr))` }}>
                {mapData.stages.map((stage, index) => (
                  <div key={stage.key} className={`rounded-xl border p-3 ${stageAccent[stage.key] || 'border-gray-200 bg-gray-50'}`}>
                    <div className="flex items-start justify-between gap-2 mb-3">
                      <div>
                        <h3 className="font-semibold text-sm text-gray-900">{stage.label}</h3>
                        <p className="text-[11px] text-gray-500 mt-0.5">{stage.description}</p>
                      </div>
                      <span className="text-xs px-2 py-1 rounded-full bg-white/70 text-gray-600">{nodesByStage[stage.key]?.length || 0}</span>
                    </div>
                    <div className="space-y-3">
                      {(nodesByStage[stage.key] || []).map((node) => <WorkItemCard key={node.id} node={node} />)}
                      {index < mapData.stages.length - 1 && <div className="hidden xl:flex justify-end text-gray-300 pr-1"><ArrowRight className="w-4 h-4" /></div>}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
          <div className="flex items-center gap-2 px-4 py-3 border-t border-gray-100 text-xs text-gray-500 bg-gray-50">
            <Filter className="w-3.5 h-3.5" /> 标签约定：value/outcome/goal 定义价值目标，metric 定义衡量指标，persona 定义用户角色。
          </div>
        </section>
      </div>
    </div>
  );
}
