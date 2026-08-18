import { useState, useEffect, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { FileText, Plus, ChevronRight, ChevronDown, Sparkles, Split, Lightbulb, X, Search, Filter, Target, Link2, BarChart3 } from 'lucide-react';
import { requirementsApi, aiApi } from '../api/client';
import { flattenRequirements, getTypeGroup } from '../utils/normalize';

const mockRequirements = [
  {
    id: 1, title: '用户管理模块', type: 'business', status: 'approved', priority: 'high',
    description: '实现完整的用户管理功能，包括注册、登录、权限控制等', business_value: '提升用户自助完成账号管理的效率', value_outcome: '提升自助服务效率', value_metric: '账号问题人工工单数', stakeholder: '运营负责人',
    children: [
      { id: 11, title: '用户注册功能', type: 'solution_functional', status: 'in_progress', priority: 'high', description: '支持邮箱和手机号注册', value_outcome: '提升自助服务效率', value_metric: '注册成功率', stakeholder: '新用户', children: [] },
      { id: 12, title: '用户登录功能', type: 'solution_functional', status: 'implemented', priority: 'high', description: '支持密码和SSO登录', value_outcome: '提升自助服务效率', value_metric: '登录成功率', stakeholder: '注册用户', children: [] },
      { id: 13, title: '权限控制', type: '功能需求', status: '评审中', priority: 'medium', description: 'RBAC权限模型', children: [] },
    ],
  },
  {
    id: 2, title: '数据分析功能', type: 'business', status: 'under_review', priority: 'high',
    description: '提供数据分析和可视化能力',
    children: [
      { id: 21, title: '数据看板', type: 'solution_functional', status: 'draft', priority: 'medium', description: '自定义数据看板', children: [] },
      { id: 22, title: '报表导出', type: 'transition', status: 'draft', priority: 'low', description: '支持PDF和Excel导出，迁移旧报表模板', children: [] },
    ],
  },
  {
    id: 3, title: '系统性能要求', type: 'solution_non_functional', status: 'approved', priority: 'high',
    description: '系统性能和稳定性要求',
    children: [
      { id: 31, title: 'API响应时间<200ms', type: 'solution_non_functional', status: 'verified', priority: 'high', description: '核心API响应时间小于200毫秒', children: [] },
    ],
  },
  {
    id: 4, title: '合规性要求', type: 'constraint', status: 'approved', priority: 'medium',
    description: '满足数据安全和隐私保护法规要求',
    children: [],
  },
  {
    id: 5, title: '多语言支持', type: 'stakeholder', status: 'draft', priority: 'low',
    description: '国际化客户要求支持中英文切换',
    children: [],
  },
];

const requirementTypeOptions = [
  { value: 'business', label: '业务需求', group: 'business', className: 'bg-blue-100 text-blue-700' },
  { value: 'stakeholder', label: '干系人需求', group: 'stakeholder', className: 'bg-purple-100 text-purple-700' },
  { value: 'solution_functional', label: '解决方案需求-功能', group: 'solution', className: 'bg-green-100 text-green-700' },
  { value: 'solution_non_functional', label: '解决方案需求-非功能', group: 'solution', className: 'bg-emerald-100 text-emerald-700' },
  { value: 'transition', label: '过渡需求', group: 'transition', className: 'bg-cyan-100 text-cyan-700' },
  { value: 'constraint', label: '约束', group: 'constraint', className: 'bg-red-100 text-red-700' },
  { value: 'functional', label: '解决方案需求-功能', group: 'solution', className: 'bg-green-100 text-green-700' },
  { value: 'non_functional', label: '解决方案需求-非功能', group: 'solution', className: 'bg-emerald-100 text-emerald-700' },
];

const requirementStatusOptions = [
  { value: 'draft', label: '草稿', className: 'bg-gray-100 text-gray-600' },
  { value: 'under_review', label: '评审中', className: 'bg-yellow-100 text-yellow-700' },
  { value: 'approved', label: '已批准', className: 'bg-green-100 text-green-700' },
  { value: 'in_progress', label: '进行中', className: 'bg-blue-100 text-blue-700' },
  { value: 'implemented', label: '已实现', className: 'bg-purple-100 text-purple-700' },
  { value: 'verified', label: '已验证', className: 'bg-teal-100 text-teal-700' },
  { value: 'rejected', label: '已拒绝', className: 'bg-red-100 text-red-700' },
];

const typeConfig = Object.fromEntries(requirementTypeOptions.map((option) => [option.value, option.className]));
const typeLabels = Object.fromEntries(requirementTypeOptions.map((option) => [option.value, option.label]));
const statusConfig = Object.fromEntries(requirementStatusOptions.map((option) => [option.value, option.className]));
const statusLabels = Object.fromEntries(requirementStatusOptions.map((option) => [option.value, option.label]));

const priorityConfig = {
  critical: { label: '紧急', color: 'text-red-700', dot: 'bg-red-700' },
  high: { label: '高', color: 'text-red-500', dot: 'bg-red-500' },
  medium: { label: '中', color: 'text-yellow-500', dot: 'bg-yellow-500' },
  low: { label: '低', color: 'text-green-500', dot: 'bg-green-500' },
};

const baFilterOptions = [
  { value: 'all', label: '全部' },
  { value: 'business', label: '业务需求' },
  { value: 'stakeholder', label: '干系人需求' },
  { value: 'solution', label: '解决方案需求' },
  { value: 'transition', label: '过渡需求' },
];

const BA_FIELDS = [
  { key: 'business_value', label: '业务价值', fallback: '未填写' },
  { key: 'value_outcome', label: '价值目标', fallback: '未关联' },
  { key: 'value_metric', label: '衡量指标', fallback: '未填写' },
  { key: 'stakeholder', label: '干系人', fallback: '未填写' },
  { key: 'acceptance_criteria', label: '验收标准', fallback: '未填写' },
];

const createEmptyForm = () => ({
  title: '',
  type: 'business',
  priority: 'medium',
  description: '',
  parent_id: null,
  business_value: '',
  value_outcome: '',
  value_metric: '',
  stakeholder: '',
  acceptance_criteria: '',
  notes: '',
});

const pickValue = (obj, key, fallback) => obj[key] || fallback;

const formFromRequirement = (req) => ({
  title: pickValue(req, 'title', ''),
  type: pickValue(req, 'type', 'business'),
  priority: pickValue(req, 'priority', 'medium'),
  description: pickValue(req, 'description', ''),
  parent_id: pickValue(req, 'parent_id', null),
  business_value: pickValue(req, 'business_value', ''),
  value_outcome: pickValue(req, 'value_outcome', ''),
  value_metric: pickValue(req, 'value_metric', ''),
  stakeholder: pickValue(req, 'stakeholder', ''),
  acceptance_criteria: pickValue(req, 'acceptance_criteria', ''),
  notes: pickValue(req, 'notes', ''),
});

const AI_ACTIONS = {
  clarify: { label: 'AI澄清', api: aiApi.clarify, buildPayload: (req, text) => ({ requirement_text: text }) },
  split: { label: 'AI拆分', api: aiApi.split, buildPayload: (req, text) => ({ requirement_text: text, requirement_type: req.type || 'functional' }) },
  brainstorm: { label: 'AI头脑风暴', api: aiApi.brainstorm, buildPayload: (req, text) => ({ requirement_text: text, context: req.description || '' }) },
};

const MOCK_AI_RESULTS = {
  clarify: (req) => `**需求澄清分析 - ${req.title}**\n\n1. **目标用户**: 需要明确主要使用角色\n2. **边界条件**: 建议补充异常处理流程\n3. **验收标准**: 建议增加可量化的验收指标\n4. **依赖关系**: 需确认与其他模块的接口约定`,
  split: (req) => `**需求拆分建议 - ${req.title}**\n\n建议拆分为以下子需求:\n1. 基础数据模型设计\n2. 核心业务逻辑实现\n3. 用户界面开发\n4. 接口联调与测试\n5. 性能优化与监控`,
  brainstorm: (req) => `**头脑风暴 - ${req.title}**\n\n💡 创新点子:\n1. 引入AI辅助决策功能\n2. 增加实时协作编辑能力\n3. 支持自定义工作流模板\n4. 集成第三方数据源\n5. 添加智能推荐引擎`,
};

function ConfigBadge({ config, labels, value, fallbackClass = 'bg-gray-100 text-gray-600' }) {
  return (
    <span className={`text-xs px-2 py-0.5 rounded-full ${config[value] || fallbackClass}`}>
      {labels[value] || value}
    </span>
  );
}

function RowActions({ req, onAiAction }) {
  return (
    <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
      <button onClick={(e) => { e.stopPropagation(); onAiAction('clarify', req); }} className="p-1 text-blue-500 hover:bg-blue-50 rounded text-xs flex items-center gap-1" title="AI澄清">
        <Sparkles className="w-3 h-3" />
      </button>
      <button onClick={(e) => { e.stopPropagation(); onAiAction('split', req); }} className="p-1 text-purple-500 hover:bg-purple-50 rounded text-xs flex items-center gap-1" title="AI拆分">
        <Split className="w-3 h-3" />
      </button>
      <button onClick={(e) => { e.stopPropagation(); onAiAction('brainstorm', req); }} className="p-1 text-amber-500 hover:bg-amber-50 rounded text-xs flex items-center gap-1" title="AI头脑风暴">
        <Lightbulb className="w-3 h-3" />
      </button>
    </div>
  );
}

function RequirementRow({ req, level = 0, onSelect, onAiAction }) {
  const [expanded, setExpanded] = useState(true);
  const hasChildren = req.children?.length > 0;
  const priority = priorityConfig[req.priority] || priorityConfig.medium;

  return (
    <>
      <div
        className="flex items-center gap-2 px-4 py-3 hover:bg-gray-50 border-b border-gray-50 cursor-pointer transition-colors group"
        style={{ paddingLeft: `${level * 24 + 16}px` }}
      >
        {hasChildren ? (
          <button onClick={() => setExpanded(!expanded)} className="p-0.5 hover:bg-gray-200 rounded">
            {expanded ? <ChevronDown className="w-4 h-4 text-gray-400" /> : <ChevronRight className="w-4 h-4 text-gray-400" />}
          </button>
        ) : (
          <span className="w-5" />
        )}

        <div className={`w-2 h-2 rounded-full ${priority.dot}`} title={`优先级: ${priority.label}`} />

        <span className="flex-1 text-sm font-medium text-gray-800 cursor-pointer hover:text-indigo-600" onClick={() => onSelect(req)}>
          {req.title}
        </span>

        <ConfigBadge config={typeConfig} labels={typeLabels} value={req.type} />
        <ConfigBadge config={statusConfig} labels={statusLabels} value={req.status} />

        <RowActions req={req} onAiAction={onAiAction} />
      </div>

      {expanded && hasChildren && req.children.map((child) => (
        <RequirementRow key={child.id} req={child} level={level + 1} onSelect={onSelect} onAiAction={onAiAction} />
      ))}
    </>
  );
}

export default function Requirements() {
  const navigate = useNavigate();
  const [requirements, setRequirements] = useState(mockRequirements);
  const [selectedReq, setSelectedReq] = useState(null);
  const [showPanel, setShowPanel] = useState(false);
  const [panelMode, setPanelMode] = useState('view');
  const [searchQuery, setSearchQuery] = useState('');
  const [typeFilter, setTypeFilter] = useState('all');
  const [aiResult, setAiResult] = useState(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [formData, setFormData] = useState(createEmptyForm());

  useEffect(() => {
    const load = async () => {
      try {
        const projectId = localStorage.getItem('selectedProjectId');
        if (!projectId) return;
        const res = await requirementsApi.list(projectId, true);
        if (res.data?.length) setRequirements(res.data);
      } catch { /* keep mock requirements */ }
    };
    load();
  }, []);

  const allRequirements = useMemo(() => flattenRequirements(requirements), [requirements]);
  const baStats = useMemo(() => {
    const counts = { business: 0, stakeholder: 0, solution: 0, transition: 0, linkedValue: 0 };
    for (const req of allRequirements) {
      const group = getTypeGroup(req.type);
      if (counts[group] !== undefined) counts[group] += 1;
      if (req.value_outcome) counts.linkedValue += 1;
    }
    return counts;
  }, [allRequirements]);

  const filteredRequirements = useMemo(() => {
    const needle = searchQuery.trim().toLowerCase();
    const matches = (req) => {
      const typeMatches = typeFilter === 'all' || getTypeGroup(req.type) === typeFilter;
      const textMatches = !needle || [req.title, req.description, req.value_outcome, req.stakeholder].some((value) => (value || '').toLowerCase().includes(needle));
      const childMatches = (req.children || []).some(matches);
      return (typeMatches && textMatches) || childMatches;
    };
    return requirements.filter(matches);
  }, [requirements, searchQuery, typeFilter]);

  const handleSelect = (req) => {
    setSelectedReq(req);
    setPanelMode('view');
    setShowPanel(true);
    setAiResult(null);
  };

  const handleCreate = () => {
    setSelectedReq(null);
    setPanelMode('create');
    setFormData(createEmptyForm());
    setShowPanel(true);
    setAiResult(null);
  };

  const handleSave = async () => {
    try {
      if (panelMode === 'create') {
        const projectId = localStorage.getItem('selectedProjectId');
        if (!projectId) {
          setShowPanel(false);
          return;
        }
        await requirementsApi.create({ ...formData, project_id: projectId });
      } else {
        await requirementsApi.update(selectedReq.id, formData);
      }
    } catch {
      if (panelMode === 'create') {
        const newReq = { ...formData, id: Date.now(), children: [], status: 'draft' };
        setRequirements([...requirements, newReq]);
      }
    }
    setShowPanel(false);
  };

  const handleAiAction = async (action, req) => {
    setSelectedReq(req);
    setShowPanel(true);
    setPanelMode('view');
    setAiLoading(true);
    setAiResult(null);

    const config = AI_ACTIONS[action];
    const requirementText = `${req.title}\n${req.description || ''}`.trim();
    try {
      const res = await config.api(config.buildPayload(req, requirementText));
      const content = res.data?.content || res.data?.suggestions || res.data;
      setAiResult({ type: action, label: config.label, content: typeof content === 'string' ? content : JSON.stringify(content, null, 2) });
    } catch {
      setAiResult({ type: action, label: config.label, content: MOCK_AI_RESULTS[action](req) });
    }
    setAiLoading(false);
  };

  return (
    <div className="flex gap-0 h-full">
      <div className={`flex-1 transition-all ${showPanel ? 'mr-96' : ''}`}>
        <div className="flex items-center justify-between mb-4">
          <div>
            <h1 className="text-xl font-bold text-gray-800">需求管理</h1>
            <p className="text-sm text-gray-500 mt-1">管理和跟踪所有项目需求</p>
          </div>
          <button onClick={handleCreate} className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium">
            <Plus className="w-4 h-4" />
            新建需求
          </button>
        </div>

        <StatsBar baStats={baStats} allCount={allRequirements.length} />

        <div className="flex items-center gap-3 mb-4">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="搜索需求..."
              className="w-full pl-10 pr-4 py-2 border border-gray-200 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
            />
          </div>
          <button className="flex items-center gap-2 px-3 py-2 border border-gray-200 rounded-lg hover:bg-gray-50 text-sm text-gray-600">
            <Filter className="w-4 h-4" />
            筛选
          </button>
        </div>

        <div className="flex items-center gap-2 mb-4 flex-wrap">
          {baFilterOptions.map((option) => (
            <button
              key={option.value}
              onClick={() => setTypeFilter(option.value)}
              className={`px-3 py-1.5 rounded-full text-xs font-medium border transition-colors ${typeFilter === option.value ? 'bg-indigo-600 text-white border-indigo-600' : 'bg-white text-gray-600 border-gray-200 hover:border-indigo-200'}`}
            >
              {option.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-3 mb-4 flex-wrap">
          {Object.entries(typeConfig).map(([type, cls]) => (
            <span key={type} className={`text-xs px-2 py-0.5 rounded-full ${cls}`}>{typeLabels[type] || type}</span>
          ))}
        </div>

        <div className="bg-white rounded-xl shadow-sm border border-gray-100">
          <div className="border-b border-gray-100 px-4 py-3 flex items-center gap-2 text-xs font-medium text-gray-500 uppercase">
            <FileText className="w-4 h-4" />
            需求列表 ({requirements.length})
          </div>
          {filteredRequirements
            .map((req) => (
              <RequirementRow key={req.id} req={req} onSelect={handleSelect} onAiAction={handleAiAction} />
            ))}
        </div>
      </div>

      {showPanel && (
        <SidePanel
          panelMode={panelMode}
          selectedReq={selectedReq}
          formData={formData}
          setFormData={setFormData}
          aiLoading={aiLoading}
          aiResult={aiResult}
          onClose={() => setShowPanel(false)}
          onSave={handleSave}
          onAiAction={handleAiAction}
          onEdit={() => { setPanelMode('edit'); setFormData(formFromRequirement(selectedReq)); }}
          navigate={navigate}
        />
      )}
    </div>
  );
}

function StatsBar({ baStats, allCount }) {
  const cards = [
    { label: '业务需求', value: baStats.business, icon: BarChart3, color: 'text-blue-500' },
    { label: '干系人需求', value: baStats.stakeholder, icon: FileText, color: 'text-purple-500' },
    { label: '解决方案需求', value: baStats.solution, icon: Split, color: 'text-green-500' },
    { label: '过渡需求', value: baStats.transition, icon: ChevronRight, color: 'text-cyan-500' },
    { label: '已关联价值', value: `${baStats.linkedValue}/${allCount || 0}`, icon: Target, color: 'text-indigo-500' },
  ];

  return (
    <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-4">
      {cards.map((c) => (
        <div key={c.label} className="bg-white border border-gray-100 rounded-xl p-3 shadow-sm">
          <div className="flex items-center gap-2 text-xs text-gray-500"><c.icon className={`w-3.5 h-3.5 ${c.color}`} />{c.label}</div>
          <div className="mt-2 text-xl font-semibold text-gray-900">{c.value}</div>
        </div>
      ))}
    </div>
  );
}

function SidePanel({ panelMode, selectedReq, formData, setFormData, aiLoading, aiResult, onClose, onSave, onAiAction, onEdit, navigate }) {
  const title = panelMode === 'create' ? '新建需求' : panelMode === 'edit' ? '编辑需求' : '需求详情';
  const showForm = panelMode === 'create' || panelMode === 'edit';

  return (
    <div className="fixed right-0 top-0 h-full w-96 bg-white shadow-xl border-l border-gray-200 z-40 overflow-y-auto">
      <div className="sticky top-0 bg-white border-b border-gray-100 px-5 py-4 flex items-center justify-between">
        <h3 className="font-semibold text-gray-800">{title}</h3>
        <button onClick={onClose} className="p-1 hover:bg-gray-100 rounded">
          <X className="w-5 h-5 text-gray-400" />
        </button>
      </div>

      <div className="p-5">
        {!showForm && selectedReq && (
          <RequirementView selectedReq={selectedReq} aiLoading={aiLoading} aiResult={aiResult} onAiAction={onAiAction} onEdit={onEdit} navigate={navigate} />
        )}
        {showForm && <RequirementForm formData={formData} setFormData={setFormData} onSave={onSave} onCancel={onClose} />}
      </div>
    </div>
  );
}

function RequirementView({ selectedReq, aiLoading, aiResult, onAiAction, onEdit, navigate }) {
  return (
    <div className="space-y-4">
      <div>
        <h4 className="text-lg font-semibold text-gray-800">{selectedReq.title}</h4>
        <div className="flex items-center gap-2 mt-2">
          <ConfigBadge config={typeConfig} labels={typeLabels} value={selectedReq.type} />
          <ConfigBadge config={statusConfig} labels={statusLabels} value={selectedReq.status} />
          <span className={`text-xs font-medium ${priorityConfig[selectedReq.priority]?.color}`}>
            优先级: {priorityConfig[selectedReq.priority]?.label}
          </span>
        </div>
      </div>
      <div>
        <label className="block text-xs font-medium text-gray-500 mb-1">描述</label>
        <p className="text-sm text-gray-700">{selectedReq.description || '暂无描述'}</p>
      </div>
      <div className="rounded-xl border border-indigo-100 bg-indigo-50/50 p-3 space-y-2">
        <div className="flex items-center gap-2 text-sm font-medium text-indigo-700"><Target className="w-4 h-4" />Business Analysis</div>
        <div className="grid grid-cols-1 gap-2 text-xs text-gray-600">
          {BA_FIELDS.map((field) => <BaField key={field.key} req={selectedReq} field={field} />)}
        </div>
        {selectedReq.value_outcome && (
          <button
            onClick={() => navigate(`/value-map?outcome=${encodeURIComponent(selectedReq.value_outcome)}`)}
            className="mt-2 inline-flex items-center gap-1.5 text-xs text-indigo-600 hover:text-indigo-800 font-medium"
          >
            <Link2 className="w-3.5 h-3.5" /> 查看对应价值地图
          </button>
        )}
      </div>
      <div className="flex gap-2">
        <button
          onClick={onEdit}
          className="flex-1 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors"
        >
          编辑
        </button>
      </div>

      <div className="border-t border-gray-100 pt-4">
        <h5 className="text-sm font-medium text-gray-700 mb-3">AI 操作</h5>
        <div className="flex flex-col gap-2">
          <AiActionButton action="clarify" onAiAction={onAiAction} selectedReq={selectedReq} />
          <AiActionButton action="split" onAiAction={onAiAction} selectedReq={selectedReq} />
          <AiActionButton action="brainstorm" onAiAction={onAiAction} selectedReq={selectedReq} />
        </div>
      </div>

      {aiLoading && (
        <div className="border-t border-gray-100 pt-4">
          <div className="flex items-center gap-2 text-sm text-gray-500">
            <div className="w-4 h-4 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin" />
            AI分析中...
          </div>
        </div>
      )}
      {aiResult && (
        <div className="border-t border-gray-100 pt-4">
          <h5 className="text-sm font-medium text-gray-700 mb-2">{aiResult.label} 结果</h5>
          <div className="bg-gray-50 rounded-lg p-3 text-sm text-gray-700 whitespace-pre-wrap">{aiResult.content}</div>
        </div>
      )}
    </div>
  );
}

function AiActionButton({ action, selectedReq, onAiAction }) {
  const styles = {
    clarify: 'bg-blue-50 text-blue-700 hover:bg-blue-100',
    split: 'bg-purple-50 text-purple-700 hover:bg-purple-100',
    brainstorm: 'bg-amber-50 text-amber-700 hover:bg-amber-100',
  };
  const icons = { clarify: Sparkles, split: Split, brainstorm: Lightbulb };
  const Icon = icons[action];
  const label = AI_ACTIONS[action].label;
  return (
    <button onClick={() => onAiAction(action, selectedReq)} className={`flex items-center gap-2 px-3 py-2 text-sm rounded-lg transition-colors ${styles[action]}`}>
      <Icon className="w-4 h-4" /> {label}
    </button>
  );
}

function BaField({ req, field }) {
  return (
    <div><span className="text-gray-400">{field.label}：</span>{req[field.key] || field.fallback}</div>
  );
}

function RequirementForm({ formData, setFormData, onSave, onCancel }) {
  return (
    <div className="space-y-4">
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">标题</label>
        <input
          type="text"
          value={formData.title}
          onChange={(e) => setFormData({ ...formData, title: e.target.value })}
          placeholder="请输入需求标题"
          className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
        />
      </div>
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">类型</label>
        <select value={formData.type} onChange={(e) => setFormData({ ...formData, type: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm">
          {requirementTypeOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
      </div>
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">优先级</label>
        <select value={formData.priority} onChange={(e) => setFormData({ ...formData, priority: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm">
          <option value="high">高</option>
          <option value="medium">中</option>
          <option value="low">低</option>
        </select>
      </div>
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">描述</label>
        <textarea
          value={formData.description}
          onChange={(e) => setFormData({ ...formData, description: e.target.value })}
          placeholder="请输入需求描述"
          rows={4}
          className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm resize-none"
        />
      </div>
      <div className="border-t border-gray-100 pt-4 space-y-3">
        <div className="flex items-center gap-2 text-sm font-medium text-gray-700"><Target className="w-4 h-4 text-indigo-500" />价值与 BA 信息</div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">业务价值</label>
          <textarea value={formData.business_value} onChange={(e) => setFormData({ ...formData, business_value: e.target.value })} placeholder="说明为什么值得做" rows={2} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">价值目标</label>
          <input value={formData.value_outcome} onChange={(e) => setFormData({ ...formData, value_outcome: e.target.value })} placeholder="如：提升转化率" className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">衡量指标</label>
          <input value={formData.value_metric} onChange={(e) => setFormData({ ...formData, value_metric: e.target.value })} placeholder="如：下单转化率" className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">干系人/用户角色</label>
          <input value={formData.stakeholder} onChange={(e) => setFormData({ ...formData, stakeholder: e.target.value })} placeholder="如：采购经理" className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">验收标准</label>
          <textarea value={formData.acceptance_criteria} onChange={(e) => setFormData({ ...formData, acceptance_criteria: e.target.value })} placeholder="价值验证或验收条件" rows={2} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" />
        </div>
      </div>
      <div className="flex gap-2 pt-2">
        <button onClick={onCancel} className="flex-1 py-2 text-sm border border-gray-300 text-gray-700 rounded-lg hover:bg-gray-50 transition-colors">取消</button>
        <button onClick={onSave} className="flex-1 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors">保存</button>
      </div>
    </div>
  );
}
