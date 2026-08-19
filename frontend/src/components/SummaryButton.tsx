import { useState } from 'react';
import { FileText, Loader2, X, Check, ChevronRight } from 'lucide-react';
import { aiApi } from '../api/client';

type SummaryData = { summary?: string; key_points?: string[] };

export default function SummaryButton({ text, label = '摘要' }: { text: string; label?: string }) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [summary, setSummary] = useState<SummaryData | null>(null);

  const handleSummarize = async () => {
    if (summary) { setOpen(true); return; }
    setLoading(true);
    try {
      const { data } = await aiApi.summarize({ text, max_length: 'medium' });
      setSummary(data);
      setOpen(true);
    } catch (err) {
      console.warn('Summarize failed:', err);
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <button
        type="button"
        onClick={handleSummarize}
        disabled={loading || !text}
        className="inline-flex items-center gap-1.5 text-xs text-indigo-600 hover:text-indigo-800 font-medium disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
      >
        {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}
        {label}
      </button>

      {open && summary && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30" onClick={() => setOpen(false)}>
          <div className="bg-white rounded-xl shadow-xl max-w-lg w-full mx-4 max-h-[70vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between px-5 py-4 border-b border-gray-100">
              <h3 className="text-sm font-semibold text-gray-900">AI 内容摘要</h3>
              <button type="button" onClick={() => setOpen(false)} className="text-gray-400 hover:text-gray-600 transition-colors">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="px-5 py-4 space-y-4">
              <div>
                <p className="text-sm text-gray-700 leading-relaxed">{summary.summary}</p>
              </div>
              {summary.key_points && summary.key_points.length > 0 && (
                <div className="border-t border-gray-100 pt-3">
                  <h4 className="text-xs font-semibold text-gray-500 uppercase tracking-wider mb-2">关键要点</h4>
                  <ul className="space-y-2">
                    {summary.key_points.map((point, i) => (
                      <li key={i} className="flex items-start gap-2 text-sm text-gray-700">
                        <Check className="w-4 h-4 text-green-500 mt-0.5 shrink-0" />
                        <span>{point}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
