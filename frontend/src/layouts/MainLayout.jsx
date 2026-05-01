import { Outlet, NavLink, useLocation } from 'react-router-dom';
import { LayoutDashboard, FolderKanban, FileText, TestTube2, Zap, Bot, BookOpen, GitBranch, Users, Settings, LogOut, User, Rocket, BarChart3 } from 'lucide-react';

const navigation = [
  { name: '工作台', href: '/', icon: LayoutDashboard },
  { name: '事项池', href: '/work-items', icon: FileText },
  { name: '计划', href: '/sprints', icon: Zap },
  { name: '验证', href: '/test-cases', icon: TestTube2 },
  { name: '发布', href: '/releases', icon: Rocket },
  { name: '洞察', href: '/insights', icon: BarChart3 },
  { name: '知识', href: '/wiki', icon: BookOpen },
  { name: '项目', href: '/projects', icon: FolderKanban },
  { name: '代码', href: '/repos', icon: GitBranch },
  { name: '组织', href: '/team', icon: Users },
  { name: 'AI助手', href: '/ai', icon: Bot },
];

const pageTitles = {
  '/': '工作台',
  '/dashboard': '仪表盘',
  '/work-items': '事项池',
  '/projects': '项目管理',
  '/requirements': '需求管理',
  '/test-cases': '测试管理',
  '/sprints': '迭代管理',
  '/releases': '发布',
  '/insights': '洞察',
  '/wiki': '知识库',
  '/repos': '代码仓库',
  '/team': '团队管理',
  '/ai': 'AI助手',
};

export default function MainLayout() {
  const location = useLocation();
  const currentTitle = pageTitles[location.pathname] || '仪表盘';

  return (
    <div className="flex h-screen bg-gray-50">
      {/* Sidebar */}
      <aside className="w-64 bg-slate-800 text-white flex flex-col">
        {/* Logo */}
        <div className="h-16 flex items-center px-6 border-b border-slate-700">
          <div>
            <h1 className="text-xl font-bold text-white">RDTools</h1>
            <p className="text-xs text-slate-400">R&D全流程管控</p>
          </div>
        </div>

        {/* Navigation */}
        <nav className="flex-1 px-3 py-4 space-y-1">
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
              <item.icon className="w-5 h-5" />
              {item.name}
            </NavLink>
          ))}
        </nav>

        {/* User section */}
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

      {/* Main content */}
      <div className="flex-1 flex flex-col overflow-hidden">
        {/* Header */}
        <header className="h-16 bg-white border-b border-gray-200 flex items-center justify-between px-6 shadow-sm">
          <h2 className="text-lg font-semibold text-gray-800">{currentTitle}</h2>
          <div className="flex items-center gap-4">
            <div className="w-8 h-8 rounded-full bg-indigo-100 flex items-center justify-center">
              <User className="w-4 h-4 text-indigo-600" />
            </div>
          </div>
        </header>

        {/* Page content */}
        <main className="flex-1 overflow-auto p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
