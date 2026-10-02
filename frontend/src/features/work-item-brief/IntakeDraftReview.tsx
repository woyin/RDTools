/** Human review surface for a persisted PO intake draft (I04). */

import { useState } from 'react';
import { Plus, Save, Trash2 } from 'lucide-react';
import RequirementProvenance, { editedProvenance, type Provenance } from '../../components/RequirementProvenance';

type ClarificationQuestion = {
  id: string;
  question: string;
  answer: string | null;
  required: boolean;
};

type SpecProposal = {
  rule_id?: string | null;
  given_clause: string;
  when_clause: string;
  then_clause: string;
  assertion_type: string;
  assertion_payload?: Record<string, unknown> | null;
  verification_method: string;
  auto_verifiable: boolean;
  origin: string;
};

export type IntakeDraft = {
  id: string;
  kind: string;
  status: string;
  revision: number;
  source_ref?: string | null;
  source_revision?: number | null;
  source_hash?: string | null;
  generation_mode?: string | null;
  generation_model?: string | null;
  prompt_version?: string;
  payload: {
    provenance?: Provenance;
    title?: string;
    description?: string | null;
    type?: string;
    priority?: string;
    acceptance_criteria?: string | null;
    intent_summary?: string;
    raw_text?: string;
    source?: { type?: string; url?: string | null; reference?: string | null };
    degraded?: boolean;
    po_mode?: string;
    reviewed_revision?: number | null;
    clarification_questions?: ClarificationQuestion[];
    scope?: string[];
    non_goals?: string[];
    edge_cases?: string[];
    executable_specs?: SpecProposal[];
  };
};

export type ReviewSnapshot = {
  expected_revision: number;
  title: string;
  description: string | null;
  type: string;
  priority: string;
  intent_summary: string;
  acceptance_criteria: string | null;
  clarification_questions: ClarificationQuestion[];
  scope: string[];
  non_goals: string[];
  edge_cases: string[];
  executable_specs: Array<Omit<SpecProposal, 'origin'>>;
};

type DraftForm = Omit<ReviewSnapshot, 'expected_revision' | 'scope' | 'non_goals' | 'edge_cases' | 'executable_specs'> & {
  scopeText: string;
  nonGoalsText: string;
  edgeCasesText: string;
  executable_specs: SpecProposal[];
};

type Props = {
  draft: IntakeDraft;
  onSave: (snapshot: ReviewSnapshot) => Promise<IntakeDraft>;
  onRebase: () => Promise<IntakeDraft>;
  onAdopt: (expectedRevision: number) => Promise<void>;
};

const text = (value: unknown, fallback = ''): string =>
  typeof value === 'string' ? value : fallback;
const lines = (value: string): string[] =>
  value.split('\n').map((line) => line.trim()).filter(Boolean);
