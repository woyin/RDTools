/**
 * useKeyboardShortcuts — Global keyboard shortcuts hook.
 */
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';

const isInputFocused = () => {
  const el = document.activeElement;
  if (!el) return false;
  const tag = el.tagName.toLowerCase();
  return tag === 'input' || tag === 'textarea' || tag === 'select' || el.isContentEditable;
};

export default function useKeyboardShortcuts() {
  const navigate = useNavigate();
  const [showHelp, setShowHelp] = useState(false);
  const pendingKey = useRef(null);
  const pendingTimer = useRef(null);

  useEffect(() => {
    const handler = (e) => {
      if (isInputFocused() && !e.metaKey && !e.ctrlKey) return;
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') return;

      if (pendingKey.current === 'g') {
        clearTimeout(pendingTimer.current);
        pendingKey.current = null;
        const map = { d: '/dashboard', w: '/work-items', p: '/projects', i: '/issues', a: '/ai', s: '/sprints', r: '/requirements', k: '/wiki', m: '/metrics', n: '/notifications' };
        if (map[e.key]) { navigate(map[e.key]); e.preventDefault(); }
        return;
      }

      switch (e.key) {
        case 'g':
          pendingKey.current = 'g';
          pendingTimer.current = setTimeout(() => { pendingKey.current = null; }, 1500);
          e.preventDefault();
          break;
        case 'c':
          if (!isInputFocused()) { navigate('/work-items?create=1'); e.preventDefault(); }
          break;
        case '/':
          document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', metaKey: true, bubbles: true }));
          e.preventDefault();
          break;
        case '?':
          if (!isInputFocused()) { setShowHelp(v => !v); e.preventDefault(); }
          break;
      }
    };
    document.addEventListener('keydown', handler);
    return () => { document.removeEventListener('keydown', handler); clearTimeout(pendingTimer.current); };
  }, [navigate]);

  return { showHelp, setShowHelp };
}

export const SHORTCUTS = [
  { keys: ['⌘/Ctrl', 'K'], description: '打开命令面板（搜索）' },
  { keys: ['c'], description: '创建新工作项' },
  { keys: ['/'], description: '聚焦搜索' },
  { keys: ['g', 'd'], description: '前往仪表盘' },
  { keys: ['g', 'w'], description: '前往工作项' },
  { keys: ['g', 'p'], description: '前往项目' },
  { keys: ['g', 'i'], description: '前往问题' },
  { keys: ['g', 'a'], description: 'AI 助手' },
  { keys: ['g', 's'], description: '前往迭代' },
  { keys: ['g', 'r'], description: '前往需求' },
  { keys: ['g', 'k'], description: '前往知识库' },
  { keys: ['g', 'm'], description: '前往指标' },
  { keys: ['g', 'n'], description: '前往通知' },
  { keys: ['?'], description: '显示快捷键帮助' },
];
