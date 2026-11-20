import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { projectsApi, testCasesApi, workItemsApi } from '../../api/client';
import SummaryButton from '../../components/SummaryButton';
import AdoptionFeedbackPrompt from './AdoptionFeedbackPrompt';
import RequirementProvenance, { editedProvenance, type Provenance } from '../../components/RequirementProvenance';

type Draft = { id: string; revision: number; source_revision?: number | null; payload: Record<string, unknown> };
type Suggestion = { value: string | string[] | null; certainty: 'fact' | 'assumption' | 'question'; reason: string; provenance?: Provenance };
type DecompositionItem = {
  id: string;
  title: string;
  type: string;
  description?: string | null;
  story_points?: number | null;
  estimate_basis?: string | null;
  acceptance_criteria: string[];
  depends_on: string[];
  reason?: string | null;
  provenance?: Provenance;
};
type AcceptanceItem = { id: string; text: string };
type TriageRecommendation = { user_id: string; name: string; score: number; reason: string; provenance?: Provenance };
type TriageOptions = {
  components?: Array<{ id: string; name: string }>;
  labels?: Array<{ id: string; name: string }>;
  parents?: Array<{ id: string; title: string; type: string }>;
};
type Props = { workItemId: string; projectId?: string | null; sourceRevision: number; acceptanceItems?: Array<{ id?: string | null; text: string }> | null; onUpdated: (item?: unknown) => void };

/** Frozen change rule (design §4.1): null and "" differ; strings are trimmed and
 * CRLF-normalised; arrays compare item-wise; object arrays compare by canonical
 * JSON. Both sides must judge "changed" the same way. */
