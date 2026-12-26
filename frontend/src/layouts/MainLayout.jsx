import { Outlet, Link, NavLink, useLocation, useNavigate } from 'react-router-dom';
import BrandMark from '../components/BrandMark';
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
  Plus,
  AlertTriangle,
  HeartPulse,
} from 'lucide-react';
import { useState, useEffect, useRef } from 'react';
import CommandPalette from '../components/CommandPalette';
import ShortcutsHelp from '../components/ShortcutsHelp';
import useKeyboardShortcuts from '../hooks/useKeyboardShortcuts';
import useAuth from '../hooks/useAuth';
import useAIStatus, { AI_UNCONFIGURED_REASON } from '../hooks/useAIStatus';
import useFeatures from '../hooks/useFeatures';
import { navigationGroups, filterNavigation } from '../lib/navigation';
import { projectsApi, notificationsApi } from '../api/client';
import QuickCreateDialog from '../features/create-work-item/QuickCreateDialog';

// Icon string keys (see src/lib/navigation.js) mapped to lucide components.
const iconMap = {
  dashboard: LayoutDashboard,
  chart: BarChart3,
  file: FileText,
  zap: Zap,
  test: TestTube2,
  check: CheckCircle2,
  rocket: Rocket,
  book: BookOpen,
  folder: FolderKanban,
  git: GitBranch,
  shield: ShieldCheck,
  network: Network,
  calendar: Calendar,
  grid: LayoutGrid,
  bot: Bot,
  wand: WandSparkles,
  users: Users,
  key: KeyRound,
  map: Map,
  workflow: GitPullRequestArrow,
  bell: Bell,
  process: Workflow,
  bug: Bug,
  pie: PieChart,
  link: Link2,
  award: Award,
  help: HelpCircle,
  user: User,
  alert: AlertTriangle,
  heart: HeartPulse,
};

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
  '/notifications': '通知中心',
  '/account': '账号设置',
  '/admin/users': '用户管理',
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
  '/repos': '代码仓库',
  '/team': '团队管理',
  '/ai': 'AI助手',
  '/ai-agent': 'AI Agent',
  '/ai-sdlc': 'AI SDLC 编排',
  '/ai-governance': 'AI4Coding 双闸门治理',
  '/portfolio-governance': '项目群治理与容量',
  '/wiki': '知识库 Wiki',
  '/metrics': '开发指标',
  '/my-work': '我的工作',
  '/pm-assessment': '项目经理考核',
  '/gantt': '甘特图',
  '/lean-kanban': '精益看板',
  '/five-whys': '五问法',
  '/projects/wizard': '项目初始化向导',
  '/process-templates': '企业流程模板',
  '/enterprise': '组织与隔离',
  '/audit-logs': '审计日志',
  '/anomalies': '异常中心',
  '/system-health': '系统健康',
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
  const Icon = iconMap[item.icon] || LayoutDashboard;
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
      <Icon className="w-5 h-5 shrink-0" />
      <span className="truncate">{item.name}</span>
    </NavLink>
  );
}

function ProjectNavigation({ project, location, onNavigate }) {
  if (!project) return null;
  const id = String(project.id);
  const links = [
    { label: '看板', to: `/projects/${project.key}/board` },
    { label: 'Backlog', to: `/projects/${project.key}/backlog` },
    { label: '事项', to: `/work-items?project_id=${encodeURIComponent(id)}` },
    { label: '时间线', to: `/projects/${id}?tab=timeline` },
    { label: '工时与人员', to: `/projects/${id}?tab=workload` },
    { label: '迭代管理', to: `/sprints?project_id=${encodeURIComponent(id)}` },
    { label: '迭代报表', to: `/sprint-reports?project_id=${encodeURIComponent(id)}` },
    { label: '版本与发布', to: `/releases?project_id=${encodeURIComponent(id)}` },
    { label: '测试用例', to: `/test-cases?project_id=${encodeURIComponent(id)}` },
    { label: '项目设置', to: `/projects/${id}?tab=overview` },
  ];
  const activeTab = new URLSearchParams(location.search).get('tab');

  return (
    <div className="border-b border-slate-700 px-3 pb-3">
      <div className="px-3 pt-4 pb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
        当前项目 · {project.key}
      </div>
      {links.map((item) => {
        const [path, query] = item.to.split('?');
        const params = new URLSearchParams(query || '');
        const isActive = location.pathname === path &&
          (params.has('tab') ? activeTab === params.get('tab') : true);
        return (
          <Link
            key={item.to}
            to={item.to}
            onClick={onNavigate}
            aria-current={isActive ? 'page' : undefined}
            className={`block rounded-lg px-3 py-2 text-sm transition-colors ${
              isActive ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-slate-700 hover:text-white'
            }`}
          >
            {item.label}
          </Link>
        );
      })}
    </div>
  );
}

