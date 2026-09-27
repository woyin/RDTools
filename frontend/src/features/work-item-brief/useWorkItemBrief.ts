/** Editable task-brief state for one selected work item (R06).
 *
 * Edits cover scope/constraints, the target repository, and structured
 * acceptance entries. Saves carry the item's expected_revision so a
 * concurrent edit conflicts instead of clobbering; a failed save keeps the
 * local content. Ideas without repo/acceptance stay saveable — the missing
 * pre-execution requirements are listed, never blocking a save.
 */
import { useCallback, useRef, useState } from 'react';
import { reposApi, workItemsApi } from '../../api/client';
import type { BriefFields, BriefSaveState, ClarificationEntry } from './types';

export interface BriefRepoOption {
  id: string;
  name: string;
}

export interface BriefItemInput {
  id: string;
  execution_constraints?: string | null;
  target_repository_id?: string | null;
  acceptance_items?: Array<{ id?: string | null; text?: string }> | null;
  clarification_questions?: ClarificationEntry[] | null;
  revision?: number | null;
  project_id?: string | null;
}

export interface WorkItemBrief {
  itemId: string | null;
  revision: number | null;
  fields: BriefFields;
  repos: BriefRepoOption[];
  missingRequirements: string[];
  saveState: BriefSaveState;
  error: string;
  load: (item: BriefItemInput) => Promise<void>;
  setConstraints: (value: string) => void;
  setRepository: (repositoryId: string | null) => void;
  setEntryText: (index: number, text: string) => void;
  addEntry: () => void;
  removeEntry: (index: number) => void;
  setClarificationAnswer: (index: number, answer: string) => void;
  save: () => Promise<boolean>;
  reset: () => void;
}

const EMPTY: BriefFields = {
  execution_constraints: '',
  target_repository_id: null,
  acceptance_items: [],
  clarification_questions: [],
};

const sameProjectRepoAllowed = (_repoId: string, _projectId: string) => true;

export function useWorkItemBrief(): WorkItemBrief {
  const [itemId, setItemId] = useState<string | null>(null);
  const [revision, setRevision] = useState<number | null>(null);
  const [fields, setFields] = useState<BriefFields>(EMPTY);
  const [repos, setRepos] = useState<BriefRepoOption[]>([]);
  const [saveState, setSaveState] = useState<BriefSaveState>('idle');
  const [error, setError] = useState('');
  const projectIdRef = useRef<string | null>(null);

  const load = useCallback(async (item: BriefItemInput): Promise<void> => {
    setItemId(item.id);
    setRevision(item.revision ?? 1);
    setSaveState('idle');
    setError('');
    setFields({
      execution_constraints: item.execution_constraints ?? '',
      target_repository_id: item.target_repository_id ?? null,
      acceptance_items: (item.acceptance_items ?? []).map((entry: { id?: string | null; text?: string }) => ({
        id: entry.id ?? null,
        text: entry.text ?? '',
      })),
      clarification_questions: (item.clarification_questions ?? []).map((entry) => ({
        ...entry,
        answer: entry.answer ?? '',
      })),
    });
    // Repository options follow the item's project; a project switch therefore
    // drops a stale selection naturally (options no longer contain it).
    const projectId = item.project_id ?? null;
    if (projectId && projectId !== projectIdRef.current) {
      setFields((current) =>
        current.target_repository_id &&
        !sameProjectRepoAllowed(current.target_repository_id, projectId)
          ? { ...current, target_repository_id: null }
          : current,
      );
      projectIdRef.current = projectId;
      try {
        const res = await reposApi.list(projectId);
        setRepos((res.data ?? []).map((repo: { id: string; name: string }) => ({ id: String(repo.id), name: repo.name })));
      } catch {
        setRepos([]);
      }
    }
  }, []);

  const setConstraints = useCallback((value: string) => {
    setFields((current) => ({ ...current, execution_constraints: value }));
  }, []);

  const setRepository = useCallback((repositoryId: string | null) => {
    setFields((current) => ({ ...current, target_repository_id: repositoryId }));
  }, []);

  const setEntryText = useCallback((index: number, text: string) => {
    setFields((current) => ({
      ...current,
      acceptance_items: current.acceptance_items.map((entry, i) =>
        i === index ? { ...entry, text } : entry,
      ),
    }));
  }, []);

  const addEntry = useCallback(() => {
    setFields((current) => ({
      ...current,
      acceptance_items: [...current.acceptance_items, { id: null, text: '' }],
    }));
  }, []);

  const removeEntry = useCallback((index: number) => {
    setFields((current) => ({
      ...current,
      acceptance_items: current.acceptance_items.filter((_, i) => i !== index),
    }));
  }, []);

  const setClarificationAnswer = useCallback((index: number, answer: string) => {
    setFields((current) => ({
      ...current,
      clarification_questions: current.clarification_questions.map((question, i) =>
        i === index ? { ...question, answer } : question,
      ),
    }));
  }, []);

  const missingRequirements: string[] = [];
  if (!fields.target_repository_id) missingRequirements.push('目标仓库');
  if (!fields.acceptance_items.some((entry) => entry.text.trim())) {
    missingRequirements.push('验收条目');
  }
  const unresolved = fields.clarification_questions.filter(
    (question) => question.required && !question.answer?.trim(),
  );
  if (unresolved.length > 0) missingRequirements.push('必答澄清问题');

  const save = useCallback(async (): Promise<boolean> => {
    if (!itemId || revision === null || saveState === 'saving') return false;
    setSaveState('saving');
    setError('');
    try {
      const payload: Record<string, unknown> = {
        expected_revision: revision,
        execution_constraints: fields.execution_constraints || null,
        target_repository_id: fields.target_repository_id,
        acceptance_items: fields.acceptance_items
          .filter((entry) => entry.text.trim())
          .map((entry) => ({ id: entry.id, text: entry.text.trim() })),
        clarification_questions: fields.clarification_questions,
      };
      const res = await workItemsApi.update(itemId, payload);
      // State advances only from the backend receipt.
      setRevision(res.data.revision);
      setFields({
        execution_constraints: res.data.execution_constraints ?? '',
        target_repository_id: res.data.target_repository_id ?? null,
        acceptance_items: (res.data.acceptance_items ?? []).map((entry: { id?: string; text?: string }) => ({
          id: entry.id ?? null,
          text: entry.text ?? '',
        })),
        clarification_questions: (res.data.clarification_questions ?? []).map((entry: ClarificationEntry) => ({
          ...entry,
          answer: entry.answer ?? '',
        })),
      });
      setSaveState('saved');
      return true;
    } catch (err) {
      const status = (err as { response?: { status?: number } }).response?.status;
      if (status === 409) {
        setSaveState('conflict');
        setError('事项已被其他人更新，请刷新后重试');
      } else {
        setSaveState('error');
        setError('保存失败，编辑内容仍保留在本页');
      }
      return false;
    }
  }, [itemId, revision, fields, saveState]);

  const reset = useCallback(() => {
    setItemId(null);
    setRevision(null);
    setFields(EMPTY);
    setSaveState('idle');
    setError('');
  }, []);

  return {
    itemId, revision, fields, repos, missingRequirements,
    saveState, error, load, setConstraints, setRepository,
    setEntryText, addEntry, removeEntry, save, reset,
    setClarificationAnswer,
  };
}