const idFor = (prefix: string): string =>
  `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;

function formFromDraft(draft: IntakeDraft): DraftForm {
  const payload = draft.payload;
  return {
    title: text(payload.title),
    description: text(payload.description),
    type: text(payload.type, 'task'),
    priority: text(payload.priority, 'medium'),
    intent_summary: text(payload.intent_summary, text(payload.description)),
    acceptance_criteria: text(payload.acceptance_criteria),
    clarification_questions: (payload.clarification_questions ?? []).map((item) => ({
      ...item,
      answer: item.answer ?? '',
      required: item.required !== false,
    })),
    scopeText: (payload.scope ?? []).join('\n'),
    nonGoalsText: (payload.non_goals ?? []).join('\n'),
    edgeCasesText: (payload.edge_cases ?? []).join('\n'),
    executable_specs: (payload.executable_specs ?? []).map((rule) => ({
      ...rule,
      given_clause: rule.given_clause ?? '',
      when_clause: rule.when_clause ?? '',
      then_clause: rule.then_clause ?? '',
      assertion_type: rule.assertion_type || 'manual_observation',
      assertion_payload: rule.assertion_payload ?? null,
      verification_method: 'manual',
      auto_verifiable: false,
      origin: rule.origin || 'heuristic',
    })),
  };
}

function toSnapshot(form: DraftForm, revision: number): ReviewSnapshot {
  return {
    expected_revision: revision,
    title: form.title,
    description: form.description || null,
    type: form.type,
    priority: form.priority,
    intent_summary: form.intent_summary,
    acceptance_criteria: form.acceptance_criteria || null,
    clarification_questions: form.clarification_questions.map((item) => ({
      ...item,
      answer: item.answer?.trim() || null,
    })),
    scope: lines(form.scopeText),
    non_goals: lines(form.nonGoalsText),
    edge_cases: lines(form.edgeCasesText),
    // `origin` is server-owned provenance. The backend restores it from the
    // existing draft by rule_id and rejects it in the human review request.
    executable_specs: form.executable_specs.map((rule) => ({
      rule_id: rule.rule_id,
      given_clause: rule.given_clause,
      when_clause: rule.when_clause,
      then_clause: rule.then_clause,
      assertion_type: rule.assertion_type,
      assertion_payload: rule.assertion_payload,
      verification_method: 'manual',
      auto_verifiable: false,
    })),
  };
}

export function IntakeDraftReview({ draft, onSave, onRebase, onAdopt }: Props) {
  const [form, setForm] = useState(() => formFromDraft(draft));
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [adopting, setAdopting] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [rebased, setRebased] = useState(false);
  const [error, setError] = useState('');
  const unresolved = form.clarification_questions.filter(
    (question) => question.required && !question.answer?.trim(),
  );
  const isCurrentReview = draft.payload.reviewed_revision === draft.revision && !dirty;
  const degraded = Boolean(draft.payload.degraded)
    || draft.payload.po_mode === 'heuristic'
    || draft.generation_mode === 'heuristic';
  const source = draft.payload.source;
  const sourceLabel = source?.url || source?.reference || source?.type
    || (draft.source_ref?.startsWith('work_item:')
      ? `事项 ${draft.source_ref.slice('work_item:'.length)}`
      : '手动输入');

  const change = (update: Partial<DraftForm>) => {
    setForm((current) => ({ ...current, ...update }));
    setDirty(true);
    setConflict(false);
    setRebased(false);
    setError('');
  };

  const save = async () => {
    setSaving(true);
    setError('');
    try {
      const updated = await onSave(toSnapshot(form, draft.revision));
      setForm(formFromDraft(updated));
      setDirty(false);
      setConflict(false);
      setRebased(false);
    } catch (caught) {
      const status = (caught as { response?: { status?: number } }).response?.status;
      setConflict(status === 409);
      setError(status === 409
        ? '草稿已被其他人更新。本地编辑仍保留，可先获取最新 revision，再明确保存当前内容。'
        : '审阅版本保存失败，本地编辑仍保留。');
    } finally {
      setSaving(false);
    }
  };

  const rebase = async () => {
    setError('');
    try {
      await onRebase();
      setConflict(false);
      setRebased(true);
      setError('最新 revision 已读取；本地编辑已保留，请保存后再采纳。');
    } catch {
      setError('无法读取最新 revision，本地编辑仍保留。');
    }
  };

  const adopt = async () => {
    setAdopting(true);
    setError('');
    try {
      await onAdopt(draft.revision);
    } catch (caught) {
      const status = (caught as { response?: { status?: number } }).response?.status;
      setError(status === 409
        ? '采纳冲突：来源事项或草稿版本已更新；草稿仍保留，请重新审阅后再试。'
        : '采纳失败，审阅草稿仍保留。');
    } finally {
      setAdopting(false);
    }
  };

  return (
    <section className="space-y-4 rounded-lg border border-indigo-200 bg-white p-4 shadow-sm dark:border-indigo-800 dark:bg-gray-800" data-testid="intake-draft-review">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-gray-900 dark:text-gray-100">PO 澄清与事项审阅</h2>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
            来源：{sourceLabel} · revision <span data-testid="intake-draft-revision">v{draft.revision}</span>
            {draft.source_revision != null && ` · 来源 revision v${draft.source_revision}`}
            {draft.source_hash && ` · 摘要 ${draft.source_hash.slice(0, 12)}`}
          </p>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
            {draft.generation_model ? `模型 ${draft.generation_model}` : '本地规则整理'}
            {draft.prompt_version ? ` · ${draft.prompt_version}` : ''}
          </p>
        </div>
        <div className="flex gap-2">
          {degraded && <span data-testid="intake-draft-origin" className="rounded bg-amber-100 px-2 py-1 text-xs text-amber-800">启发式 / 降级</span>}
          {!degraded && <span data-testid="intake-draft-origin" className="rounded bg-indigo-100 px-2 py-1 text-xs text-indigo-800">PO 模型建议，待人工确认</span>}
        </div>
      </header>

      {draft.payload.raw_text && (
        <details className="rounded bg-gray-50 px-3 py-2 text-sm dark:bg-gray-900/50">
          <summary className="cursor-pointer font-medium text-gray-700 dark:text-gray-200">查看原始输入</summary>
          <p className="mt-2 whitespace-pre-wrap text-gray-600 dark:text-gray-300">{draft.payload.raw_text}</p>
        </details>
      )}

      <div className="grid gap-3 md:grid-cols-2">
        <label className="text-xs font-medium text-gray-600 dark:text-gray-300">
          事项标题
          <input aria-label="事项标题" value={form.title} onChange={(e) => change({ title: e.target.value })} className="mt-1 w-full rounded border border-gray-300 px-2 py-2 text-sm" />
        </label>
        <div className="grid grid-cols-2 gap-2">
          <label className="text-xs font-medium text-gray-600 dark:text-gray-300">
            类型
            <select aria-label="事项类型" value={form.type} onChange={(e) => change({ type: e.target.value })} className="mt-1 w-full rounded border border-gray-300 px-2 py-2 text-sm">
              <option value="epic">Epic</option><option value="story">故事</option><option value="subtask">子任务</option><option value="requirement">需求</option><option value="bug">Bug</option><option value="change">变更</option><option value="task">任务</option><option value="idea">想法</option><option value="decision_follow_up">决策跟进</option><option value="technical_debt">技术债</option>
            </select>
          </label>
          <label className="text-xs font-medium text-gray-600 dark:text-gray-300">
            优先级
            <select aria-label="优先级" value={form.priority} onChange={(e) => change({ priority: e.target.value })} className="mt-1 w-full rounded border border-gray-300 px-2 py-2 text-sm">
              <option value="critical">P0</option><option value="high">P1</option><option value="medium">P2</option><option value="low">P3</option>
            </select>
          </label>
        </div>
        <label className="text-xs font-medium text-gray-600 dark:text-gray-300 md:col-span-2">
          描述
          <textarea value={form.description ?? ''} onChange={(e) => change({ description: e.target.value })} rows={2} className="mt-1 w-full rounded border border-gray-300 px-2 py-2 text-sm" />
        </label>
        <label className="text-xs font-medium text-gray-600 dark:text-gray-300 md:col-span-2">
          意图摘要
          <textarea value={form.intent_summary} onChange={(e) => change({ intent_summary: e.target.value })} rows={2} className="mt-1 w-full rounded border border-gray-300 px-2 py-2 text-sm" />
        </label>
        <label className="text-xs font-medium text-gray-600 dark:text-gray-300 md:col-span-2">
          验收摘要
          <textarea value={form.acceptance_criteria ?? ''} onChange={(e) => change({ acceptance_criteria: e.target.value })} rows={2} className="mt-1 w-full rounded border border-gray-300 px-2 py-2 text-sm" />
        </label>
      </div>

      <div className="space-y-2 rounded-lg border border-gray-200 p-3 dark:border-gray-700">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-200">澄清问题</h3>
          <button type="button" onClick={() => change({
            clarification_questions: [...form.clarification_questions, {
              id: idFor('question'), question: '', answer: '', required: true,
            }],
          })} className="inline-flex items-center gap-1 text-xs text-indigo-600"><Plus size={14} />添加问题</button>
        </div>
        {form.clarification_questions.map((question, index) => (
          <div key={question.id} className="grid gap-2 rounded bg-gray-50 p-2 dark:bg-gray-900/50 md:grid-cols-[1fr_1fr_auto]">
            <label className="text-xs text-gray-600 dark:text-gray-300">
              问题
              <input aria-label={`澄清问题 ${index + 1}`} value={question.question} onChange={(e) => change({ clarification_questions: form.clarification_questions.map((item, i) => i === index ? { ...item, question: e.target.value } : item) })} className="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
            </label>
            <label className="text-xs text-gray-600 dark:text-gray-300">
              回答：{question.question || `澄清问题 ${index + 1}`}
              <input aria-label={`回答：${question.question || `澄清问题 ${index + 1}`}`} value={question.answer ?? ''} onChange={(e) => change({ clarification_questions: form.clarification_questions.map((item, i) => i === index ? { ...item, answer: e.target.value } : item) })} className="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
            </label>
            <div className="flex items-center gap-2">
              <label className="flex items-center gap-1 text-xs text-gray-600"><input type="checkbox" checked={question.required} onChange={(e) => change({ clarification_questions: form.clarification_questions.map((item, i) => i === index ? { ...item, required: e.target.checked } : item) })} />必答</label>
              <button type="button" aria-label={`删除澄清问题 ${index + 1}`} onClick={() => change({ clarification_questions: form.clarification_questions.filter((_, i) => i !== index) })} className="text-gray-400 hover:text-red-500"><Trash2 size={15} /></button>
            </div>
          </div>
        ))}
        {unresolved.length > 0 && (
          <div role="alert" data-testid="intake-clarification-blockers" className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
            委托执行会被阻止，先回答必答问题：{unresolved.map((item) => item.question || '请补全问题').join('；')}
          </div>
        )}
      </div>

      <div className="grid gap-3 md:grid-cols-3">
        <label className="text-xs font-medium text-gray-600 dark:text-gray-300">范围<textarea value={form.scopeText} onChange={(e) => change({ scopeText: e.target.value })} rows={3} className="mt-1 w-full rounded border border-gray-300 px-2 py-2 text-sm" placeholder="每行一项" /></label>
        <label className="text-xs font-medium text-gray-600 dark:text-gray-300">非目标<textarea value={form.nonGoalsText} onChange={(e) => change({ nonGoalsText: e.target.value })} rows={3} className="mt-1 w-full rounded border border-gray-300 px-2 py-2 text-sm" placeholder="每行一项" /></label>
        <label className="text-xs font-medium text-gray-600 dark:text-gray-300">边缘情况<textarea value={form.edgeCasesText} onChange={(e) => change({ edgeCasesText: e.target.value })} rows={3} className="mt-1 w-full rounded border border-gray-300 px-2 py-2 text-sm" placeholder="每行一项" /></label>
      </div>

      <section className="space-y-2 rounded-lg border border-gray-200 p-3 dark:border-gray-700">
        <div className="flex items-center justify-between">
          <div><h3 className="text-sm font-semibold text-gray-800 dark:text-gray-200">验收规则提案</h3><p className="text-xs text-gray-500">所有提案保持人工验证；需要评审后才会写入事项。</p></div>
          <button type="button" onClick={() => change({ executable_specs: [...form.executable_specs, {
            given_clause: '', when_clause: '', then_clause: '', assertion_type: 'manual_observation',
            assertion_payload: null, verification_method: 'manual', auto_verifiable: false, origin: 'human',
          }] })} className="inline-flex items-center gap-1 text-xs text-indigo-600"><Plus size={14} />添加规则</button>
        </div>
        {form.executable_specs.map((rule, index) => (
          <div key={rule.rule_id ?? `new-rule-${index}`} className="space-y-2 rounded bg-gray-50 p-3 dark:bg-gray-900/50">
            <div className="flex items-center justify-between text-xs text-gray-500">
              <span>规则 {index + 1} · {rule.origin === 'human' ? '人工编辑' : rule.origin === 'llm' ? 'PO 模型建议' : '启发式建议'} · 人工验证</span>
              <button type="button" aria-label={`删除规则 ${index + 1}`} onClick={() => change({ executable_specs: form.executable_specs.filter((_, i) => i !== index) })} className="text-gray-400 hover:text-red-500"><Trash2 size={15} /></button>
            </div>
            {(['given_clause', 'when_clause', 'then_clause'] as const).map((field) => (
              <label key={field} className="block text-xs text-gray-600 dark:text-gray-300">
                {field === 'given_clause' ? 'Given' : field === 'when_clause' ? 'When' : 'Then'}
                <input aria-label={`规则 ${index + 1} ${field}`} value={rule[field]} onChange={(e) => change({ executable_specs: form.executable_specs.map((item, i) => i === index ? { ...item, [field]: e.target.value } : item) })} className="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
              </label>
            ))}
          </div>
        ))}
      </section>

      <RequirementProvenance value={dirty ? editedProvenance(draft.payload.provenance) : draft.payload.provenance} />
      {error && <div role="alert" className={`rounded px-3 py-2 text-sm ${conflict ? 'bg-amber-50 text-amber-800' : 'bg-red-50 text-red-700'}`} data-testid={conflict ? 'intake-draft-conflict' : rebased ? 'intake-draft-rebased' : 'intake-draft-error'}>{error}</div>}
      {conflict && <button type="button" data-testid="intake-draft-rebase" onClick={() => void rebase()} className="rounded border border-amber-300 px-3 py-2 text-sm text-amber-800">基于最新版本保留本地编辑</button>}

      <footer className="flex flex-wrap justify-end gap-2 border-t border-gray-100 pt-3 dark:border-gray-700">
        <button type="button" data-testid="intake-draft-save" onClick={() => void save()} disabled={saving || adopting} className="inline-flex items-center gap-2 rounded border border-indigo-300 px-3 py-2 text-sm text-indigo-700 disabled:opacity-50"><Save size={15} />{saving ? '保存中…' : '保存审阅版本'}</button>
        <button type="button" data-testid="intake-draft-adopt" onClick={() => void adopt()} disabled={!isCurrentReview || saving || adopting} className="rounded bg-indigo-600 px-3 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50">{adopting ? '采纳中…' : '采纳到事项池'}</button>
      </footer>
      {!isCurrentReview && <p className="text-right text-xs text-gray-500">先保存当前完整审阅版本，才能采纳。</p>}
    </section>
  );
}
