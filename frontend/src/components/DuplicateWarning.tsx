import { useState, useEffect, useRef } from 'react';
import { AlertTriangle, X, ExternalLink } from 'lucide-react';
import { aiEnhancementApi, projectsApi, workItemsApi } from '../api/client';

type DuplicateItem = { id?: string; key?: string | null; title?: string; status?: string; url?: string; reason?: string };

export default function DuplicateWarning({ title, description, entityType = 'work_item', projectId, workItemId, onLinked, threshold = 3 }: {
  title?: string;
  description?: string;
  entityType?: string;
  projectId?: string;
  workItemId?: string;
  onLinked?: () => void;
  threshold?: number;
}) {
  const [duplicates, setDuplicates] = useState<DuplicateItem[] | null>(null);
  const [checkError, setCheckError] = useState('');
  const [enabled, setEnabled] = useState(false);
  const [linkingId, setLinkingId] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const prevKey = useRef('');

  const searchKey = `${title}|${description}`;
  const visibleDuplicates = (title?.length ?? 0) >= 3 ? duplicates : null;

  useEffect(() => {
    let active = true;
    setEnabled(false);
    setDuplicates(null);
    prevKey.current = '';
    if (!projectId || typeof projectsApi?.aiFeatures !== 'function') return () => { active = false; };
    projectsApi.aiFeatures(projectId).then((response) => {
      if (!active) return;
      const features = (response.data as { features?: { id: string; enabled: boolean }[] }).features || [];
      setEnabled(features.some((feature) => feature.id === 'duplicate.detect' && feature.enabled));
    }).catch(() => { if (active) setEnabled(false); });
    return () => { active = false; };
  }, [projectId]);

  useEffect(() => {
    if (!enabled || !projectId || !title || title.length < 3) return;
    if (searchKey === prevKey.current) return;
    prevKey.current = searchKey;
    setDuplicates(null);
    setCheckError('');

    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(async () => {
      try {
        const { data } = await aiEnhancementApi.detectDuplicates({
          text: `${title}\n${description || ''}`,
          project_id: projectId,
          // R4-D02: tell the backend which item is being edited so it can
          // exclude the item itself from candidates.
          ...(workItemId ? { current_work_item_id: workItemId } : {}),
        });
        // 后端返回 { status, data: { duplicates: [...], total_checked } }
        // R4-D02 兜底：即使后端漏排除，也绝不能把当前事项自身列为重复候选。
        const items: DuplicateItem[] = (data?.data?.duplicates || [])
          .filter((item: DuplicateItem) => !workItemId || item.id !== workItemId);
        if (items.length > 0) {
          setDuplicates(items.slice(0, threshold));
        } else {
          setDuplicates(null);
        }
      } catch {
        // R4-D01：查重失败绝不能静默当作“无重复”。
        // 明确报错并保留用户输入，等待下一次输入变化重试。
        setDuplicates(null);
        setCheckError('查重暂不可用，请稍后重试；已保留您的输入。');
      }
    }, 600);
    return () => { if (timerRef.current) clearTimeout(timerRef.current); };
  }, [enabled, title, description, projectId, searchKey, threshold]);

  const linkAsDuplicate = async (candidate: DuplicateItem) => {
    if (!workItemId || !candidate.id || linkingId) return;
    setLinkingId(candidate.id);
    setError('');
    setNotice('');
    try {
      await workItemsApi.links.create(workItemId, { link_type: 'duplicates', target_id: candidate.id });
      setNotice(`已关联重复事项${candidate.key ? ` ${candidate.key}` : ''}。`);
      onLinked?.();
    } catch {
      setError('关联失败；请检查事项权限或刷新后重试。');
    } finally {
      setLinkingId('');
    }
  };

  if (!enabled) return null;

  if (checkError && !visibleDuplicates?.length) {
    return (
      <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
        ⚠ {checkError}
      </div>
    );
  }

  if (!visibleDuplicates?.length) return null;

  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 space-y-2">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-sm font-medium text-amber-800">
          <AlertTriangle className="w-4 h-4" />
          检测到可能重复的{entityType === 'work_item' ? '事项' : '需求'}
        </div>
        <button type="button" onClick={() => setDuplicates(null)} className="text-amber-400 hover:text-amber-600">
          <X className="w-4 h-4" />
        </button>
      </div>
      <ul className="space-y-1.5">
        {visibleDuplicates.map((item, i) => (
          <li key={i} className="flex items-center justify-between text-xs text-amber-700 bg-white rounded px-2.5 py-1.5 border border-amber-100">
            <span className="min-w-0 flex-1 truncate">
              {item.key && <span className="mr-1 font-mono">{item.key}</span>}
              {item.title || '未知事项'}
              {item.reason && <span className="ml-1 text-amber-600">· {item.reason}</span>}
            </span>
            <span className="flex items-center gap-1 shrink-0 ml-2">
              {item.status && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-100 text-amber-600">{item.status}</span>
              )}
              {item.url && (
                <a href={item.url} target="_blank" rel="noopener noreferrer" className="text-amber-500 hover:text-amber-700">
                  <ExternalLink className="w-3 h-3" />
                </a>
              )}
              {workItemId && item.id && <button type="button" disabled={Boolean(linkingId)} onClick={() => void linkAsDuplicate(item)} className="rounded border border-amber-300 px-2 py-1 text-[10px] disabled:opacity-50">
                {linkingId === item.id ? '关联中…' : '关联为重复'}
              </button>}
            </span>
          </li>
        ))}
      </ul>
      {notice && <p role="status" className="text-xs text-green-800">{notice}</p>}
      {error && <p role="alert" className="text-xs text-red-700">{error}</p>}
    </div>
  );
}
