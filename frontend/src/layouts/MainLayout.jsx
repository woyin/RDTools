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
  Map,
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
  Award,
  Keyboard,
  Moon,
  Sun,
  Menu,
  X,
  Calendar,
  LayoutGrid,
  HelpCircle,
} from 'lucide-react';
import { useState, useEffect } from 'react';
import CommandPalette from '../components/CommandPalette';
import ShortcutsHelp from '../components/ShortcutsHelp';
import useKeyboardShortcuts from '../hooks/useKeyboardShortcuts';
import useAuth from '../hooks/useAuth';
import useAIStatus, { AI_UNCONFIGURED_REASON } from '../hooks/useAIStatus';

const navigationGroups = [
  {
    label: '规划',
    items: [
      { name: '工作台', href: '/', icon: LayoutDashboard, adminOnly: false },
      { name: '仪表盘', href: '/dashboard', icon: BarChart3, adminOnly: false },
      { name: '事项池', href: '/work-items', icon: FileText, adminOnly: false },
      { name: '计划', href: '/sprints', icon: Zap, adminOnly: false },
    ],
  },
  {
    label: '执行',
    items: [
      { name: '验证', href: '/test-cases', icon: TestTube2, adminOnly: false },
      { name: '测试执行', href: '/test-runs', icon: CheckCircle2, adminOnly: false },
      { name: '发布', href: '/releases', icon: Rocket, adminOnly: false },
      { name: '洞察', href: '/insights', icon: BarChart3, adminOnly: false },
      { name: '知识', href: '/wiki', icon: BookOpen, adminOnly: false },
      { name: '项目', href: '/projects', icon: FolderKanban, adminOnly: false },
      { name: '代码', href: '/repos', icon: GitBranch, adminOnly: false },
      { name: '审批中心', href: '/approvals', icon: ShieldCheck, adminOnly: false },
      { name: '追踪矩阵', href: '/traceability', icon: Network, adminOnly: false },
    ],
  },
  {
    label: '协作',
    items: [
      { name: '甘特图', href: '/gantt', icon: Calendar, adminOnly: false },
      { name: '精益看板', href: '/lean-kanban', icon: LayoutGrid, adminOnly: false },
      { name: 'AI助手', href: '/ai', icon: Bot, adminOnly: false },
      { name: 'AI Agent', href: '/ai-agent', icon: Bot, adminOnly: false },
      { name: 'AI SDLC', href: '/ai-sdlc', icon: WandSparkles, adminOnly: false },
    ],
  },
  {
    label: '管理',
    items: [
      { name: '组织', href: '/team', icon: Users, adminOnly: true },
      { name: '权限矩阵', href: '/permissions', icon: KeyRound, adminOnly: true },
      { name: '价值地图', href: '/value-map', icon: Map, adminOnly: true },
      { name: '工作流规则', href: '/workflows', icon: GitPullRequestArrow, adminOnly: true },
      { name: '自动化规则', href: '/automations', icon: WandSparkles, adminOnly: true },
      { name: '通知集成', href: '/notifications', icon: Bell, adminOnly: true },
      { name: '流程管理', href: '/processes', icon: Workflow, adminOnly: true },
      { name: 'Issue管理', href: '/issues', icon: Bug, adminOnly: true },
      { name: '迭代报告', href: '/sprint-reports', icon: BarChart3, adminOnly: true },
      { name: '缺陷分析', href: '/defect-analysis', icon: PieChart, adminOnly: true },
      { name: '自定义看板', href: '/custom-dashboard', icon: LayoutDashboard, adminOnly: true },
      { name: '集成管理', href: '/integrations', icon: Link2, adminOnly: true },
      { name: '开发指标', href: '/metrics', icon: BarChart3, adminOnly: true },
      { name: 'PM考核', href: '/pm-assessment', icon: Award, adminOnly: true },
      { name: '五问法', href: '/five-whys', icon: HelpCircle, adminOnly: true },
    ],
  },
];

