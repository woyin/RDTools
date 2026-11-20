import { useState } from 'react';
import { Loader2 } from 'lucide-react';
import { describeApiError } from '../../lib/apiError';

/** F4: post-adoption quality signal. The caller owns the request; this
 * component only reports the user's choice, so it stays usable for both the
 * draft and the schedule receipt. */
export type AdoptionFeedbackValue = {
  usefulness: 'useful' | 'not_useful';
  reason: string | null;
};

type Props = {
  onSubmit: (value: AdoptionFeedbackValue) => Promise<void> | void;
  title?: string;
};

const MAX_REASON_LENGTH = 200;

function messageFor(error: unknown): string {
  return describeApiError(error, '反馈提交失败，请稍后重试。');
}

export default function AdoptionFeedbackPrompt({ onSubmit, title = '这次 AI 建议对你有用吗？' }: Props) {
  const [usefulness, setUsefulness] = useState<'useful' | 'not_useful' | null>(null);
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [submitted, setSubmitted] = useState(false);

  const submit = async () => {
    if (!usefulness || submitting) return;
    setSubmitting(true);
    setError('');
    try {
      const trimmed = reason.trim();
      await onSubmit({ usefulness, reason: trimmed ? trimmed.slice(0, MAX_REASON_LENGTH) : null });
      setSubmitted(true);
    } catch (failure) {
      // Keep the user's choice and text so a retry does not lose input.
      setError(messageFor(failure));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="rounded border border-gray-200 bg-gray-50 p-3 dark:border-gray-700 dark:bg-gray-900/40" role="group" aria-label="采纳质量反馈">
      <p className="text-sm font-medium text-gray-700 dark:text-gray-200">{title}</p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button
          type="button"
          aria-pressed={usefulness === 'useful'}
          disabled={submitting || submitted}
          onClick={() => setUsefulness('useful')}
          className={`rounded border px-3 py-1.5 text-sm disabled:opacity-50 ${usefulness === 'useful' ? 'border-green-600 bg-green-50 text-green-800' : 'border-gray-300 bg-white text-gray-700'}`}
        >
          有用
        </button>
        <button
          type="button"
          aria-pressed={usefulness === 'not_useful'}
          disabled={submitting || submitted}
          onClick={() => setUsefulness('not_useful')}
          className={`rounded border px-3 py-1.5 text-sm disabled:opacity-50 ${usefulness === 'not_useful' ? 'border-amber-600 bg-amber-50 text-amber-800' : 'border-gray-300 bg-white text-gray-700'}`}
        >
          没用
        </button>
      </div>
      <label className="mt-2 block text-xs text-gray-600 dark:text-gray-300">
        原因（可选，最多 200 字）
        <textarea
          aria-label="反馈原因"
          value={reason}
          maxLength={MAX_REASON_LENGTH}
          disabled={submitting || submitted}
          onChange={(event) => setReason(event.target.value.slice(0, MAX_REASON_LENGTH))}
          rows={2}
          className="mt-1 w-full rounded border border-gray-300 px-2 py-1 text-sm disabled:opacity-50 dark:bg-gray-700"
        />
      </label>
      <p className="mt-1 text-xs text-gray-500">请不要粘贴客户数据、凭据或个人信息。</p>
      <div className="mt-2 flex items-center gap-2">
        <button
          type="button"
          disabled={!usefulness || submitting || submitted}
          onClick={() => void submit()}
          className="inline-flex items-center gap-1.5 rounded bg-indigo-600 px-3 py-1.5 text-sm text-white disabled:opacity-50"
        >
          {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          提交反馈
        </button>
        {submitted && <span role="status" className="text-xs text-green-700">已记录反馈，谢谢。</span>}
      </div>
      {error && <p role="alert" className="mt-2 text-xs text-red-700">{error}</p>}
    </div>
  );
}
