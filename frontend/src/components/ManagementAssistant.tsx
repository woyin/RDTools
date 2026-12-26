import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, Bot, CheckCircle2, Loader2, Send, ShieldCheck } from 'lucide-react';
import api from '../api/client';
import { describeApiError } from '../lib/apiError';

interface ManagementAssistantProps {
  projectId: string;
}

interface TimeWindow {
  days: number;
  start: string;
  end: string;
}

interface EvidenceItem {
  source: string;
  metric: string;
  value: unknown;
  sample_size?: number | null;
  threshold?: unknown;
  observed_at: string;
  limitation?: string;
}

interface DeliveryForecast {
  status: string;
  basis: string;
  window_days: number;
  visible_items_sample: number;
  active_items: number;
  completed_in_window: number;
  sample_size: number;
  minimum_done_samples: number;
  daily_throughput: number | null;
  estimated_days: number | null;
  estimated_completion_date: string | null;
  limitations: string[];
}

interface AssistantAI {
  used: boolean;
  feature_id: string;
  prompt_version: string;
  model?: string;
  content?: string;
  data_boundary: string;
}

interface AssistantResult {
  project_id: string;
  generated_at: string;
  question: string;
  intent: string;
  answer: string;
  read_only: boolean;
  auto_actions_executed: boolean;
  time_window: TimeWindow;
  delivery_forecast: DeliveryForecast;
  evidence: EvidenceItem[];
  limitations: string[];
  ai?: AssistantAI | null;
}

const EXAMPLE_QUESTIONS = [
  { id: 'health', label: '项目健康度与风险如何？' },
  { id: 'delivery', label: '项目交付预测如何，多久能完成？' },
  { id: 'resource', label: '当前资源瓶颈和负责人负载怎样？' },
  { id: 'ai_efficacy', label: 'AI 效能和投入产出如何？' },
];

const INTENT_LABELS: Record<string, string> = {
  health: '项目健康度',
  delivery: '交付预测',
  resource: '资源瓶颈',
  ai_efficacy: 'AI 效能',
  overview: '综合概览',
};

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function formatTime(value: string | null | undefined): string {
  if (!value) return '—';
  const parsed = new Date(value);
  return Number.isNaN(parsedDate(parsed)) ? value : parsed.toLocaleString('zh-CN');
}

function parsedDate(date: Date): number {
  return date.getTime();
}

function forecastSummary(forecast: DeliveryForecast): string {
  if (forecast.estimated_days !== null && forecast.estimated_days !== undefined) {
    const date = forecast.estimated_completion_date || '未知日期';
    return `预计约 ${forecast.estimated_days} 天，完成日期约 ${date}`;
  }
  return forecast.basis || '样本不足，暂不输出完成日期预测';
}

