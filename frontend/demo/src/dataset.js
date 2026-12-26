/**
 * 公开演示（OSS08）合成数据集。
 * 全部为虚构内容：项目、成员、事项、验收证据、AI 记录均为演示占位数据，
 * 不含任何真实个人信息、真实接口返回或真实 AI 模型输出。
 * 浏览器内数据持久化在 localStorage 的 STORAGE_KEY 命名空间下。
 */

export const STORAGE_KEY = 'rdtools-demo:v1';
export const DATA_VERSION = 1;

export const TYPE_LABELS = {
  requirement: '需求',
  story: '故事',
  task: '任务',
  bug: '缺陷',
};

export const TYPE_COLORS = {
  requirement: 'bg-blue-100 text-blue-700',
  story: 'bg-indigo-100 text-indigo-700',
  task: 'bg-orange-100 text-orange-700',
  bug: 'bg-red-100 text-red-700',
};

export const PRIORITY_LABELS = {
  critical: '紧急',
  high: '高',
  medium: '中',
  low: '低',
};

export const PRIORITY_COLORS = {
  critical: 'bg-red-100 text-red-700',
  high: 'bg-orange-100 text-orange-700',
  medium: 'bg-yellow-100 text-yellow-700',
  low: 'bg-gray-100 text-gray-600',
};

export const STATUS_LABELS = {
  todo: '待办',
  in_progress: '进行中',
  review: '待验收',
  done: '已完成',
};

export const STATUS_ORDER = ['todo', 'in_progress', 'review', 'done'];

export const EVIDENCE_KINDS = ['测试记录', '评审结论', '截图', '文档'];

export const AI_KINDS = ['需求细化', '验收标准生成', '测试用例建议', '缺陷根因分析', '文档摘要'];

export const REVIEW_LABELS = {
  accepted: '已采纳',
  pending: '待复核',
  rejected: '已驳回',
};

