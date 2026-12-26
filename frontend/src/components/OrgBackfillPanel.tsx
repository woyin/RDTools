import { useMemo, useState, type FormEvent } from 'react';
import { AlertTriangle, ClipboardCheck, Eye, ShieldAlert } from 'lucide-react';
import { organizationsApi } from '../api/client';
import { describeApiError } from '../lib/apiError';
import useAuth from '../hooks/useAuth';

export type BackfillOrganization = {
  id: string;
  name: string;
  isolation_mode?: string;
};

export type BackfillOutcome = {
  kind: string;
  id: string;
  organization_id: string;
  current_organization_id: string | null;
  action: string;
  conflict?: string;
};

export type BackfillResult = {
  dry_run: boolean;
  digest: string;
  counts: Record<string, number>;
  strict_organizations: string[];
  items: BackfillOutcome[];
  applied?: number;
};

type Row = {
  key: string;
  kind: 'user' | 'project';
  recordId: string;
  organizationId: string;
  expectedOrganizationId: string;
};

type BackfillItem = {
  kind: 'user' | 'project';
  id: string;
  organization_id: string;
  expected_organization_id: string | null;
};

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const actionLabels: Record<string, string> = {
  assign: '归属（原未归属）',
  reassign: '改归属（原已归属）',
  unchanged: '无变化（已在该组织）',
  conflict: '冲突（整批不写入）',
};

const conflictLabels: Record<string, string> = {
  original_value_mismatch: '原值与声明不符',
  record_not_found: '记录不存在',
  organization_not_found: '目标组织不存在',
};

let rowSeq = 0;
function newRow(): Row {
  rowSeq += 1;
  return { key: `row-${rowSeq}`, kind: 'user', recordId: '', organizationId: '', expectedOrganizationId: '' };
}

function buildItems(rows: Row[]): { items: BackfillItem[]; error: string } {
  const items: BackfillItem[] = [];
  const seen = new Set<string>();
  for (let index = 0; index < rows.length; index += 1) {
    const row = rows[index];
    const id = row.recordId.trim().toLowerCase();
    const orgId = row.organizationId.trim().toLowerCase();
    const label = `第 ${index + 1} 行`;
    if (!UUID_RE.test(id)) return { items: [], error: `${label}：记录 ID 必须是完整 UUID` };
    if (!UUID_RE.test(orgId)) return { items: [], error: `${label}：请选择目标组织` };
    const expected = row.expectedOrganizationId.trim().toLowerCase();
    if (expected && !UUID_RE.test(expected)) return { items: [], error: `${label}：声明原值无效` };
    const dedupe = `${row.kind}:${id}`;
    if (seen.has(dedupe)) return { items: [], error: `${label}：同一记录不能重复映射` };
    seen.add(dedupe);
    items.push({
      kind: row.kind,
      id,
      organization_id: orgId,
      expected_organization_id: expected || null,
    });
  }
  if (items.length === 0) return { items: [], error: '至少添加一条显式映射（kind + 记录 ID + 目标组织）' };
  return { items, error: '' };
}

function orgName(organizations: BackfillOrganization[], id: string | null | undefined): string {
  if (!id) return '未归属';
  const found = organizations.find((org) => org.id === id);
  return found ? found.name : id;
}

function extractConflictResult(error: unknown): BackfillResult | null {
  const response = (error as { response?: { status?: number; data?: unknown } })?.response;
  if (response?.status !== 409) return null;
  const data = response.data as Partial<BackfillResult> | undefined;
  if (!data || !Array.isArray(data.items)) return null;
  return data as BackfillResult;
}

function hasConflictItems(preview: BackfillResult): boolean {
  return (preview.counts?.conflict ?? 0) > 0;
}

function collectStrictTargets(rows: Row[], organizations: BackfillOrganization[]): string[] {
  const ids = new Set<string>();
  for (const row of rows) {
    const org = organizations.find((entry) => entry.id === row.organizationId);
    if (org?.isolation_mode === 'strict') ids.add(org.id);
  }
  return Array.from(ids);
}

function previewBlocker(rows: Row[], strictTargets: string[], acknowledgeStrict: boolean): string {
  const { error } = buildItems(rows);
  if (error) return error;
  if (strictTargets.length > 0 && !acknowledgeStrict) {
    return '目标组织处于 strict 隔离模式，需先勾选确认 strict 隔离影响，再重新预演';
  }
  return '';
}

function canConfirmPreview(preview: BackfillResult | null, acknowledgeStrict: boolean): boolean {
  if (!preview || !preview.dry_run || hasConflictItems(preview)) return false;
  const strict = (preview.strict_organizations?.length ?? 0) > 0;
  return !strict || acknowledgeStrict;
}

