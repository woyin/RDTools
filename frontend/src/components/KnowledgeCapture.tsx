/** 项目知识捕获：按需生成草稿、核对来源、编辑并显式人工确认发布到共享上下文。 */
import { useCallback, useEffect, useRef, useState } from 'react';
import api from '../api/client';
import { describeApiError } from '../lib/apiError';

type KnowledgeSource = {
  type?: string;
  id?: string;
  title?: string;
  url?: string;
  work_item_id?: string;
  project_id?: string;
};

type KnowledgeDraft = {
  key?: string;
  draft_key?: string;
  work_item_id?: string;
  source_revision?: number;
  title?: string;
  category?: string;
  content?: string;
  source_url?: string;
  sources?: KnowledgeSource[];
  missing?: string[];
  editable?: boolean;
  redacted?: boolean;
  truncated?: boolean;
};

type KnowledgePreview = {
  project_id?: string;
  work_item_id?: string;
  source_revision?: number;
  generated_at?: string;
  mode?: string;
  requires_confirmation?: boolean;
  drafts?: KnowledgeDraft[];
  sources?: KnowledgeSource[];
  missing?: string[];
  missing_notes?: string[];
  redacted?: boolean;
  truncated?: boolean;
  persisted?: boolean;
};

type SharedContext = {
  id?: string;
  title?: string;
  category?: string;
  version?: number;
};

type PublishResult = {
  published?: SharedContext[];
  shared_contexts?: SharedContext[];
  count?: number;
  source_revision?: number;
};

type EditableDraft = {
  key: string;
  work_item_id: string;
  source_revision: number;
  title: string;
  category: string;
  content: string;
  source_url: string;
  sources: KnowledgeSource[];
  missing: string[];
  redacted: boolean;
  truncated: boolean;
  verified: boolean;
};

type Props = {
  workItemId: string;
  projectId: string;
};

type Phase = 'idle' | 'loading' | 'loaded' | 'error';

const panel = 'rounded-lg border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-800';
const headingClass = 'text-sm font-semibold text-gray-900 dark:text-gray-100';
const mutedClass = 'text-xs text-gray-500 dark:text-gray-400';
const labelClass = 'mb-1 block text-xs font-medium text-gray-600 dark:text-gray-300';
const inputClass = 'w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 disabled:opacity-60 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100';
const buttonPrimary = 'inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white transition-colors hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50';
const buttonSecondary = 'inline-flex items-center gap-2 rounded-lg border border-gray-300 px-3 py-2 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700';

const SOURCE_LABELS: Record<string, string> = {
  work_item: '工作事项',
  linked_work_item: '关联事项',
  defect: '缺陷',
  pull_request: '拉取请求',
  review: '评审记录',
  retro: '回顾记录',
  comment: '评论',
  evidence: '证据',
};

function runeLength(value: string): number {
  return Array.from(value).length;
}

function sourceTypeLabel(type?: string): string {
  if (!type) return '项目记录';
  return SOURCE_LABELS[type] || type;
}

function isSafeHttpUrl(url: string): boolean {
  return /^https?:\/\//i.test(url.trim());
}

function draftIssue(draft: EditableDraft): string {
  if (!draft.title.trim()) return '知识标题不能为空';
  if (runeLength(draft.title.trim()) > 200) return '知识标题不能超过 200 字';
  if (runeLength(draft.category.trim()) > 50) return '知识分类不能超过 50 字';
  if (!draft.content.trim()) return '知识内容不能为空';
  if (runeLength(draft.content.trim()) > 20000) return '知识内容不能超过 20000 字';
  if (runeLength(draft.source_url.trim()) > 1000) return '来源链接不能超过 1000 字';
  return '';
}

function toEditableDraft(raw: KnowledgeDraft, fallbackItem: string, fallbackRevision: number): EditableDraft {
  const revision = typeof raw.source_revision === 'number' && raw.source_revision > 0 ? raw.source_revision : fallbackRevision;
  return {
    key: raw.key || raw.draft_key || fallbackItem,
    work_item_id: raw.work_item_id || fallbackItem,
    source_revision: revision,
    title: typeof raw.title === 'string' ? raw.title : '',
    category: typeof raw.category === 'string' ? raw.category : '',
    content: typeof raw.content === 'string' ? raw.content : '',
    source_url: typeof raw.source_url === 'string' ? raw.source_url : '',
    sources: Array.isArray(raw.sources) ? raw.sources : [],
    missing: Array.isArray(raw.missing) ? raw.missing : [],
    redacted: Boolean(raw.redacted),
    truncated: Boolean(raw.truncated),
    verified: false,
  };
}

