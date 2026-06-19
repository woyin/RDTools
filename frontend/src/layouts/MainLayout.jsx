import { Outlet, NavLink, useLocation } from 'react-router-dom';
import {
  BarChart3,
  Bell,
  BookOpen,
  Bot,
  Bug,
  CheckCircle2,
  FileText,
  FolderKanban,
  GitBranch,
  GitPullRequestArrow,
  KeyRound,
  LayoutDashboard,
  Link2,
  LogOut,
  Network,
  PieChart,
  Rocket,
  Search,
  Settings,
  ShieldCheck,
  TestTube2,
  User,
  Users,
  WandSparkles,
  Workflow,
  Zap,
  Keyboard,
} from 'lucide-react';
import CommandPalette from '../components/CommandPalette';
import ShortcutsHelp from '../components/ShortcutsHelp';
import useKeyboardShortcuts from '../hooks/useKeyboardShortcuts';

const navigation = [
  { name: '工作台', href: '/', icon: LayoutDashboard },
  { name: '仪表盘', href: '/dashboard', icon: BarChart3 },
  { name: '事项池', href: '/work-items', icon: FileText },
  { name: '计划', href: '/sprints', icon: Zap },
  { name: '验证', href: '/test-cases', icon: TestTube2 },
  { name: '测试执行', href: '/test-runs', icon: CheckCircle2 },
  { name: '发布', href: '/releases', icon: Rocket },
  { name: '洞察', href: '/insights', icon: BarChart3 },
  { name: '知识', href: '/wiki', icon: BookOpen },
  { name: '项目', href: '/projects', icon: FolderKanban },
  { name: '代码', href: '/repos', icon: GitBranch },
  { name: '组织', href: '/team', icon: Users },
  { name: '审批中心', href: '/approvals', icon: ShieldCheck },
  { name: '追踪矩阵', href: '/traceability', icon: Network },
  { name: '权限矩阵', href: '/permissions', icon: KeyRound },
  { name: '工作流规则', href: '/workflows', icon: GitPullRequestArrow },
  { name: '自动化规则', href: '/automations', icon: WandSparkles },
  { name: '通知集成', href: '/notifications', icon: Bell },
  { name: '流程管理', href: '/processes', icon: Workflow },
  { name: 'Issue管理', href: '/issues', icon: Bug },
  { name: '迭代报告', href: '/sprint-reports', icon: BarChart3 },
  { name: '缺陷分析', href: '/defect-analysis', icon: PieChart },
  { name: '自定义看板', href: '/custom-dashboard', icon: LayoutDashboard },
  { name: '集成管理', href: '/integrations', icon: Link2 },
  { name: 'AI助手', href: '/ai', icon: Bot },
  { name: 'AI Agent', href: '/ai-agent', icon: Bot },
  { name: '开发指标', href: '/metrics', icon: BarChart3 },
];

const pageTitles = {
  '/': '工作台',
  '/dashboard': '仪表盘',
  '/work-items': '事项池',
  '/projects': '项目管理',
  '/approvals': '审批中心',
  '/traceability': '追踪矩阵',
  '/permissions': '权限矩阵',
  '/workflows': '工作流规则',
  '/automations': '自动化规则',
  '/notifications': '通知集成',
  '/requirements': '需求管理',
  '/processes': '流程管理',
  '/issues': 'Issue管理',
  '/sprint-reports': '迭代报告',
  '/defect-analysis': '缺陷分析',
  '/custom-dashboard': '自定义看板',
  '/integrations': '集成管理',
  '/test-cases': '测试用例',
  '/test-runs': '测试执行',
  '/sprints': '迭代管理',
  '/releases': '发布',
  '/insights': '洞察',
  '/wiki': '知识库',
  '/repos': '代码仓库',
  '/team': '团队管理',
  '/ai': 'AI助手',
  '/ai-agent': 'AI Agent',
  '/metrics': '开发指标',
};

export default function MainLayout() {
  const location = useLocation();
  const currentTitle = pageTitles[location.pathname] || '工作台';
  const { showHelp, setShowHelp } = useKeyboardShortcuts();

  return (
    <div className="flex h-screen bg-gray-50">
      <aside className="w-64 bg-slate-800 text-white flex flex-col">
        <div className="h-16 flex items-center px-6 border-b border-slate-700">
          <div>
            <h1 className="text-xl font-bold text-white">RDTools</h1>
            <p className="text-xs text-slate-400">R&D全流程管控</p>
          </div>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-1 overflow-y-auto">
          {navigation.map((item) => (
            <NavLink
              key={item.href}
              to={item.href}
              end={item.href === '/'}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-indigo-600 text-white'
                    : 'text-slate-300 hover:bg-slate-700 hover:text-white'
                }`
              }
            >
              <item.icon className="w-5 h-5 shrink-0" />
              <span className="truncate">{item.name}</span>
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-slate-700 p-4">
          <div className="flex items-center gap-3 mb-3">
            <div className="w-8 h-8 rounded-full bg-indigo-500 flex items-center justify-center">
              <User className="w-4 h-4" />
            </div>
            <div>
              <p className="text-sm font-medium">张三</p>
              <p className="text-xs text-slate-400">项目经理</p>
            </div>
          </div>
          <div className="flex gap-2">
            <button className="flex items-center gap-2 text-xs text-slate-400 hover:text-white transition-colors">
              <Settings className="w-4 h-4" />
              设置
            </button>
            <button
              onClick={() => {
                localStorage.removeItem('token');
                window.location.href = '/login';
              }}
              className="flex items-center gap-2 text-xs text-slate-400 hover:text-white transition-colors ml-auto"
            >
              <LogOut className="w-4 h-4" />
              退出
            </button>
          </div>
        </div>
      </aside>

      <div className="flex-1 flex flex-col overflow-hidden">
        <header className="h-16 bg-white border-b border-gray-200 flex items-center justify-between px-6 shadow-sm">
          <h2 className="text-lg font-semibold text-gray-800">{currentTitle}</h2>
          <div className="flex items-center gap-3">
            {/* Search button (opens command palette) */}
            <button
              onClick={() => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', metaKey: true, bubbles: true }))}
              className="flex items-center gap-2 px-3 py-1.5 text-sm text-gray-500 bg-gray-50 border border-gray-200 rounded-lg hover:bg-gray-100 hover:text-gray-700 transition-colors"
            >
              <Search className="w-4 h-4" />
              <span className="hidden sm:inline">搜索...</span>
              <kbd className="hidden sm:inline-block px-1.5 py-0.5 text-[10px] font-medium text-gray-400 bg-white border border-gray-200 rounded">
                ⌘K
              </kbd>
            </button>

            {/* Keyboard shortcuts help */}
            <button
              onClick={() => setShowHelp(true)}
              className="p-2 text-gray-400 hover:text-gray-600 rounded-lg hover:bg-gray-100 transition-colors"
              title="键盘快捷键 (?)"
            >
              <Keyboard className="w-4 h-4" />
            </button>

            <div className="w-8 h-8 rounded-full bg-indigo-100 flex items-center justify-center">
              <User className="w-4 h-4 text-indigo-600" />
            </div>
          </div>
        </header>

        <main className="flex-1 overflow-auto p-6">
          <Outlet />
        </main>
      </div>

      {/* Global overlays */}
      <CommandPalette />
      <ShortcutsHelp isOpen={showHelp} onClose={() => setShowHelp(false)} />
    </div>
  );
}
