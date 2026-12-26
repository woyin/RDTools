import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import ActionDialog from '../../components/ActionDialog';

function Harness({ busy = false, onConfirm = vi.fn(), onCancel = vi.fn() }: {
  busy?: boolean;
  onConfirm?: () => void;
  onCancel?: () => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button type="button" onClick={() => setOpen(true)}>打开确认</button>
      <ActionDialog
        open={open}
        role="alertdialog"
        title="确认删除规则"
        description="删除后无法恢复。"
        confirmLabel="确认删除"
        busyLabel="删除中…"
        cancelLabel="取消"
        tone="danger"
        busy={busy}
        onConfirm={onConfirm}
        onCancel={() => { onCancel(); setOpen(false); }}
      />
    </div>
  );
}

describe('ActionDialog', () => {
  it('manages focus, cancels with Escape and returns focus to the trigger', async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn();
    render(<Harness onCancel={onCancel} />);

    const trigger = screen.getByRole('button', { name: '打开确认' });
    await user.click(trigger);
    const dialog = screen.getByRole('alertdialog', { name: '确认删除规则' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(dialog).toHaveTextContent('删除后无法恢复。');
    expect(screen.getByRole('button', { name: '取消' })).toHaveFocus();

    await user.tab();
    expect(screen.getByRole('button', { name: '确认删除' })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole('button', { name: '取消' })).toHaveFocus();

    await user.keyboard('{Escape}');
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it('prevents duplicate confirmation while busy and ignores Escape while busy', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(<Harness busy onConfirm={onConfirm} onCancel={onCancel} />);

    await user.click(screen.getByRole('button', { name: '打开确认' }));
    const confirm = screen.getByRole('button', { name: '删除中…' });
    expect(confirm).toBeDisabled();
    await user.click(confirm);
    await user.keyboard('{Escape}');
    expect(onConfirm).not.toHaveBeenCalled();
    expect(onCancel).not.toHaveBeenCalled();
    expect(screen.getByRole('alertdialog')).toBeInTheDocument();
  });

  it('calls onConfirm once and supports primary confirmation dialogs', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(<Harness onConfirm={onConfirm} />);

    await user.click(screen.getByRole('button', { name: '打开确认' }));
    await user.click(screen.getByRole('button', { name: '确认删除' }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});
