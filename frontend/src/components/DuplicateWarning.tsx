import { useState, useEffect, useRef } from 'react';
import { AlertTriangle, X, ExternalLink } from 'lucide-react';
import { aiEnhancementApi } from '../api/client';

type DuplicateItem = { title?: string; status?: string; url?: string };

export default function DuplicateWarning({ title, description, entityType = 'work_item', projectId, threshold = 3 }: {
  title?: string;
  description?: string;
  entityType?: string;
  projectId?: string;
  threshold?: number;
}) {
  const [duplicates, setDuplicates] = useState<DuplicateItem[] | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const prevKey = useRef('');

  const searchKey = `${title}|${description}`;
  const visibleDuplicates = (title?.length ?? 0) >= 3 ? duplicates : null;

  useEffect(() => {
    if (!title || title.length < 3) return;
    if (searchKey === prevKey.current) return;
    prevKey.current = searchKey;

    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(async () => {
      try {
        const { data } = await aiEnhancementApi.detectDuplicates({
          text: `${title}\n${description || ''}`,
          project_id: projectId,
        });
        // 后端返回 { status, data: { duplicates: [...], total_checked } }
        const items: DuplicateItem[] = data?.data?.duplicates || [];
        if (items.length > 0) {
          setDuplicates(items.slice(0, threshold));
        } else {
          setDuplicates(null);
        }
      } catch {
        setDuplicates(null);
      }
    }, 600);
    return () => { if (timerRef.current) clearTimeout(timerRef.current); };
  }, [title, description, projectId, searchKey, threshold]);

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
            <span className="truncate flex-1">{item.title || 'Unknown'}</span>
            <span className="flex items-center gap-1 shrink-0 ml-2">
              {item.status && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-100 text-amber-600">{item.status}</span>
              )}
              {item.url && (
                <a href={item.url} target="_blank" rel="noopener noreferrer" className="text-amber-500 hover:text-amber-700">
                  <ExternalLink className="w-3 h-3" />
                </a>
              )}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