function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}`;
  if (value && typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, entry]) => entry !== undefined)
      .sort(([left], [right]) => (left < right ? -1 : left > right ? 1 : 0));
    return `{${entries.map(([key, entry]) => `${JSON.stringify(key)}:${canonicalJson(entry)}`).join(',')}}`;
  }
  return JSON.stringify(value ?? null);
}

function normalizeComparable(value: unknown): unknown {
  if (value === null || value === undefined) return null;
  if (typeof value === 'string') return value.trim().replace(/\r\n/g, '\n');
  if (Array.isArray(value)) {
    const items = value.map(normalizeComparable);
    return items.some((item) => item && typeof item === 'object') ? items.map(canonicalJson) : items;
  }
  return value;
}

export function suggestionChanged(original: unknown, suggested: unknown): boolean {
  return canonicalJson(normalizeComparable(original)) !== canonicalJson(normalizeComparable(suggested));
}

function displayValue(value: unknown): string {
  if (value === null || value === undefined) return '（空）';
  if (Array.isArray(value)) return value.length === 0 ? '（空）' : value.map((entry) => typeof entry === 'string' ? entry : JSON.stringify(entry)).join('\n');
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value) === '' ? '（空）' : String(value);
}

const fieldLabels: Record<string, string> = {
  title: '标题',
  description: '描述',
  acceptance_criteria: '验收标准',
  risk: '风险',
  execution_constraints: '范围与约束',
  clarification_questions: '澄清问题',
};
const typeLabels: Record<string, string> = { fact: '原文事实', assumption: '假设', question: '待确认' };
const itemTypes = ['story', 'task', 'subtask', 'bug', 'requirement', 'change'];
const EMPTY_ACCEPTANCE_ITEMS: Array<{ id?: string | null; text: string }> = [];

function messageFor(error: unknown): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object' && 'message' in detail && typeof detail.message === 'string') return detail.message;
  if ((error as { response?: { status?: number } })?.response?.status === 409) return '事项或草稿版本已更新，请刷新后重新生成。';
  if ((error as { response?: { status?: number } })?.response?.status === 403) return '此 AI 功能已关闭，或当前账号没有权限。';
  return 'AI 操作失败，草稿仍保留，请检查后重试。';
}

export default function RequirementAIPanel({ workItemId, projectId, sourceRevision, acceptanceItems: sourceAcceptanceItemsInput, onUpdated }: Props) {
  const sourceAcceptanceItems = sourceAcceptanceItemsInput ?? EMPTY_ACCEPTANCE_ITEMS;
  const navigate = useNavigate();
  const [enabled, setEnabled] = useState<Record<string, boolean>>({});
  const [featuresLoaded, setFeaturesLoaded] = useState(false);
  const [refinement, setRefinement] = useState<Draft | null>(null);
  const [refinementSuggestions, setRefinementSuggestions] = useState<Record<string, Suggestion>>({});
  const [refinementOriginalValues, setRefinementOriginalValues] = useState<Record<string, unknown>>({});
  const [selectedFields, setSelectedFields] = useState<string[]>([]);
  // F4: the accepted draft id, so the quality prompt can post to its receipt.
  const [feedbackDraftId, setFeedbackDraftId] = useState<string | null>(null);
  const [decomposition, setDecomposition] = useState<Draft | null>(null);
  const [triage, setTriage] = useState<Draft | null>(null);
  const [triageRecommendations, setTriageRecommendations] = useState<TriageRecommendation[]>([]);
  const [triageOwner, setTriageOwner] = useState('');
  const [triageType, setTriageType] = useState('');
  const [triagePriority, setTriagePriority] = useState('');
  const [triageComponent, setTriageComponent] = useState('');
  const [triageLabels, setTriageLabels] = useState<string[]>([]);
  const [triageParent, setTriageParent] = useState('');
  const [triageOptions, setTriageOptions] = useState<TriageOptions>({});
  const [triageFields, setTriageFields] = useState<string[]>([]);
  const [selectedAcceptanceIds, setSelectedAcceptanceIds] = useState<string[]>([]);
  const [decompositionItems, setDecompositionItems] = useState<DecompositionItem[]>([]);
  const [acceptanceItems, setAcceptanceItems] = useState<AcceptanceItem[]>([]);
  const [selectedItems, setSelectedItems] = useState<string[]>([]);
  const [mode, setMode] = useState<'children' | 'acceptance'>('children');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    if (!projectId || typeof projectsApi.aiFeatures !== 'function') {
      setEnabled({});
      setFeaturesLoaded(true);
      return;
    }
    let active = true;
    setFeaturesLoaded(false);
    projectsApi.aiFeatures(projectId).then((response) => {
      if (!active) return;
      const rows = (response.data as { features?: { id: string; enabled: boolean }[] }).features || [];
      setEnabled(Object.fromEntries(rows.map((row) => [row.id, row.enabled])));
      setFeaturesLoaded(true);
    }).catch(() => {
      if (active) {
        setEnabled({});
        setFeaturesLoaded(true);
      }
    });
    return () => { active = false; };
  }, [projectId]);

  useEffect(() => {
    setSelectedAcceptanceIds(sourceAcceptanceItems.flatMap((criterion) => criterion.id ? [criterion.id] : []));
  }, [sourceAcceptanceItems]);

  const run = useCallback(async (operation: () => Promise<void>) => {
    setBusy(true);
    setError('');
    setNotice('');
    try { await operation(); }
    catch (reason) { setError(messageFor(reason)); }
    finally { setBusy(false); }
  }, []);

  const generateRefinement = () => run(async () => {
    const response = await workItemsApi.ai.createRefinementDraft(workItemId);
    const draft = response.data as Draft;
    const suggestions = (draft.payload.suggestions || {}) as Record<string, Suggestion>;
    const originalValues = (draft.payload.original_values || {}) as Record<string, unknown>;
    setRefinement(draft);
    setRefinementSuggestions(suggestions);
    setRefinementOriginalValues(originalValues);
    setFeedbackDraftId(null);
    // Design §4.1: default-check only factual suggestions that actually change a value.
    setSelectedFields(Object.keys(suggestions).filter((field) => suggestions[field].certainty === 'fact'
      && suggestionChanged(originalValues[field], suggestions[field].value)));
  });

  const generateTriage = () => run(async () => {
    const response = await workItemsApi.ai.createTriageDraft(workItemId);
    const draft = response.data as Draft;
    const suggestions = (draft.payload.suggestions || {}) as Record<string, { value?: string | string[] | null }>;
    setTriage(draft);
    setTriageRecommendations(Array.isArray(draft.payload.recommendations) ? draft.payload.recommendations as TriageRecommendation[] : []);
    setTriageOwner(typeof suggestions.owner_id?.value === 'string' ? suggestions.owner_id.value : '');
    setTriageType(typeof suggestions.type?.value === 'string' ? suggestions.type.value : '');
    setTriagePriority(typeof suggestions.priority?.value === 'string' ? suggestions.priority.value : '');
    setTriageComponent(typeof suggestions.component_id?.value === 'string' ? suggestions.component_id.value : '');
    setTriageLabels(Array.isArray(suggestions.label_ids?.value) ? suggestions.label_ids.value : []);
    setTriageParent(typeof suggestions.parent_id?.value === 'string' ? suggestions.parent_id.value : '');
    setTriageOptions((draft.payload.options && typeof draft.payload.options === 'object' ? draft.payload.options : {}) as TriageOptions);
    setTriageFields(Object.entries(suggestions).filter(([, suggestion]) => Array.isArray(suggestion.value) ? suggestion.value.length > 0 : Boolean(suggestion.value)).map(([field]) => field));
  });

  const generateTestDraft = () => run(async () => {
    const response = await testCasesApi.generateDraft({
      work_item_id: workItemId,
      acceptance_item_ids: selectedAcceptanceIds,
      test_type: 'functional',
    });
    navigate(`/test-cases?draft_id=${encodeURIComponent(response.data.id)}`);
  });

  const decideTriage = (decision: 'accept' | 'reject') => run(async () => {
    if (!triage) return;
    let current = triage;
    if (decision === 'accept') {
      // R6-T03: submit only the fields the user actually ticked; a field with no
      // candidates is disabled in the UI and must never be sent (the backend
      // rejects an explicitly-set field that has no allowed candidate).
      const payload: Record<string, unknown> = { expected_revision: triage.revision };
      if (triageFields.includes('owner_id')) payload.owner_id = triageOwner || null;
      if (triageFields.includes('type')) payload.type = triageType;
      if (triageFields.includes('priority')) payload.priority = triagePriority;
      if (triageFields.includes('component_id')) payload.component_id = triageComponent || null;
      if (triageFields.includes('label_ids')) payload.label_ids = triageLabels;
      if (triageFields.includes('parent_id')) payload.parent_id = triageParent || null;
      const reviewed = await workItemsApi.ai.reviewTriageDraft(triage.id, payload);
      current = reviewed.data as Draft;
      setTriage(current);
    }
    const response = await workItemsApi.ai.decideTriageDraft(current.id, {
      decision,
      expected_revision: current.revision,
      selected_fields: decision === 'accept' ? triageFields : [],
      operation_id: crypto.randomUUID(),
    });
    const result = response.data as { work_item?: unknown };
    setTriage(null);
    setNotice(decision === 'accept' ? '已采纳所选分诊字段。' : '已拒绝分诊草稿。');
    if (result.work_item) onUpdated(result.work_item);
  });

  const reviewRefinement = async (draft = refinement) => {
    if (!draft) return draft;
    const response = await workItemsApi.ai.reviewRefinementDraft(draft.id, {
      expected_revision: draft.revision,
      suggestions: refinementSuggestions,
      clarification_questions: Array.isArray(draft.payload.clarification_questions) ? draft.payload.clarification_questions : [],
    });
    const updated = response.data as Draft;
    setRefinement(updated);
    return updated;
  };

  const decideRefinement = (decision: 'accept' | 'reject') => run(async () => {
    let current = refinement;
    if (decision === 'accept') current = await reviewRefinement();
    if (!current) return;
    const response = await workItemsApi.ai.decideRefinementDraft(current.id, {
      decision,
      expected_revision: current.revision,
      selected_fields: decision === 'accept' ? selectedFields : [],
      operation_id: crypto.randomUUID(),
    });
    const result = response.data as { work_item?: unknown };
    setRefinement(null);
    setNotice(decision === 'accept' ? '已采纳所选字段。' : '已拒绝此草稿。');
    // F4: offer one lightweight quality signal on the receipt just written.
    if (decision === 'accept') setFeedbackDraftId(current.id);
    if (result.work_item) onUpdated(result.work_item);
  });

  const generateDecomposition = () => run(async () => {
    const response = await workItemsApi.ai.createDecompositionDraft(workItemId, { mode });
    const draft = response.data as Draft;
    setDecomposition(draft);
    const candidates = Array.isArray(draft.payload.items) ? draft.payload.items : [];
    if (mode === 'children') {
      const rows = candidates as DecompositionItem[];
      setDecompositionItems(rows);
      setSelectedItems(rows.map((row) => row.id));
    } else {
      const rows = candidates as AcceptanceItem[];
      setAcceptanceItems(rows);
      setSelectedItems(rows.map((row) => row.id));
    }
  });

  const decideDecomposition = (decision: 'accept' | 'reject') => run(async () => {
    if (!decomposition) return;
    let current = decomposition;
    if (decision === 'accept') {
      const response = mode === 'children'
        ? await workItemsApi.ai.reviewDecompositionDraft(decomposition.id, {
          expected_revision: decomposition.revision,
          items: decompositionItems,
        })
        : await workItemsApi.ai.reviewAcceptanceDraft(decomposition.id, {
          expected_revision: decomposition.revision,
          items: acceptanceItems,
        });
      current = response.data as Draft;
      setDecomposition(current);
    }
    const response = await workItemsApi.ai.decideDecompositionDraft(current.id, {
      decision,
      expected_revision: current.revision,
      selected_fields: decision === 'accept' ? selectedItems : [],
      operation_id: crypto.randomUUID(),
    });
    const result = response.data as { work_items?: unknown[] };
    setDecomposition(null);
    setNotice(decision === 'accept' ? (mode === 'children' ? `已创建 ${result.work_items?.length || 0} 个子项。` : '已更新验收清单。') : '已拒绝此草稿。');
    if (mode === 'acceptance') onUpdated(result.work_items?.[0]);
    else onUpdated();
  });

  // Design §4.1: source drift blocks adoption; the page already carries the
  // live revision, so no extra request is needed.
  const refinementStale = Boolean(refinement) && refinement?.source_revision != null && refinement.source_revision !== sourceRevision;

  const submitRefinementFeedback = async (draftId: string, value: { usefulness: 'useful' | 'not_useful'; reason: string | null }) => {
    await workItemsApi.draftAdoptionFeedback(draftId, value);
    setFeedbackDraftId(null);
    setNotice('已记录本次采纳的质量反馈。');
  };

  const updateSuggestion = (field: string, patch: Partial<Suggestion>) => {
    setRefinementSuggestions((current) => ({
      ...current,
      [field]: { ...current[field], ...patch, provenance: editedProvenance(current[field].provenance) },
    }));
  };

  const updateChild = (id: string, patch: Partial<DecompositionItem>) => {
    setDecompositionItems((current) => current.map((item) => item.id === id ? { ...item, ...patch, provenance: editedProvenance(item.provenance) } : item));
  };

  const updateAcceptance = (id: string, text: string) => {
    setAcceptanceItems((current) => current.map((item) => item.id === id ? { ...item, text } : item));
  };

  const anyDraftFeatureEnabled = enabled['requirement.refine'] || enabled['requirement.decompose'] || enabled['work_item.triage'] || enabled['test.draft'];
  // R6-T03: a field is only adoptable when the draft actually carries a
  // candidate for it; otherwise its checkbox stays disabled and is never sent.
  const triageCandidate: Record<string, boolean> = {
    owner_id: triageRecommendations.length > 0,
    type: Boolean(triageType),
    priority: Boolean(triagePriority),
    component_id: (triageOptions.components ?? []).length > 0,
    label_ids: (triageOptions.labels ?? []).length > 0,
    parent_id: (triageOptions.parents ?? []).length > 0,
  };
  return (
    <section className="rounded-lg border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-800" data-testid="detail-ai-placeholder">
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">AI 事项草稿</h3>
        {enabled['report.summary'] && <SummaryButton workItemId={workItemId} projectId={projectId || undefined} sourceRevision={sourceRevision} />}
      </div>
      <p className="mt-1 text-xs text-gray-500">结果会先保存为草稿；你选择并确认后，系统才会更新事项。</p>
      {error && <p role="alert" className="mt-3 rounded border border-red-200 bg-red-50 p-2 text-sm text-red-700">{error}</p>}
      {notice && <p role="status" className="mt-3 rounded border border-green-200 bg-green-50 p-2 text-sm text-green-700">{notice}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        {enabled['requirement.refine'] && <button type="button" disabled={busy} onClick={() => void generateRefinement()} className="rounded bg-indigo-600 px-3 py-1.5 text-sm text-white disabled:opacity-50">完善需求</button>}
        {enabled['work_item.triage'] && <button type="button" disabled={busy} onClick={() => void generateTriage()} className="rounded border border-indigo-300 px-3 py-1.5 text-sm text-indigo-700 disabled:opacity-50">生成分诊建议</button>}
        {enabled['test.draft'] && <button type="button" disabled={busy || selectedAcceptanceIds.length === 0} onClick={() => void generateTestDraft()} className="rounded border border-indigo-300 px-3 py-1.5 text-sm text-indigo-700 disabled:opacity-50">生成测试用例草稿</button>}
        {enabled['requirement.decompose'] && <>
          <select aria-label="AI 草稿类型" disabled={Boolean(decomposition)} value={mode} onChange={(event) => setMode(event.target.value as 'children' | 'acceptance')} className="rounded border border-gray-300 px-2 py-1 text-sm disabled:opacity-50 dark:bg-gray-700"><option value="children">拆分子项</option><option value="acceptance">验收标准</option></select>
          <button type="button" disabled={busy} onClick={() => void generateDecomposition()} className="rounded border border-indigo-300 px-3 py-1.5 text-sm text-indigo-700 disabled:opacity-50">生成草稿</button>
        </>}
        {!featuresLoaded && <span className="text-sm text-gray-500">正在读取项目 AI 功能…</span>}
        {featuresLoaded && !anyDraftFeatureEnabled && <span className="text-sm text-gray-500">项目已关闭 AI 草稿功能，或你没有使用权限。</span>}
      </div>

      {enabled['test.draft'] && <fieldset className="mt-3 rounded border border-gray-200 p-3">
        <legend className="px-1 text-xs font-medium text-gray-600">测试草稿覆盖项</legend>
        {sourceAcceptanceItems.filter((criterion): criterion is { id: string; text: string } => Boolean(criterion.id)).length === 0
          ? <p className="text-xs text-gray-500">此事项还没有带 ID 的结构化验收项。</p>
          : sourceAcceptanceItems.filter((criterion): criterion is { id: string; text: string } => Boolean(criterion.id)).map((criterion) => <label key={criterion.id} className="flex items-start gap-2 py-1 text-xs text-gray-700">
            <input type="checkbox" checked={selectedAcceptanceIds.includes(criterion.id)} onChange={(event) => setSelectedAcceptanceIds((current) => event.target.checked ? [...current, criterion.id] : current.filter((id) => id !== criterion.id))} aria-label={`纳入验收项 ${criterion.text}`} />
            <span>{criterion.text}</span>
          </label>)}
      </fieldset>}

      {triage && <div className="mt-4 space-y-3 rounded border border-gray-200 p-3" aria-label="事项分诊草稿">
        <h4 className="text-sm font-medium">分诊建议 · 来源 revision {triage.source_revision ?? '未知'}</h4>
        <label className="flex items-center gap-2 text-sm font-medium"><input aria-label="采纳责任人" type="checkbox" disabled={!triageCandidate.owner_id} checked={triageFields.includes('owner_id')} onChange={(event) => setTriageFields((current) => event.target.checked ? [...current, 'owner_id'] : current.filter((field) => field !== 'owner_id'))} />责任人</label>
        <select aria-label="分诊建议责任人" disabled={!triageCandidate.owner_id} value={triageOwner} onChange={(event) => setTriageOwner(event.target.value)} className="w-full rounded border border-gray-300 px-2 py-1 text-sm disabled:opacity-50 dark:bg-gray-700">
          <option value="">未分配</option>
          {triageRecommendations.map((candidate) => <option key={candidate.user_id} value={candidate.user_id}>{candidate.name} · {Math.round(candidate.score)} 分</option>)}
        </select>
        {triageRecommendations.filter((candidate) => candidate.user_id === triageOwner && candidate.reason).map((candidate) => <p key={candidate.user_id} className="text-xs text-gray-500">匹配理由：{candidate.reason}</p>)}
        <label className="flex items-center gap-2 text-sm font-medium"><input aria-label="采纳事项类型" type="checkbox" disabled={!triageCandidate.type} checked={triageFields.includes('type')} onChange={(event) => setTriageFields((current) => event.target.checked ? [...current, 'type'] : current.filter((field) => field !== 'type'))} />事项类型</label>
        <select aria-label="分诊建议事项类型" disabled={!triageCandidate.type} value={triageType} onChange={(event) => setTriageType(event.target.value)} className="w-full rounded border border-gray-300 px-2 py-1 text-sm disabled:opacity-50 dark:bg-gray-700"><option value="">不变</option>{itemTypes.concat(['epic', 'idea', 'decision_follow_up', 'technical_debt']).filter((value, index, all) => all.indexOf(value) === index).map((value) => <option key={value} value={value}>{value}</option>)}</select>
        {(triage.payload.suggestions as Record<string, { reason?: string }> | undefined)?.type?.reason && <p className="text-xs text-gray-500">类型理由：{(triage.payload.suggestions as Record<string, { reason?: string }>).type.reason}</p>}
        <label className="flex items-center gap-2 text-sm font-medium"><input aria-label="采纳优先级" type="checkbox" disabled={!triageCandidate.priority} checked={triageFields.includes('priority')} onChange={(event) => setTriageFields((current) => event.target.checked ? [...current, 'priority'] : current.filter((field) => field !== 'priority'))} />优先级</label>
        <select aria-label="分诊建议优先级" disabled={!triageCandidate.priority} value={triagePriority} onChange={(event) => setTriagePriority(event.target.value)} className="w-full rounded border border-gray-300 px-2 py-1 text-sm disabled:opacity-50 dark:bg-gray-700"><option value="">不变</option>{['critical', 'high', 'medium', 'low'].map((value) => <option key={value} value={value}>{value}</option>)}</select>
        {(triage.payload.suggestions as Record<string, { reason?: string }> | undefined)?.priority?.reason && <p className="text-xs text-gray-500">优先级理由：{(triage.payload.suggestions as Record<string, { reason?: string }>).priority.reason}</p>}
        <label className="flex items-center gap-2 text-sm font-medium"><input aria-label="采纳组件" type="checkbox" disabled={!triageCandidate.component_id} checked={triageFields.includes('component_id')} onChange={(event) => setTriageFields((current) => event.target.checked ? [...current, 'component_id'] : current.filter((field) => field !== 'component_id'))} />组件</label>
        <select aria-label="分诊建议组件" disabled={!triageCandidate.component_id} value={triageComponent} onChange={(event) => setTriageComponent(event.target.value)} className="w-full rounded border border-gray-300 px-2 py-1 text-sm disabled:opacity-50 dark:bg-gray-700"><option value="">不变</option>{(triageOptions.components ?? []).map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}</select>
        {(triage.payload.suggestions as Record<string, { reason?: string }> | undefined)?.component_id?.reason && <p className="text-xs text-gray-500">组件理由：{(triage.payload.suggestions as Record<string, { reason?: string }>).component_id.reason}</p>}
        <label className="flex items-center gap-2 text-sm font-medium"><input aria-label="采纳标签" type="checkbox" disabled={!triageCandidate.label_ids} checked={triageFields.includes('label_ids')} onChange={(event) => setTriageFields((current) => event.target.checked ? [...current, 'label_ids'] : current.filter((field) => field !== 'label_ids'))} />标签</label>
        <div aria-label="分诊建议标签" className="flex flex-wrap gap-2">{(triageOptions.labels ?? []).map((option) => <label key={option.id} className="flex items-center gap-1 text-xs text-gray-600"><input type="checkbox" aria-label={`标签 ${option.name}`} checked={triageLabels.includes(option.id)} onChange={(event) => setTriageLabels((current) => event.target.checked ? [...current, option.id] : current.filter((id) => id !== option.id))} />{option.name}</label>)}</div>
        {(triage.payload.suggestions as Record<string, { reason?: string }> | undefined)?.label_ids?.reason && <p className="text-xs text-gray-500">标签理由：{(triage.payload.suggestions as Record<string, { reason?: string }>).label_ids.reason}</p>}
        <label className="flex items-center gap-2 text-sm font-medium"><input aria-label="采纳父级史诗" type="checkbox" disabled={!triageCandidate.parent_id} checked={triageFields.includes('parent_id')} onChange={(event) => setTriageFields((current) => event.target.checked ? [...current, 'parent_id'] : current.filter((field) => field !== 'parent_id'))} />父级史诗</label>
        <select aria-label="分诊建议父级" disabled={!triageCandidate.parent_id} value={triageParent} onChange={(event) => setTriageParent(event.target.value)} className="w-full rounded border border-gray-300 px-2 py-1 text-sm disabled:opacity-50 dark:bg-gray-700"><option value="">不变</option>{(triageOptions.parents ?? []).map((option) => <option key={option.id} value={option.id}>{option.title} · {option.type}</option>)}</select>
        {(triage.payload.suggestions as Record<string, { reason?: string }> | undefined)?.parent_id?.reason && <p className="text-xs text-gray-500">父级理由：{(triage.payload.suggestions as Record<string, { reason?: string }>).parent_id.reason}</p>}
        <div className="flex gap-2"><button type="button" disabled={busy || triageFields.length === 0} onClick={() => void decideTriage('accept')} className="rounded bg-green-700 px-3 py-1.5 text-sm text-white disabled:opacity-50">采纳分诊建议</button><button type="button" disabled={busy} onClick={() => void decideTriage('reject')} className="rounded border border-gray-300 px-3 py-1.5 text-sm">拒绝</button></div>
      </div>}

      {refinement && <div className="mt-4 space-y-3 rounded border border-gray-200 p-3" aria-label="需求完善草稿">
        <h4 className="text-sm font-medium">字段建议 · 来源 revision {refinement.source_revision ?? '未知'}</h4>
        {refinementStale && <p role="alert" className="rounded border border-amber-200 bg-amber-50 p-2 text-sm text-amber-800">事项已更新到 revision {sourceRevision}，此草稿基于旧版本，已过期，不能采纳。请重新生成草稿。</p>}
        {Object.entries(refinementSuggestions).map(([field, suggestion]) => {
          const value = suggestion.value;
          const editable = Array.isArray(value) ? value.join('\n') : value || '';
          const original = refinementOriginalValues[field];
          const changed = suggestionChanged(original, value);
          return <article key={field} className="border-t border-gray-100 pt-3">
            <label className="flex items-center gap-2 text-sm font-medium"><input aria-label={`采纳${fieldLabels[field] || field}`} type="checkbox" disabled={suggestion.certainty === 'question' && field !== 'clarification_questions'} checked={selectedFields.includes(field)} onChange={(event) => setSelectedFields((current) => event.target.checked ? [...current, field] : current.filter((entry) => entry !== field))} />{fieldLabels[field] || field}<span className="text-xs text-gray-500">{typeLabels[suggestion.certainty] || suggestion.certainty}</span><span data-testid={`field-change-${field}`} className={`rounded px-1.5 py-0.5 text-xs ${changed ? 'bg-indigo-50 text-indigo-700' : 'bg-gray-100 text-gray-500'}`}>{changed ? '有变化' : '无变化'}</span></label>
            <div className="mt-2 grid gap-2 md:grid-cols-2">
              <div>
                <p className="text-xs text-gray-500">当前值</p>
                <p data-testid={`field-current-${field}`} className="mt-1 whitespace-pre-wrap rounded border border-gray-100 bg-gray-50 px-2 py-1 text-sm text-gray-700 dark:bg-gray-900/40">{displayValue(original)}</p>
              </div>
              <div>
                <p className="text-xs text-gray-500">建议值（可编辑）</p>
                <textarea aria-label={`${fieldLabels[field] || field}建议内容`} value={editable} onChange={(event) => updateSuggestion(field, { value: Array.isArray(value) ? event.target.value.split('\n').filter(Boolean) : event.target.value })} rows={field === 'description' ? 3 : 2} className="mt-1 w-full rounded border border-gray-300 px-2 py-1 text-sm dark:bg-gray-700" />
              </div>
            </div>
            <RequirementProvenance value={suggestion.provenance} />
            {suggestion.reason && <p className="mt-1 text-xs text-gray-500">理由：{suggestion.reason}</p>}
          </article>;
        })}
        {Array.isArray(refinement.payload.clarification_questions) && refinement.payload.clarification_questions.length > 0 && <p className="text-sm text-amber-700">待澄清：{refinement.payload.clarification_questions.map(String).join('；')}</p>}
        <div className="flex gap-2"><button type="button" disabled={busy || selectedFields.length === 0 || refinementStale} onClick={() => void decideRefinement('accept')} className="rounded bg-green-700 px-3 py-1.5 text-sm text-white disabled:opacity-50">采纳所选字段</button><button type="button" disabled={busy} onClick={() => void decideRefinement('reject')} className="rounded border border-gray-300 px-3 py-1.5 text-sm">拒绝</button></div>
      </div>}

      {feedbackDraftId && <div className="mt-4">
        <AdoptionFeedbackPrompt onSubmit={(value) => submitRefinementFeedback(feedbackDraftId, value)} />
      </div>}

      {decomposition && mode === 'children' && <div className="mt-4 space-y-3 rounded border border-gray-200 p-3" aria-label="子项拆分草稿">
        <h4 className="text-sm font-medium">子项草稿 · 依赖必须一并选择</h4>
        {decompositionItems.map((child, index) => <article key={child.id} className="border-t border-gray-100 pt-3">
          <label className="flex items-center gap-2 text-sm"><input aria-label={`选择子项 ${index + 1}`} type="checkbox" checked={selectedItems.includes(child.id)} onChange={(event) => setSelectedItems((current) => event.target.checked ? [...current, child.id] : current.filter((id) => id !== child.id))} />创建子项</label>
          <input aria-label={`子项 ${index + 1} 标题`} value={child.title} onChange={(event) => updateChild(child.id, { title: event.target.value })} className="mt-2 w-full rounded border border-gray-300 px-2 py-1 text-sm" />
          <div className="mt-2 grid grid-cols-2 gap-2 text-xs text-gray-500"><label>子项类型<select aria-label={`子项 ${index + 1} 类型`} value={child.type} onChange={(event) => updateChild(child.id, { type: event.target.value })} className="mt-1 w-full rounded border border-gray-300 p-1 text-sm text-gray-800 dark:bg-gray-700">{itemTypes.map((itemType) => <option key={itemType} value={itemType}>{itemType}</option>)}</select></label><label>故事点（未知留空）<input aria-label={`子项 ${index + 1} 故事点`} type="number" min="0" step="0.5" value={child.story_points ?? ''} onChange={(event) => updateChild(child.id, { story_points: event.target.value ? Number(event.target.value) : null })} className="mt-1 w-full rounded border border-gray-300 p-1 text-sm text-gray-800" /></label></div>
          <textarea aria-label={`子项 ${index + 1} 验收标准`} value={child.acceptance_criteria.join('\n')} onChange={(event) => updateChild(child.id, { acceptance_criteria: event.target.value.split('\n').filter(Boolean) })} className="mt-2 w-full rounded border border-gray-300 p-1 text-sm" />
          <RequirementProvenance value={child.provenance} />
          {child.estimate_basis && <p className="mt-1 text-xs text-gray-500">估算依据：{child.estimate_basis}</p>}
          {child.reason && <p className="mt-1 text-xs text-gray-500">理由：{child.reason}</p>}
          {child.depends_on.length > 0 && <p className="mt-1 text-xs text-amber-700">依赖草稿：{child.depends_on.join('、')}</p>}
        </article>)}
        <div className="flex gap-2"><button type="button" disabled={busy || selectedItems.length === 0} onClick={() => void decideDecomposition('accept')} className="rounded bg-green-700 px-3 py-1.5 text-sm text-white disabled:opacity-50">创建所选子项</button><button type="button" disabled={busy} onClick={() => void decideDecomposition('reject')} className="rounded border border-gray-300 px-3 py-1.5 text-sm">拒绝</button></div>
      </div>}

      {decomposition && mode === 'acceptance' && <div className="mt-4 space-y-3 rounded border border-gray-200 p-3" aria-label="验收标准草稿">
        <h4 className="text-sm font-medium">验收清单草稿</h4>
        {acceptanceItems.map((criterion, index) => <label key={criterion.id} className="flex items-start gap-2 border-t border-gray-100 pt-2 text-sm"><input aria-label={`选择验收标准 ${index + 1}`} type="checkbox" checked={selectedItems.includes(criterion.id)} onChange={(event) => setSelectedItems((current) => event.target.checked ? [...current, criterion.id] : current.filter((id) => id !== criterion.id))} /><textarea aria-label={`验收标准 ${index + 1} 内容`} value={criterion.text} onChange={(event) => updateAcceptance(criterion.id, event.target.value)} rows={2} className="w-full rounded border border-gray-300 px-2 py-1 dark:bg-gray-700" /></label>)}
        <div className="flex gap-2"><button type="button" disabled={busy || selectedItems.length === 0} onClick={() => void decideDecomposition('accept')} className="rounded bg-green-700 px-3 py-1.5 text-sm text-white disabled:opacity-50">采纳所选标准</button><button type="button" disabled={busy} onClick={() => void decideDecomposition('reject')} className="rounded border border-gray-300 px-3 py-1.5 text-sm">拒绝</button></div>
      </div>}
    </section>
  );
}
