import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { componentsApi, versionsApi, workItemsApi } from '../../api/client';
import { describeApiError } from '../../lib/apiError';

type Option = { id: string; name: string };
type ComponentLink = { component_id: string; component_name?: string };
type VersionLink = { id: string; version_id: string; version_name?: string; version_type: string };

type Props = {
  item: { id: string; project_id?: string | null; parent_id?: string | null; revision?: number };
  onSave: (changes: Record<string, unknown>) => Promise<void>;
};

export default function PlanningAssociationsPanel({ item, onSave }: Props) {
  const [parent, setParent] = useState<{ key?: string | null; title: string } | null>(null);
  const [parentKey, setParentKey] = useState('');
  const [components, setComponents] = useState<Option[]>([]);
  const [versions, setVersions] = useState<Option[]>([]);
  const [componentLinks, setComponentLinks] = useState<ComponentLink[]>([]);
  const [versionLinks, setVersionLinks] = useState<VersionLink[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setError('');
    setParent(null);
    setParentKey('');
    if (item.parent_id) {
      workItemsApi.get(item.parent_id).then((response) => {
        if (!cancelled) { setParent(response.data); setParentKey(response.data.key || ''); }
      }).catch((err) => { if (!cancelled) setError(`父级加载失败：${describeApiError(err)}`); });
    }
    if (item.project_id) {
      Promise.all([
        componentsApi.list(item.project_id), versionsApi.list(item.project_id),
        componentsApi.listWorkItemComponents(item.id), versionsApi.listWorkItemVersions(item.id),
      ]).then(([cs, vs, cls, vls]) => {
        if (!cancelled) { setComponents(cs.data); setVersions(vs.data); setComponentLinks(cls.data); setVersionLinks(vls.data); }
      }).catch((err) => { if (!cancelled) setError(`计划字段加载失败：${describeApiError(err)}`); });
    }
    return () => { cancelled = true; };
  }, [item.id, item.project_id, item.parent_id]);

  async function change(action: () => Promise<void>) {
    setBusy(true); setError('');
    try { await action(); } catch (err) { setError(describeApiError(err)); } finally { setBusy(false); }
  }

  const input = 'w-full rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-2 py-1 text-sm text-gray-800 dark:text-gray-100';
  return <section className="mt-4 space-y-3 text-sm" aria-label="父级与计划字段">
    {error && <p role="alert">{error}</p>}
    <div>
      <label htmlFor={`parent-${item.id}`}>父级事项编号</label>
      {parent && <p>{parent.key ? <Link to={`/browse/${parent.key}`} data-testid="detail-parent-link">{parent.key} {parent.title}</Link> : parent.title}</p>}
      <input id={`parent-${item.id}`} data-testid="detail-parent-input" value={parentKey} onChange={(event) => setParentKey(event.target.value)} placeholder="留空移除父级" className={input} />
      <button type="button" disabled={busy} onClick={() => void change(async () => {
        const response = parentKey.trim() ? await workItemsApi.getByKey(parentKey.trim()) : null;
        await onSave({ parent_id: response?.data.id || null });
      })}>保存父级</button>
    </div>
    {item.project_id && <>
      <div>
        <label htmlFor={`component-${item.id}`}>组件</label>
        <ul>{componentLinks.map((link) => <li key={link.component_id}>{link.component_name}<button type="button" disabled={busy} aria-label={`移除组件 ${link.component_name}`} onClick={() => void change(async () => {
          await componentsApi.removeWorkItemComponent(item.id, link.component_id);
          setComponentLinks((previous) => previous.filter((entry) => entry.component_id !== link.component_id));
        })}>移除</button></li>)}</ul>
        <select id={`component-${item.id}`} data-testid="detail-component-select" value="" disabled={busy} className={input} onChange={(event) => {
          const componentId = event.target.value;
          if (componentId) void change(async () => {
            const response = await componentsApi.addWorkItemComponent(item.id, { component_id: componentId });
            setComponentLinks((previous) => [...previous, response.data]);
          });
        }}><option value="">添加组件</option>{components.filter((entry) => !componentLinks.some((link) => link.component_id === entry.id)).map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}</select>
      </div>
      <div>
        <label htmlFor={`version-${item.id}`}>修复版本</label>
        <ul>{versionLinks.filter((entry) => entry.version_type === 'fix').map((link) => <li key={link.id}>{link.version_name}<button type="button" disabled={busy} aria-label={`移除修复版本 ${link.version_name}`} onClick={() => void change(async () => {
          await versionsApi.removeWorkItemVersion(item.id, link.id);
          setVersionLinks((previous) => previous.filter((entry) => entry.id !== link.id));
        })}>移除</button></li>)}</ul>
        <select id={`version-${item.id}`} data-testid="detail-fix-version-select" value="" disabled={busy} className={input} onChange={(event) => {
          const versionId = event.target.value;
          if (versionId) void change(async () => {
            const response = await versionsApi.addWorkItemVersion(item.id, { version_id: versionId, version_type: 'fix' });
            setVersionLinks((previous) => [...previous, response.data]);
          });
        }}><option value="">添加修复版本</option>{versions.filter((entry) => !versionLinks.some((link) => link.version_type === 'fix' && link.version_id === entry.id)).map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}</select>
      </div>
    </>}
  </section>;
}