function errorStatus(error: unknown): number | undefined {
  return (error as { response?: { status?: number } })?.response?.status;
}

function isStaleConflict(error: unknown, message: string): boolean {
  return errorStatus(error) === 409 && /过期|版本/.test(message);
}

function isDuplicateConflict(error: unknown, message: string): boolean {
  return errorStatus(error) === 409 && /已发布|重复/.test(message);
}

function SourceList({ sources }: { sources: KnowledgeSource[] }) {
  if (sources.length === 0) {
    return <p className={mutedClass}>本草案未引用外部来源。</p>;
  }
  return (
    <ul className="space-y-1">
      {sources.map((source, index) => {
        const url = typeof source.url === 'string' ? source.url.trim() : '';
        const title = source.title?.trim() || source.id || '未命名来源';
        return (
          <li key={`${source.type || 'source'}-${source.id || index}`} className="text-xs text-gray-700 dark:text-gray-300">
            <span className="mr-1 rounded bg-gray-100 px-1.5 py-0.5 text-[11px] text-gray-600 dark:bg-gray-700 dark:text-gray-300">
              {sourceTypeLabel(source.type)}
            </span>
            <span>{title}</span>
            {source.id && <span className="ml-1 text-gray-500 dark:text-gray-400">（{source.id}）</span>}
            {url && isSafeHttpUrl(url) && (
              <a href={url} target="_blank" rel="noreferrer" className="ml-1 text-indigo-600 underline dark:text-indigo-400">
                查看来源
              </a>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function DraftEditor({
  draft,
  index,
  disabled,
  onChange,
}: {
  draft: EditableDraft;
  index: number;
  disabled: boolean;
  onChange: (index: number, patch: Partial<EditableDraft>) => void;
}) {
  const issue = draftIssue(draft);
  const idPrefix = `knowledge-draft-${index}`;
  return (
    <section className="space-y-3 rounded-lg border border-gray-200 p-3 dark:border-gray-700" aria-label={`知识草稿 ${index + 1}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-semibold text-gray-700 dark:text-gray-200">草稿 {index + 1}（源事项版本 {draft.source_revision}）</h4>
        <div className="flex flex-wrap gap-1">
          {draft.redacted && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[11px] text-amber-800 dark:bg-amber-900/40 dark:text-amber-200">已脱敏</span>}
          {draft.truncated && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[11px] text-amber-800 dark:bg-amber-900/40 dark:text-amber-200">内容已截断</span>}
        </div>
      </div>

      <div>
        <label htmlFor={`${idPrefix}-title`} className={labelClass}>知识标题</label>
        <input
          id={`${idPrefix}-title`}
          type="text"
          className={inputClass}
          value={draft.title}
          disabled={disabled}
          onChange={(event) => onChange(index, { title: event.target.value })}
        />
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor={`${idPrefix}-category`} className={labelClass}>知识分类</label>
          <input
            id={`${idPrefix}-category`}
            type="text"
            className={inputClass}
            value={draft.category}
            disabled={disabled}
            onChange={(event) => onChange(index, { category: event.target.value })}
          />
        </div>
        <div>
          <label htmlFor={`${idPrefix}-source-url`} className={labelClass}>来源链接</label>
          <input
            id={`${idPrefix}-source-url`}
            type="text"
            className={inputClass}
            value={draft.source_url}
            disabled={disabled}
            onChange={(event) => onChange(index, { source_url: event.target.value })}
          />
        </div>
      </div>

      <div>
        <label htmlFor={`${idPrefix}-content`} className={labelClass}>知识内容</label>
        <textarea
          id={`${idPrefix}-content`}
          rows={8}
          className={inputClass}
          value={draft.content}
          disabled={disabled}
          onChange={(event) => onChange(index, { content: event.target.value })}
        />
      </div>

      {draft.missing.length > 0 && (
        <p className="text-xs text-amber-700 dark:text-amber-300">缺失材料：{draft.missing.join('、')}</p>
      )}
      {issue && <p role="alert" className="text-xs text-red-600 dark:text-red-400">{issue}</p>}

      <fieldset className="rounded-lg border border-gray-100 p-3 dark:border-gray-700">
        <legend className="px-1 text-xs font-medium text-gray-600 dark:text-gray-300">来源核对（共 {draft.sources.length} 条）</legend>
        <SourceList sources={draft.sources} />
        <label className="mt-2 flex items-center gap-2 text-xs text-gray-700 dark:text-gray-300">
          <input
            type="checkbox"
            checked={draft.verified}
            disabled={disabled}
            onChange={(event) => onChange(index, { verified: event.target.checked })}
          />
          我已核对本草稿的来源与内容
        </label>
      </fieldset>
    </section>
  );
}

function PreviewWarnings({ preview }: { preview: KnowledgePreview }) {
  const hasNotes = Array.isArray(preview.missing_notes) && preview.missing_notes.length > 0;
  return (
    <>
      {(preview.redacted || preview.truncated) && (
        <p className="text-xs text-amber-700 dark:text-amber-300">
          {preview.redacted && '草稿已脱敏。'}
          {preview.truncated && '部分内容因长度限制已截断。'}
        </p>
      )}
      {hasNotes && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-2 text-xs text-amber-800 dark:border-amber-800 dark:bg-amber-900/20 dark:text-amber-200">
          <p className="font-medium">缺失材料提示</p>
          <ul className="list-disc pl-4">
            {(preview.missing_notes || []).map((note, i) => <li key={i}>{note}</li>)}
          </ul>
        </div>
      )}
    </>
  );
}

function PublishPanel({
  drafts,
  confirmed,
  onConfirmChange,
  onChangeDraft,
  locked,
  invalid,
  allVerified,
  canPublish,
  submitting,
  onPublish,
}: {
  drafts: EditableDraft[];
  confirmed: boolean;
  onConfirmChange: (checked: boolean) => void;
  onChangeDraft: (index: number, patch: Partial<EditableDraft>) => void;
  locked: boolean;
  invalid: boolean;
  allVerified: boolean;
  canPublish: boolean;
  submitting: boolean;
  onPublish: () => void;
}) {
  if (drafts.length === 0) {
    return <p className="text-sm text-gray-600 dark:text-gray-300">当前事项暂无可生成的知识草稿。</p>;
  }
  return (
    <>
      <div className="space-y-3">
        {drafts.map((draft, index) => (
          <DraftEditor key={draft.key + index} draft={draft} index={index} disabled={locked} onChange={onChangeDraft} />
        ))}
      </div>
      <div className="space-y-2 rounded-lg border border-gray-200 p-3 dark:border-gray-700">
        <label className="flex items-start gap-2 text-sm text-gray-700 dark:text-gray-200">
          <input
            type="checkbox"
            className="mt-1"
            checked={confirmed}
            disabled={locked || !allVerified || invalid}
            onChange={(event) => onConfirmChange(event.target.checked)}
          />
          <span>我已核对全部草稿与来源，确认发布到项目共享上下文（发布后将持久化并对项目可见）</span>
        </label>
        {!allVerified && <p className={mutedClass}>请先完成每份草稿的来源核对。</p>}
        {invalid && <p className="text-xs text-red-600 dark:text-red-400">请修正草稿中的校验错误后再发布。</p>}
        <button type="button" className={buttonPrimary} disabled={!canPublish} onClick={onPublish}>
          {submitting ? '发布中…' : '确认发布'}
        </button>
      </div>
    </>
  );
}

function PublishFeedback({
  submitError,
  stale,
  duplicate,
  published,
}: {
  submitError: string;
  stale: boolean;
  duplicate: boolean;
  published: SharedContext[] | null;
}) {
  return (
    <>
      {submitError && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{submitError}</p>}
      {stale && <p className="text-xs text-gray-500 dark:text-gray-400">源事项已变更，请点击“重新生成草稿”获取最新版本。</p>}
      {duplicate && <p className="text-xs text-gray-500 dark:text-gray-400">相同知识条目已存在，已阻止重复发布。</p>}
      {published && (
        <div role="status" className="rounded-lg border border-green-200 bg-green-50 p-3 text-sm text-green-800 dark:border-green-800 dark:bg-green-900/20 dark:text-green-200">
          <p className="font-medium">已发布 {published.length} 条知识到项目共享上下文。</p>
          <ul className="mt-1 list-disc pl-4 text-xs">
            {published.map((item, index) => (
              <li key={item.id || index}>
                {item.title || '共享上下文条目'}
                {item.category ? `（${item.category}）` : ''}
                {typeof item.version === 'number' ? ` v${item.version}` : ''}
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

export default function KnowledgeCapture({ workItemId, projectId }: Props) {
  const [phase, setPhase] = useState<Phase>('idle');
  const [preview, setPreview] = useState<KnowledgePreview | null>(null);
  const [drafts, setDrafts] = useState<EditableDraft[]>([]);
  const [loadError, setLoadError] = useState('');
  const [submitError, setSubmitError] = useState('');
  const [stale, setStale] = useState(false);
  const [duplicate, setDuplicate] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [published, setPublished] = useState<SharedContext[] | null>(null);
  const requestSeq = useRef(0);
  const submittingRef = useRef(false);
  const scopeRef = useRef({ workItemId, projectId });

  const resetAll = useCallback(() => {
    setPhase('idle');
    setPreview(null);
    setDrafts([]);
    setLoadError('');
    setSubmitError('');
    setStale(false);
    setDuplicate(false);
    setConfirmed(false);
    setSubmitting(false);
    setPublished(null);
    submittingRef.current = false;
  }, []);

  useEffect(() => {
    scopeRef.current = { workItemId, projectId };
    requestSeq.current += 1;
    resetAll();
    return () => {
      requestSeq.current += 1;
    };
  }, [workItemId, projectId, resetAll]);

  const generate = useCallback(async () => {
    const scope = { workItemId, projectId };
    const seq = requestSeq.current + 1;
    requestSeq.current = seq;
    setPhase('loading');
    setPreview(null);
    setDrafts([]);
    setLoadError('');
    setSubmitError('');
    setStale(false);
    setDuplicate(false);
    setConfirmed(false);
    setPublished(null);
    try {
      const response = await api.post(
        `/ai-governance/projects/${encodeURIComponent(scope.projectId)}/knowledge/preview`,
        { work_item_id: scope.workItemId },
      );
      if (requestSeq.current !== seq || scopeRef.current.workItemId !== scope.workItemId || scopeRef.current.projectId !== scope.projectId) return;
      const data = (response?.data || {}) as KnowledgePreview;
      const revision = typeof data.source_revision === 'number' ? data.source_revision : 0;
      const rawDrafts = Array.isArray(data.drafts) ? data.drafts : [];
      setPreview(data);
      setDrafts(rawDrafts.map((item) => toEditableDraft(item, scope.workItemId, revision)));
      setPhase('loaded');
    } catch (error) {
      if (requestSeq.current !== seq || scopeRef.current.workItemId !== scope.workItemId || scopeRef.current.projectId !== scope.projectId) return;
      setLoadError(describeApiError(error, '生成知识草稿失败'));
      setPhase('error');
    }
  }, [projectId, workItemId]);

  const updateDraft = useCallback((index: number, patch: Partial<EditableDraft>) => {
    setDrafts((current) => current.map((item, i) => (i === index ? { ...item, ...patch } : item)));
  }, []);

  const locked = submitting || stale || duplicate || published !== null;
  const invalid = drafts.some((draft) => Boolean(draftIssue(draft)));
  const allVerified = drafts.length > 0 && drafts.every((draft) => draft.verified);
  const canPublish = phase === 'loaded' && !locked && !invalid && allVerified && confirmed;

  const publish = async () => {
    if (!canPublish || submittingRef.current || !preview) return;
    const scope = { workItemId, projectId };
    const seq = requestSeq.current;
    const sourceRevision = typeof preview.source_revision === 'number' ? preview.source_revision : 0;
    const payload = {
      work_item_id: scope.workItemId,
      confirm: true,
      expected_revision: sourceRevision,
      drafts: drafts.map((draft) => ({
        work_item_id: scope.workItemId,
        title: draft.title.trim(),
        category: draft.category.trim(),
        content: draft.content.trim(),
        source_url: draft.source_url.trim(),
        source_revision: draft.source_revision,
        sources: draft.sources,
      })),
    };
    submittingRef.current = true;
    setSubmitting(true);
    setSubmitError('');
    try {
      const response = await api.post(
        `/ai-governance/projects/${encodeURIComponent(scope.projectId)}/knowledge/publish`,
        payload,
      );
      if (requestSeq.current !== seq || scopeRef.current.workItemId !== scope.workItemId || scopeRef.current.projectId !== scope.projectId) return;
      const data = (response?.data || {}) as PublishResult;
      const created = Array.isArray(data.published) ? data.published : (Array.isArray(data.shared_contexts) ? data.shared_contexts : []);
      setPublished(created.length > 0 ? created : [{ title: '已发布到共享上下文' }]);
      setConfirmed(false);
    } catch (error) {
      if (requestSeq.current !== seq || scopeRef.current.workItemId !== scope.workItemId || scopeRef.current.projectId !== scope.projectId) return;
      const message = describeApiError(error, '发布知识失败');
      if (isStaleConflict(error, message)) {
        setStale(true);
        setSubmitError('源事项版本已过期，请重新生成草稿后再发布。');
      } else if (isDuplicateConflict(error, message)) {
        setDuplicate(true);
        setSubmitError(message);
      } else {
        setSubmitError(message);
      }
    } finally {
      if (requestSeq.current === seq) {
        submittingRef.current = false;
        setSubmitting(false);
      }
    }
  };

  return (
    <div className={panel} data-testid="knowledge-capture">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className={headingClass}>项目知识捕获</h3>
          <p className={mutedClass}>按需从当前事项及关联记录生成草稿，经人工核对、编辑并显式确认后发布到项目共享上下文。</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {phase === 'loaded' && (
            <button type="button" className={buttonSecondary} onClick={() => void generate()} disabled={submitting}>
              {stale ? '重新生成草稿' : '重新生成'}
            </button>
          )}
        </div>
      </div>

      {phase === 'idle' && (
        <div className="mt-3 space-y-2 rounded-lg border border-dashed border-gray-300 p-4 text-center dark:border-gray-600">
          <p className="text-sm text-gray-600 dark:text-gray-300">尚未生成知识草稿。生成操作不会写入共享上下文。</p>
          <button type="button" className={buttonPrimary} onClick={() => void generate()}>生成知识草稿</button>
        </div>
      )}

      {phase === 'loading' && (
        <p role="status" className="mt-3 text-sm text-gray-600 dark:text-gray-300">正在生成知识草稿…</p>
      )}

      {phase === 'error' && (
        <div className="mt-3 space-y-2">
          <p role="alert" className="text-sm text-red-600 dark:text-red-400">{loadError || '生成知识草稿失败'}</p>
          <button type="button" className={buttonSecondary} onClick={() => void generate()}>重试</button>
        </div>
      )}

      {phase === 'loaded' && preview && (
        <div className="mt-3 space-y-3">
          <div className="flex flex-wrap gap-2 text-xs text-gray-600 dark:text-gray-300">
            <span>源事项版本：{preview.source_revision ?? 0}</span>
            <span>生成模式：{preview.mode === 'rules' ? '规则提取（未调用模型）' : (preview.mode || '未知')}</span>
            <span>未写入共享上下文</span>
          </div>

          <PreviewWarnings preview={preview} />

          <PublishPanel
            drafts={drafts}
            confirmed={confirmed}
            onConfirmChange={setConfirmed}
            onChangeDraft={updateDraft}
            locked={locked}
            invalid={invalid}
            allVerified={allVerified}
            canPublish={canPublish}
            submitting={submitting}
            onPublish={() => void publish()}
          />

          <PublishFeedback submitError={submitError} stale={stale} duplicate={duplicate} published={published} />
        </div>
      )}
    </div>
  );
}