export function createInitialData() {
  return {
    project: {
      key: 'DEMO',
      name: '研发效能平台（合成演示）',
      description: '用于公开演示的虚构项目：展示项目概览、看板、事项详情、验收追溯、AI 效能与迭代报告。所有数据均在浏览器内合成，不连接后端。',
      currentSprintId: 's2',
    },
    members: [
      { id: 'u1', name: '演示成员甲', role: '产品', initials: '甲' },
      { id: 'u2', name: '演示成员乙', role: '前端', initials: '乙' },
      { id: 'u3', name: '演示成员丙', role: '后端', initials: '丙' },
      { id: 'u4', name: '演示成员丁', role: '测试', initials: '丁' },
    ],
    sprints: [
      { id: 's1', name: '迭代 1', status: '已完成', start: '2026-11-16', end: '2026-11-27' },
      { id: 's2', name: '迭代 2', status: '进行中', start: '2026-11-30', end: '2026-12-11' },
      { id: 's3', name: '迭代 3', status: '规划中', start: '2026-12-14', end: '2026-12-25' },
    ],
    burndown: {
      s1: [
        { date: '11-16', ideal: 20, actual: 20 },
        { date: '11-17', ideal: 18, actual: 19 },
        { date: '11-18', ideal: 16, actual: 17 },
        { date: '11-19', ideal: 14, actual: 15 },
        { date: '11-20', ideal: 12, actual: 13 },
        { date: '11-23', ideal: 10, actual: 11 },
        { date: '11-24', ideal: 8, actual: 8 },
        { date: '11-25', ideal: 6, actual: 6 },
        { date: '11-26', ideal: 4, actual: 4 },
        { date: '11-27', ideal: 0, actual: 0 },
      ],
      s2: [
        { date: '11-30', ideal: 16, actual: 16 },
        { date: '12-01', ideal: 14, actual: 15 },
        { date: '12-02', ideal: 13, actual: 14 },
        { date: '12-03', ideal: 11, actual: 12 },
        { date: '12-04', ideal: 9, actual: 11 },
        { date: '12-07', ideal: 7, actual: 9 },
      ],
      s3: [],
    },
    workItems: [
      {
        id: 'w1',
        key: 'DEMO-1',
        type: 'requirement',
        title: '统一研发事项状态流转',
        description: '定义事项从 **待办** 到 **已完成** 的统一流转规则，并约束跨状态回退时的原因填写。\n\n- 状态集合：待办 / 进行中 / 待验收 / 已完成\n- 每次流转记录操作人与时间（演示中仅本地保存）',
        status: 'done',
        priority: 'high',
        assignee: 'u1',
        sprintId: 's1',
        storyPoints: 5,
        labels: ['流程', '后端'],
        acceptance: [
          { id: 'a1', text: '四类状态定义与流转规则可查', passed: true },
          { id: 'a2', text: '跨状态回退需填写原因', passed: true },
          { id: 'a3', text: '流转记录可在详情页查看', passed: true },
        ],
        evidence: [
          { id: 'e1', title: '状态流转评审结论', kind: '评审结论', status: 'verified', note: '评审通过，规则文档已归档（合成）' },
          { id: 'e2', title: '流转规则测试记录', kind: '测试记录', status: 'verified', note: '12 条合成用例全部通过' },
        ],
        updatedAt: '2026-11-26 16:20',
      },
      {
        id: 'w2',
        key: 'DEMO-2',
        type: 'story',
        title: '事项池支持多条件过滤',
        description: '事项池支持按关键词、类型、状态、负责人、优先级与迭代组合过滤，并支持一键清空条件。',
        status: 'done',
        priority: 'medium',
        assignee: 'u2',
        sprintId: 's1',
        storyPoints: 3,
        labels: ['前端', '过滤'],
        acceptance: [
          { id: 'a4', text: '六个过滤条件可组合生效', passed: true },
          { id: 'a5', text: '过滤结果为空时展示空状态提示', passed: true },
        ],
        evidence: [
          { id: 'e3', title: '过滤交互截图', kind: '截图', status: 'verified', note: '合成截图占位，未包含真实界面数据' },
        ],
        updatedAt: '2026-11-27 10:05',
      },
      {
        id: 'w3',
        key: 'DEMO-3',
        type: 'bug',
        title: '看板拖拽后状态未持久化（合成缺陷）',
        description: '现象：看板拖拽卡片到「已完成」后刷新页面，卡片回到原列。\n\n期望：状态变更立即写入本地存储并在刷新后保留。',
        status: 'done',
        priority: 'high',
        assignee: 'u3',
        sprintId: 's1',
        storyPoints: 2,
        labels: ['看板', '缺陷'],
        acceptance: [
          { id: 'a6', text: '拖拽后刷新页面状态保留', passed: true },
        ],
        evidence: [
          { id: 'e4', title: '缺陷复现与修复记录', kind: '测试记录', status: 'verified', note: '复现步骤与修复验证均为合成记录' },
        ],
        updatedAt: '2026-11-25 09:40',
      },
      {
        id: 'w4',
        key: 'DEMO-4',
        type: 'requirement',
        title: '验收证据追溯矩阵',
        description: '将需求、验收标准与验收证据建立可追溯关系，并在矩阵中展示每条需求的可追溯状态。\n\n追溯状态判定：\n1. 全部验收标准通过且至少一条已核验证据 → **可追溯**\n2. 存在未通过验收标准 → **未通过**\n3. 其余 → **证据不足**',
        status: 'in_progress',
        priority: 'high',
        assignee: 'u1',
        sprintId: 's2',
        storyPoints: 5,
        labels: ['追溯', '验收'],
        acceptance: [
          { id: 'a7', text: '矩阵按需求展示验收标准与证据', passed: true },
          { id: 'a8', text: '可追溯状态判定规则与文档一致', passed: false },
          { id: 'a9', text: '支持按追溯状态过滤', passed: false },
        ],
        evidence: [
          { id: 'e5', title: '追溯矩阵设计评审', kind: '评审结论', status: 'verified', note: '设计评审通过（合成）' },
          { id: 'e6', title: '矩阵联调测试记录', kind: '测试记录', status: 'pending', note: '待补充未通过场景的合成用例' },
        ],
        updatedAt: '2026-12-04 14:10',
      },
      {
        id: 'w5',
        key: 'DEMO-5',
        type: 'story',
        title: 'AI 建议采纳率看板',
        description: '展示合成 AI 建议的采纳率、节省工时与双闸门通过率；所有指标均在浏览器内计算，不调用任何真实 AI 模型。',
        status: 'in_progress',
        priority: 'medium',
        assignee: 'u2',
        sprintId: 's2',
        storyPoints: 3,
        labels: ['AI', '看板'],
        acceptance: [
          { id: 'a10', text: '指标卡片与图表口径一致', passed: true },
          { id: 'a11', text: '页面明确标注为合成数据且无真实 AI 调用', passed: false },
        ],
        evidence: [
          { id: 'e7', title: '看板口径说明文档', kind: '文档', status: 'pending', note: '待补充合成口径说明' },
        ],
        updatedAt: '2026-12-05 11:30',
      },
      {
        id: 'w6',
        key: 'DEMO-6',
        type: 'task',
        title: '补充合成演示数据集',
        description: '为公开演示补充中文合成项目、事项、验收与 AI 记录，确保不含真实个人资料。',
        status: 'review',
        priority: 'low',
        assignee: 'u4',
        sprintId: 's2',
        storyPoints: 1,
        labels: ['演示', '数据'],
        acceptance: [
          { id: 'a12', text: '数据集覆盖看板/详情/追溯/AI/报告五类页面', passed: true },
          { id: 'a13', text: '数据中不含真实姓名、邮箱、路径或密钥', passed: true },
        ],
        evidence: [
          { id: 'e8', title: '合成数据集清单', kind: '文档', status: 'pending', note: '等待验收人复核' },
        ],
        updatedAt: '2026-12-06 17:45',
      },
      {
        id: 'w7',
        key: 'DEMO-7',
        type: 'bug',
        title: '报告导出缺少迭代过滤（合成缺陷）',
        description: '现象：导出报告摘要时未按所选迭代过滤事项，导致其他迭代数据混入。\n\n期望：导出内容与页面所选迭代一致。',
        status: 'review',
        priority: 'critical',
        assignee: 'u3',
        sprintId: 's2',
        storyPoints: 2,
        labels: ['报告', '缺陷'],
        acceptance: [
          { id: 'a14', text: '导出内容与所选迭代一致', passed: true },
          { id: 'a15', text: '切换迭代后导出内容随之变化', passed: false },
        ],
        evidence: [
          { id: 'e9', title: '导出结果对比记录', kind: '测试记录', status: 'pending', note: '待补充切换迭代的对比样例' },
        ],
        updatedAt: '2026-12-07 09:15',
      },
      {
        id: 'w8',
        key: 'DEMO-8',
        type: 'story',
        title: '迭代燃尽与速率报表',
        description: '按迭代展示计划/完成故事点速率与燃尽曲线，数据来自当前演示状态与合成基准曲线。',
        status: 'todo',
        priority: 'medium',
        assignee: 'u2',
        sprintId: 's2',
        storyPoints: 3,
        labels: ['报表'],
        acceptance: [
          { id: 'a16', text: '速率图按迭代汇总计划与完成故事点', passed: false },
          { id: 'a17', text: '燃尽图展示理想与实际剩余', passed: false },
        ],
        evidence: [],
        updatedAt: '2026-12-07 15:00',
      },
      {
        id: 'w9',
        key: 'DEMO-9',
        type: 'requirement',
        title: 'AI4Coding 双闸门治理策略',
        description: '定义 AI 辅助生成的准入与准出双闸门：生成前登记用途，合入前核对验收证据。\n\n> 演示页面不执行任何真实 AI 调用。',
        status: 'todo',
        priority: 'high',
        assignee: 'u1',
        sprintId: 's3',
        storyPoints: 8,
        labels: ['AI', '治理'],
        acceptance: [
          { id: 'a18', text: '准入闸门检查项可配置', passed: false },
          { id: 'a19', text: '准出闸门与验收证据联动', passed: false },
          { id: 'a20', text: '治理记录可导出', passed: false },
        ],
        evidence: [],
        updatedAt: '2026-12-08 10:20',
      },
      {
        id: 'w10',
        key: 'DEMO-10',
        type: 'task',
        title: '整理发布说明模板',
        description: '整理一份中文发布说明模板，覆盖新增、变更、修复与已知问题四节。',
        status: 'todo',
        priority: 'low',
        assignee: 'u4',
        sprintId: 's3',
        storyPoints: 2,
        labels: ['发布', '文档'],
        acceptance: [
          { id: 'a21', text: '模板包含四个固定章节', passed: false },
        ],
        evidence: [],
        updatedAt: '2026-12-08 16:40',
      },
    ],
    aiRecords: [
      { id: 'ai1', itemKey: 'DEMO-1', kind: '需求细化', suggestions: 6, adopted: 5, savedMinutes: 40, gate: 'pass', sprintId: 's1', review: 'accepted', note: '拆分状态流转子任务（合成）' },
      { id: 'ai2', itemKey: 'DEMO-2', kind: '测试用例建议', suggestions: 8, adopted: 6, savedMinutes: 55, gate: 'pass', sprintId: 's1', review: 'accepted', note: '补充过滤组合用例（合成）' },
      { id: 'ai3', itemKey: 'DEMO-3', kind: '缺陷根因分析', suggestions: 4, adopted: 3, savedMinutes: 30, gate: 'pass', sprintId: 's1', review: 'accepted', note: '定位持久化时机问题（合成）' },
      { id: 'ai4', itemKey: 'DEMO-4', kind: '验收标准生成', suggestions: 5, adopted: 3, savedMinutes: 25, gate: 'pass', sprintId: 's2', review: 'pending', note: '生成三条验收标准（合成）' },
      { id: 'ai5', itemKey: 'DEMO-5', kind: '测试用例建议', suggestions: 7, adopted: 4, savedMinutes: 35, gate: 'blocked', sprintId: 's2', review: 'pending', note: '存在未覆盖的权限场景，闸门拦截（合成）' },
      { id: 'ai6', itemKey: 'DEMO-6', kind: '文档摘要', suggestions: 3, adopted: 2, savedMinutes: 15, gate: 'pass', sprintId: 's2', review: 'accepted', note: '生成数据集说明摘要（合成）' },
      { id: 'ai7', itemKey: 'DEMO-7', kind: '缺陷根因分析', suggestions: 5, adopted: 2, savedMinutes: 20, gate: 'blocked', sprintId: 's2', review: 'rejected', note: '根因证据不足，闸门拦截（合成）' },
      { id: 'ai8', itemKey: 'DEMO-9', kind: '需求细化', suggestions: 6, adopted: 4, savedMinutes: 45, gate: 'pass', sprintId: 's3', review: 'pending', note: '拆分双闸门检查项（合成）' },
    ],
  };
}
