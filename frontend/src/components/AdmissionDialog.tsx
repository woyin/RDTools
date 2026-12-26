import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import type { components } from '../api/generated/schema';
import { createPortal } from 'react-dom';
import api, { teamsApi } from '../api/client';
import { describeApiError } from '../lib/apiError';
import type { SpecGate } from '../pages/AIGovernance';

const SpecEditor = lazy(() => import('../pages/AIGovernance').then((m) => ({ default: m.SpecEditorDrawer })));
const titles = {
  spec_gate: '开始前请补齐规格',
  dod_gate: '完成前请补充验证证据',
  wip_limit: '目标列已满',
  project_entry: '请先放入待办',
};
const labels: Record<string, string> = {
  problem_statement: '问题陈述',
  acceptance_criteria: '可测验收标准',
  non_goals: '明确不做项',
  success_metrics: '成功指标与埋点',
  context_links: '上下文链接',
  independent_code_review: '独立代码评审',
  independent_seen_red_test: '独立红色验收测试',
  contract_verified: '接口契约校验',
  license_scan_passed: '许可证扫描',
  security_scan_passed: '安全扫描',
  telemetry_instrumented: '指标埋点',
};
type Conflict = components['schemas']['WorkItemConflict'];
export type Admission = Conflict & {
  itemId: string;
  code: NonNullable<Conflict['code']>;
  missing_clauses: string[];
};
export function admissionFrom(error: unknown, itemId: string): Admission | null {
  const r = (error as { response?: { status: number; data?: Admission } })?.response;
  const data = r?.data;
  if (r?.status !== 409 || !data || !Object.hasOwn(titles, data.code) || typeof data.detail !== 'string')
    return null;
  return {
    ...data,
    itemId,
    missing_clauses: Array.isArray(data.missing_clauses) ? data.missing_clauses : [],
  };
}

type Member = { user_id: string; username?: string; full_name?: string };
const primary = 'rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50';
const field = 'mt-1 block w-full rounded-lg border border-gray-300 bg-white p-2 text-gray-900';
function Evidence({ admission, clause, done }: { admission: Admission; clause: string; done: () => void }) {
  const [members, setMembers] = useState<Member[]>([]);
  const [author, setAuthor] = useState('');
  const [seenRed, setSeenRed] = useState('');
  const [url, setUrl] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const independent = clause.startsWith('independent_');
  useEffect(() => {
    if (!independent || !admission.project_id) return;
    let live = true;
    teamsApi
      .listMembers(admission.project_id)
      .then((r) => {
        if (live) setMembers(r.data);
      })
      .catch((e) => {
        if (live) setError(describeApiError(e));
      });
    return () => {
      live = false;
    };
  }, [admission.project_id, independent]);
  async function save() {
    setBusy(true);
    setError('');
    try {
      const verifier = (await api.get('/auth/me')).data.id;
      if (independent && author === verifier) {
        setError('请由实现人以外的成员验证。');
        return;
      }
      await api.put(
        `/ai-governance/work-items/${admission.itemId}/dod-checks/${encodeURIComponent(clause)}`,
        {
          status: 'passed',
          verifier_id: verifier,
          author_id: author || verifier,
          evidence_url: url.trim(),
          seen_red_ref: seenRed.trim(),
        },
      );
      done();
    } catch (e) {
      setError(describeApiError(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="mt-4 space-y-3 text-sm"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <h3 className="font-semibold">{labels[clause] ?? clause}</h3>
      {independent && (
        <label className="block">
          实现人（当前账号作为验证人）
          <select className={field} required value={author} onChange={(e) => setAuthor(e.target.value)}>
            <option value="">选择项目成员</option>
            {members.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {m.full_name || m.username || m.user_id}
              </option>
            ))}
          </select>
        </label>
      )}
      {clause === 'independent_seen_red_test' && (
        <label className="block">
          首次失败记录
          <input
            required
            pattern=".*\S.*"
            className={field}
            value={seenRed}
            onChange={(e) => setSeenRed(e.target.value)}
          />
        </label>
      )}
      <label className="block">
        验证证据链接
        <input
          type="url"
          required
          className={field}
          placeholder="https://…"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
        />
      </label>
      {error && (
        <p role="alert" className="text-red-700">
          {error}
        </p>
      )}
      <button className={primary} disabled={busy}>
        {busy ? '提交中…' : '确认验证通过'}
      </button>
    </form>
  );
}

export default function AdmissionDialog({
  admission,
  onClose,
}: {
  admission: Admission;
  onClose: () => void;
}) {
  const { code, detail, itemId } = admission;
  const [missing, setMissing] = useState(admission.missing_clauses);
  const [gate, setGate] = useState<SpecGate | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = dialog.current;
    if (!el || gate) return;
    el.showModal?.();
    return () => el.close?.();
  }, [gate]);
  async function edit() {
    setBusy(true);
    try {
      setGate((await api.get(`/ai-governance/work-items/${itemId}/spec-gate`)).data);
    } catch (e) {
      setMessage(describeApiError(e));
    } finally {
      setBusy(false);
    }
  }
  if (gate)
    return createPortal(
      <Suspense fallback={<p role="status">加载规格…</p>}>
        <SpecEditor
          gate={gate}
          onClose={() => setGate(null)}
          onSaved={() => {
            setGate(null);
            setMissing([]);
            setMessage('规格已保存，请关闭后重新尝试流转。');
          }}
        />
      </Suspense>,
      document.body,
    );
  return createPortal(
    <dialog
      ref={dialog}
      open={typeof HTMLDialogElement === 'undefined' || !HTMLDialogElement.prototype.showModal || undefined}
      aria-label={titles[code]}
      onCancel={onClose}
      className="m-auto w-[min(92vw,28rem)] rounded-2xl bg-white p-6 text-gray-900 shadow-xl backdrop:bg-slate-900/40"
    >
      <h2 className="text-lg font-semibold">{titles[code]}</h2>
      <p className="mt-2 text-sm text-gray-600">
        {detail.includes('（') && (code === 'spec_gate' || code === 'dod_gate') ? '事项状态未改变。' : detail}
      </p>
      {missing.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-2">
          {missing.map((key) => (
            <li key={key} className="rounded bg-amber-50 px-2 py-1 text-xs text-amber-900">
              {labels[key] ?? key}
            </li>
          ))}
        </ul>
      )}
      {code === 'dod_gate' && missing.length > 0 && (
        <Evidence
          key={missing[0]}
          admission={admission}
          clause={missing[0]}
          done={() => {
            setMissing(missing.slice(1));
            setMessage(
              missing.length === 1 ? '证据已保存，请关闭后重新尝试流转。' : '已保存，请继续验证下一项。',
            );
          }}
        />
      )}
      {code === 'wip_limit' && (
        <p className="mt-2 text-sm">请先移出该列中的其他事项，或联系项目负责人调整上限。</p>
      )}
      {message && (
        <p role="status" className="mt-3 text-sm">
          {message}
        </p>
      )}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className="rounded-lg border px-4 py-2 text-sm" onClick={onClose}>
          关闭
        </button>
        {code === 'spec_gate' && missing.length > 0 && (
          <button type="button" className={primary} disabled={busy} onClick={edit}>
            补充规格
          </button>
        )}
      </div>
    </dialog>,
    document.body,
  );
}
