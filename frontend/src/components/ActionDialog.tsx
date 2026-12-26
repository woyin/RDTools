import { useEffect, useId, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

export type ActionDialogProps = {
  open: boolean;
  title: string;
  description?: ReactNode;
  children?: ReactNode;
  confirmLabel?: string;
  busyLabel?: string;
  cancelLabel?: string;
  busy?: boolean;
  tone?: 'danger' | 'primary' | 'default';
  role?: 'alertdialog' | 'dialog';
  /** 可选：将标题、内容与按钮包在具名 region 中，兼容既有预览区域语义。 */
  regionLabel?: string;
  onConfirm: () => void;
  onCancel: () => void;
};

const focusableSelector = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',');

const toneClass = {
  danger: 'bg-red-600 text-white hover:bg-red-700 focus-visible:ring-red-500',
  primary: 'bg-indigo-600 text-white hover:bg-indigo-700 focus-visible:ring-indigo-500',
  default: 'bg-gray-800 text-white hover:bg-gray-900 focus-visible:ring-gray-500',
};

/** 可复用的确认/操作弹窗：焦点管理、Esc 取消、忙态防重与焦点归还。 */
export function ActionDialog({
  open,
  title,
  description,
  children,
  confirmLabel = '确认',
  busyLabel = '处理中…',
  cancelLabel = '取消',
  busy = false,
  tone = 'default',
  role = 'alertdialog',
  regionLabel,
  onConfirm,
  onCancel,
}: ActionDialogProps) {
  const titleId = useId();
  const descriptionId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const busyRef = useRef(busy);
  const onCancelRef = useRef(onCancel);

  useEffect(() => {
    busyRef.current = busy;
    onCancelRef.current = onCancel;
  }, [busy, onCancel]);

  useEffect(() => {
    if (!open) return;
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    cancelRef.current?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        if (!busyRef.current) onCancelRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const container = dialogRef.current;
      if (!container) return;
      const focusable = Array.from(container.querySelectorAll<HTMLElement>(focusableSelector))
        .filter((element) => !element.hasAttribute('disabled') && element.getAttribute('aria-hidden') !== 'true');
      if (focusable.length === 0) {
        event.preventDefault();
        container.focus();
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const active = document.activeElement;
      if (event.shiftKey) {
        if (active === first || !container.contains(active)) {
          event.preventDefault();
          last.focus();
        }
      } else if (active === last || !container.contains(active)) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      if (previousFocus?.isConnected) previousFocus.focus();
    };
  }, [open]);

  if (!open) return null;

  const body = (
    <>
      <h2 id={titleId} className="text-lg font-semibold text-gray-800 dark:text-gray-100">{title}</h2>
      {description && (
        <div id={descriptionId} className="mt-2 text-sm text-gray-600 dark:text-gray-300">{description}</div>
      )}
      {children && <div className="mt-3 text-sm text-gray-700 dark:text-gray-200">{children}</div>}
      <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <button
          ref={cancelRef}
          type="button"
          onClick={() => { if (!busy) onCancel(); }}
          disabled={busy}
          className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-700 hover:bg-gray-50 disabled:opacity-60 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-100 dark:hover:bg-gray-600"
        >
          {cancelLabel}
        </button>
        <button
          type="button"
          onClick={() => { if (!busy) onConfirm(); }}
          disabled={busy}
          className={`rounded-lg px-3 py-2 text-sm font-medium disabled:opacity-60 ${toneClass[tone]}`}
        >
          {busy ? busyLabel : confirmLabel}
        </button>
      </div>
    </>
  );

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onCancel();
      }}
    >
      <div
        ref={dialogRef}
        role={role}
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        tabIndex={-1}
        className="max-h-[90vh] w-full max-w-md overflow-y-auto rounded-lg bg-white p-6 shadow-xl outline-none dark:bg-gray-800"
      >
        {regionLabel ? (
          <div role="region" aria-label={regionLabel}>{body}</div>
        ) : body}
      </div>
    </div>,
    document.body,
  );
}

export default ActionDialog;
