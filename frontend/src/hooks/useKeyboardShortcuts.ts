/**
 * useKeyboardShortcuts — Global keyboard shortcuts hook.
 */
import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { useNavigate, type NavigateFunction } from 'react-router-dom';

const isInputFocused = (): boolean => {
  const el = document.activeElement;
  if (!el) return false;
  const tag = el.tagName.toLowerCase();
  return tag === 'input' || tag === 'textarea' || tag === 'select'
    || (el instanceof HTMLElement && el.isContentEditable);
};

const GOTO_ROUTES: Record<string, string> = {
  d: '/dashboard',
  w: '/work-items',
  p: '/projects',
  i: '/work-items',
  a: '/ai',
  s: '/sprints',
  r: '/requirements',
  k: '/wiki',
  m: '/my-work',
  n: '/notifications',
};

function handleShortcutKey(
  e: KeyboardEvent,
  navigate: NavigateFunction,
  setShowHelp: Dispatch<SetStateAction<boolean>>,
): void {
  switch (e.key) {
    case 'c':
      if (!isInputFocused()) {
        document.dispatchEvent(new CustomEvent('rdtools:quick-create'));
        e.preventDefault();
      }
      break;
    case '/':
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', metaKey: true, bubbles: true }));
      e.preventDefault();
      break;
    case '?':
      if (!isInputFocused()) { setShowHelp(v => !v); e.preventDefault(); }
      break;
    default:
      break;
  }
}

export default function useKeyboardShortcuts() {
  const navigate = useNavigate();
  const [showHelp, setShowHelp] = useState(false);
  const pendingKey = useRef<string | null>(null);
  const pendingTimer = useRef<number | null>(null);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (isInputFocused() && !e.metaKey && !e.ctrlKey) return;
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') return;

      if (pendingKey.current === 'g') {
        if (pendingTimer.current !== null) clearTimeout(pendingTimer.current);
        pendingKey.current = null;
        const selectedProjectId = localStorage.getItem('selectedProjectId');
        const selectedProjectKey = localStorage.getItem('selectedProjectKey');
        const projectRoute = selectedProjectId && selectedProjectKey
          ? {
              b: `/projects/${selectedProjectKey}/board`,
              l: `/projects/${selectedProjectKey}/backlog`,
              i: `/work-items?project_id=${encodeURIComponent(selectedProjectId)}`,
            }[e.key]
          : undefined;
        const route = projectRoute || GOTO_ROUTES[e.key];
        if (route) { navigate(route); e.preventDefault(); }
        return;
      }

      if (e.key === 'g') {
        pendingKey.current = 'g';
        pendingTimer.current = window.setTimeout(() => { pendingKey.current = null; }, 1500);
        e.preventDefault();
        return;
      }

      handleShortcutKey(e, navigate, setShowHelp);
    };
    document.addEventListener('keydown', handler);
    return () => {
      document.removeEventListener('keydown', handler);
      if (pendingTimer.current !== null) clearTimeout(pendingTimer.current);
    };
  }, [navigate]);

  return { showHelp, setShowHelp };
}

export const SHORTCUTS = [
  { keys: ['⌘/Ctrl', 'K'], description: '打开命令面板（搜索）' },
  { keys: ['c'], description: '快速创建事项' },
  { keys: ['/'], description: '聚焦搜索' },
  { keys: ['g', 'b'], description: '前往当前项目看板' },
  { keys: ['g', 'l'], description: '前往当前项目 Backlog' },
  { keys: ['g', 'i'], description: '前往当前项目事项' },
  { keys: ['g', 'd'], description: '前往仪表盘' },
  { keys: ['g', 'w'], description: '前往工作项' },
  { keys: ['g', 'p'], description: '前往项目' },
  { keys: ['g', 'a'], description: 'AI 助手' },
  { keys: ['g', 's'], description: '前往迭代' },
  { keys: ['g', 'r'], description: '前往需求' },
  { keys: ['g', 'k'], description: '前往知识库' },
  { keys: ['g', 'm'], description: '前往我的工作' },
  { keys: ['g', 'n'], description: '前往通知' },
  { keys: ['?'], description: '显示快捷键帮助' },
];
