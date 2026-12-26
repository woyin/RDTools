/**
 * JR-B01: navigation definition + module feature filtering.
 *
 * The default navigation focuses on core modules (项目、事项、迭代、时间线、报表、
 * 版本/发布、测试用例/执行、审批与 AI 草稿、通知、设置). Optional
 * modules stay hidden until enabled via RDTOOLS_FEATURES__* on the backend
 * (GET /api/v1/features). Items without a `module` key are always shown;
 * items with one disappear only when that feature flag is exactly false.
 */

export const navigationGroups = [
  {
    label: '规划',
    items: [
      { name: '我的工作', href: '/my-work', icon: 'user', adminOnly: false },
      { name: '工作台', href: '/', icon: 'dashboard', adminOnly: false },
      { name: '仪表盘', href: '/dashboard', icon: 'chart', adminOnly: false },
      { name: '事项池', href: '/work-items', icon: 'file', adminOnly: false },
      { name: '计划', href: '/sprints', icon: 'zap', adminOnly: false },
      { name: '时间线', href: '/gantt', icon: 'calendar', adminOnly: false },
    ],
  },
  {
    label: '执行',
    items: [
      { name: '验证', href: '/test-cases', icon: 'test', adminOnly: false },
      { name: '测试执行', href: '/test-runs', icon: 'check', adminOnly: false },
      { name: '发布', href: '/releases', icon: 'rocket', adminOnly: false },
      { name: '洞察', href: '/insights', icon: 'chart', adminOnly: false, module: 'insights' },
      { name: '项目', href: '/projects', icon: 'folder', adminOnly: false },
      { name: '代码', href: '/repos', icon: 'git', adminOnly: false, module: 'repos' },
      { name: '审批中心', href: '/approvals', icon: 'shield', adminOnly: false },
      { name: '追踪矩阵', href: '/traceability', icon: 'network', adminOnly: false, module: 'traceability' },
    ],
  },
  {
    label: '协作',
    items: [
      { name: '精益看板', href: '/lean-kanban', icon: 'grid', adminOnly: false, module: 'lean_kanban' },
      { name: 'AI助手', href: '/ai', icon: 'bot', adminOnly: false },
      { name: 'AI Agent', href: '/ai-agent', icon: 'bot', adminOnly: false, module: 'ai_agent' },
      { name: 'AI SDLC', href: '/ai-sdlc', icon: 'wand', adminOnly: false, module: 'ai_sdlc' },
      { name: 'AI4Coding 治理', href: '/ai-governance', icon: 'shield', adminOnly: false },
      { name: '企业流程模板', href: '/process-templates', icon: 'process', adminOnly: true },
      { name: '项目群治理与容量', href: '/portfolio-governance', icon: 'award', adminOnly: false },
      { name: '知识库 Wiki', href: '/wiki', icon: 'book', adminOnly: false },
      { name: '通知中心', href: '/notifications', icon: 'bell', adminOnly: false },
    ],
  },
  {
    label: '管理',
    items: [
      { name: '用户管理', href: '/admin/users', icon: 'users', adminOnly: true },
      { name: '组织', href: '/team', icon: 'users', adminOnly: true },
      { name: '权限矩阵', href: '/permissions', icon: 'key', adminOnly: true },
      { name: '价值地图', href: '/value-map', icon: 'map', adminOnly: true, module: 'value_map' },
      { name: '工作流规则', href: '/workflows', icon: 'workflow', adminOnly: true },
      { name: '自动化规则', href: '/automations', icon: 'wand', adminOnly: true },
      { name: '流程管理', href: '/processes', icon: 'process', adminOnly: true, module: 'processes' },
      { name: 'Issue管理', href: '/issues', icon: 'bug', adminOnly: true },
      { name: '迭代报告', href: '/sprint-reports', icon: 'chart', adminOnly: true },
      { name: '缺陷分析', href: '/defect-analysis', icon: 'pie', adminOnly: true, module: 'defect_analysis' },
      { name: '自定义看板', href: '/custom-dashboard', icon: 'dashboard', adminOnly: true, module: 'custom_dashboard' },
      { name: '集成管理', href: '/integrations', icon: 'link', adminOnly: true },
      { name: '开发指标', href: '/metrics', icon: 'chart', adminOnly: true, module: 'metrics' },
      { name: 'PM考核', href: '/pm-assessment', icon: 'award', adminOnly: true, module: 'pm_assessment' },
      { name: '五问法', href: '/five-whys', icon: 'help', adminOnly: true, module: 'five_whys' },
      { name: '组织与隔离', href: '/enterprise', icon: 'users', adminOnly: true },
      { name: '审计日志', href: '/audit-logs', icon: 'file', adminOnly: true },
      { name: '异常中心', href: '/anomalies', icon: 'alert', adminOnly: false },
      { name: '系统健康', href: '/system-health', icon: 'heart', adminOnly: true },
    ],
  },
];

/**
 * Filter nav groups by feature flags. Items whose `module` flag is exactly
 * false are removed; everything else (including unknown/null features)
 * stays visible so the nav renders before /features resolves.
 */
export function filterNavigation(groups, features) {
  return groups
    .map((group) => ({
      ...group,
      items: group.items.filter(
        (item) => !item.module || features?.[item.module] !== false,
      ),
    }))
    .filter((group) => group.items.length > 0);
}
