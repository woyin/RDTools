import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Check, Plus, Save, Trash2, X } from 'lucide-react';
import EmptyState from '../../../src/components/EmptyState';
import { useDemo } from '../store.jsx';
import {
  AI_KINDS,
  EVIDENCE_KINDS,
  PRIORITY_LABELS,
  REVIEW_LABELS,
  STATUS_LABELS,
  STATUS_ORDER,
  TYPE_LABELS,
} from '../dataset.js';
import {
  Avatar,
  DemoTag,
  Field,
  MarkdownPreview,
  PageHeader,
  StatusBadge,
  TypeBadge,
  btnGhost,
  btnPrimary,
  inputClass,
  selectClass,
} from '../ui.jsx';
import { memberMap } from './Overview.jsx';

export default function WorkItemDetail() {
  const { id } = useParams();
  const {
    data,
    updateWorkItem,
    addAcceptance,
    updateAcceptance,
    removeAcceptance,
    addEvidence,
    updateEvidence,
    removeEvidence,
  } = useDemo();
  const item = data.workItems.find((w) => w.id === id);
  const members = memberMap(data);
  const [newAcc, setNewAcc] = useState('');
  const [newEv, setNewEv] = useState({ title: '', kind: '测试记录', note: '' });
  const [descDraft, setDescDraft] = useState(null);
  const [savedFlash, setSavedFlash] = useState(false);

  if (!item) {
    return (
      <div>
        <PageHeader title="事项详情" />
        <EmptyState
          title="未找到该演示事项"
          description="可能已被重置或编号不存在，请返回事项池重新选择。"
          action={{ label: '返回事项池', href: '#/work-items' }}
        />
      </div>
    );
  }

  const flash = () => {
    setSavedFlash(true);
    window.setTimeout(() => setSavedFlash(false), 1200);
  };
  const patch = (p) => { updateWorkItem(item.id, p); flash(); };

  const description = descDraft === null ? item.description : descDraft;
  const aiRecords = data.aiRecords.filter((r) => r.itemKey === item.key);
  const passed = item.acceptance.filter((a) => a.passed).length;
  const verified = item.evidence.filter((e) => e.status === 'verified').length;

  return (
    <div>
      <PageHeader title="事项详情" description={item.key + ' · 编辑内容自动保存到本机浏览器'}>
        <DemoTag />
        <Link to="/work-items" className={btnGhost}><ArrowLeft className="h-4 w-4" /> 返回事项池</Link>
      </PageHeader>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <TypeBadge type={item.type} />
              <span className="font-mono text-xs text-gray-500">{item.key}</span>
              <StatusBadge status={item.status} />
              {savedFlash && (
                <span className="ml-auto inline-flex items-center gap-1 text-xs text-emerald-600" data-testid="detail-saved-flash">
                  <Check className="h-3.5 w-3.5" /> 已保存到本机
                </span>
              )}
            </div>
            <Field label="标题">
              <input
                value={item.title}
                onChange={(e) => patch({ title: e.target.value })}
                className={inputClass + ' text-base font-medium'}
                data-testid="detail-title-input"
              />
            </Field>

            <div className="mt-4">
              <div className="mb-1 flex items-center justify-between">
                <span className="text-xs font-medium text-gray-500">描述（支持 Markdown，实时预览）</span>
                {descDraft !== null && descDraft !== item.description && (
                  <span className="text-xs text-amber-600">有未保存修改</span>
                )}
              </div>
              <textarea
                value={description}
                onChange={(e) => setDescDraft(e.target.value)}
                rows={7}
                className={inputClass + ' font-mono text-xs leading-relaxed'}
                data-testid="detail-description-input"
              />
              <div className="mt-2 flex items-center gap-2">
                <button
                  type="button"
                  className={btnPrimary}
                  disabled={descDraft === null || descDraft === item.description}
                  onClick={() => { patch({ description: descDraft ?? item.description }); setDescDraft(null); }}
                  data-testid="detail-description-save"
                >
                  <Save className="h-4 w-4" /> 保存描述
                </button>
                {descDraft !== null && (
                  <button type="button" className={btnGhost} onClick={() => setDescDraft(null)}>
                    <X className="h-4 w-4" /> 放弃修改
                  </button>
                )}
              </div>
              <div className="mt-3 rounded-lg border border-gray-100 bg-gray-50 p-3">
                <div className="mb-1 text-xs font-medium text-gray-500">预览（marked + DOMPurify 净化）</div>
                <MarkdownPreview content={description} />
              </div>
            </div>
          </section>

          <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-gray-800">验收标准</h3>
              <span className="text-xs text-gray-500 text-gray-500">{passed}/{item.acceptance.length} 项通过</span>
            </div>
            {item.acceptance.length === 0 && <p className="mb-2 text-sm text-gray-400">尚未定义验收标准，可在下方添加。</p>}
            <ul className="space-y-2">
              {item.acceptance.map((acc) => (
                <li key={acc.id} className="flex items-start gap-2 rounded-lg border border-gray-100 px-3 py-2">
                  <label className="demo-check-label flex min-w-0 flex-1 items-start gap-2">
                    <input
                      type="checkbox"
                      checked={acc.passed}
                      onChange={(e) => { updateAcceptance(item.id, acc.id, { passed: e.target.checked }); flash(); }}
                      className="mt-1 h-4 w-4 rounded border-gray-300 text-indigo-600"
                      aria-label={'验收标准：' + acc.text}
                      data-testid={'acceptance-toggle-' + acc.id}
                    />
                    <span className={'flex-1 text-sm ' + (acc.passed ? 'text-gray-500 line-through' : 'text-gray-800')}>{acc.text}</span>
                  </label>
                  <button
                    type="button"
                    onClick={() => { removeAcceptance(item.id, acc.id); flash(); }}
                    className="rounded p-1 text-gray-400 text-gray-400 hover:bg-red-50 hover:text-red-600"
                    aria-label={'删除验收标准：' + acc.text}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </li>
              ))}
            </ul>
            <form
              className="mt-3 flex gap-2"
              onSubmit={(e) => { e.preventDefault(); if (newAcc.trim()) { addAcceptance(item.id, newAcc); setNewAcc(''); flash(); } }}
            >
              <input
                value={newAcc}
                onChange={(e) => setNewAcc(e.target.value)}
                placeholder="新增验收标准（合成描述）"
                className={inputClass}
                data-testid="acceptance-new-input"
              />
              <button type="submit" className={btnPrimary} data-testid="acceptance-add">
                <Plus className="h-4 w-4" /> 添加
              </button>
            </form>
          </section>

          <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-gray-800">验收证据</h3>
              <span className="text-xs text-gray-500">{verified}/{item.evidence.length} 条已核验</span>
            </div>
            {item.evidence.length === 0 && <p className="mb-2 text-sm text-gray-400">尚无验收证据，可在下方登记合成证据。</p>}
            <ul className="space-y-3">
              {item.evidence.map((ev) => (
                <li key={ev.id} className="rounded-lg border border-gray-100 p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium text-gray-800">{ev.title}</span>
                    <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600">{ev.kind}</span>
                    <select
                      value={ev.status}
                      onChange={(e) => { updateEvidence(item.id, ev.id, { status: e.target.value }); flash(); }}
                      className={'ml-auto rounded-lg border px-2 py-1 text-xs ' + (ev.status === 'verified' ? 'border-emerald-300 bg-emerald-50 text-emerald-700' : 'border-amber-300 bg-amber-50 text-amber-800')}
                      aria-label={'证据状态：' + ev.title}
                      data-testid={'evidence-status-' + ev.id}
                    >
                      <option value="pending">待核验</option>
                      <option value="verified">已核验</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => { removeEvidence(item.id, ev.id); flash(); }}
                      className="rounded p-1 text-gray-400 hover:bg-red-50 hover:text-red-600"
                      aria-label={'删除证据：' + ev.title}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <textarea
                    value={ev.note}
                    onChange={(e) => { updateEvidence(item.id, ev.id, { note: e.target.value }); }}
                    onBlur={flash}
                    rows={2}
                    placeholder="证据说明（合成）"
                    className={inputClass + ' mt-2 text-xs'}
                    aria-label={'证据说明：' + ev.title}
                    data-testid={'evidence-note-' + ev.id}
                  />
                </li>
              ))}
            </ul>
            <form
              className="mt-3 grid gap-2 sm:grid-cols-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (!newEv.title.trim()) return;
                addEvidence(item.id, newEv);
                setNewEv({ title: '', kind: '测试记录', note: '' });
                flash();
              }}
            >
              <input
                value={newEv.title}
                onChange={(e) => setNewEv({ ...newEv, title: e.target.value })}
                placeholder="证据标题（合成）"
                className={inputClass}
                data-testid="evidence-new-title"
              />
              <select value={newEv.kind} onChange={(e) => setNewEv({ ...newEv, kind: e.target.value })} className={selectClass}>
                {EVIDENCE_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
              </select>
              <input
                value={newEv.note}
                onChange={(e) => setNewEv({ ...newEv, note: e.target.value })}
                placeholder="证据说明（可选）"
                className={inputClass + ' sm:col-span-2'}
              />
              <button type="submit" className={btnPrimary + ' sm:col-span-2 sm:w-fit'} data-testid="evidence-add">
                <Plus className="h-4 w-4" /> 登记证据
              </button>
            </form>
          </section>
        </div>

        <div className="space-y-4">
          <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
            <h3 className="mb-3 text-sm font-semibold text-gray-800">属性（可编辑）</h3>
            <div className="space-y-3">
              <Field label="状态">
                <select value={item.status} onChange={(e) => patch({ status: e.target.value })} className={selectClass} data-testid="detail-status-select">
                  {STATUS_ORDER.map((s) => <option key={s} value={s}>{STATUS_LABELS[s]}</option>)}
                </select>
              </Field>
              <Field label="类型">
                <select value={item.type} onChange={(e) => patch({ type: e.target.value })} className={selectClass} data-testid="detail-type-select">
                  {Object.entries(TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </Field>
              <Field label="优先级">
                <select value={item.priority} onChange={(e) => patch({ priority: e.target.value })} className={selectClass}>
                  {Object.entries(PRIORITY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </Field>
              <Field label="负责人">
                <div className="flex items-center gap-2">
                  <Avatar member={members[item.assignee]} />
                  <select value={item.assignee} onChange={(e) => patch({ assignee: e.target.value })} className={selectClass} data-testid="detail-assignee-select">
                    {data.members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                  </select>
                </div>
              </Field>
              <Field label="迭代">
                <select value={item.sprintId} onChange={(e) => patch({ sprintId: e.target.value })} className={selectClass}>
                  {data.sprints.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              </Field>
              <Field label="故事点">
                <input
                  type="number"
                  min="0"
                  step="1"
                  value={item.storyPoints ?? 0}
                  onChange={(e) => patch({ storyPoints: Number(e.target.value) || 0 })}
                  className={inputClass}
                />
              </Field>
              <Field label="标签（逗号分隔）" hint="修改后按回车或失焦保存">
                <input
                  defaultValue={item.labels.join(', ')}
                  onBlur={(e) => {
                    const labels = e.target.value.split(/[,，]/).map((s) => s.trim()).filter(Boolean);
                    patch({ labels });
                  }}
                  className={inputClass}
                  data-testid="detail-labels-input"
                />
              </Field>
              <p className="text-xs text-gray-400">最后更新：{item.updatedAt}</p>
            </div>
          </section>

          <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
            <h3 className="mb-2 text-sm font-semibold text-gray-800">关联 AI 记录（合成）</h3>
            {aiRecords.length === 0 ? (
              <p className="text-xs text-gray-400">该事项暂无关联的合成 AI 记录。</p>
            ) : (
              <ul className="space-y-2">
                {aiRecords.map((r) => (
                  <li key={r.id} className="rounded-lg border border-gray-100 bg-gray-50 p-2.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-gray-800">{r.kind}</span>
                      <span className={'rounded px-1.5 py-0.5 ' + (r.gate === 'pass' ? 'bg-emerald-100 text-emerald-700' : 'bg-red-100 text-red-700')}>
                        {r.gate === 'pass' ? '闸门通过' : '闸门拦截'}
                      </span>
                    </div>
                    <p className="mt-1 text-gray-600">建议 {r.suggestions} 条 · 采纳 {r.adopted} 条 · 节省 {r.savedMinutes} 分钟 · {REVIEW_LABELS[r.review] || r.review}</p>
                    {r.note && <p className="mt-0.5 text-gray-500">{r.note}</p>}
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-2 text-xs text-gray-400">以上记录为本地合成数据，未调用任何真实 AI 模型。</p>
          </section>
        </div>
      </div>
    </div>
  );
}