function MappingRowEditor(props: {
  row: Row;
  index: number;
  organizations: BackfillOrganization[];
  canRemove: boolean;
  onPatch: (patch: Partial<Row>) => void;
  onRemove: () => void;
}) {
  const { row, index, organizations, canRemove, onPatch, onRemove } = props;
  const label = (text: string) => `第 ${index + 1} 行${text}`;
  return (
    <div className="grid gap-2 rounded-lg border border-gray-200 p-3 md:grid-cols-[110px_1fr_1fr_1fr_auto]" data-testid="backfill-row">
      <label className="text-xs text-gray-500">
        类型
        <select
          aria-label={label('类型')}
          value={row.kind}
          onChange={(event) => onPatch({ kind: event.target.value as Row['kind'] })}
          className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-sm"
        >
          <option value="user">用户 user</option>
          <option value="project">项目 project</option>
        </select>
      </label>
      <label className="text-xs text-gray-500">
        记录 ID（UUID）
        <input
          aria-label={label('记录 ID')}
          value={row.recordId}
          onChange={(event) => onPatch({ recordId: event.target.value })}
          placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
          className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm"
        />
      </label>
      <label className="text-xs text-gray-500">
        目标组织
        <select
          aria-label={label('目标组织')}
          value={row.organizationId}
          onChange={(event) => onPatch({ organizationId: event.target.value })}
          className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-sm"
        >
          <option value="">选择目标组织</option>
          {organizations.map((org) => (
            <option key={org.id} value={org.id}>
              {org.name}{org.isolation_mode === 'strict' ? '（strict）' : ''}
            </option>
          ))}
        </select>
      </label>
      <label className="text-xs text-gray-500">
        声明原值（expected）
        <select
          aria-label={label('声明原值')}
          value={row.expectedOrganizationId}
          onChange={(event) => onPatch({ expectedOrganizationId: event.target.value })}
          className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-sm"
        >
          <option value="">当前未归属（null）</option>
          {organizations.map((org) => (
            <option key={org.id} value={org.id}>{org.name}</option>
          ))}
        </select>
      </label>
      <div className="flex items-end">
        <button
          type="button"
          onClick={onRemove}
          disabled={!canRemove}
          className="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs text-gray-600 hover:bg-gray-50 disabled:opacity-50"
        >移除</button>
      </div>
    </div>
  );
}

function OutcomeRow(props: { item: BackfillOutcome; organizations: BackfillOrganization[] }) {
  const { item, organizations } = props;
  const conflict = item.action === 'conflict';
  return (
    <tr data-testid="backfill-outcome">
      <td className="px-2 py-2">
        <div className="font-medium text-gray-800">{item.kind}</div>
        <div className="text-gray-400 break-all">{item.id}</div>
      </td>
      <td className="px-2 py-2">{orgName(organizations, item.organization_id)}</td>
      <td className="px-2 py-2">{orgName(organizations, item.current_organization_id)}</td>
      <td className="px-2 py-2">
        <span className={conflict ? 'text-red-700 font-medium' : 'text-gray-700'}>
          {actionLabels[item.action] || item.action}
        </span>
        {item.conflict && (
          <div className="text-red-600">{conflictLabels[item.conflict] || item.conflict}（{item.conflict}）</div>
        )}
      </td>
    </tr>
  );
}

