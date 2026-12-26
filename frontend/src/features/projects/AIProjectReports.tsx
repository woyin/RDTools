import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { aiApi, sprintsApi } from '../../api/client';

type ReportType = 'daily' | 'weekly' | 'retrospective' | 'pilot';
type FinOpsMetrics = {
  window_days: number;
  total_ai_tokens: number;
  estimated_cost_usd: number | null;
  cost_status: 'known' | 'unknown' | 'no_data' | string;
  drafts_generated: number;
  drafts_adopted: number;
  adoption_rate_pct: number | null;
  completed_work_items: number;
  cost_per_completed_item_usd: number | null;
  labor_hours: number;
  labor_cost_usd: number | null;
  rework_hours: number;
  rework_cost_usd: number | null;
  saved_hours: number | null;
  net_benefit_usd: number | null;
  roi_pct: number | null;
  benefit_hourly_rate_usd: number | null;
};
type Entry = { text: string; work_item_ids: string[] };
// R8-R01: the stored narrative holds {{metric}} placeholders; `rendered` is the
// server-rendered text and `placeholders` names the metric behind every number.
type Narrative = {
  summary: string;
  highlights: Entry[];
  risks: Entry[];
  next_steps: Entry[];
  rendered?: Omit<Narrative, 'rendered' | 'placeholders'>;
  placeholders?: Record<string, { value: string; source: string }>;
};
type Reference = { id: string; key: string | null; title: string };
type ReportPayload = {
  report_type: ReportType;
  date_from: string;
  date_to: string;
  as_of: string;
  metrics: { visible_work_item_count: number; work_hours: { actual_hours: number }; finops?: FinOpsMetrics | null };
  narrative: Narrative;
  references: Reference[];
};
type Draft = { id: string; revision: number; status: string; payload: ReportPayload };
type DraftTask = {
  task_id: string;
  status: 'queued' | 'generating' | 'succeeded' | 'failed' | 'cancelled';
  draft_id?: string | null;
  error_code?: string | null;
  error_detail?: string | null;
  attempt_count?: number | null;
  attempts?: { attempt: number; reason: string; outcome: string; code?: string | null; detail?: string }[];
};
type PublishedReport = { id: string; report_type: ReportType; date_from: string; date_to: string; published_at: string; metrics: ReportPayload['metrics']; narrative: Narrative };
type Sprint = { id: string; name: string; start_date?: string | null; end_date?: string | null };

const sectionLabels: Record<'highlights' | 'risks' | 'next_steps', string> = {
  highlights: '进展', risks: '风险', next_steps: '下一步',
};
const reportLabels: Record<ReportType, string> = { daily: '站会', weekly: '周报', retrospective: '迭代回顾', pilot: '试点报告' };
const finopsStatusLabels: Record<string, string> = { known: '已计量', unknown: '部分未知', no_data: '无数据' };

function moneyText(value: number | null | undefined): string {
  return value === null || value === undefined ? '未知' : `$${value.toFixed(2)}`;
}

function pctText(value: number | null | undefined): string {
  return value === null || value === undefined ? '未知' : `${value.toFixed(1)}%`;
}