const pageTitles = {
  '/': '工作台',
  '/dashboard': '仪表盘',
  '/work-items': '事项池',
  '/projects': '项目管理',
  '/approvals': '审批中心',
  '/traceability': '追踪矩阵',
  '/value-map': '价值实现地图',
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
  '/ai-sdlc': 'AI SDLC 编排',
  '/metrics': '开发指标',
  '/pm-assessment': '项目经理考核',
  '/gantt': '甘特图',
  '/lean-kanban': '精益看板',
  '/five-whys': '五问法',
};

function resolveUser(user, roleLabel) {
  const displayName = user?.full_name || user?.username || '用户';
  return {
    displayName,
    displayRole: roleLabel || '成员',
    userInitial: displayName.charAt(0).toUpperCase(),
    isAdmin: user?.role === 'admin',
  };
}

function NavItem({ item, onNavigate }) {
  return (
    <NavLink
      to={item.href}
      end={item.href === '/'}
      onClick={onNavigate}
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
  );
}

function SidebarNav({ navGroups, isAdmin, onNavigate }) {
  return (
    <nav className="overflow-y-auto flex-1 min-h-0 px-3 py-4 space-y-1">
      {navGroups.map((group) => {
        if (group.label === '管理' && !isAdmin) return null;
        return (
          <div key={group.label}>
            <div className="pt-4 pb-1 px-3">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                {group.label}
              </p>
            </div>
            {group.items.map((item) => (
              <NavItem key={item.href} item={item} onNavigate={onNavigate} />
            ))}
          </div>
        );
      })}
    </nav>
  );
}

