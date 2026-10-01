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
    localStorage.clear();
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

  it('opens quick create on c', () => {
    const quickCreate = vi.fn();
    document.addEventListener('rdtools:quick-create', quickCreate);
    render();
    act(() => {
      fireKey('c');
    });
    expect(quickCreate).toHaveBeenCalledOnce();
    expect(navigateMock).not.toHaveBeenCalled();
    document.removeEventListener('rdtools:quick-create', quickCreate);
  });

  it('does not trigger shortcuts while an input is focused', () => {
    const input = document.createElement('input');
    document.body.append(input);
    input.focus();
    const quickCreate = vi.fn();
    document.addEventListener('rdtools:quick-create', quickCreate);
    render();
    act(() => {
      fireKey('c');
      fireKey('g');
      fireKey('b');
      fireKey('?');
    });
    expect(quickCreate).not.toHaveBeenCalled();
    expect(navigateMock).not.toHaveBeenCalled();
    input.remove();
    document.removeEventListener('rdtools:quick-create', quickCreate);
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

  it('routes g+b, g+l and g+i through the selected project', () => {
    localStorage.setItem('selectedProjectId', 'project-1');
    localStorage.setItem('selectedProjectKey', 'DEMO');
    render();

    act(() => { fireKey('g'); fireKey('b'); });
    act(() => { fireKey('g'); fireKey('l'); });
    act(() => { fireKey('g'); fireKey('i'); });

    expect(navigateMock.mock.calls).toEqual([
      ['/projects/DEMO/board'],
      ['/projects/DEMO/backlog'],
      ['/work-items?project_id=project-1'],
    ]);
  });
});