function EvidenceTable({ evidence }: { evidence: EvidenceItem[] }) {
  if (!evidence.length) {
    return <p className="text-sm text-slate-400">本次回答未返回可展示的依据条目。</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] border-collapse text-left text-sm">
        <thead>
          <tr className="border-b border-slate-700 text-xs uppercase tracking-wide text-slate-400">
            <th className="py-2 pr-3">来源</th>
            <th className="py-2 pr-3">指标</th>
            <th className="py-2 pr-3">数值</th>
            <th className="py-2 pr-3">样本</th>
            <th className="py-2 pr-3">阈值</th>
            <th className="py-2 pr-3">观测时间</th>
          </tr>
        </thead>
        <tbody>
          {evidence.map((item, index) => (
            <tr key={`${item.source}-${item.metric}-${index}`} className="border-b border-slate-800/80 align-top text-slate-200">
              <td className="py-2 pr-3">{item.source}</td>
              <td className="py-2 pr-3">
                <div>{item.metric}</div>
                {item.limitation ? <div className="mt-1 text-xs text-amber-300/80">{item.limitation}</div> : null}
              </td>
              <td className="py-2 pr-3 font-mono text-xs">{formatValue(item.value)}</td>
              <td className="py-2 pr-3">{item.sample_size ?? '—'}</td>
              <td className="py-2 pr-3 font-mono text-xs">{formatValue(item.threshold)}</td>
              <td className="py-2 pr-3 text-xs text-slate-400">{formatTime(item.observed_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ForecastPanel({ forecast }: { forecast: DeliveryForecast }) {
  return (
    <section aria-labelledby="ma-forecast-title" className="rounded-lg border border-slate-700/80 bg-slate-900/60 p-4">
      <h3 id="ma-forecast-title" className="mb-2 text-sm font-semibold text-sky-300">交付预测</h3>
      <p className="text-sm text-slate-100">{forecastSummary(forecast)}</p>
      <dl className="mt-3 grid grid-cols-2 gap-3 text-xs text-slate-300 sm:grid-cols-4">
        <div><dt className="text-slate-400">窗口天数</dt><dd>{forecast.window_days}</dd></div>
        <div><dt className="text-slate-400">可见事项</dt><dd>{forecast.visible_items_sample}</dd></div>
        <div><dt className="text-slate-400">活跃事项</dt><dd>{forecast.active_items}</dd></div>
        <div><dt className="text-slate-400">窗口内完成</dt><dd>{forecast.completed_in_window}</dd></div>
        <div><dt className="text-slate-400">完成样本</dt><dd>{forecast.sample_size} / 最低 {forecast.minimum_done_samples}</dd></div>
        <div><dt className="text-slate-400">日均吞吐</dt><dd>{forecast.daily_throughput === null ? '—' : forecast.daily_throughput.toFixed(2)}</dd></div>
        <div><dt className="text-slate-400">预测天数</dt><dd>{forecast.estimated_days ?? '—'}</dd></div>
        <div><dt className="text-slate-400">预测日期</dt><dd>{forecast.estimated_completion_date ?? '—'}</dd></div>
      </dl>
    </section>
  );
}

function ResultPanel({ result }: { result: AssistantResult }) {
  const aiUsed = Boolean(result.ai?.used);
  return (
    <div className="space-y-4" data-testid="ma-result">
      <section aria-labelledby="ma-answer-title" className="rounded-lg border border-slate-700/80 bg-slate-900/60 p-4">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <h2 id="ma-answer-title" className="text-base font-semibold text-slate-100">回答</h2>
          <span className="rounded-full bg-sky-500/15 px-2 py-0.5 text-xs text-sky-300">{INTENT_LABELS[result.intent] ?? result.intent}</span>
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-xs text-emerald-300">
            <ShieldCheck aria-hidden="true" size={12} /> {aiUsed ? 'AI 辅助回答' : '本地回答'}
          </span>
          {result.read_only ? <span className="rounded-full bg-slate-700/50 px-2 py-0.5 text-xs text-slate-300">只读分析</span> : null}
        </div>
        <p className="whitespace-pre-wrap text-sm leading-6 text-slate-100">{result.answer}</p>
        <p className="mt-2 text-xs text-slate-400">
          时间窗口：最近 {result.time_window.days} 天（{formatTime(result.time_window.start)} 至 {formatTime(result.time_window.end)}）
        </p>
        {result.ai ? (
          <div className="mt-3 rounded-md border border-slate-700 bg-slate-950/50 p-3 text-sm text-slate-200">
            <div className="mb-1 flex items-center gap-2 text-xs text-slate-400">
              <Bot aria-hidden="true" size={14} />
              <span>{aiUsed ? 'AI 生成内容' : 'AI 未生成内容'}</span>
              {result.ai.model ? <span>模型：{result.ai.model}</span> : null}
              <span>数据边界：{result.ai.data_boundary}</span>
            </div>
            {result.ai.content ? <p className="whitespace-pre-wrap leading-6">{result.ai.content}</p> : null}
          </div>
        ) : null}
      </section>
      <ForecastPanel forecast={result.delivery_forecast} />
      <section aria-labelledby="ma-evidence-title" className="rounded-lg border border-slate-700/80 bg-slate-900/60 p-4">
        <h2 id="ma-evidence-title" className="mb-2 text-base font-semibold text-slate-100">依据</h2>
        <EvidenceTable evidence={result.evidence} />
      </section>
      <section aria-labelledby="ma-limits-title" className="rounded-lg border border-slate-700/80 bg-slate-900/60 p-4">
        <h2 id="ma-limits-title" className="mb-2 flex items-center gap-2 text-base font-semibold text-amber-300">
          <AlertTriangle aria-hidden="true" size={16} /> 局限
        </h2>
        <ul className="list-disc space-y-1 pl-5 text-sm text-slate-200">
          {result.limitations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}
        </ul>
      </section>
    </div>
  );
}

export default function ManagementAssistant({ projectId }: ManagementAssistantProps) {
  const [question, setQuestion] = useState('');
  const [result, setResult] = useState<AssistantResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const requestSeq = useRef(0);
  const projectRef = useRef(projectId);

  useEffect(() => {
    projectRef.current = projectId;
    requestSeq.current += 1;
    setQuestion('');
    setResult(null);
    setError(null);
    setLoading(false);
    setConfirmOpen(false);
  }, [projectId]);

  const ask = useCallback(async (text: string, useAI: boolean) => {
    const trimmed = text.trim();
    if (!trimmed) {
      setError('请输入要咨询的项目管理问题');
      return;
    }
    const seq = ++requestSeq.current;
    const targetProject = projectId;
    setLoading(true);
    setError(null);
    try {
      const response = await api.post(
        `/ai-governance/projects/${encodeURIComponent(targetProject)}/management-assistant`,
        { question: trimmed, use_ai: useAI },
      );
      if (seq !== requestSeq.current || projectRef.current !== targetProject) return;
      setResult(response.data as AssistantResult);
    } catch (err) {
      if (seq !== requestSeq.current || projectRef.current !== targetProject) return;
      setResult(null);
      setError(describeApiError(err, '管理问答请求失败，请稍后重试'));
    } finally {
      if (seq === requestSeq.current && projectRef.current === targetProject) setLoading(false);
    }
  }, [projectId]);

  const handleLocalAsk = () => {
    setConfirmOpen(false);
    void ask(question, false);
  };

  const handleConfirmAI = () => {
    const text = question.trim();
    setConfirmOpen(false);
    void ask(text, true);
  };

  return (
    <div className="min-h-full bg-slate-950 p-4 text-slate-100" data-testid="management-assistant">
      <div className="mx-auto max-w-5xl space-y-4">
        <header className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-slate-50">项目管理问答</h1>
            <p className="mt-1 text-sm text-slate-400">基于当前项目可见数据的只读分析，默认仅在本机后端回答，不会自动把内容发送给外部 AI。</p>
          </div>
          <span className="inline-flex items-center gap-1 rounded-full border border-slate-700 px-2 py-1 text-xs text-slate-300">
            <CheckCircle2 aria-hidden="true" size={14} /> 只读 · 不自动执行动作
          </span>
        </header>

        <section aria-labelledby="ma-examples-title" className="rounded-lg border border-slate-800 bg-slate-900/50 p-4">
          <h2 id="ma-examples-title" className="mb-2 text-sm font-semibold text-slate-200">示例问题</h2>
          <div className="grid gap-2 sm:grid-cols-2">
            {EXAMPLE_QUESTIONS.map((example) => (
              <button
                key={example.id}
                type="button"
                onClick={() => setQuestion(example.label)}
                className="rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-left text-sm text-slate-200 transition hover:border-sky-500 hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
              >
                {example.label}
              </button>
            ))}
          </div>
        </section>

        <section className="rounded-lg border border-slate-800 bg-slate-900/50 p-4">
          <label htmlFor="ma-question" className="mb-2 block text-sm font-semibold text-slate-200">你的问题</label>
          <textarea
            id="ma-question"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            rows={3}
            maxLength={2000}
            placeholder="例如：项目健康度、交付预测、资源瓶颈和 AI 效能如何？"
            className="w-full resize-y rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
          />
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={handleLocalAsk}
              disabled={loading}
              className="inline-flex items-center gap-2 rounded-md bg-sky-600 px-3 py-2 text-sm font-medium text-white transition hover:bg-sky-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? <Loader2 aria-hidden="true" className="animate-spin" size={16} /> : <ShieldCheck aria-hidden="true" size={16} />}
              本地回答
            </button>
            <button
              type="button"
              onClick={() => setConfirmOpen(true)}
              disabled={loading}
              className="inline-flex items-center gap-2 rounded-md border border-amber-500/60 px-3 py-2 text-sm font-medium text-amber-200 transition hover:bg-amber-500/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-300 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Send aria-hidden="true" size={16} />
              使用 AI 回答（需确认）
            </button>
          </div>
          <p className="mt-2 text-xs text-slate-400">“本地回答”不会调用外部 AI；只有点击 AI 按钮并在确认框中再次确认后，才会为本次请求发送脱敏内容。</p>
        </section>

        {error ? (
          <div role="alert" data-testid="ma-error" className="flex items-start gap-2 rounded-lg border border-rose-500/50 bg-rose-950/40 p-3 text-sm text-rose-200">
            <AlertTriangle aria-hidden="true" size={16} className="mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        ) : null}

        {!result && !loading && !error ? (
          <div data-testid="ma-empty" className="rounded-lg border border-dashed border-slate-700 bg-slate-900/30 p-6 text-center text-sm text-slate-400">
            暂无回答。请选择一个示例问题或输入问题后点击“本地回答”。
          </div>
        ) : null}

        {loading ? (
          <div role="status" data-testid="ma-loading" className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/40 p-4 text-sm text-slate-300">
            <Loader2 aria-hidden="true" className="animate-spin" size={16} /> 正在分析当前项目数据…
          </div>
        ) : null}

        {result ? <ResultPanel result={result} /> : null}

        {confirmOpen ? (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="presentation">
            <div role="dialog" aria-modal="true" aria-labelledby="ma-confirm-title" className="w-full max-w-lg rounded-lg border border-amber-500/50 bg-slate-900 p-4 text-slate-100 shadow-xl">
              <h2 id="ma-confirm-title" className="text-base font-semibold text-amber-200">确认本次发送给 AI 的内容</h2>
              <p className="mt-2 text-sm text-slate-300">本次仅对当前这一次请求启用 AI，不会自动持续外发。</p>
              <div className="mt-3 rounded-md border border-slate-700 bg-slate-950 p-3 text-sm">
                <p className="text-slate-400">将发送：</p>
                <ul className="mt-1 list-disc space-y-1 pl-5 text-slate-200">
                  <li>你的问题：{question.trim() || '（尚未输入）'}</li>
                  <li>当前项目最近 30 天的脱敏聚合指标（健康度、交付预测、资源瓶颈、AI 效能等）</li>
                  <li>样本量、阈值、时间窗口与局限说明</li>
                </ul>
                <p className="mt-2 text-xs text-slate-400">系统提取的指标不会发送：事项标题、人员姓名、原始事项明细或其他项目的数据。你输入的问题将原样发送，请先移除敏感内容。</p>
              </div>
              <div className="mt-4 flex flex-wrap justify-end gap-2">
                <button type="button" onClick={() => setConfirmOpen(false)} className="rounded-md border border-slate-600 px-3 py-2 text-sm text-slate-200 hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400">
                  取消
                </button>
                <button type="button" onClick={handleConfirmAI} disabled={!question.trim()} className="rounded-md bg-amber-500 px-3 py-2 text-sm font-medium text-slate-950 hover:bg-amber-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-200 disabled:cursor-not-allowed disabled:opacity-50">
                  确认发送并获取 AI 回答
                </button>
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
