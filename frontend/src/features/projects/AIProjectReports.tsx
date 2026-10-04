import { useCallback, useEffect, useMemo, useState } from 'react';
import { aiApi, sprintsApi } from '../../api/client';

type ReportType = 'daily' | 'weekly' | 'retrospective';
type Entry = { text: string; work_item_ids: string[] };
type Narrative = { summary: string; highlights: Entry[]; risks: Entry[]; next_steps: Entry[] };
type Reference = { id: string; key: string | null; title: string };
type ReportPayload = {
  report_type: ReportType;
  date_from: string;
  date_to: string;
  as_of: string;
  metrics: { visible_work_item_count: number; work_hours: { actual_hours: number } };
  narrative: Narrative;
  references: Reference[];
};
type Draft = { id: string; revision: number; status: string; payload: ReportPayload };
type PublishedReport = { id: string; report_type: ReportType; date_from: string; date_to: string; published_at: string; metrics: ReportPayload['metrics']; narrative: Narrative };
type Sprint = { id: string; name: string; start_date?: string | null; end_date?: string | null };

const sectionLabels: Record<keyof Omit<Narrative, 'summary'>, string> = {
  highlights: '进展', risks: '风险', next_steps: '下一步',
};
const reportLabels: Record<ReportType, string> = { daily: '站会', weekly: '周报', retrospective: '迭代回顾' };

function localDate(offset = 0): string {
  const date = new Date();
  date.setDate(date.getDate() + offset);
  const timezoneOffset = date.getTimezoneOffset() * 60_000;
  return new Date(date.getTime() - timezoneOffset).toISOString().slice(0, 10);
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
  };
}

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

  const selectedDraft = drafts.find((draft) => draft.id === selectedDraftId) || null;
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
    if (!projectId || loading || saving) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const body = reportType === 'retrospective'
        ? { project_id: projectId, report_type: reportType, sprint_id: sprintId }
        : { project_id: projectId, report_type: reportType, date_from: dateFrom, date_to: reportType === 'daily' ? dateFrom : dateTo };
      const response = await aiApi.createProjectReportDraft(body);
      const draft = response.data as Draft;
      await refresh();
      setSelectedDraftId(draft.id);
      setNarrative(narrativeOf(draft.payload));
      setNotice('报告草稿已生成；数值和事项引用由项目数据提供。');
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setSaving(false);
    }
  };

  const saveDraft = async () => {
    if (!selectedDraft || !narrative || saving) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const response = await aiApi.updateProjectReportDraft(selectedDraft.id, {
        expected_revision: selectedDraft.revision,
        ...narrative,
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

  const updateEntry = (section: keyof Omit<Narrative, 'summary'>, index: number, patch: Partial<Entry>) => {
    setNarrative((current) => current ? {
      ...current,
      [section]: current[section].map((entry, entryIndex) => entryIndex === index ? { ...entry, ...patch } : entry),
    } : current);
  };

  return (
    <section className="space-y-4 rounded-lg border border-indigo-100 bg-white p-4 shadow-sm">
      <div>
        <h2 className="text-base font-semibold text-gray-800">AI 项目报告草稿</h2>
        <p className="mt-1 text-xs text-gray-500">数值从项目管理数据读取，AI 只整理文字与可验证的事项引用；发布前可编辑并确认。</p>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <label className="grid gap-1 text-xs text-gray-500">报告类型
          <select value={reportType} onChange={(event) => setReportType(event.target.value as ReportType)} className="rounded-md border border-gray-200 px-2 py-1.5 text-sm text-gray-700">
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
          {reportType === 'weekly' && <label className="grid gap-1 text-xs text-gray-500">结束日期<input type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} className="rounded-md border border-gray-200 px-2 py-1.5 text-sm text-gray-700" /></label>}
        </>}
        <button type="button" disabled={!projectId || loading || saving || (reportType === 'retrospective' && !sprintId)} onClick={() => void createDraft()} className="rounded-md bg-indigo-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">{saving ? '处理中…' : '生成草稿'}</button>
      </div>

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
          </div>
          <label className="grid gap-1 text-xs font-medium text-gray-600">摘要<textarea value={narrative.summary} onChange={(event) => setNarrative((current) => current ? { ...current, summary: event.target.value } : current)} rows={3} className="rounded-md border border-gray-200 bg-white p-2 text-sm font-normal text-gray-800" /></label>
          {(['highlights', 'risks', 'next_steps'] as const).map((section) => (
            <div key={section} className="space-y-2">
              <h3 className="text-xs font-semibold text-gray-700">{sectionLabels[section]}</h3>
              {narrative[section].length === 0 && <p className="text-xs text-gray-400">暂无有来源的条目</p>}
              {narrative[section].map((entry, index) => (
                <div key={`${section}-${index}`} className="grid gap-2 rounded-md border border-gray-100 bg-white p-2">
                  <textarea aria-label={`${sectionLabels[section]} ${index + 1}`} value={entry.text} onChange={(event) => updateEntry(section, index, { text: event.target.value })} rows={2} className="rounded border border-gray-200 p-2 text-sm text-gray-800" />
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
          <p className="mt-2 text-sm text-gray-700">{report.narrative.summary}</p>
          <p className="mt-1 text-xs text-gray-500">事项 {report.metrics.visible_work_item_count} 项；实际工时 {report.metrics.work_hours.actual_hours} 小时</p>
        </details>)}
      </div>}
    </section>
  );
}