function SidebarFooter({ userInitial, displayName, displayRole, darkMode, setDarkMode, logout }) {
  return (
    <div className="flex-shrink-0 border-t border-slate-700 p-4">
      <div className="flex items-center gap-3 mb-3">
        <div className="w-8 h-8 rounded-full bg-indigo-500 flex items-center justify-center text-white font-medium text-sm">
          {userInitial}
        </div>
        <div className="min-w-0">
          <p className="text-sm font-medium truncate">{displayName}</p>
          <p className="text-xs text-slate-400 truncate">{displayRole}</p>
        </div>
      </div>
      <div className="flex gap-2">
        <button
          onClick={() => setDarkMode(!darkMode)}
          className="flex items-center gap-2 text-xs text-slate-400 hover:text-white transition-colors"
          title={darkMode ? '切换到亮色模式' : '切换到深色模式'}
        >
          {darkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
        </button>
        <button className="flex items-center gap-2 text-xs text-slate-400 hover:text-white transition-colors">
          <Settings className="w-4 h-4" />
          设置
        </button>
        <button
          onClick={logout}
          className="flex items-center gap-2 text-xs text-slate-400 hover:text-white transition-colors ml-auto"
        >
          <LogOut className="w-4 h-4" />
          退出
        </button>
      </div>
    </div>
  );
}

function HeaderBar({ currentTitle, setSidebarOpen, darkMode, setDarkMode, userInitial, setShowHelp }) {
  return (
    <header className="h-16 bg-white dark:bg-gray-850 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between px-4 sm:px-6 shadow-sm">
      <div className="flex items-center gap-3">
        <button
          onClick={() => setSidebarOpen(true)}
          className="lg:hidden p-2 text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-200 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700"
        >
          <Menu className="w-5 h-5" />
        </button>
        <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">RDTools / {currentTitle}</h2>
      </div>
      <div className="flex items-center gap-3">
        <button
          onClick={() => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', metaKey: true, bubbles: true }))}
          className="flex items-center gap-2 px-3 py-1.5 text-sm text-gray-500 dark:text-gray-400 bg-gray-50 dark:bg-gray-700 border border-gray-200 dark:border-gray-600 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-600 hover:text-gray-700 dark:hover:text-gray-200 transition-colors"
        >
          <Search className="w-4 h-4" title="搜索事项、项目、成员 (⌘K)" />
          <span className="hidden sm:inline">搜索...</span>
          <kbd className="hidden sm:inline-block px-1.5 py-0.5 text-[10px] font-medium text-gray-400 dark:text-gray-500 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-600 rounded">
            ⌘K
          </kbd>
        </button>
        <button
          onClick={() => setShowHelp(true)}
          className="p-2 text-gray-400 hover:text-gray-600 dark:text-gray-500 dark:hover:text-gray-300 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 transition-colors"
          title="键盘快捷键 (?)"
        >
          <Keyboard className="w-4 h-4" />
        </button>
        <button
          onClick={() => setDarkMode(!darkMode)}
          className="p-2 text-gray-400 hover:text-gray-600 dark:text-gray-500 dark:hover:text-gray-300 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 transition-colors"
          title={darkMode ? '切换到亮色模式' : '切换到深色模式'}
        >
          {darkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
        </button>
        <div className="w-8 h-8 rounded-full bg-indigo-100 dark:bg-indigo-900 flex items-center justify-center">
          <span className="text-sm font-medium text-indigo-600 dark:text-indigo-300">{userInitial}</span>
        </div>
      </div>
    </header>
  );
}

export default function MainLayout() {
  const location = useLocation();
  const currentTitle = pageTitles[location.pathname] || '工作台';
  const { showHelp, setShowHelp } = useKeyboardShortcuts();
  const { user, roleLabel, logout } = useAuth();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [darkMode, setDarkMode] = useState(() => {
    if (typeof window !== 'undefined') {
      return localStorage.getItem('theme') === 'dark' ||
        (!localStorage.getItem('theme') && window.matchMedia('(prefers-color-scheme: dark)').matches);
    }
    return false;
  });

  useEffect(() => {
    if (darkMode) {
      document.documentElement.classList.add('dark');
      localStorage.setItem('theme', 'dark');
    } else {
      document.documentElement.classList.remove('dark');
      localStorage.setItem('theme', 'light');
    }
  }, [darkMode]);

  const { displayName, displayRole, userInitial, isAdmin } = resolveUser(user, roleLabel);
  const { status: aiStatus } = useAIStatus();
  const showAiBanner = isAdmin && aiStatus !== null && !aiStatus.configured;

  return (
    <div className="flex h-screen bg-gray-50 dark:bg-gray-900">
      {/* Mobile sidebar overlay */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/50 lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-50 w-64 bg-slate-800 text-white flex flex-col transform transition-transform duration-200 ease-in-out lg:relative lg:translate-x-0 ${
          sidebarOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="h-16 flex items-center justify-between px-6 border-b border-slate-700">
          <div>
            <h1 className="text-xl font-bold text-white">RDTools</h1>
            <p className="text-xs text-slate-400">R&D全流程管控</p>
          </div>
          <button
            onClick={() => setSidebarOpen(false)}
            className="lg:hidden p-1 text-slate-400 hover:text-white"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <SidebarNav navGroups={navigationGroups} isAdmin={isAdmin} onNavigate={() => setSidebarOpen(false)} />

        <SidebarFooter userInitial={userInitial} displayName={displayName} displayRole={displayRole} darkMode={darkMode} setDarkMode={setDarkMode} logout={logout} />
      </aside>

      <div className="flex-1 flex flex-col overflow-hidden">
        <HeaderBar currentTitle={currentTitle} setSidebarOpen={setSidebarOpen} darkMode={darkMode} setDarkMode={setDarkMode} userInitial={userInitial} setShowHelp={setShowHelp} />

        {showAiBanner && (
          <div className="bg-amber-50 border-b border-amber-200 px-4 sm:px-6 py-2 text-sm text-amber-800" role="alert">
            {AI_UNCONFIGURED_REASON}
          </div>
        )}

        <main className="flex-1 overflow-auto p-4 sm:p-6">
          <Outlet />
        </main>
      </div>

      {/* Global overlays */}
      <CommandPalette />
      <ShortcutsHelp isOpen={showHelp} onClose={() => setShowHelp(false)} />
    </div>
  );
}
