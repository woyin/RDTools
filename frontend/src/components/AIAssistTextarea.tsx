import { useState } from 'react';
import { Loader2, Sparkles, RefreshCw, Languages, FileText, CheckCircle, Type } from 'lucide-react';
import { aiApi } from '../api/client';
import useAIStatus, { AI_UNCONFIGURED_REASON } from '../hooks/useAIStatus';

const ACTIONS = [
  { key: 'improve', label: '改进', icon: Sparkles },
  { key: 'simplify', label: '简化', icon: RefreshCw },
  { key: 'translate_en', label: '翻译英文', icon: Languages },
  { key: 'translate_zh', label: '翻译中文', icon: Languages },
  { key: 'generate', label: '生成', icon: FileText },
  { key: 'fix_grammar', label: '修正语法', icon: CheckCircle },
];

type AIAssistTextareaProps = {
  value: string;
  onChange: (value: { target: { value: string } }) => void;
  placeholder?: string;
  rows?: number;
  label?: string;
  context?: string;
  className?: string;
};

export default function AIAssistTextarea({
  value,
  onChange,
  placeholder,
  rows = 4,
  label,
  context,
  className = '',
}: AIAssistTextareaProps) {
  const [loading, setLoading] = useState<Set<string>>(new Set());
  const { status } = useAIStatus();
  const aiUnavailable = status !== null && !status.configured;

  const handleAction = async (actionKey: string) => {
    if (loading.size > 0) return;

    setLoading((prev) => {
      const next = new Set(prev);
      next.add(actionKey);
      return next;
    });

    try {
      const { data } = await aiApi.assist({
        text: value,
        action: actionKey,
        context,
      });
      onChange({ target: { value: data.result } });
    } catch (err) {
      console.warn('AI assist failed:', err);
    } finally {
      setLoading((prev) => {
        const next = new Set(prev);
        next.delete(actionKey);
        return next;
      });
    }
  };

  const isLoading = loading.size > 0;

  return (
    <div className={`space-y-2 ${className}`}>
      {label && (
        <label className="block text-sm font-medium text-gray-700">
          {label}
        </label>
      )}
      <textarea
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        rows={rows}
        className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent resize-y"
      />
      <div className="flex flex-wrap gap-1.5">
        {ACTIONS.map(({ key, label: actionLabel, icon: Icon }) => {
          const active = loading.has(key);
          return (
            <button
              key={key}
              type="button"
              onClick={() => handleAction(key)}
              disabled={isLoading || aiUnavailable}
              title={aiUnavailable ? AI_UNCONFIGURED_REASON : undefined}
              className="inline-flex items-center gap-1 px-2 py-1 text-xs rounded border border-gray-300 text-gray-600 hover:bg-gray-100 transition disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {active ? (
                <Loader2 className="w-3 h-3 animate-spin" />
              ) : (
                <Icon className="w-3 h-3" />
              )}
              <span>{actionLabel}</span>
            </button>
          );
        })}
      </div>
      {aiUnavailable && (
        <p className="text-xs text-amber-600" role="note">{AI_UNCONFIGURED_REASON}</p>
      )}
    </div>
  );
}
