/** Z4-T3: human acceptance evidence panel (list, add, delete). */

import { useCallback, useEffect, useState } from 'react';
import { authApi, workItemsApi } from '../../api/client';
import { describeApiError } from '../../lib/apiError';

type Kind = 'pull_request' | 'commit' | 'test_result' | 'human_conclusion';

type Evidence = {
  id: string;
  kind: Kind;
  url?: string | null;
  title?: string | null;
  sha?: string | null;
  test_name?: string | null;
  test_status?: string | null;
  verdict?: string | null;
  note?: string | null;
  work_item_revision: number;
  stale: boolean;
  created_by: string;
  created_at?: string;
};

type Summary = {
  conclusion: 'unknown' | 'satisfied' | 'not_satisfied';
  self_reported?: boolean;
  current_count?: number;
  stale_count?: number;
  kinds_present?: Kind[];
  missing_kinds?: Kind[];
  conflicts?: string[];
};

type Payload = {
  work_item_revision: number;
  items: Evidence[];
  summary: Summary;
};

type Props = {
  workItemId: string;
  revision?: number | null;
};

const KIND_LABELS: Record<Kind, string> = {
  pull_request: 'PR 链接',
  commit: '提交 SHA',
  test_result: '测试结果',
  human_conclusion: '人工结论',
};

const KIND_ORDER: Kind[] = ['pull_request', 'commit', 'test_result', 'human_conclusion'];

const CONCLUSION_TEXT: Record<Summary['conclusion'], string> = {
  unknown: '未知：没有当前版本的人工结论',
  satisfied: '已满足：当前版本有人工通过结论',
  not_satisfied: '未满足：存在失败证据或人工不通过结论',
};

const input = 'w-full rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-2 py-1 text-sm text-gray-800 dark:text-gray-100';

/** Surface missing or conflicting evidence alongside the recorded conclusion. */
function EvidenceSummary({ summary }: { summary: Summary | undefined }) {
  return (
    <div>
      <p data-testid="evidence-conclusion">
        当前结论：{CONCLUSION_TEXT[summary?.conclusion ?? 'unknown']}
      </p>
      {summary?.self_reported && <p data-testid="evidence-self-reported">以下证据由用户手工填报，系统未做验证。</p>}
      {summary?.missing_kinds?.length ? (
        <p data-testid="evidence-missing">缺失：{summary.missing_kinds.map((entry) => KIND_LABELS[entry]).join('、')}</p>
      ) : null}
      {summary?.conflicts?.length ? (
        <p data-testid="evidence-conflicts">冲突：{summary.conflicts.join('、')}</p>
      ) : null}
    </div>
  );
}