function FinOpsSummaryBlock({ finops }: { finops?: FinOpsMetrics | null }) {
  if (!finops) {
    return (
      <p className="rounded-md border border-amber-100 bg-amber-50 px-3 py-2 text-xs text-amber-800">
        未获得 ai_finops 查看授权，财务段（成本、人工成本、返工、收益、ROI）已隐藏。
      </p>
    );
  }
  const statusLabel = finopsStatusLabels[finops.cost_status] ?? finops.cost_status;
  return (
    <div className="rounded-md border border-emerald-100 bg-emerald-50/50 p-3" data-testid="report-finops">
      <h4 className="text-xs font-semibold text-gray-700">
        成本与收益（最近 {finops.window_days} 天）· 成本状态：{statusLabel}
      </h4>
      <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-gray-700 sm:grid-cols-3">
        <span>AI Token：{finops.total_ai_tokens}</span>
        <span>AI 成本估算：{moneyText(finops.estimated_cost_usd)}</span>
        <span>单位完成成本：{moneyText(finops.cost_per_completed_item_usd)}</span>
        <span>人工工时：{finops.labor_hours.toFixed(2)} h</span>
        <span>人工成本：{moneyText(finops.labor_cost_usd)}</span>
        <span>返工工时：{finops.rework_hours.toFixed(2)} h</span>
        <span>返工成本：{moneyText(finops.rework_cost_usd)}</span>
        <span>节省工时：{finops.saved_hours === null ? '未知' : `${finops.saved_hours.toFixed(2)} h`}</span>
        <span>净收益：{moneyText(finops.net_benefit_usd)}</span>
        <span>ROI：{pctText(finops.roi_pct)}</span>
        <span>采纳率：{pctText(finops.adoption_rate_pct)}</span>
        <span>费率：{finops.benefit_hourly_rate_usd === null ? '未知' : `$${finops.benefit_hourly_rate_usd.toFixed(2)}/h`}</span>
      </div>
      <p className="mt-2 text-[11px] text-gray-500">“未知”表示缺少计量或费率，不等同于 0。</p>
    </div>
  );
}

function dayDiff(from: string, to: string): number {
  const start = Date.parse(`${from}T00:00:00Z`);
  const end = Date.parse(`${to}T00:00:00Z`);
  if (!Number.isFinite(start) || !Number.isFinite(end)) return Number.NaN;
  return Math.round((end - start) / 86_400_000);
}

function localDate(offset = 0): string {
  const date = new Date();
  date.setDate(date.getDate() + offset);
  const timezoneOffset = date.getTimezoneOffset() * 60_000;
  return new Date(date.getTime() - timezoneOffset).toISOString().slice(0, 10);
}

function taskFailureMessage(task: DraftTask): string {
  const detail = task.error_detail || '';
  const retries = task.attempt_count && task.attempt_count > 1
    ? `（已自动重试 ${task.attempt_count - 1} 次）`
    : '';
  switch (task.error_code) {
    case 'ai_report_draft_timeout':
      return 'AI 生成报告超时（含全部重试，总时限 180 秒），请稍后重试。';
    case 'ai_report_draft_upstream_error':
      return 'AI 上游服务出错，报告生成失败，请稍后重试。';
    case 'ai_report_draft_invalid_response':
      return 'AI 返回内容未通过校验，报告生成失败。请重试或调整时间范围。';
    case 'ai_invalid_project_report_narrative':
      // R8-W01: report the real validation reason, never a bare HTTP status.
      return `报告生成失败：${detail || '生成内容包含未经核实的数字，已拒绝'}${retries}`;
    default:
      return detail ? `报告生成失败：${detail}${retries}` : '报告生成失败，请稍后重试。';
  }
}

/** Render {{key}} tokens the way the server did, for instant local preview. */
function renderTemplate(
  text: string,
  placeholders: Record<string, { value: string; source: string }> | undefined,
): string {
  const values = placeholders || {};
  return text.replace(/\{\{\s*([^{}]+?)\s*\}\}/g, (token, key: string) => (
    values[key.trim()]?.value ?? token
  ));
}

