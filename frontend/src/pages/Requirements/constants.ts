export const mockRequirements = [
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

export const requirementTypeOptions = [
  { value: 'business', label: '业务需求', group: 'business', className: 'bg-blue-100 text-blue-700' },
  { value: 'stakeholder', label: '干系人需求', group: 'stakeholder', className: 'bg-purple-100 text-purple-700' },
  { value: 'solution_functional', label: '解决方案需求-功能', group: 'solution', className: 'bg-green-100 text-green-700' },
  { value: 'solution_non_functional', label: '解决方案需求-非功能', group: 'solution', className: 'bg-emerald-100 text-emerald-700' },
  { value: 'transition', label: '过渡需求', group: 'transition', className: 'bg-cyan-100 text-cyan-700' },
  { value: 'constraint', label: '约束', group: 'constraint', className: 'bg-red-100 text-red-700' },
  { value: 'functional', label: '解决方案需求-功能', group: 'solution', className: 'bg-green-100 text-green-700' },
  { value: 'non_functional', label: '解决方案需求-非功能', group: 'solution', className: 'bg-emerald-100 text-emerald-700' },
];

export const requirementStatusOptions = [
  { value: 'draft', label: '草稿', className: 'bg-gray-100 text-gray-600' },
  { value: 'under_review', label: '评审中', className: 'bg-yellow-100 text-yellow-700' },
  { value: 'approved', label: '已批准', className: 'bg-green-100 text-green-700' },
  { value: 'in_progress', label: '进行中', className: 'bg-blue-100 text-blue-700' },
  { value: 'implemented', label: '已实现', className: 'bg-purple-100 text-purple-700' },
  { value: 'verified', label: '已验证', className: 'bg-teal-100 text-teal-700' },
  { value: 'rejected', label: '已拒绝', className: 'bg-red-100 text-red-700' },
];

export const typeConfig = Object.fromEntries(requirementTypeOptions.map((option) => [option.value, option.className]));
export const typeLabels = Object.fromEntries(requirementTypeOptions.map((option) => [option.value, option.label]));
export const statusConfig = Object.fromEntries(requirementStatusOptions.map((option) => [option.value, option.className]));
export const statusLabels = Object.fromEntries(requirementStatusOptions.map((option) => [option.value, option.label]));

export const priorityConfig = {
  critical: { label: '紧急', color: 'text-red-700', dot: 'bg-red-700' },
  high: { label: '高', color: 'text-red-500', dot: 'bg-red-500' },
  medium: { label: '中', color: 'text-yellow-500', dot: 'bg-yellow-500' },
  low: { label: '低', color: 'text-green-500', dot: 'bg-green-500' },
};

export const baFilterOptions = [
  { value: 'all', label: '全部' },
  { value: 'business', label: '业务需求' },
  { value: 'stakeholder', label: '干系人需求' },
  { value: 'solution', label: '解决方案需求' },
  { value: 'transition', label: '过渡需求' },
];

export const BA_FIELDS = [
  { key: 'business_value', label: '业务价值', fallback: '未填写' },
  { key: 'value_outcome', label: '价值目标', fallback: '未关联' },
  { key: 'value_metric', label: '衡量指标', fallback: '未填写' },
  { key: 'stakeholder', label: '干系人', fallback: '未填写' },
  { key: 'acceptance_criteria', label: '验收标准', fallback: '未填写' },
];

import { aiApi } from '../../api/client';

// 需求树的节点形状：mock 数据与表单之间的映射对象，字段均可选。
export type RequirementNode = {
  id?: number;
  title?: string;
  type?: string;
  status?: string;
  priority?: string;
  description?: string;
  business_value?: string;
  value_outcome?: string;
  value_metric?: string;
  stakeholder?: string;
  acceptance_criteria?: string;
  notes?: string;
  parent_id?: number | null;
  children?: RequirementNode[];
};

export const createEmptyForm = () => ({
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

const pickValue = <T,>(obj: RequirementNode, key: keyof RequirementNode, fallback: T): T =>
  (obj[key] as T | null | undefined) || fallback;

export const formFromRequirement = (req: RequirementNode) => ({
  title: pickValue(req, 'title', ''),
  type: pickValue(req, 'type', 'business'),
  priority: pickValue(req, 'priority', 'medium'),
  description: pickValue(req, 'description', ''),
  parent_id: pickValue(req, 'parent_id', null as number | null),
  business_value: pickValue(req, 'business_value', ''),
  value_outcome: pickValue(req, 'value_outcome', ''),
  value_metric: pickValue(req, 'value_metric', ''),
  stakeholder: pickValue(req, 'stakeholder', ''),
  acceptance_criteria: pickValue(req, 'acceptance_criteria', ''),
  notes: pickValue(req, 'notes', ''),
});

export const AI_ACTIONS = {
  clarify: { label: 'AI澄清', api: aiApi.clarify, buildPayload: (_req: RequirementNode, text: string) => ({ requirement_text: text }) },
  split: { label: 'AI拆分', api: aiApi.split, buildPayload: (req: RequirementNode, text: string) => ({ requirement_text: text, requirement_type: req.type || 'functional' }) },
  brainstorm: { label: 'AI头脑风暴', api: aiApi.brainstorm, buildPayload: (req: RequirementNode, text: string) => ({ requirement_text: text, context: req.description || '' }) },
};

export const MOCK_AI_RESULTS = {
  clarify: (req: RequirementNode) => `**需求澄清分析 - ${req.title}**\n\n1. **目标用户**: 需要明确主要使用角色\n2. **边界条件**: 建议补充异常处理流程\n3. **验收标准**: 建议增加可量化的验收指标\n4. **依赖关系**: 需确认与其他模块的接口约定`,
  split: (req: RequirementNode) => `**需求拆分建议 - ${req.title}**\n\n建议拆分为以下子需求:\n1. 基础数据模型设计\n2. 核心业务逻辑实现\n3. 用户界面开发\n4. 接口联调与测试\n5. 性能优化与监控`,
  brainstorm: (req: RequirementNode) => `**头脑风暴 - ${req.title}**\n\n💡 创新点子:\n1. 引入AI辅助决策功能\n2. 增加实时协作编辑能力\n3. 支持自定义工作流模板\n4. 集成第三方数据源\n5. 添加智能推荐引擎`,
};
