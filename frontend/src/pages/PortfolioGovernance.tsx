import { useState, useEffect, useCallback, lazy, Suspense } from 'react';
import { ShieldCheck, Users, LayoutGrid, Plus, Trash2, Save, AlertTriangle, CheckCircle2 } from 'lucide-react';
import api, { projectsApi } from '../api/client';

const PortfolioRisks = lazy(() => import('../components/PortfolioRisks'));

type TabKey = 'policy' | 'capacity' | 'sle' | 'risks';

type PortfolioItem = { id: string; name: string; key: string };
type ProjectItem = { id: string; name: string };
type BoardItem = { id: string; name: string };

type ApprovedTool = { name: string; provider: string; scope: string; approved: boolean };

type PortfolioPolicy = {
  portfolio_id: string;
  approved_tools: ApprovedTool[];
  data_boundary_rules: string;
  license_compliance_owner: string;
  default_dod_clauses: string[];
  review_cadence_days: number;
  version: number;
};

type CapacityMember = {
  capacity_id: string;
  user_id: string;
  coding_hours_per_day: number;
  review_hours_per_day: number;
  verification_hours_per_day: number;
  max_review_slots: number;
};

type CapacitySummary = {
  project_id: string;
  total_coding_hours_per_day: number;
  total_review_hours_per_day: number;
  total_verification_hours_per_day: number;
  pending_review_backlog: number;
  review_overloaded: boolean;
  members: CapacityMember[];
};

type KanbanColumnWIP = {
  column_id: string;
  name: string;
  status_key: string;
  wip_limit: number | null;
  enforce_wip_hard: boolean;
  active_count: number;
  over_limit: boolean;
};

type KanbanSLE = {
  board_id: string;
  board_name: string;
  sle_days: number | null;
  sle_percentile: number;
  sample_count: number;
  actual_percentile_days: number;
  sle_compliant: boolean;
  downstream_wip_protected: boolean;
  columns: KanbanColumnWIP[];
};

function errorMessage(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  return fallback;
}

