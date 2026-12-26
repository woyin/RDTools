/**
 * 演示状态存储：全部数据仅保存在本机浏览器 localStorage（命名空间 rdtools-demo:v1）。
 * 不发送任何网络请求；重置即清除该命名空间并恢复初始合成快照。
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { createInitialData, DATA_VERSION, STORAGE_KEY, STATUS_ORDER } from './dataset.js';

const DemoContext = createContext(null);

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function normalizeLoaded(parsed) {
  const base = createInitialData();
  if (!parsed || parsed.version !== DATA_VERSION) return { data: base, savedAt: null };
  if (!Array.isArray(parsed.workItems) || !Array.isArray(parsed.aiRecords)) return { data: base, savedAt: null };
  const workItems = parsed.workItems
    .filter((item) => item && typeof item.id === 'string')
    .map((item) => {
      const fallback = base.workItems.find((b) => b.id === item.id) || {};
      return {
        ...fallback,
        ...item,
        acceptance: Array.isArray(item.acceptance) ? item.acceptance : [],
        evidence: Array.isArray(item.evidence) ? item.evidence : [],
        labels: Array.isArray(item.labels) ? item.labels : [],
        status: STATUS_ORDER.includes(item.status) ? item.status : 'todo',
      };
    });
  const knownKeys = new Set(workItems.map((item) => item.key));
  const baseRecords = base.aiRecords.filter((r) => knownKeys.has(r.itemKey));
  const parsedRecords = parsed.aiRecords.filter((r) => r && knownKeys.has(r.itemKey));
  const aiRecords = parsedRecords.length ? parsedRecords : baseRecords;
  return {
    data: {
      ...base,
      workItems,
      aiRecords,
      // 保持基础元数据（项目/成员/迭代/燃尽基准）来自初始快照
      project: base.project,
      members: base.members,
      sprints: base.sprints,
      burndown: base.burndown,
    },
    savedAt: typeof parsed.savedAt === 'string' ? parsed.savedAt : null,
  };
}

function readInitial() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return { data: createInitialData(), savedAt: null };
    return normalizeLoaded(JSON.parse(raw));
  } catch {
    return { data: createInitialData(), savedAt: null };
  }
}

function nowLabel() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
}

function uid(prefix) {
  return prefix + '-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 7);
}

export function DemoProvider({ children }) {
  const initial = useMemo(() => readInitial(), []);
  const [data, setData] = useState(initial.data);
  const [savedAt, setSavedAt] = useState(initial.savedAt);

  useEffect(() => {
    try {
      window.localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ version: DATA_VERSION, savedAt, workItems: data.workItems, aiRecords: data.aiRecords }),
      );
    } catch {
      // localStorage 不可用（隐私模式等）时仅保留内存状态，不发起任何网络请求。
    }
  }, [data, savedAt]);

  const commit = useCallback((updater) => {
    setData((prev) => updater(prev));
    setSavedAt(nowLabel());
  }, []);

  const updateWorkItem = useCallback((id, patch) => {
    commit((prev) => ({
      ...prev,
      workItems: prev.workItems.map((item) => (item.id === id ? { ...item, ...patch, updatedAt: nowLabel() } : item)),
    }));
  }, [commit]);

  const moveWorkItem = useCallback((id, status) => {
    if (!STATUS_ORDER.includes(status)) return;
    commit((prev) => ({
      ...prev,
      workItems: prev.workItems.map((item) => (item.id === id ? { ...item, status, updatedAt: nowLabel() } : item)),
    }));
  }, [commit]);

  const addWorkItem = useCallback((input) => {
    const title = (input.title || '').trim();
    if (!title) return null;
    let createdId = null;
    commit((prev) => {
      const maxNum = prev.workItems.reduce((max, item) => {
        const n = Number(String(item.key).replace(/^\D+/, ''));
        return Number.isFinite(n) && n > max ? n : max;
      }, 0);
      const id = uid('w');
      createdId = id;
      const item = {
        id,
        key: 'DEMO-' + (maxNum + 1),
        type: input.type || 'story',
        title,
        description: input.description || '',
        status: 'todo',
        priority: input.priority || 'medium',
        assignee: input.assignee || 'u1',
        sprintId: input.sprintId || prev.project.currentSprintId,
        storyPoints: Number.isFinite(Number(input.storyPoints)) ? Number(input.storyPoints) : 1,
        labels: Array.isArray(input.labels) ? input.labels : [],
        acceptance: [],
        evidence: [],
        updatedAt: nowLabel(),
      };
      return { ...prev, workItems: [...prev.workItems, item] };
    });
    return createdId;
  }, [commit]);

  const addAcceptance = useCallback((itemId, text) => {
    const value = (text || '').trim();
    if (!value) return;
    commit((prev) => ({
      ...prev,
      workItems: prev.workItems.map((item) => (item.id === itemId
        ? { ...item, acceptance: [...item.acceptance, { id: uid('a'), text: value, passed: false }], updatedAt: nowLabel() }
        : item)),
    }));
  }, [commit]);

  const updateAcceptance = useCallback((itemId, accId, patch) => {
    commit((prev) => ({
      ...prev,
      workItems: prev.workItems.map((item) => (item.id === itemId
        ? { ...item, acceptance: item.acceptance.map((a) => (a.id === accId ? { ...a, ...patch } : a)), updatedAt: nowLabel() }
        : item)),
    }));
  }, [commit]);

  const removeAcceptance = useCallback((itemId, accId) => {
    commit((prev) => ({
      ...prev,
      workItems: prev.workItems.map((item) => (item.id === itemId
        ? { ...item, acceptance: item.acceptance.filter((a) => a.id !== accId), updatedAt: nowLabel() }
        : item)),
    }));
  }, [commit]);

  const addEvidence = useCallback((itemId, input) => {
    const title = (input.title || '').trim();
    if (!title) return;
    commit((prev) => ({
      ...prev,
      workItems: prev.workItems.map((item) => (item.id === itemId
        ? {
          ...item,
          evidence: [...item.evidence, {
            id: uid('e'),
            title,
            kind: input.kind || '测试记录',
            status: 'pending',
            note: (input.note || '').trim(),
          }],
          updatedAt: nowLabel(),
        }
        : item)),
    }));
  }, [commit]);

  const updateEvidence = useCallback((itemId, evId, patch) => {
    commit((prev) => ({
      ...prev,
      workItems: prev.workItems.map((item) => (item.id === itemId
        ? { ...item, evidence: item.evidence.map((e) => (e.id === evId ? { ...e, ...patch } : e)), updatedAt: nowLabel() }
        : item)),
    }));
  }, [commit]);

  const removeEvidence = useCallback((itemId, evId) => {
    commit((prev) => ({
      ...prev,
      workItems: prev.workItems.map((item) => (item.id === itemId
        ? { ...item, evidence: item.evidence.filter((e) => e.id !== evId), updatedAt: nowLabel() }
        : item)),
    }));
  }, [commit]);

  const updateAiRecord = useCallback((recordId, patch) => {
    commit((prev) => ({
      ...prev,
      aiRecords: prev.aiRecords.map((r) => (r.id === recordId ? { ...r, ...patch } : r)),
    }));
  }, [commit]);

  const resetAll = useCallback(() => {
    try {
      window.localStorage.removeItem(STORAGE_KEY);
    } catch {
      // 忽略存储不可用
    }
    setData(createInitialData());
    setSavedAt(null);
  }, []);

  const exportJson = useCallback(() => {
    return JSON.stringify(
      { exportedAt: nowLabel(), note: 'RDTools 公开演示合成数据（非真实数据）', workItems: data.workItems, aiRecords: data.aiRecords },
      null,
      2,
    );
  }, [data]);

  const value = useMemo(() => ({
    data,
    savedAt,
    updateWorkItem,
    moveWorkItem,
    addWorkItem,
    addAcceptance,
    updateAcceptance,
    removeAcceptance,
    addEvidence,
    updateEvidence,
    removeEvidence,
    updateAiRecord,
    resetAll,
    exportJson,
  }), [
    data, savedAt, updateWorkItem, moveWorkItem, addWorkItem, addAcceptance, updateAcceptance,
    removeAcceptance, addEvidence, updateEvidence, removeEvidence, updateAiRecord, resetAll, exportJson,
  ]);

  return <DemoContext.Provider value={value}>{children}</DemoContext.Provider>;
}

export function useDemo() {
  const ctx = useContext(DemoContext);
  if (!ctx) throw new Error('useDemo 必须在 DemoProvider 内使用');
  return ctx;
}

export { clone };
