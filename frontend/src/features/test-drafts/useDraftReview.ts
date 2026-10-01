/** Review-state module for one AI test-case draft (D07).
 *
 * Owns the editable entries, the selection, the stable operation id, and
 * the save/adopt/reject actions against the versioned draft API. UI state
 * is only advanced from backend receipts; conflicts surface a reload
 * affordance instead of guessing.
 */
import { useCallback, useRef, useState } from 'react';
import { testCasesApi } from '../../api/client';
import type { DraftAcceptanceItem, DraftConflictState, DraftDecisionResult, DraftReviewItem } from './types';

function makeOperationId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return crypto.randomUUID();
  }
  return `op-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

interface ServerDraftItem {
  item_id?: string | null;
  title?: string;
  steps?: string | null;
  expected_result?: string | null;
  covered_acceptance_item_ids?: string[];
}

type ServerDraftPayload = { test_cases?: ServerDraftItem[]; acceptance_items?: DraftAcceptanceItem[] };

export function itemsFromServer(payload: ServerDraftPayload | undefined): DraftReviewItem[] {
  const cases = payload?.test_cases ?? [];
  return cases.map((item) => ({
    item_id: item.item_id ?? null,
    title: item.title ?? '',
    steps: item.steps ?? '',
    expected_result: item.expected_result ?? '',
    covered_acceptance_item_ids: item.covered_acceptance_item_ids ?? [],
    selected: true,
  }));
}

export interface DraftReview {
  draftId: string | null;
  revision: number | null;
  items: DraftReviewItem[];
  coverageItems: DraftAcceptanceItem[];
  operationId: string;
  saving: boolean;
  adopting: boolean;
  rejecting: boolean;
  error: string;
  conflict: DraftConflictState;
  /** Set after a successful adopt; carries backend case ids only. */
  decision: DraftDecisionResult | null;
  rejected: boolean;
  load: (draftId: string) => Promise<void>;
  editItem: (index: number, field: 'title' | 'steps' | 'expected_result', value: string) => void;
  toggleItem: (index: number) => void;
  toggleCoverage: (index: number, acceptanceItemId: string) => void;
  save: () => Promise<boolean>;
  adopt: () => Promise<DraftDecisionResult | null>;
  reject: (reason: string) => Promise<boolean>;
  reloadAfterConflict: () => Promise<void>;
  reset: () => void;
}

export function useDraftReview(onChanged: () => Promise<void> | void): DraftReview {
  const [draftId, setDraftId] = useState<string | null>(null);
  const [revision, setRevision] = useState<number | null>(null);
  const [items, setItems] = useState<DraftReviewItem[]>([]);
  const [coverageItems, setCoverageItems] = useState<DraftAcceptanceItem[]>([]);
  const operationIdRef = useRef<string>(makeOperationId());
  // Synchronous re-entry guard: state alone is stale for a same-tick
  // double click, which would fire the decision twice.
  const busyRef = useRef(false);
  const [saving, setSaving] = useState(false);
  const [adopting, setAdopting] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [error, setError] = useState('');
  const [conflict, setConflict] = useState<DraftConflictState>('none');
  const [decision, setDecision] = useState<DraftDecisionResult | null>(null);
  const [rejected, setRejected] = useState(false);

  const load = useCallback(async (targetId: string) => {
    operationIdRef.current = makeOperationId();
    setDecision(null);
    setRejected(false);
    setError('');
    setConflict('none');
    try {
      const res = await testCasesApi.getDraft(targetId);
      setDraftId(res.data.id);
      setRevision(res.data.revision ?? 1);
      setItems(itemsFromServer(res.data.payload));
      setCoverageItems(res.data.payload.acceptance_items ?? []);
    } catch {
      setError('草稿加载失败，可能已被处理或无权访问');
    }
  }, []);

  const editItem = useCallback((index: number, field: 'title' | 'steps' | 'expected_result', value: string) => {
    setItems((prev) => prev.map((item, i) => (i === index ? { ...item, [field]: value } : item)));
  }, []);

  const toggleItem = useCallback((index: number) => {
    setItems((prev) => prev.map((item, i) => (i === index ? { ...item, selected: !item.selected } : item)));
  }, []);

  const toggleCoverage = useCallback((index: number, acceptanceItemId: string) => {
    setItems((prev) => prev.map((item, i) => {
      if (i !== index) return item;
      const current = new Set(item.covered_acceptance_item_ids);
      if (current.has(acceptanceItemId)) current.delete(acceptanceItemId);
      else current.add(acceptanceItemId);
      return { ...item, covered_acceptance_item_ids: [...current] };
    }));
  }, []);

  const save = useCallback(async (): Promise<boolean> => {
    if (!draftId || revision === null || busyRef.current) return false;
    busyRef.current = true;
    setSaving(true);
    setError('');
    try {
      const res = await testCasesApi.updateDraft(draftId, {
        expected_revision: revision,
        items: items.map((item) => ({
          item_id: item.item_id,
          title: item.title,
          steps: item.steps || null,
          expected_result: item.expected_result || null,
          covered_acceptance_item_ids: item.covered_acceptance_item_ids,
        })),
      });
      // State advances only from the backend receipt.
      setRevision(res.data.revision);
      setItems(itemsFromServer(res.data.payload));
      setCoverageItems(res.data.payload.acceptance_items ?? []);
      await onChanged();
      return true;
    } catch (err) {
      const status = (err as { response?: { status?: number } }).response?.status;
      if (status === 409) {
        setConflict('conflict');
        setError('草稿已被其他人更新（或已处理），请重新加载后继续');
      } else {
        setError('保存失败，编辑内容仍保留在本页');
      }
      return false;
    } finally {
      busyRef.current = false;
      setSaving(false);
    }
  }, [draftId, revision, items, onChanged]);

  const adopt = useCallback(async (): Promise<DraftDecisionResult | null> => {
    if (!draftId || busyRef.current) return null;
    busyRef.current = true;
    setAdopting(true);
    setError('');
    try {
      const selectedIds = items.filter((item) => item.selected && item.item_id).map((item) => item.item_id as string);
      const res = await testCasesApi.adoptDraft(draftId, {
        item_ids: selectedIds.length > 0 && selectedIds.length < items.length ? selectedIds : selectedIds,
        expected_revision: revision,
        operation_id: operationIdRef.current,
      });
      const result: DraftDecisionResult = {
        draftId,
        adoptedCaseIds: (res.data.adopted_case_ids ?? []).map(String),
        replayed: Boolean(res.data.replayed),
      };
      setDecision(result);
      setConflict('decided');
      await onChanged();
      return result;
    } catch (err) {
      const status = (err as { response?: { status?: number } }).response?.status;
      if (status === 409) {
        setConflict('conflict');
        setError('草稿已被其他人处理，请重新加载查看最新状态');
      } else {
        setError('采纳失败，请稍后重试');
      }
      return null;
    } finally {
      busyRef.current = false;
      setAdopting(false);
    }
  }, [draftId, items, revision, onChanged]);

  const reject = useCallback(async (reason: string): Promise<boolean> => {
    if (!draftId || busyRef.current) return false;
    busyRef.current = true;
    setRejecting(true);
    setError('');
    try {
      await testCasesApi.rejectDraft(draftId, {
        feedback: reason || null,
        operation_id: operationIdRef.current,
        expected_revision: revision,
      });
      setConflict('decided');
      setRejected(true);
      await onChanged();
      return true;
    } catch (err) {
      const status = (err as { response?: { status?: number } }).response?.status;
      if (status === 409) {
        setConflict('conflict');
        setError('草稿已被其他人处理，请重新加载查看最新状态');
      } else {
        // The draft remains pending; nothing was decided.
        setError('拒绝失败，草稿仍保留在待处理列表');
      }
      return false;
    } finally {
      busyRef.current = false;
      setRejecting(false);
    }
  }, [draftId, revision, onChanged]);

  const reloadAfterConflict = useCallback(async () => {
    if (!draftId) return;
    await load(draftId);
  }, [draftId, load]);

  const reset = useCallback(() => {
    setDraftId(null);
    setRevision(null);
    setItems([]);
    setCoverageItems([]);
    setError('');
    setConflict('none');
    setDecision(null);
    setRejected(false);
    operationIdRef.current = makeOperationId();
  }, []);

  return {
    draftId, revision, items, coverageItems, operationId: operationIdRef.current,
    saving, adopting, rejecting, error, conflict, decision, rejected,
    load, editItem, toggleItem, toggleCoverage, save, adopt, reject, reloadAfterConflict, reset,
  };
}