function NarrativeProvenance({ placeholders }: { placeholders?: Record<string, { value: string; source: string }> }) {
  const rows = Object.entries(placeholders || {});
  if (rows.length === 0) {
    return <p className="text-xs text-gray-500">本段叙述未引用任何指标数值。</p>;
  }
  return (
    <table className="w-full text-xs text-gray-600">
      <thead>
        <tr className="text-left text-gray-500">
          <th className="py-1 pr-3 font-medium">占位符</th>
          <th className="py-1 pr-3 font-medium">渲染值</th>
          <th className="py-1 font-medium">数值来源</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([key, meta]) => (
          <tr key={key} className="border-t border-indigo-100">
            <td className="py-1 pr-3 font-mono text-[11px] text-indigo-700">{`{{${key}}}`}</td>
            <td className="py-1 pr-3 font-medium text-gray-800">{meta.value}</td>
            <td className="py-1">{meta.source}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function errorMessage(error: unknown): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object' && 'code' in detail) {
    const code = String((detail as { code: unknown }).code);
    // R4-G01: surface the reason instead of a bare code when upstream is slow or broken.
    if (code === 'ai_report_draft_timeout') {
      const seconds = (detail as { timeout_seconds?: unknown }).timeout_seconds;
      return seconds ? `AI 生成报告超时（${String(seconds)} 秒），请稍后重试` : 'AI 生成报告超时，请稍后重试';
    }
    if (code === 'ai_report_draft_upstream_error') return 'AI 上游服务出错，报告生成失败，请稍后重试';
    return code;
  }
  return 'AI 报告操作失败，请重试';
}

function narrativeOf(payload: ReportPayload): Narrative {
  return {
    summary: payload.narrative?.summary || '',
    highlights: payload.narrative?.highlights || [],
    risks: payload.narrative?.risks || [],
    next_steps: payload.narrative?.next_steps || [],
    rendered: payload.narrative?.rendered,
    placeholders: payload.narrative?.placeholders || {},
  };
}

/** 按项目生成和审阅报告草稿，发布由用户确认。 */
export default function AIProjectReports({ projectId }: { projectId: string | null }) {
  const [reportType, setReportType] = useState<ReportType>('daily');
  const [dateFrom, setDateFrom] = useState(localDate());
  const [dateTo, setDateTo] = useState(localDate());
  const [sprints, setSprints] = useState<Sprint[]>([]);
  const [sprintId, setSprintId] = useState('');
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [published, setPublished] = useState<PublishedReport[]>([]);
  const [selectedDraftId, setSelectedDraftId] = useState('');
  const [narrative, setNarrative] = useState<Narrative | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  // JR-AI08: report drafts run as a background task; the API returns a task id
  // immediately and the UI polls until the task reaches a terminal state.
  const [task, setTask] = useState<DraftTask | null>(null);
  const taskRef = useRef<DraftTask | null>(null);
  taskRef.current = task;

  const selectedDraft = drafts.find((draft) => draft.id === selectedDraftId) || null;
  const taskActive = Boolean(task && (task.status === 'queued' || task.status === 'generating'));
  const refresh = useCallback(async () => {
    if (!projectId) return;
    const [draftResponse, reportResponse] = await Promise.all([
      aiApi.listProjectReportDrafts(projectId),
      aiApi.listProjectReports(projectId),
    ]);
    const nextDrafts = draftResponse.data as Draft[];
    setDrafts(nextDrafts);
    setPublished(reportResponse.data as PublishedReport[]);
    if (selectedDraftId && !nextDrafts.some((draft) => draft.id === selectedDraftId)) {
      setSelectedDraftId('');
      setNarrative(null);
    }
  }, [projectId, selectedDraftId]);

  useEffect(() => {
    if (!projectId) {
      setSprints([]);
      setSprintId('');
      setDrafts([]);
      setPublished([]);
      setSelectedDraftId('');
      setNarrative(null);
      setTask(null);
      return;
    }
    let active = true;
    setLoading(true);
    setError('');
    Promise.all([sprintsApi.list(projectId), aiApi.listProjectReportDrafts(projectId), aiApi.listProjectReports(projectId)])
      .then(([sprintResponse, draftResponse, reportResponse]) => {
        if (!active) return;
        const nextSprints = sprintResponse.data as Sprint[];
        setSprints(nextSprints);
        setSprintId(nextSprints[0]?.id || '');
        setDrafts(draftResponse.data as Draft[]);
        setPublished(reportResponse.data as PublishedReport[]);
      })
      .catch((requestError: unknown) => { if (active) setError(errorMessage(requestError)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [projectId]);

  useEffect(() => {
    setNarrative(selectedDraft ? narrativeOf(selectedDraft.payload) : null);
  }, [selectedDraftId, selectedDraft]);

  const referenceLabels = useMemo(() => new Map(
    (selectedDraft?.payload.references || []).map((reference) => [reference.id, reference.key || reference.title]),
  ), [selectedDraft]);

  const createDraft = async () => {
    if (!projectId || loading || saving || taskActive) return;
    setError('');
    setNotice('');
    if (reportType !== 'retrospective') {
      const diff = dayDiff(dateFrom, dateTo);
      if (!dateFrom || !dateTo || Number.isNaN(diff) || diff < 0) {
        setError('请填写有效的开始与结束日期，结束日期不得早于开始日期。');
        return;
      }
      if (reportType === 'weekly' && diff > 6) {
        setError('周报日期区间最多 7 天（开始与结束相差不超过 6 天）。');
        return;
      }
      if (reportType === 'pilot' && diff > 366) {
        setError('试点报告日期区间最长 366 天。');
        return;
      }
      if (reportType === 'daily' && diff !== 0) {
        setError('站会报告只支持单日日期。');
        return;
      }
    }
    setSaving(true);
    try {
      const body = reportType === 'retrospective'
        ? { project_id: projectId, report_type: reportType, sprint_id: sprintId }
        : { project_id: projectId, report_type: reportType, date_from: dateFrom, date_to: reportType === 'daily' ? dateFrom : dateTo };
      const response = await aiApi.createProjectReportDraft(body);
      setTask({ task_id: (response.data as { task_id: string }).task_id, status: 'queued' });
      setNotice('报告生成中，完成后自动显示草稿。');
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setSaving(false);
    }
  };

  const cancelTask = useCallback(async () => {
    const current = taskRef.current;
    if (!projectId || !current) return;
    try {
      await aiApi.cancelReportDraftTask(current.task_id, projectId);
      setNotice('已取消生成。');
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setTask(null);
    }
  }, [projectId]);

  // Poll the background task until it reaches a terminal state. The server
  // enforces the 180-second total budget (including retries); the client just
  // mirrors it with a slightly larger watch window.
  useEffect(() => {
    if (!projectId || !task || (task.status !== 'queued' && task.status !== 'generating')) return;
    const taskId = task.task_id;
    let stopped = false;
    const stop = () => { stopped = true; window.clearInterval(timer); };
    const startedAt = Date.now();
    const timer = window.setInterval(async () => {
      if (stopped) return;
      if (Date.now() - startedAt > 200_000) {
        stop();
        setTask(null);
        setError('报告任务状态轮询超时，请稍后在草稿列表中查看结果。');
        return;
      }
      try {
        const response = await aiApi.getReportDraftTask(taskId, projectId);
        const next = response.data as DraftTask;
        if (stopped) return;
        if (next.status === 'queued' || next.status === 'generating') {
          setTask(next);
          return;
        }
        stop();
        setTask(next);
        if (next.status === 'succeeded' && next.draft_id) {
          const draftResponse = await aiApi.listProjectReportDrafts(projectId);
          const nextDrafts = draftResponse.data as Draft[];
          setDrafts(nextDrafts);
          const created = nextDrafts.find((draft) => draft.id === next.draft_id);
          if (created) {
            setSelectedDraftId(created.id);
            setNarrative(narrativeOf(created.payload));
          }
          setNotice('报告草稿已生成；数值和事项引用由项目数据提供。');
        } else if (next.status === 'failed') {
          setError(taskFailureMessage(next));
        } else {
          setNotice('已取消生成。');
        }
      } catch {
        if (!stopped) {
          stop();
          setTask(null);
          setError('无法获取报告任务状态，请稍后在草稿列表中查看结果。');
        }
      }
    }, 2000);
    return () => { stopped = true; window.clearInterval(timer); };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, task?.task_id, task === null]);

  const saveDraft = async () => {
    if (!selectedDraft || !narrative || saving) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const response = await aiApi.updateProjectReportDraft(selectedDraft.id, {
        expected_revision: selectedDraft.revision,
        summary: narrative.summary,
        highlights: narrative.highlights,
        risks: narrative.risks,
        next_steps: narrative.next_steps,
      });
      const updated = response.data as Draft;
      setDrafts((current) => current.map((row) => row.id === updated.id ? updated : row));
      setNotice('草稿已保存。');
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setSaving(false);
    }
  };

  const decideDraft = async (decision: 'accept' | 'reject') => {
    if (!selectedDraft || saving) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      await aiApi.decideProjectReportDraft(selectedDraft.id, {
        decision,
        expected_revision: selectedDraft.revision,
        operation_id: crypto.randomUUID(),
      });
      setSelectedDraftId('');
      setNarrative(null);
      await refresh();
      setNotice(decision === 'accept' ? '报告已发布。' : '草稿已拒绝。');
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setSaving(false);
    }
  };

  const updateEntry = (section: keyof Omit<Narrative, 'summary' | 'rendered' | 'placeholders'>, index: number, patch: Partial<Entry>) => {
    setNarrative((current) => current ? {
      ...current,
      [section]: current[section].map((entry, entryIndex) => entryIndex === index ? { ...entry, ...patch } : entry),
    } : current);
  };

  const renderReportFilters = () => (
    <div className="flex flex-wrap items-end gap-3">
      <label className="grid gap-1 text-xs text-gray-500">报告类型
        <select value={reportType} onChange={(event) => {
          const next = event.target.value as ReportType;
          setReportType(next);
          if (next === 'pilot') { setDateFrom(localDate(-29)); setDateTo(localDate()); }
          else if (next === 'weekly') { setDateFrom(localDate(-6)); setDateTo(localDate()); }
          else if (next === 'daily') { setDateTo(dateFrom); }
        }} className="rounded-md border border-gray-200 px-2 py-1.5 text-sm text-gray-700">
          {Object.entries(reportLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      {reportType === 'retrospective' ? (
        <label className="grid gap-1 text-xs text-gray-500">迭代
          <select value={sprintId} onChange={(event) => setSprintId(event.target.value)} className="max-w-64 rounded-md border border-gray-200 px-2 py-1.5 text-sm text-gray-700">
            {sprints.map((sprint) => <option key={sprint.id} value={sprint.id}>{sprint.name}</option>)}
          </select>
        </label>
      ) : <>
        <label className="grid gap-1 text-xs text-gray-500">开始日期<input type="date" value={dateFrom} onChange={(event) => { setDateFrom(event.target.value); if (reportType === 'daily') setDateTo(event.target.value); }} className="rounded-md border border-gray-200 px-2 py-1.5 text-sm text-gray-700" /></label>
        {(reportType === 'weekly' || reportType === 'pilot') && <label className="grid gap-1 text-xs text-gray-500">结束日期<input type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} className="rounded-md border border-gray-200 px-2 py-1.5 text-sm text-gray-700" /></label>}
        {reportType === 'weekly' && <span className="pb-2 text-[11px] text-gray-500">周报默认最近 7 天，窗口最长 7 天。</span>}
        {reportType === 'pilot' && <span className="pb-2 text-[11px] text-gray-500">试点报告默认最近 30 天，窗口最长 366 天；不按迭代生成。</span>}
      </>}
      <button type="button" disabled={!projectId || loading || saving || taskActive || (reportType === 'retrospective' && !sprintId)} onClick={() => void createDraft()} className="rounded-md bg-indigo-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">生成草稿</button>
      {taskActive && (
        <span className="flex items-center gap-2 rounded-md bg-indigo-50 px-3 py-2 text-sm text-indigo-700" role="status">
          正在生成报告…
          <button type="button" onClick={() => void cancelTask()} className="rounded border border-indigo-300 px-2 py-0.5 text-xs text-indigo-700">取消</button>
        </span>
      )}
    </div>
  );

  return (
    <section className="space-y-4 rounded-lg border border-indigo-100 bg-white p-4 shadow-sm">
      <div>
        <h2 className="text-base font-semibold text-gray-800">AI 项目报告草稿</h2>
        <p className="mt-1 text-xs text-gray-500">数值从项目管理数据读取，AI 只整理文字与可验证的事项引用；发布前可编辑并确认。</p>
      </div>

      {renderReportFilters()}

      {loading && <p role="status" className="text-sm text-gray-500">正在读取报告…</p>}
      {error && <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      {notice && <p role="status" className="rounded-md bg-green-50 px-3 py-2 text-sm text-green-700">{notice}</p>}

      {drafts.length > 0 && <div className="flex flex-wrap gap-2">{drafts.map((draft) => <button key={draft.id} type="button" onClick={() => setSelectedDraftId(draft.id)} className={`rounded-md border px-3 py-1.5 text-xs ${draft.id === selectedDraftId ? 'border-indigo-400 bg-indigo-50 text-indigo-700' : 'border-gray-200 text-gray-600'}`}>{reportLabels[draft.payload.report_type]} · {draft.payload.date_from} · 草稿</button>)}</div>}

      {selectedDraft && narrative && (
        <div className="space-y-3 rounded-md border border-indigo-100 bg-indigo-50/40 p-3">
          <div className="flex flex-wrap gap-4 text-xs text-gray-600">
            <span>事项：{selectedDraft.payload.metrics.visible_work_item_count} 项</span>
            <span>实际工时：{selectedDraft.payload.metrics.work_hours.actual_hours} 小时</span>
            <span>统计日期：{selectedDraft.payload.date_from} 至 {selectedDraft.payload.date_to}</span>
            {selectedDraft.payload.as_of !== selectedDraft.payload.date_to && (
              <span>生成基准：{selectedDraft.payload.as_of}</span>
            )}
          </div>

          {(selectedDraft.payload.report_type === 'pilot' || selectedDraft.payload.metrics.finops) && (
            <FinOpsSummaryBlock finops={selectedDraft.payload.metrics.finops} />
          )}

          <div className="rounded-md border border-indigo-100 bg-white p-3">
            <h3 className="text-xs font-semibold text-gray-700">渲染后的报告正文</h3>
            <p className="mt-1 text-sm leading-relaxed text-gray-800">
              {narrative.rendered?.summary || renderTemplate(narrative.summary, narrative.placeholders)}
            </p>
            {(['highlights', 'risks', 'next_steps'] as const).map((section) => (
              (narrative.rendered?.[section] || narrative[section]).length > 0 && (
                <div key={`rendered-${section}`} className="mt-3">
                  <h4 className="text-xs font-semibold text-gray-600">{sectionLabels[section]}</h4>
                  <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-gray-800">
                    {(narrative.rendered?.[section] || narrative[section]).map((entry, index) => (
                      <li key={`rendered-${section}-${index}`}>
                        {entry.text}
                        {entry.work_item_ids.length > 0 && (
                          <span className="ml-2 text-xs text-gray-500">
                            [{entry.work_item_ids.map((id) => referenceLabels.get(id) || '事项引用').join('、')}]
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )
            ))}
          </div>

          <details className="rounded-md border border-indigo-100 bg-white p-3">
            <summary className="cursor-pointer text-xs font-semibold text-gray-700">
              数字来源（共 {Object.keys(narrative.placeholders || {}).length} 项指标）
            </summary>
            <p className="mt-1 text-xs text-gray-500">
              正文中的数字全部由以下 management 指标渲染，AI 无法自行编造数值。
            </p>
            <div className="mt-2">
              <NarrativeProvenance placeholders={narrative.placeholders} />
            </div>
          </details>

          <label className="grid gap-1 text-xs font-medium text-gray-600">摘要模板
            <span className="text-[11px] font-normal text-gray-500">只可引用 {'{{metrics.<字段>}}'} / {'{{period.start}}'} 等占位符；出现裸数字或未知占位符会被拒绝。</span>
            <textarea aria-label="摘要模板" value={narrative.summary} onChange={(event) => setNarrative((current) => current ? { ...current, summary: event.target.value } : current)} rows={3} className="rounded-md border border-gray-200 bg-white p-2 text-sm font-normal text-gray-800" />
          </label>
          {narrative.summary && (
            <p className="text-xs text-gray-600">
              将渲染为：<span className="font-medium text-gray-800">{renderTemplate(narrative.summary, narrative.placeholders)}</span>
            </p>
          )}
          {(['highlights', 'risks', 'next_steps'] as const).map((section) => (
            <div key={section} className="space-y-2">
              <h3 className="text-xs font-semibold text-gray-700">{sectionLabels[section]}</h3>
              {narrative[section].length === 0 && <p className="text-xs text-gray-400">暂无有来源的条目</p>}
              {narrative[section].map((entry, index) => (
                <div key={`${section}-${index}`} className="grid gap-2 rounded-md border border-gray-100 bg-white p-2">
                  <textarea aria-label={`${sectionLabels[section]} ${index + 1}`} value={entry.text} onChange={(event) => updateEntry(section, index, { text: event.target.value })} rows={2} className="rounded border border-gray-200 p-2 text-sm text-gray-800" />
                  <p className="text-xs text-gray-600">
                    将渲染为：<span className="font-medium text-gray-800">{renderTemplate(entry.text, narrative.placeholders)}</span>
                  </p>
                  <div className="flex flex-wrap gap-2">{entry.work_item_ids.map((id) => <span key={id} className="rounded bg-gray-100 px-2 py-1 text-xs text-gray-600">{referenceLabels.get(id) || '事项引用'}</span>)}</div>
                </div>
              ))}
            </div>
          ))}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" disabled={saving} onClick={() => void decideDraft('reject')} className="rounded-md border border-gray-300 px-3 py-2 text-sm text-gray-600 disabled:opacity-50">拒绝</button>
            <button type="button" disabled={saving} onClick={() => void saveDraft()} className="rounded-md border border-indigo-300 px-3 py-2 text-sm text-indigo-700 disabled:opacity-50">保存编辑</button>
            <button type="button" disabled={saving} onClick={() => void decideDraft('accept')} className="rounded-md bg-indigo-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">确认发布</button>
          </div>
        </div>
      )}

      {published.length > 0 && <div className="space-y-2 border-t border-gray-100 pt-3">
        <h3 className="text-sm font-semibold text-gray-700">已发布报告</h3>
        {published.slice(0, 5).map((report) => <details key={report.id} className="rounded-md border border-gray-100 px-3 py-2">
          <summary className="cursor-pointer text-sm text-gray-700">{reportLabels[report.report_type]} · {report.date_from} 至 {report.date_to} · {report.published_at.slice(0, 10)}</summary>
          <p className="mt-2 text-sm text-gray-700">{report.narrative.rendered?.summary || renderTemplate(report.narrative.summary, report.narrative.placeholders)}</p>
          {(['highlights', 'risks', 'next_steps'] as const).map((section) => {
            const entries = report.narrative.rendered?.[section] || report.narrative[section];
            return entries.length > 0 && <div key={`pub-${section}`} className="mt-2">
              <h4 className="text-xs font-semibold text-gray-600">{sectionLabels[section]}</h4>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-gray-700">
                {entries.map((entry, index) => <li key={`pub-${section}-${index}`}>{entry.text}</li>)}
              </ul>
            </div>;
          })}
          <p className="mt-1 text-xs text-gray-500">事项 {report.metrics.visible_work_item_count} 项；实际工时 {report.metrics.work_hours.actual_hours} 小时</p>
          {(report.report_type === 'pilot' || report.metrics.finops) && <div className="mt-2"><FinOpsSummaryBlock finops={report.metrics.finops} /></div>}
        </details>)}
      </div>}
    </section>
  );
}
