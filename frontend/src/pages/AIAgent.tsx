import { useState, useEffect, useCallback, useRef, type Dispatch, type SetStateAction } from 'react';
import { Bot, Play, Loader2, Clock, CheckCircle2, XCircle, AlertCircle, ListChecks, ChevronRight, Sparkles, X, type LucideIcon } from 'lucide-react';
import { agentApi, projectsApi } from '../api/client';

type AgentRun = {
  id: string;
  goal: string;
  status: string;
  steps?: AgentStep[];
  step_count?: number;
  created_at: string;
  answer?: string;
  error_code?: string;
  approval_request_id?: string;
  project_id?: string;
};

type AgentStep = {
  index?: number;
  tool?: string;
  thought?: string;
  observation?: string;
  error?: string;
};

type Project = { id: string; name: string; key?: string };

type StreamPayload = {
  event?: string;
  type?: string;
  step?: AgentStep;
  status?: string;
  message?: string;
  error_code?: string;
};

type StatusMeta = { label: string; icon: LucideIcon; color: string; spin: boolean };

const STATUS_META: Record<string, StatusMeta> = {
  running: { label: '运行中', icon: Loader2, color: 'text-blue-600 bg-blue-50', spin: true },
  completed: { label: '已完成', icon: CheckCircle2, color: 'text-green-600 bg-green-50', spin: false },
  failed: { label: '失败', icon: XCircle, color: 'text-red-600 bg-red-50', spin: false },
  awaiting_approval: { label: '待审批', icon: AlertCircle, color: 'text-amber-600 bg-amber-50', spin: false },
  cancelled: { label: '已取消', icon: XCircle, color: 'text-gray-600 bg-gray-50', spin: false },
};

const PRESET_GOALS = [
  { label: '需求澄清 + 拆解', text: '请对以下需求进行澄清分析，然后拆解为可执行的子工作项：用户登录功能需要支持邮箱和手机号' },
  { label: '需求 → 测试用例', text: '分析这条需求并生成对应的功能测试用例：购物车结算支持优惠券抵扣' },
  { label: '风险识别', text: '识别以下项目上下文中的潜在风险：迭代剩余3天，2个核心模块未联调，1名后端请假' },
];

const TERMINAL_STATUSES = new Set(['completed', 'failed', 'cancelled', 'awaiting_approval']);

const ERROR_CODE_GUIDE: Record<string, string> = {
  sandbox_clone_failed: '沙箱克隆失败，请检查仓库 URL 和访问权限（部署密钥 / PAT）。',
  tool_timeout: '工具执行超时，请检查仓库大小或稍后重试。',
  provider_auth: 'AI 服务认证失败，请检查 API Key 配置是否过期。',
  llm_unavailable: 'AI 服务暂时不可用，请稍后重试。',
  unknown: '未知错误，请查看服务端日志。',
};

function errorMessage(e: unknown, fallback: string) {
  const err = e as { response?: { data?: { detail?: string } }; message?: string };
  return err.response?.data?.detail || err.message || fallback;
}

function updateRunStatus(
  setSelected: Dispatch<SetStateAction<AgentRun | null>>,
  run: AgentRun,
  status: string,
  extra: Partial<AgentRun> = {}
) {
  setSelected((cur) => (cur && cur.id === run.id ? { ...cur, status, ...extra } : cur));
}

function closeEventSource(setActiveStream: Dispatch<SetStateAction<EventSource | null>>, es: EventSource) {
  es.close();
  setActiveStream(null);
}

function handleStepEvent(payload: StreamPayload, setLiveSteps: Dispatch<SetStateAction<AgentStep[]>>) {
  if (payload.step) setLiveSteps((prev) => [...prev, payload.step as AgentStep]);
}

function handleStatusEvent(
  payload: StreamPayload,
  run: AgentRun,
  es: EventSource,
  setSelected: Dispatch<SetStateAction<AgentRun | null>>,
  setActiveStream: Dispatch<SetStateAction<EventSource | null>>
) {
  updateRunStatus(setSelected, run, payload.status || run.status);
  if (payload.status && TERMINAL_STATUSES.has(payload.status)) closeEventSource(setActiveStream, es);
}