/** 展示验收结论与证据来源，并提供对应证据类型的录入表单。 */
export default function AcceptanceEvidencePanel({ workItemId, revision }: Props) {
  const [data, setData] = useState<Payload | null>(null);
  const [currentUser, setCurrentUser] = useState<{ id: string; role: string } | null>(null);
  const [kind, setKind] = useState<Kind>('pull_request');
  const [fields, setFields] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const load = useCallback(async () => {
    try {
      const [evidence, profile] = await Promise.all([
        workItemsApi.acceptanceEvidence(workItemId),
        authApi.me(),
      ]);
      setData(evidence.data as Payload);
      const user = profile.data as { id?: string; role?: string };
      setCurrentUser({ id: user.id ?? '', role: user.role ?? '' });
      setError('');
    } catch (err) {
      setError(`验收证据加载失败：${describeApiError(err)}`);
    }
  }, [workItemId]);

  useEffect(() => { void load(); }, [load]);

  function canDelete(evidence: Evidence): boolean {
    if (!currentUser) return false;
    return evidence.created_by === currentUser.id || currentUser.role === 'admin';
  }

  async function submit() {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await workItemsApi.createAcceptanceEvidence(workItemId, {
        kind,
        expected_revision: revision ?? data?.work_item_revision ?? 0,
        ...Object.fromEntries(Object.entries(fields).filter(([, value]) => value !== '')),
      });
      setFields({});
      setMessage('证据已保存');
      await load();
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusy(false);
    }
  }

  async function remove(evidence: Evidence) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await workItemsApi.deleteAcceptanceEvidence(workItemId, evidence.id);
      await load();
    } catch (err) {
      setError(describeApiError(err));
    } finally {
      setBusy(false);
    }
  }

  const summary = data?.summary;
  const items = data?.items ?? [];

  return <section className="mt-4 space-y-3 text-sm" aria-label="验收证据">
    {error && <p role="alert" data-testid="evidence-error">{error}</p>}
    {message && <p role="status" data-testid="evidence-status">{message}</p>}

    <EvidenceSummary summary={summary} />

    <ul data-testid="evidence-list">
      {items.map((evidence) => <li key={evidence.id} data-testid={`evidence-${evidence.id}`}>
        <span>{KIND_LABELS[evidence.kind] ?? evidence.kind}</span>
        {' '}
        <span>{evidence.sha || evidence.url || evidence.test_name || evidence.note || ''}</span>
        {evidence.test_status && <span>（{evidence.test_status}）</span>}
        {evidence.verdict && <span>（{evidence.verdict === 'pass' ? '通过' : '不通过'}）</span>}
        {evidence.stale && <span data-testid={`evidence-stale-${evidence.id}`}>旧版本（r{evidence.work_item_revision}）</span>}
        {canDelete(evidence) && (
          <button
            type="button"
            disabled={busy}
            aria-label={`删除证据 ${evidence.id}`}
            onClick={() => void remove(evidence)}
          >
            删除
          </button>
        )}
      </li>)}
      {items.length === 0 && <li data-testid="evidence-empty">暂无验收证据</li>}
    </ul>

    <div>
      <label htmlFor={`evidence-kind-${workItemId}`}>证据类型</label>
      <select
        id={`evidence-kind-${workItemId}`}
        data-testid="evidence-kind"
        className={input}
        value={kind}
        disabled={busy}
        onChange={(event) => { setKind(event.target.value as Kind); setFields({}); }}
      >
        {KIND_ORDER.map((entry) => <option key={entry} value={entry}>{KIND_LABELS[entry]}</option>)}
      </select>

      {kind === 'pull_request' && <>
        <input
          data-testid="evidence-url"
          className={input}
          placeholder="https://..."
          value={fields.url ?? ''}
          onChange={(event) => setFields((previous) => ({ ...previous, url: event.target.value }))}
        />
        <input
          data-testid="evidence-title"
          className={input}
          placeholder="PR 标题（可选）"
          value={fields.title ?? ''}
          onChange={(event) => setFields((previous) => ({ ...previous, title: event.target.value }))}
        />
      </>}

      {kind === 'commit' && (
        <input
          data-testid="evidence-sha"
          className={input}
          placeholder="小写十六进制 SHA"
          value={fields.sha ?? ''}
          onChange={(event) => setFields((previous) => ({ ...previous, sha: event.target.value }))}
        />
      )}

      {kind === 'test_result' && <>
        <input
          data-testid="evidence-test-name"
          className={input}
          placeholder="测试名称"
          value={fields.test_name ?? ''}
          onChange={(event) => setFields((previous) => ({ ...previous, test_name: event.target.value }))}
        />
        <select
          data-testid="evidence-test-status"
          className={input}
          value={fields.test_status ?? 'passed'}
          onChange={(event) => setFields((previous) => ({ ...previous, test_status: event.target.value }))}
        >
          <option value="passed">passed</option>
          <option value="failed">failed</option>
          <option value="skipped">skipped</option>
        </select>
      </>}

      {kind === 'human_conclusion' && <>
        <select
          data-testid="evidence-verdict"
          className={input}
          value={fields.verdict ?? 'pass'}
          onChange={(event) => setFields((previous) => ({ ...previous, verdict: event.target.value }))}
        >
          <option value="pass">通过</option>
          <option value="fail">不通过</option>
        </select>
        <textarea
          data-testid="evidence-note"
          className={input}
          placeholder="人工结论说明（必填）"
          value={fields.note ?? ''}
          onChange={(event) => setFields((previous) => ({ ...previous, note: event.target.value }))}
        />
      </>}

      <button type="button" data-testid="evidence-submit" disabled={busy} onClick={() => void submit()}>
        添加证据
      </button>
    </div>
  </section>;
}
