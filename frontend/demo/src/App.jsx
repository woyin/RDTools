import { useMemo } from 'react';
import { NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import {
  BarChart3,
  Bot,
  FileText,
  FolderKanban,
  LayoutDashboard,
  Network,
  RotateCcw,
  ShieldCheck,
} from 'lucide-react';
import { useDemo } from './store.jsx';
import { createInitialData } from './dataset.js';
import Overview from './pages/Overview.jsx';
import Board from './pages/Board.jsx';
import WorkItemList from './pages/WorkItemList.jsx';
import WorkItemDetail from './pages/WorkItemDetail.jsx';
import Traceability from './pages/Traceability.jsx';
import AIEfficiency from './pages/AIEfficiency.jsx';
import Reports from './pages/Reports.jsx';

const NAV = [
  { to: '/', label: '项目概览', icon: LayoutDashboard, end: true },
  { to: '/board', label: '看板', icon: FolderKanban },
  { to: '/work-items', label: '事项池', icon: FileText },
  { to: '/traceability', label: '验收追溯', icon: Network },
  { to: '/ai-efficiency', label: 'AI 效能', icon: Bot },
  { to: '/reports', label: '迭代报告', icon: BarChart3 },
];

export default function App() {
  const { data, savedAt, resetAll } = useDemo();
  const navigate = useNavigate();
  const location = useLocation();
  // 初始快照的事项 id 集合：重置后若当前详情指向已消失的事项，自动回到事项池，避免停留在失效路由。
  const initialItemIds = useMemo(() => new Set(createInitialData().workItems.map((w) => w.id)), []);

  const handleReset = () => {
    resetAll();
    const detailMatch = /^\/work-items\/([^/]+)\/?$/.exec(location.pathname);
    if (detailMatch) {
      const currentId = decodeURIComponent(detailMatch[1]);
      if (!initialItemIds.has(currentId)) navigate('/work-items', { replace: true });
    }
  };

  return (
    <div className="min-h-screen bg-gray-50 text-gray-900">
      <div className="sticky top-0 z-30 border-b border-amber-200 bg-amber-50/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 text-xs text-amber-900">
          <span className="inline-flex items-center gap-1 font-semibold">
            <ShieldCheck className="h-4 w-4" /> 公开演示模式
          </span>
          <span>全部为合成中文数据 · 不连接后端、不登录、不调用真实 AI · 无任何外部网络请求</span>
          <span className="ml-auto text-amber-700">
            {savedAt ? '已保存到本机浏览器：' + savedAt : '当前为初始合成快照（尚未修改）'}
          </span>
          <button
            type="button"
            onClick={handleReset}
            data-testid="reset-demo"
            className="inline-flex items-center gap-1 rounded-lg border border-amber-400 bg-white px-2.5 py-1 font-medium text-amber-900 hover:bg-amber-100"
          >
            <RotateCcw className="h-3.5 w-3.5" /> 重置演示数据
          </button>
        </div>
      </div>

      <div className="mx-auto flex max-w-[1400px] flex-col md:flex-row">
        <aside className="border-b border-gray-200 bg-white md:min-h-[calc(100vh-37px)] md:w-56 md:shrink-0 md:border-b-0 md:border-r">
          <div className="px-4 py-4">
            <div className="flex items-center gap-2">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-sm font-bold text-white">RD</span>
              <div>
                <div className="text-sm font-semibold text-gray-900">RDTools 演示</div>
                <div className="text-xs text-gray-500">{data.project.name}</div>
              </div>
            </div>
          </div>
          <nav className="flex flex-wrap gap-1 px-3 pb-3 md:flex-col" aria-label="演示导航">
            {NAV.map(({ to, label, icon: Icon, end }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                className={({ isActive }) =>
                  'flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition-colors ' +
                  (isActive ? 'bg-indigo-50 text-indigo-700' : 'text-gray-600 hover:bg-gray-100 hover:text-gray-900')
                }
              >
                <Icon className="h-4 w-4" /> {label}
              </NavLink>
            ))}
          </nav>
          <div className="mx-4 mb-4 rounded-lg border border-gray-200 bg-gray-50 p-3 text-xs text-gray-500">
            <p className="font-medium text-gray-700">演示数据说明</p>
            <p className="mt-1 leading-relaxed">
              项目、成员、事项、验收证据与 AI 记录均为虚构内容；所有修改只保存在本机浏览器 localStorage（命名空间 rdtools-demo:v1），点击「重置演示数据」即可恢复初始快照。
            </p>
          </div>
        </aside>

        <main className="min-w-0 flex-1 px-4 py-5 md:px-6">
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/board" element={<Board />} />
            <Route path="/work-items" element={<WorkItemList />} />
            <Route path="/work-items/:id" element={<WorkItemDetail />} />
            <Route path="/traceability" element={<Traceability />} />
            <Route path="/ai-efficiency" element={<AIEfficiency />} />
            <Route path="/reports" element={<Reports />} />
            <Route
              path="*"
              element={(
                <div className="rounded-lg border border-gray-200 bg-white p-6 text-sm text-gray-600">
                  未找到该演示页面，请从左侧导航选择。
                </div>
              )}
            />
          </Routes>
        </main>
      </div>
    </div>
  );
}