function handleDoneEvent(
  payload: StreamPayload,
  run: AgentRun,
  es: EventSource,
  setSelected: Dispatch<SetStateAction<AgentRun | null>>,
  setActiveStream: Dispatch<SetStateAction<EventSource | null>>,
  startPolling: (run: AgentRun) => void
) {
  if (payload.status) updateRunStatus(setSelected, run, payload.status);
  closeEventSource(setActiveStream, es);
  if (payload.status === 'awaiting_approval') startPolling(run);
}

function handleErrorEvent(
  payload: StreamPayload,
  run: AgentRun,
  es: EventSource,
  setSelected: Dispatch<SetStateAction<AgentRun | null>>,
  setActiveStream: Dispatch<SetStateAction<EventSource | null>>
) {
  updateRunStatus(setSelected, run, 'failed', {
    answer: payload.message || '',
    error_code: payload.error_code || 'unknown',
  });
  closeEventSource(setActiveStream, es);
}

function dispatchStreamEvent(
  payload: StreamPayload,
  run: AgentRun,
  es: EventSource,
  setLiveSteps: Dispatch<SetStateAction<AgentStep[]>>,
  setSelected: Dispatch<SetStateAction<AgentRun | null>>,
  setActiveStream: Dispatch<SetStateAction<EventSource | null>>,
  startPolling: (run: AgentRun) => void
) {
  const evt = payload.event || payload.type;
  if (evt === 'step' && payload.step) {
    handleStepEvent(payload, setLiveSteps);
    return;
  }
  if (evt === 'status' || evt === 'run.status') {
    handleStatusEvent(payload, run, es, setSelected, setActiveStream);
    return;
  }
  if (evt === 'done' || evt === 'terminal') {
    handleDoneEvent(payload, run, es, setSelected, setActiveStream, startPolling);
    return;
  }
  if (evt === 'error') {
    handleErrorEvent(payload, run, es, setSelected, setActiveStream);
  }
}

