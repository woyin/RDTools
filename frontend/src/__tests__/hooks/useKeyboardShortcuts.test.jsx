import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, renderHook } from '@testing-library/react';

const navigateMock = vi.fn();

vi.mock('react-router-dom', () => ({
  useNavigate: () => navigateMock,
}));

import useKeyboardShortcuts from '../../hooks/useKeyboardShortcuts';

function render() {
  return renderHook(() => useKeyboardShortcuts());
}

function fireKey(key, opts = {}) {
  document.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, ...opts }));
}

describe('useKeyboardShortcuts', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
  });

  it('navigates on g+d sequence', () => {
    render();
    act(() => {
      fireKey('g');
      fireKey('d');
    });
    expect(navigateMock).toHaveBeenCalledWith('/dashboard');
  });

  it('navigates to work items on c', () => {
    render();
    act(() => {
      fireKey('c');
    });
    expect(navigateMock).toHaveBeenCalledWith('/work-items?create=1');
  });

  it('toggles help on ?', () => {
    const { result } = render();
    act(() => {
      fireKey('?');
    });
    expect(result.current.showHelp).toBe(true);
    act(() => {
      fireKey('?');
    });
    expect(result.current.showHelp).toBe(false);
  });

  it('resets pending g after timeout', () => {
    render();
    act(() => {
      fireKey('g');
    });
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    act(() => {
      fireKey('d');
    });
    expect(navigateMock).not.toHaveBeenCalled();
  });
});