function SidebarNav({ navGroups, isAdmin, onNavigate, project, location }) {
  return (
    <nav className="overflow-y-auto flex-1 min-h-0 px-3 py-4 space-y-1">
      <ProjectNavigation project={project} location={location} onNavigate={onNavigate} />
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
        <Link
          to="/account"
          className="flex items-center gap-2 text-xs text-slate-400 hover:text-white transition-colors"
        >
          <Settings className="w-4 h-4" />
          设置
        </Link>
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

function HeaderBar({
  currentTitle, setSidebarOpen, darkMode, setDarkMode, userInitial, setShowHelp,
  projects, selectedProjectId, projectLoading, projectError, onProjectChange, onQuickCreate,
  unreadCount, onOpenNotifications,
}) {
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
        <label className="hidden items-center gap-2 text-xs text-gray-500 sm:flex">
          项目
          <select
            aria-label="切换项目"
            value={selectedProjectId}
            onChange={(event) => onProjectChange(event.target.value)}
            disabled={projectLoading || !projects.length}
            title={projectError || undefined}
            className="max-w-48 rounded-lg border border-gray-200 bg-white px-2 py-1.5 text-sm text-gray-700 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200"
          >
            {!projects.length && <option value="">{projectLoading ? '加载项目…' : '无可用项目'}</option>}
            {projects.map((project) => <option key={project.id} value={project.id}>{project.key} · {project.name}</option>)}
          </select>
        </label>
        <button
          type="button"
          onClick={onQuickCreate}
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700"
        >
          <Plus className="h-4 w-4" />
          <span className="hidden sm:inline">创建</span>
        </button>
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
        <button
          type="button"
          onClick={onOpenNotifications}
          data-testid="header-notification-button"
          className="relative p-2 text-gray-400 hover:text-gray-600 dark:text-gray-500 dark:hover:text-gray-300 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 transition-colors"
          title="通知中心"
          aria-label={unreadCount > 0 ? `通知中心（${unreadCount} 条未读）` : '通知中心'}
        >
          <Bell className="w-4 h-4" />
          {unreadCount > 0 && (
            <span
              data-testid="header-unread-badge"
              className="absolute -top-0.5 -right-0.5 min-w-4 rounded-full bg-red-500 px-1 text-center text-[10px] font-semibold leading-4 text-white"
            >
              {unreadCount > 99 ? '99+' : unreadCount}
            </span>
          )}
        </button>
        <div className="w-8 h-8 rounded-full bg-indigo-100 dark:bg-indigo-900 flex items-center justify-center">
          <span className="text-sm font-medium text-indigo-600 dark:text-indigo-300">{userInitial}</span>
        </div>
      </div>
    </header>
  );
}

/** Resolve the title for static routes, item details, and project subpages. */
function resolvePageTitle(pathname) {
  const projectPage = pathname.match(/^\/projects\/[^/]+(?:\/(board|backlog|timeline|reports))?$/);
  return pageTitles[pathname]
    || (pathname.startsWith('/browse/') ? '事项详情' : null)
    || (projectPage ? ({ board: '项目看板', backlog: '待办与迭代', timeline: '项目时间线', reports: '项目管理报表' }[projectPage[1]] || '项目详情') : null)
    || '工作台';
}

/** Provide shared navigation and project context for the active route. */
export default function MainLayout() {
  const location = useLocation();
  const navigate = useNavigate();
  const currentTitle = resolvePageTitle(location.pathname);
  const { showHelp, setShowHelp } = useKeyboardShortcuts();
  const { user, roleLabel, logout } = useAuth();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [projects, setProjects] = useState([]);
  const [selectedProjectId, setSelectedProjectId] = useState(() => localStorage.getItem('selectedProjectId') || '');
  const [projectLoading, setProjectLoading] = useState(true);
  const [projectError, setProjectError] = useState('');
  const [quickCreateOpen, setQuickCreateOpen] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [unreadRefreshKey, setUnreadRefreshKey] = useState(0);
  const [createdNotice, setCreatedNotice] = useState(null);
  const noticeTimer = useRef(null);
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

  useEffect(() => {
    let active = true;
    projectsApi.list().then((response) => {
      if (!active) return;
      const available = response.data || [];
      setProjects(available);
      const storedId = localStorage.getItem('selectedProjectId') || '';
      const selected = available.find((project) => String(project.id) === storedId)
        || available[0];
      if (selected) {
        setSelectedProjectId(String(selected.id));
        localStorage.setItem('selectedProjectId', String(selected.id));
        localStorage.setItem('selectedProjectKey', selected.key);
      }
      setProjectError('');
    }).catch(() => {
      if (active) setProjectError('项目切换器加载失败');
    }).finally(() => { if (active) setProjectLoading(false); });
    return () => { active = false; };
  }, []);

  const routeProjectKey = location.pathname.match(/^\/projects\/([^/]+)(?:\/(?:board|backlog))?$/)?.[1];
  useEffect(() => {
    if (!routeProjectKey) return;
    const project = projects.find((candidate) => String(candidate.id) === routeProjectKey || candidate.key === routeProjectKey);
    if (!project || String(project.id) === selectedProjectId) return;
    setSelectedProjectId(String(project.id));
    localStorage.setItem('selectedProjectId', String(project.id));
    localStorage.setItem('selectedProjectKey', project.key);
  }, [routeProjectKey, projects, selectedProjectId]);

  useEffect(() => {
    const handler = (event) => {
      const projectId = String(event.detail?.projectId || '');
      if (!projectId) return;
      setSelectedProjectId(projectId);
      const project = projects.find((candidate) => String(candidate.id) === projectId);
      if (project) {
        localStorage.setItem('selectedProjectId', projectId);
        localStorage.setItem('selectedProjectKey', project.key);
      }
    };
    document.addEventListener('rdtools:project-changed', handler);
    return () => document.removeEventListener('rdtools:project-changed', handler);
  }, [projects]);

  useEffect(() => {
    const handler = () => setQuickCreateOpen(true);
    document.addEventListener('rdtools:quick-create', handler);
    return () => document.removeEventListener('rdtools:quick-create', handler);
  }, []);

  useEffect(() => () => {
    if (noticeTimer.current !== null) window.clearTimeout(noticeTimer.current);
  }, []);

  // JR-U08 visibility: the notification center is a member surface, so the
  // header badge polls the existing unread-count endpoint (60s, visible tab
  // only). It covers the selected project; a cross-project aggregate would
  // need a new backend endpoint.
  // The notification page dispatches this event after marking rows read, so the
  // badge reflects the new state without waiting for the 60s poll.
  useEffect(() => {
    const handler = () => setUnreadRefreshKey((key) => key + 1);
    document.addEventListener('rdtools:notifications-changed', handler);
    return () => document.removeEventListener('rdtools:notifications-changed', handler);
  }, []);

  useEffect(() => {
    if (!selectedProjectId) {
      setUnreadCount(0);
      return;
    }
    let active = true;
    const load = async () => {
      if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return;
      try {
        const response = await notificationsApi.unreadCount(selectedProjectId);
        if (active) setUnreadCount(response.data?.count ?? 0);
      } catch {
        if (active) setUnreadCount(0);
      }
    };
    load();
    const timer = window.setInterval(load, 60000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [selectedProjectId, unreadRefreshKey]);

  const { displayName, displayRole, userInitial, isAdmin } = resolveUser(user, roleLabel);
  const { status: aiStatus } = useAIStatus();
  const showAiBanner = isAdmin && aiStatus !== null && !aiStatus.configured;
  const { features } = useFeatures();
  const navGroups = filterNavigation(navigationGroups, features);
  const selectedProject = projects.find((project) => String(project.id) === selectedProjectId) || null;

  const changeProject = (projectId) => {
    const project = projects.find((candidate) => String(candidate.id) === projectId);
    if (!project) return;
    setSelectedProjectId(String(project.id));
    localStorage.setItem('selectedProjectId', String(project.id));
    localStorage.setItem('selectedProjectKey', project.key);
    document.dispatchEvent(new CustomEvent('rdtools:project-changed', { detail: { projectId: String(project.id) } }));
    if (location.pathname.endsWith('/board')) navigate(`/projects/${project.key}/board`);
    else if (location.pathname.endsWith('/backlog')) navigate(`/projects/${project.key}/backlog`);
    else if (location.pathname === '/sprint-reports') navigate(`/sprint-reports?project_id=${encodeURIComponent(project.id)}`);
    else navigate(`/projects/${project.id}`);
  };

  const handleCreated = (item, keepOpen, warning) => {
    setCreatedNotice({
      text: warning || `已创建 ${item.key || item.title}`,
      item,
      kind: warning ? 'warning' : 'success',
    });
    if (noticeTimer.current !== null) window.clearTimeout(noticeTimer.current);
    noticeTimer.current = window.setTimeout(() => setCreatedNotice(null), 8000);
    setQuickCreateOpen(keepOpen);
  };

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
          <div className="flex items-center gap-2.5">
            <BrandMark size={34} className="shrink-0" />
            <div>
              <h1 className="text-xl font-bold text-white">RDTools</h1>
              <p className="text-xs text-slate-400">R&D全流程管控</p>
            </div>
          </div>
          <button
            onClick={() => setSidebarOpen(false)}
            className="lg:hidden p-1 text-slate-400 hover:text-white"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <SidebarNav navGroups={navGroups} isAdmin={isAdmin} project={selectedProject} location={location} onNavigate={() => setSidebarOpen(false)} />

        <SidebarFooter userInitial={userInitial} displayName={displayName} displayRole={displayRole} darkMode={darkMode} setDarkMode={setDarkMode} logout={logout} />
      </aside>

      <div className="flex-1 flex flex-col overflow-hidden">
        <HeaderBar
          currentTitle={currentTitle}
          setSidebarOpen={setSidebarOpen}
          darkMode={darkMode}
          setDarkMode={setDarkMode}
          userInitial={userInitial}
          setShowHelp={setShowHelp}
          projects={projects}
          selectedProjectId={selectedProjectId}
          projectLoading={projectLoading}
          projectError={projectError}
          onProjectChange={changeProject}
          onQuickCreate={() => setQuickCreateOpen(true)}
          unreadCount={unreadCount}
          onOpenNotifications={() => navigate('/notifications')}
        />

        {projectError && <p role="alert" className="border-b border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-800">{projectError}</p>}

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
      <CommandPalette projectId={selectedProjectId} userId={String(user?.id || 'session')} onQuickCreate={() => setQuickCreateOpen(true)} />
      <ShortcutsHelp isOpen={showHelp} onClose={() => setShowHelp(false)} />
      <QuickCreateDialog
        isOpen={quickCreateOpen}
        initialProjectId={selectedProjectId}
        onClose={() => setQuickCreateOpen(false)}
        onCreated={handleCreated}
      />
      {createdNotice && (
        <div role="status" className={`fixed bottom-5 right-5 z-[70] flex max-w-lg items-center gap-3 rounded-lg px-4 py-3 text-sm shadow-lg ${createdNotice.kind === 'warning' ? 'bg-amber-100 text-amber-900' : 'bg-slate-900 text-white'}`}>
          <span>{createdNotice.text}</span>
          {createdNotice.item?.key && (
            <button type="button" className="shrink-0 font-semibold underline" onClick={() => {
              navigate(`/browse/${createdNotice.item.key}`);
              setCreatedNotice(null);
            }}>打开事项</button>
          )}
          <button type="button" aria-label="关闭通知" onClick={() => setCreatedNotice(null)} className="shrink-0 opacity-75 hover:opacity-100">×</button>
        </div>
      )}
    </div>
  );
}