function PreviewPanel(props: {
  preview: BackfillResult;
  itemCount: number;
  organizations: BackfillOrganization[];
  acknowledgeStrict: boolean;
  canConfirm: boolean;
  confirming: boolean;
  applying: boolean;
  onStartConfirm: () => void;
  onCancel: () => void;
  onApply: () => void;
}) {
  const { preview, itemCount, organizations, acknowledgeStrict, canConfirm, confirming, applying } = props;
  const conflict = hasConflictItems(preview);
  const strictIds = preview.strict_organizations || [];
  return (
    <div className="space-y-3 rounded-lg border border-gray-200 p-4" data-testid="backfill-preview">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="font-medium text-gray-800">预演结果（未写入任何数据）</span>
        <span className="rounded-full bg-blue-50 px-2 py-0.5 text-xs text-blue-700">assign {preview.counts?.assign ?? 0}</span>
        <span className="rounded-full bg-purple-50 px-2 py-0.5 text-xs text-purple-700">reassign {preview.counts?.reassign ?? 0}</span>
        <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-600">unchanged {preview.counts?.unchanged ?? 0}</span>
        <span className={`rounded-full px-2 py-0.5 text-xs ${conflict ? 'bg-red-100 text-red-700' : 'bg-emerald-50 text-emerald-700'}`}>
          conflict {preview.counts?.conflict ?? 0}
        </span>
      </div>
      <div className="text-xs text-gray-500 break-all text-gray-500" data-testid="backfill-digest">确认摘要 digest：{preview.digest}</div>
      {strictIds.length > 0 && (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
          目标包含 strict 隔离组织：{strictIds.map((id) => orgName(organizations, id)).join('、')}
          {!acknowledgeStrict && '（尚未确认 acknowledge_strict，不能执行）'}
        </p>
      )}
      <div className="overflow-auto">
        <table className="w-full text-xs">
          <thead className="bg-gray-50 text-gray-500">
            <tr>
              <th className="px-2 py-2 text-left font-medium">记录</th>
              <th className="px-2 py-2 text-left font-medium">目标组织</th>
              <th className="px-2 py-2 text-left font-medium">当前组织</th>
              <th className="px-2 py-2 text-left font-medium">动作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {preview.items?.map((item, index) => (
              <OutcomeRow key={`${item.kind}-${item.id}-${index}`} item={item} organizations={organizations} />
            ))}
          </tbody>
        </table>
      </div>

      {conflict && (
        <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
          预览包含冲突：执行时整批会被拒绝并回滚。请修正映射或声明原值后重新预演。
        </p>
      )}

      {confirming ? (
        <div className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3" data-testid="backfill-confirm">
          <p className="text-sm text-amber-900">
            确认将按上述 {itemCount} 条显式映射改写组织归属？此操作会写入审计日志，摘要绑定本次映射：
            <span className="break-all font-mono">{preview.digest.slice(0, 12)}…</span>
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={applying}
              onClick={props.onApply}
              className="rounded-lg bg-red-600 px-4 py-2 text-sm text-white hover:bg-red-700 disabled:opacity-50"
            >{applying ? '执行中…' : '确认执行回填'}</button>
            <button
              type="button"
              disabled={applying}
              onClick={props.onCancel}
              className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm text-gray-700 hover:bg-gray-50"
            >取消</button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          disabled={!canConfirm || applying}
          onClick={props.onStartConfirm}
          className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2 text-sm text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
        >核对完毕，进入二次确认</button>
      )}
    </div>
  );
}