export default function AIAgent() {
  const [goal, setGoal] = useState('');
  const [projectId, setProjectId] = useState('');
  const [projects, setProjects] = useState<Project[]>([]);
  const [running, setRunning] = useState(false);
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [selected, setSelected] = useState<AgentRun | null>(null);
  const [liveSteps, setLiveSteps] = useState<AgentStep[]>([]);
  const [activeStream, setActiveStream] = useState<EventSource | null>(null);
  const [error, setError] = useState('');
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const loadProjects = useCallback(async () => {
    try {
      const res = await projectsApi.list();
      setProjects(res.data?.items || res.data || []);
    } catch { /* ignore */ }
  }, []);

  const loadRuns = useCallback(async () => {
    try {
      const res = await agentApi.list({ limit: 20 });
      setRuns(res.data?.items || []);
    } catch { /* ignore */ }
  }, []);

  useEffect(() => { loadProjects(); loadRuns(); }, [loadProjects, loadRuns]);

  const closeStream = useCallback(() => {
    setActiveStream((s) => {
      if (s) s.close();
      return null;
    });
  }, []);

  const stopPolling = useCallback(() => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
  }, []);

  const startPolling = useCallback((run: AgentRun) => {
    stopPolling();
    pollRef.current = setInterval(async () => {
      try {
        const res = await agentApi.get(run.id);
        const updated = res.data;
        if (!updated) return;
        if (updated.status !== 'awaiting_approval') {
          setSelected(updated);
          setLiveSteps(updated.steps || []);
          stopPolling();
        }
      } catch { /* ignore transient errors */ }
    }, 4000);
  }, [stopPolling]);

  const subscribeRun = useCallback((run: AgentRun) => {
    closeStream();
    const token = localStorage.getItem('token') || '';
    const url = `/api/v1/ai/agents/runs/${run.id}/stream?token=${encodeURIComponent(token)}`;
    const es = new EventSource(url);
    setActiveStream(es);
    es.onmessage = (ev) => {
      try {
        const payload = JSON.parse(ev.data) as StreamPayload;
        dispatchStreamEvent(payload, run, es, setLiveSteps, setSelected, setActiveStream, startPolling);
      } catch { /* ignore */ }
    };
    es.onerror = () => {
      es.close();
      setActiveStream(null);
    };
  }, [closeStream, startPolling]);

  useEffect(() => () => { closeStream(); stopPolling(); }, [closeStream, stopPolling]);

  const handleRun = async () => {
    if (!goal.trim()) { setError('请输入 Agent 目标'); return; }
    setRunning(true); setError(''); setLiveSteps([]);
    closeStream();
    try {
      const payload: Record<string, unknown> = { goal };
      if (projectId) payload.project_id = projectId;
      const res = await agentApi.run(payload);
      setSelected(res.data);
      setLiveSteps(res.data?.steps || []);
      if (res.data && !TERMINAL_STATUSES.has(res.data.status)) {
        subscribeRun(res.data);
      }
      await loadRuns();
    } catch (e) {
      setError(errorMessage(e, 'Agent 运行失败'));
    } finally {
      setRunning(false);
    }
  };

  const openRun = async (id: string) => {
    closeStream();
    try {
      const res = await agentApi.get(id);
      setSelected(res.data);
      setLiveSteps(res.data?.steps || []);
      if (res.data && !TERMINAL_STATUSES.has(res.data.status)) {
        subscribeRun(res.data);
      } else if (res.data && res.data.status === 'awaiting_approval') {
        startPolling(res.data);
      }
    } catch (e) { setError(errorMessage(e, '加载运行失败')); }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <div className="p-2.5 bg-gradient-to-br from-indigo-500 to-purple-600 rounded-xl text-white">
          <Bot size={24} />
        </div>
        <div>
          <h1 className="text-2xl font-bold text-gray-900">AI Agent</h1>
          <p className="text-sm text-gray-500">自主多步任务执行：需求澄清 → 拆解 → 测试用例生成，全程可观测、可审计</p>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-gray-200 p-5 space-y-4">
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1.5">Agent 目标</label>
          <textarea
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            rows={3}
            placeholder="描述你希望 Agent 自主完成的目标，例如：分析并拆解这条需求，然后生成测试用例"
            className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
          />
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <select
            value={projectId}
            onChange={(e) => setProjectId(e.target.value)}
            className="px-3 py-2 border border-gray-300 rounded-lg text-sm focus:ring-2 focus:ring-indigo-500 outline-none"
          >
            <option value="">不关联项目</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <button
            onClick={handleRun}
            disabled={running}
            className="inline-flex items-center gap-2 px-4 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-50 font-medium text-sm"
          >
            {running ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />}
            {running ? '执行中…' : '启动 Agent'}
          </button>
        </div>
        <div className="flex flex-wrap gap-2">
          {PRESET_GOALS.map((g) => (
            <button
              key={g.label}
              onClick={() => setGoal(g.text)}
              className="inline-flex items-center gap-1 px-2.5 py-1 text-xs bg-gray-50 text-gray-700 rounded-md hover:bg-gray-100 border border-gray-200"
            >
              <Sparkles size={12} /> {g.label}
            </button>
          ))}
        </div>
        {error && <div className="text-sm text-red-600 bg-red-50 px-3 py-2 rounded-lg">{error}</div>}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl border border-gray-200 p-5">
          <h2 className="text-sm font-semibold text-gray-700 mb-3 flex items-center gap-2">
            <ListChecks size={16} /> 执行详情
          </h2>
          {!selected ? (
            <div className="text-sm text-gray-400 py-8 text-center">启动或选择一个运行以查看步骤</div>
          ) : (
            <div className="relative">
              {activeStream && (
                <button
                  onClick={closeStream}
                  title="断开实时连接"
                  className="absolute -top-1 right-0 inline-flex items-center gap-1 text-xs text-gray-400 hover:text-red-500"
                >
                  <X size={12} /> 断开直播
                </button>
              )}
              <RunDetail run={selected} steps={liveSteps} streaming={!!activeStream} />
            </div>
          )}
        </div>

        <div className="bg-white rounded-xl border border-gray-200 p-5">
          <h2 className="text-sm font-semibold text-gray-700 mb-3 flex items-center gap-2">
            <Clock size={16} /> 历史运行
          </h2>
          {runs.length === 0 ? (
            <div className="text-sm text-gray-400 py-8 text-center">暂无运行记录</div>
          ) : (
            <ul className="divide-y divide-gray-100">
              {runs.map((r) => {
                const meta = STATUS_META[r.status] || STATUS_META.running;
                const Icon = meta.icon;
                return (
                  <li key={r.id}>
                    <button
                      onClick={() => openRun(r.id)}
                      className={`w-full text-left py-2.5 px-2 rounded-lg hover:bg-gray-50 flex items-start gap-2 ${selected?.id === r.id ? 'bg-indigo-50' : ''}`}
                    >
                      <span className={`mt-0.5 inline-flex items-center justify-center w-6 h-6 rounded-full ${meta.color}`}>
                        <Icon size={13} className={meta.spin ? 'animate-spin' : ''} />
                      </span>
                      <span className="flex-1 min-w-0">
                        <span className="block text-sm text-gray-800 truncate">{r.goal}</span>
                        <span className="block text-xs text-gray-400">{meta.label} · {r.step_count || 0} 步 · {new Date(r.created_at).toLocaleString()}</span>
                      </span>
                      <ChevronRight size={14} className="text-gray-300 mt-1" />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}

function RunDetail({ run, steps, streaming }: { run: AgentRun; steps: AgentStep[]; streaming: boolean }) {
  return (
    <div className="space-y-4">
      <RunMetaBadge run={run} steps={steps} streaming={streaming} />
      <div>
        <div className="text-xs text-gray-400 mb-1">目标</div>
        <div className="text-sm text-gray-800 bg-gray-50 rounded-lg p-2.5">{run.goal}</div>
      </div>
      <StepList steps={steps} run={run} />
      <AnswerBlock run={run} />
    </div>
  );
}

function RunMetaBadge({ run, steps, streaming }: { run: AgentRun; steps: AgentStep[]; streaming: boolean }) {
  const meta = STATUS_META[run.status] || STATUS_META.running;
  const Icon = meta.icon;
  const count = steps && steps.length > 0 ? steps.length : (run.step_count || 0);
  return (
    <div className="flex items-center gap-2">
      <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium ${meta.color}`}>
        <Icon size={12} className={meta.spin ? 'animate-spin' : ''} /> {meta.label}
      </span>
      <span className="text-xs text-gray-400">{count} 步{streaming ? " · 直播中" : ""}</span>
    </div>
  );
}

function StepList({ steps, run }: { steps: AgentStep[]; run: AgentRun }) {
  const hasLive = steps && steps.length > 0;
  const hasStored = run.steps && run.steps.length > 0;
  if (!hasLive && !hasStored) return null;
  const shownSteps = hasLive ? steps : run.steps || [];
  return (
    <div>
      <div className="text-xs text-gray-400 mb-2">执行步骤</div>
      <ol className="space-y-2">
        {shownSteps.map((s, i) => <StepItem key={i} s={s} i={i} />)}
      </ol>
    </div>
  );
}

function StepItem({ s, i }: { s: AgentStep; i: number }) {
  return (
    <li className="border border-gray-100 rounded-lg p-2.5">
      <div className="flex items-center gap-2 mb-1">
        <span className="w-5 h-5 rounded-full bg-indigo-100 text-indigo-700 text-xs font-semibold flex items-center justify-center">{s.index ?? i + 1}</span>
        {s.tool ? (
          <code className="text-xs px-1.5 py-0.5 bg-purple-50 text-purple-700 rounded">{s.tool}</code>
        ) : (
          <span className="text-xs text-gray-400">最终回答</span>
        )}
        {s.error && <span className="text-xs text-red-500">⚠ {s.error}</span>}
      </div>
      {s.thought && <div className="text-xs text-gray-500 ml-7">💭 {s.thought}</div>}
      {s.observation && (
        <pre className="mt-1.5 ml-7 text-xs text-gray-600 bg-gray-50 rounded p-2 overflow-x-auto max-h-40 whitespace-pre-wrap break-words">
          {s.observation}
        </pre>
      )}
    </li>
  );
}

function AnswerBlock({ run }: { run: AgentRun }) {
  const errorGuide = run.error_code ? ERROR_CODE_GUIDE[run.error_code] : null;
  return (
    <>
      {run.answer && (
        <div>
          <div className="text-xs text-gray-400 mb-1">最终结果</div>
          <div className={`text-sm border rounded-lg p-3 whitespace-pre-wrap ${run.status === 'failed' ? 'text-red-800 bg-red-50 border-red-100' : 'text-gray-800 bg-green-50 border-green-100'}`}>{run.answer}</div>
        </div>
      )}
      {run.status === 'failed' && errorGuide && (
        <div className="flex items-start gap-2 text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg p-2.5">
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
          <span><span className="font-semibold">{run.error_code}：</span>{errorGuide}</span>
        </div>
      )}
      {run.approval_request_id && (
        <div className="text-xs text-amber-700 bg-amber-50 border border-amber-100 rounded-lg p-2.5">
          ⏸ 该运行已暂停并创建审批请求（{run.approval_request_id}），请在「审批」页面处理。
        </div>
      )}
    </>
  );
}
