/** Traceability supports review; it does not prove that a model claim follows. */
export type Provenance = {
  review_status?: string;
  source_facts?: Array<{ id: string; quote: string }>;
  criteria?: Array<{ index: number; fact_ids: string[]; certainty: string; review_status?: string }>;
  pending_criteria?: Array<{ text: string; certainty: string; reason: string }>;
};

export function editedProvenance(value?: Provenance): Provenance | undefined {
  return value ? { ...value, review_status: 'human_edited', criteria: value.criteria?.map((row) => ({ ...row, review_status: 'human_edited' })) } : undefined;
}

export default function RequirementProvenance({ value }: { value?: unknown }) {
  if (!value || typeof value !== 'object') return null;
  const provenance = value as Provenance;
  return <div className="mt-2 space-y-1 text-xs text-gray-500" aria-label="需求来源依据">
    <p>{provenance.review_status === 'human_edited' ? '已人工编辑，原引用不再证明当前内容。' : '模型提供的来源引用，请核对含义与适用条件。'}</p>
    {provenance.source_facts?.map((fact) => <p key={fact.id}>来源 {fact.id}：{fact.quote}</p>)}
    {provenance.criteria?.map((criterion) => <p key={criterion.index}>条件 {criterion.index + 1}：引用 {criterion.fact_ids.join('、')} · {criterion.review_status === 'human_edited' ? '人工编辑' : '模型判断为事实'}</p>)}
    {provenance.pending_criteria?.map((criterion, index) => <p key={index} className="text-amber-700">待确认{criterion.certainty === 'question' ? '问题' : '假设'}（未加入标准）：{criterion.text} · {criterion.reason}</p>)}
  </div>;
}