export default function PortfolioGovernance() {
  const [tab, setTab] = useState<TabKey>('policy');
  const [portfolios, setPortfolios] = useState<PortfolioItem[]>([]);
  const [portfolioId, setPortfolioId] = useState('');
  const [policy, setPolicy] = useState<PortfolioPolicy | null>(null);
  const [newTool, setNewTool] = useState<ApprovedTool>({ name: '', provider: '', scope: '', approved: true });

  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [projectId, setProjectId] = useState('');
  const [capacity, setCapacity] = useState<CapacitySummary | null>(null);

  const [boards, setBoards] = useState<BoardItem[]>([]);
  const [boardId, setBoardId] = useState('');
  const [sle, setSle] = useState<KanbanSLE | null>(null);
  const [sleDaysInput, setSleDaysInput] = useState<string>('');
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [reloadTick, setReloadTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setError('');
    api.get('/portfolios/').then((r) => {
      if (cancelled) return;
      const list = Array.isArray(r.data) ? r.data : [];
      setPortfolios(list);
      if (list.length > 0) setPortfolioId(list[0].id);
    }).catch((reason) => {
      if (cancelled) return;
      setError(errorMessage(reason, '项目群列表加载失败，请稍后重试。'));
    });
    projectsApi.list().then((r) => {
      if (cancelled) return;
      const list = Array.isArray(r.data) ? r.data : (r.data?.items ?? []);
      setProjects(list);
      if (list.length > 0) setProjectId(list[0].id);
    }).catch((reason) => {
      if (cancelled) return;
      setError(errorMessage(reason, '项目列表加载失败，请稍后重试。'));
    });
    return () => { cancelled = true; };
  }, [reloadTick]);

  const loadPolicy = useCallback(async () => {
    if (!portfolioId) return;
    try {
      const res = await api.get(`/ai-governance/portfolios/${portfolioId}/policy`);
      setPolicy(res.data);
    } catch (reason) {
      setError(errorMessage(reason, 'AI 合规台账加载失败，请稍后重试。'));
    }
  }, [portfolioId]);

  const loadCapacity = useCallback(async () => {
    if (!projectId) return;
    try {
      const res = await api.get(`/ai-governance/projects/${projectId}/capacity-summary`);
      setCapacity(res.data);
    } catch (reason) {
      setError(errorMessage(reason, '评审与验证容量加载失败，请稍后重试。'));
    }
  }, [projectId]);

  const loadBoards = useCallback(async () => {
    if (!projectId) return;
    try {
      const res = await api.get('/kanban/boards', { params: { project_id: projectId } });
      const list = Array.isArray(res.data) ? res.data : (res.data?.items ?? []);
      setBoards(list);
      if (list.length > 0) setBoardId(list[0].id);
    } catch (reason) {
      setError(errorMessage(reason, '看板列表加载失败，请稍后重试。'));
    }
  }, [projectId]);

  const loadSLE = useCallback(async () => {
    if (!boardId) return;
    try {
      const res = await api.get(`/ai-governance/kanban/boards/${boardId}/sle`);
      setSle(res.data);
      setSleDaysInput(res.data?.sle_days != null ? String(res.data.sle_days) : '');
    } catch (reason) {
      setError(errorMessage(reason, '看板 SLE 数据加载失败，请稍后重试。'));
    }
  }, [boardId]);

  useEffect(() => { void loadPolicy(); }, [loadPolicy, reloadTick]);
  useEffect(() => { void loadCapacity(); void loadBoards(); }, [loadCapacity, loadBoards, reloadTick]);
  useEffect(() => { void loadSLE(); }, [loadSLE, reloadTick]);

  const savePolicy = async () => {
    if (!policy || !portfolioId) return;
    setError('');
    try {
      const res = await api.put(`/ai-governance/portfolios/${portfolioId}/policy`, policy);
      setPolicy(res.data);
      setNotice('项目群 AI 合规台账已保存（版本号已递增）');
    } catch (reason) {
      setError(errorMessage(reason, '保存策略失败，请稍后重试。'));
    }
  };

  const addTool = () => {
    if (!policy || !newTool.name.trim()) return;
    setPolicy({ ...policy, approved_tools: [...policy.approved_tools, newTool] });
    setNewTool({ name: '', provider: '', scope: '', approved: true });
  };

  const saveSLE = async () => {
    if (!boardId) return;
    setError('');
    const days = sleDaysInput.trim() === '' ? null : Number(sleDaysInput);
    try {
      await api.put(`/ai-governance/kanban/boards/${boardId}/sle`, {
        sle_days: days,
        sle_percentile: sle?.sle_percentile || 85,
      });
      setNotice('看板 SLE 目标已更新');
      void loadSLE();
    } catch (reason) {
      setError(errorMessage(reason, '更新 SLE 目标失败，请稍后重试。'));
    }
  };

  const toggleColumnHardWIP = async (col: KanbanColumnWIP) => {
    setError('');
    try {
      await api.patch(`/ai-governance/kanban/columns/${col.column_id}/wip`, {
        wip_limit: col.wip_limit ?? 3,
        enforce_wip_hard: !col.enforce_wip_hard,
      });
      setNotice(`列「${col.name}」WIP 强约束已更新`);
      void loadSLE();
    } catch (reason) {
      setError(errorMessage(reason, '更新 WIP 强约束失败，请稍后重试。'));
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">项目群 AI 治理、评审容量与看板 SLE</h1>
        <p className="text-sm text-gray-500 mt-1">统一维护项目群 AI 工具白名单与数据边界，显式化评审/验证容量，以 SLE + 下游列 WIP 防止评审过载，并查看跨项目团队风险、门禁与试点指标</p>
      </div>

      {notice && <div role="status" className="rounded-lg bg-green-50 p-3 text-sm text-green-700 dark:bg-green-950/40 dark:text-green-300">{notice}</div>}
      {error && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300">
          <p>{error}</p>
          <button
            type="button"
            onClick={() => { setError(''); setReloadTick((tick) => tick + 1); }}
            className="mt-2 rounded border border-red-300 bg-white px-2 py-1 text-xs text-red-700 dark:border-red-700 dark:bg-gray-800 dark:text-red-300"
          >
            重试加载
          </button>
        </div>
      )}

      <div className="flex gap-2 overflow-x-auto border-b">
        <button onClick={() => setTab('policy')} className={`inline-flex shrink-0 items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium ${tab === 'policy' ? 'border-blue-600 text-blue-600' : 'border-transparent text-gray-500 dark:text-gray-400'}`}>
          <ShieldCheck className="w-4 h-4" /> 项目群合规台账 (G6)
        </button>
        <button onClick={() => setTab('capacity')} className={`inline-flex shrink-0 items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium ${tab === 'capacity' ? 'border-blue-600 text-blue-600' : 'border-transparent text-gray-500 dark:text-gray-400'}`}>
          <Users className="w-4 h-4" /> 评审与验证容量 (G4)
        </button>
        <button onClick={() => setTab('sle')} className={`inline-flex shrink-0 items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium ${tab === 'sle' ? 'border-blue-600 text-blue-600' : 'border-transparent text-gray-500 dark:text-gray-400'}`}>
          <LayoutGrid className="w-4 h-4" /> 看板 SLE 与下游限流 (G5)
        </button>
        <button onClick={() => setTab('risks')} data-testid="portfolio-risks-tab" className={`inline-flex shrink-0 items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium ${tab === 'risks' ? 'border-blue-600 text-blue-600' : 'border-transparent text-gray-500 dark:text-gray-400'}`}>
          <AlertTriangle className="w-4 h-4" /> 跨项目风险总览
        </button>
      </div>

      {tab === 'policy' && (
        <div className="space-y-4 rounded-xl border border-gray-200 bg-white p-6 dark:border-gray-700 dark:bg-gray-800">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <select value={portfolioId} onChange={(e) => setPortfolioId(e.target.value)} className="max-w-full rounded-lg border px-3 py-2 text-sm dark:border-gray-600">
              <option value="">选择项目群</option>
              {portfolios.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.key})</option>)}
            </select>
            {policy && (
              <button onClick={savePolicy} className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-sm text-white hover:bg-blue-700">
                <Save className="w-4 h-4" /> 保存策略 (v{policy.version})
              </button>
            )}
          </div>

          {policy && (
            <div className="space-y-5">
              <div>
                <h3 className="mb-2 text-sm font-semibold">可用 AI 工具白名单</h3>
                <div className="space-y-2">
                  {policy.approved_tools.map((t, idx) => (
                    <div key={idx} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-2.5 text-sm dark:border-gray-700">
                      <div className="min-w-0 break-words">
                        <span className="font-medium">{t.name}</span>
                        <span className="ml-2 text-gray-500 dark:text-gray-400">({t.provider || '未填厂商'})</span>
                        <span className="ml-3 text-gray-600 dark:text-gray-300">{t.scope}</span>
                      </div>
                      <button
                        onClick={() => setPolicy({ ...policy, approved_tools: policy.approved_tools.filter((_, i) => i !== idx) })}
                        aria-label={`移除工具 ${t.name}`}
                        className="shrink-0 text-red-500 hover:text-red-700"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  ))}
                  <div className="grid grid-cols-1 gap-2 md:grid-cols-4">
                    <input placeholder="工具名（如 Cursor）" value={newTool.name} onChange={(e) => setNewTool({ ...newTool, name: e.target.value })} className="rounded-lg border px-3 py-1.5 text-sm dark:border-gray-600" />
                    <input placeholder="厂商" value={newTool.provider} onChange={(e) => setNewTool({ ...newTool, provider: e.target.value })} className="rounded-lg border px-3 py-1.5 text-sm dark:border-gray-600" />
                    <input placeholder="允许范围" value={newTool.scope} onChange={(e) => setNewTool({ ...newTool, scope: e.target.value })} className="rounded-lg border px-3 py-1.5 text-sm dark:border-gray-600" />
                    <button onClick={addTool} className="inline-flex items-center justify-center gap-1 rounded-lg bg-gray-100 px-3 py-1.5 text-sm hover:bg-gray-200 dark:bg-gray-700 dark:hover:bg-gray-600">
                      <Plus className="w-4 h-4" /> 添加工具
                    </button>
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div>
                  <label className="block text-sm font-medium mb-1">开源许可证合规责任人</label>
                  <input
                    value={policy.license_compliance_owner}
                    onChange={(e) => setPolicy({ ...policy, license_compliance_owner: e.target.value })}
                    placeholder="如：安全合规部 / 架构委员会"
                    className="w-full rounded-lg border px-3 py-2 text-sm dark:border-gray-600"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium mb-1">清单复审周期（天）</label>
                  <input
                    type="number"
                    value={policy.review_cadence_days}
                    onChange={(e) => setPolicy({ ...policy, review_cadence_days: Number(e.target.value) || 30 })}
                    className="w-full rounded-lg border px-3 py-2 text-sm dark:border-gray-600"
                  />
                </div>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">数据出域红线与保密边界</label>
                <textarea
                  rows={4}
                  value={policy.data_boundary_rules}
                  onChange={(e) => setPolicy({ ...policy, data_boundary_rules: e.target.value })}
                  placeholder="明确禁止向外部模型提交的旅客个人信息、运行数据、生产密钥等边界条款..."
                  className="w-full rounded-lg border px-3 py-2 text-sm dark:border-gray-600"
                />
              </div>
            </div>
          )}
        </div>
      )}

      {tab === 'capacity' && (
        <div className="space-y-4">
          <select value={projectId} onChange={(e) => setProjectId(e.target.value)} className="max-w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800">
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          {capacity && (
            <>
              {capacity.review_overloaded && (
                <div className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-200">
                  <AlertTriangle className="w-5 h-5 shrink-0" />
                  <span>当前待评审 PR 存量 ({capacity.pending_review_backlog}) 已超过项目评审容量承载，建议下调编码承诺并显式分配评审工时。</span>
                </div>
              )}
              <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-800">
                  <div className="text-xs text-gray-500">日均编码容量</div>
                  <div className="text-2xl font-bold mt-1">{capacity.total_coding_hours_per_day.toFixed(1)}h</div>
                </div>
                <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-800">
                  <div className="text-xs text-gray-500">日均评审容量</div>
                  <div className="text-2xl font-bold mt-1 text-blue-600">{capacity.total_review_hours_per_day.toFixed(1)}h</div>
                </div>
                <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-800">
                  <div className="text-xs text-gray-500">日均验证容量</div>
                  <div className="text-2xl font-bold mt-1 text-emerald-600">{capacity.total_verification_hours_per_day.toFixed(1)}h</div>
                </div>
                <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-800">
                  <div className="text-xs text-gray-500">待评审存量</div>
                  <div className="text-2xl font-bold mt-1 text-amber-600">{capacity.pending_review_backlog}</div>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {tab === 'risks' && (
        <Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-400">正在加载跨项目风险视图…</div>}>
          <PortfolioRisks />
        </Suspense>
      )}

      {tab === 'sle' && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-3">
            <select value={projectId} onChange={(e) => setProjectId(e.target.value)} className="max-w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800">
              {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <select value={boardId} onChange={(e) => setBoardId(e.target.value)} className="max-w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800">
              <option value="">选择看板</option>
              {boards.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </select>
          </div>
          {sle && (
            <div className="space-y-4 rounded-xl border border-gray-200 bg-white p-6 dark:border-gray-700 dark:bg-gray-800">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-sm font-medium">SLE 目标（{sle.sle_percentile}% 事项完成天数）：</span>
                  <input
                    type="number"
                    value={sleDaysInput}
                    onChange={(e) => setSleDaysInput(e.target.value)}
                    placeholder="如 5"
                    className="w-24 rounded-lg border px-2 py-1 text-sm dark:border-gray-600"
                  />
                  <button onClick={saveSLE} className="px-3 py-1.5 rounded-lg bg-blue-600 text-white text-sm">更新 SLE</button>
                </div>
                <div className="flex items-center gap-2 text-sm">
                  {sle.downstream_wip_protected ? (
                    <span className="inline-flex items-center gap-1 text-green-600"><CheckCircle2 className="w-4 h-4" /> 下游评审/验证列已设 WIP 限流</span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-amber-600"><AlertTriangle className="w-4 h-4" /> 尚未对评审/验证列设置 WIP 限流</span>
                  )}
                </div>
              </div>
              <div className="grid grid-cols-1 gap-3 overflow-x-auto md:grid-cols-3">
                {sle.columns.map((col) => (
                  <div key={col.column_id} className={`rounded-xl border p-4 dark:border-gray-700 ${col.over_limit ? 'border-red-300 bg-red-50/40 dark:border-red-700 dark:bg-red-950/30' : ''}`}>
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-sm">{col.name}</span>
                      <span className="text-xs text-gray-500">在制: {col.active_count} / {col.wip_limit ?? '不限'}</span>
                    </div>
                    <button
                      onClick={() => toggleColumnHardWIP(col)}
                      className="mt-3 text-xs text-blue-600 hover:underline"
                    >
                      {col.enforce_wip_hard ? '已开启硬限流（点击关闭）' : '开启 WIP 硬限流'}
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