export default function OrgBackfillPanel({ organizations }: { organizations: BackfillOrganization[] }) {
  const { user } = useAuth();
  const isAdmin = user?.role === 'admin';

  const [rows, setRows] = useState<Row[]>(() => [newRow()]);
  const [acknowledgeStrict, setAcknowledgeStrict] = useState(false);
  const [preview, setPreview] = useState<BackfillResult | null>(null);
  const [previewItems, setPreviewItems] = useState<BackfillItem[]>([]);
  const [previewError, setPreviewError] = useState('');
  const [applyError, setApplyError] = useState('');
  const [applying, setApplying] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [result, setResult] = useState<BackfillResult | null>(null);
  const [notice, setNotice] = useState('');

  const strictTargets = useMemo(() => collectStrictTargets(rows, organizations), [rows, organizations]);

  if (!isAdmin) {
    return (
      <section className="bg-white rounded-xl border border-gray-100 shadow-sm p-5" data-testid="org-backfill-guard">
        <div className="flex items-center gap-2 text-gray-700">
          <ShieldAlert className="w-4 h-4 text-amber-600" />
          <h2 className="font-semibold">组织归属回填（仅平台管理员）</h2>
        </div>
        <p className="mt-2 text-sm text-gray-500">
          组织归属回填会批量改写用户与项目的所属组织并写入审计日志，仅平台管理员可见与执行。
        </p>
      </section>
    );
  }

  const clearPreview = () => {
    setPreview(null);
    setPreviewItems([]);
    setConfirming(false);
    setPreviewError('');
    setApplyError('');
    setNotice('');
  };

  const updateRow = (key: string, patch: Partial<Row>) => {
    setRows((current) => current.map((row) => (row.key === key ? { ...row, ...patch } : row)));
    clearPreview();
  };

  const addRow = () => {
    setRows((current) => [...current, newRow()]);
    clearPreview();
  };

  const removeRow = (key: string) => {
    if (rows.length <= 1) return;
    setRows((current) => current.filter((row) => row.key !== key));
    clearPreview();
  };

  const handlePreview = async (event: FormEvent) => {
    event.preventDefault();
    setPreviewError('');
    setApplyError('');
    setNotice('');
    setResult(null);
    setConfirming(false);
    const { items } = buildItems(rows);
    const blocked = previewBlocker(rows, strictTargets, acknowledgeStrict);
    if (blocked) {
      setPreview(null);
      setPreviewItems([]);
      setPreviewError(blocked);
      return;
    }
    try {
      const response = await organizationsApi.backfill({ items, apply: false, acknowledge_strict: acknowledgeStrict });
      setPreview(response.data as BackfillResult);
      setPreviewItems(items);
    } catch (err) {
      setPreview(null);
      setPreviewItems([]);
      setPreviewError(`预演失败：${describeApiError(err, '请求失败，请重试')}`);
    }
  };

  const handleApply = async () => {
    if (!preview || !canConfirm) return;
    setApplying(true);
    setApplyError('');
    setNotice('');
    try {
      const response = await organizationsApi.backfill({
        items: previewItems,
        apply: true,
        confirm: preview.digest,
        acknowledge_strict: acknowledgeStrict,
      });
      const data = response.data as BackfillResult;
      setResult(data);
      setPreview(null);
      setPreviewItems([]);
      setConfirming(false);
      setNotice(`回填完成：已写入 ${data.applied ?? 0} 条记录（审计日志已记录）`);
    } catch (err) {
      const conflict = extractConflictResult(err);
      if (conflict) {
        setPreview(conflict);
        setResult(null);
        setConfirming(false);
        setApplyError('回填被拒绝：存在冲突，整批已回滚，未写入任何记录');
      } else {
        setApplyError(`回填失败：${describeApiError(err, '请求失败，请重试')}`);
        if ((err as { response?: { status?: number } })?.response?.status === 422) {
          setPreview(null);
          setPreviewItems([]);
          setConfirming(false);
        }
      }
    } finally {
      setApplying(false);
    }
  };

  const canConfirm = canConfirmPreview(preview, acknowledgeStrict);

  return (
    <section className="bg-white rounded-xl border border-gray-100 shadow-sm p-5 space-y-4" data-testid="org-backfill-panel">
      <div>
        <div className="flex items-center gap-2">
          <ClipboardCheck className="w-4 h-4 text-indigo-600" />
          <h2 className="font-semibold text-gray-800">组织归属回填（P06 · 仅平台管理员）</h2>
        </div>
        <p className="mt-1 text-sm text-gray-500">
          必须逐条显式给出 kind、记录 ID、目标组织与声明的原值（未归属=null）；系统不会按邮箱域名、团队或组合推断归属。
          流程为：预演（不写入）→ 核对预览与冲突 → 二次确认后回填。
        </p>
      </div>

      <form onSubmit={handlePreview} className="space-y-3">
        <div className="space-y-2">
          {rows.map((row, index) => (
            <MappingRowEditor
              key={row.key}
              row={row}
              index={index}
              organizations={organizations}
              canRemove={rows.length > 1}
              onPatch={(patch) => updateRow(row.key, patch)}
              onRemove={() => removeRow(row.key)}
            />
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={addRow}
            className="rounded-lg border border-gray-200 px-3 py-1.5 text-xs text-gray-700 hover:bg-gray-50"
          >添加映射行</button>
          <label className="flex items-center gap-2 text-sm text-gray-700">
            <input
              type="checkbox"
              checked={acknowledgeStrict}
              onChange={(event) => { setAcknowledgeStrict(event.target.checked); clearPreview(); }}
            />
            我已知晓 strict 隔离组织影响，允许对 strict 组织回填（acknowledge_strict）
          </label>
        </div>

        {strictTargets.length > 0 && !acknowledgeStrict && (
          <p role="alert" className="flex items-center gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">
            <AlertTriangle className="w-4 h-4" />
            目标组织包含 strict 隔离组织，回填前必须勾选 strict 确认并重新预演。
          </p>
        )}

        <button
          type="submit"
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm text-white hover:bg-indigo-700"
        >
          <Eye className="w-4 h-4" />预演（dry run，不写入）
        </button>
      </form>

      {previewError && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{previewError}</p>}
      {applyError && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{applyError}</p>}
      {notice && <p role="status" className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{notice}</p>}

      {preview && (
        <PreviewPanel
          preview={preview}
          itemCount={previewItems.length}
          organizations={organizations}
          acknowledgeStrict={acknowledgeStrict}
          canConfirm={canConfirm}
          confirming={confirming}
          applying={applying}
          onStartConfirm={() => setConfirming(true)}
          onCancel={() => setConfirming(false)}
          onApply={() => void handleApply()}
        />
      )}

      {result && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800" data-testid="backfill-result">
          已写入 {result.applied ?? 0} 条记录；本批动作：assign {result.counts?.assign ?? 0}、reassign {result.counts?.reassign ?? 0}、unchanged {result.counts?.unchanged ?? 0}。
        </div>
      )}
    </section>
  );
}
