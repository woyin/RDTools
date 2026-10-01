/** D07: the draft review state module — versioned saves, idempotent adopt,
 * conflict handling, and no duplicate decisions on retries. */

import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { useDraftReview } from '../../features/test-drafts/useDraftReview';
import { testCasesApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  testCasesApi: {
    getDraft: vi.fn(),
    updateDraft: vi.fn(),
    adoptDraft: vi.fn(),
    rejectDraft: vi.fn(),
  },
}));

const mocked = vi.mocked(testCasesApi);

function draftResponse(overrides: Record<string, unknown> = {}) {
  return {
    data: {
      id: 'd-1',
      revision: 1,
      payload: {
        test_cases: [
          { title: 'case A', item_id: 'i-1', steps: 's', expected_result: 'e' },
          { title: 'case B', item_id: 'i-2' },
        ],
      },
      ...overrides,
    },
  } as never;
}

async function loadedHook() {
  const onChanged = vi.fn();
  const hook = renderHook(() => useDraftReview(onChanged));
  mocked.getDraft.mockResolvedValue(draftResponse());
  await act(async () => {
    await hook.result.current.load('d-1');
  });
  return { hook, onChanged };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('useDraftReview (D07)', () => {
  it('sends expected_revision plus edited items on save and advances from the receipt', async () => {
    const { hook } = await loadedHook();
    mocked.updateDraft.mockResolvedValue(
      draftResponse({ revision: 2, payload: { test_cases: [{ title: 'case A v2', item_id: 'i-1' }] } }),
    );

    act(() => hook.result.current.editItem(0, 'title', 'case A v2'));
    await act(async () => {
      await hook.result.current.save();
    });

    expect(mocked.updateDraft).toHaveBeenCalledWith('d-1', {
      expected_revision: 1,
      items: [
        {
          item_id: 'i-1', title: 'case A v2', steps: 's', expected_result: 'e',
          covered_acceptance_item_ids: [],
        },
        {
          item_id: 'i-2', title: 'case B', steps: null, expected_result: null,
          covered_acceptance_item_ids: [],
        },
      ],
    });
    expect(hook.result.current.revision).toBe(2);
    expect(hook.result.current.items[0].title).toBe('case A v2');
  });

  it('keeps local edits when the save fails', async () => {
    const { hook } = await loadedHook();
    mocked.updateDraft.mockRejectedValue(new Error('network down'));

    act(() => hook.result.current.editItem(0, 'title', 'my local edit'));
    let saved = false;
    await act(async () => {
      saved = await hook.result.current.save();
    });

    expect(saved).toBe(false);
    expect(hook.result.current.items[0].title).toBe('my local edit');
    expect(hook.result.current.error).toContain('保存失败');
  });

  it('sends one adopt with selection, revision, and a stable operation id', async () => {
    const { hook } = await loadedHook();
    mocked.adoptDraft
      .mockResolvedValueOnce({
        data: { adopted_case_ids: ['c-1'], replayed: false },
      } as never)
      .mockResolvedValueOnce({
        data: { adopted_case_ids: ['c-1'], replayed: true },
      } as never);

    await act(async () => {
      await hook.result.current.adopt();
    });
    const firstOpId = hook.result.current.operationId;
    expect(mocked.adoptDraft).toHaveBeenCalledTimes(1);
    expect(mocked.adoptDraft).toHaveBeenCalledWith('d-1', {
      item_ids: ['i-1', 'i-2'],
      expected_revision: 1,
      operation_id: expect.any(String),
    });
    expect(firstOpId).toEqual(expect.any(String));

    await act(async () => {
      await hook.result.current.adopt();
    });
    // Same stable operation id across retries of the same review session.
    expect(mocked.adoptDraft).toHaveBeenLastCalledWith('d-1', {
      item_ids: ['i-1', 'i-2'],
      expected_revision: 1,
      operation_id: firstOpId,
    });
  });

  it('reports a conflict on 409 and offers reload instead of guessing', async () => {
    const { hook } = await loadedHook();
    mocked.adoptDraft.mockRejectedValue({
      response: { status: 409 },
    });

    await act(async () => {
      await hook.result.current.adopt();
    });
    expect(hook.result.current.conflict).toBe('conflict');
    expect(hook.result.current.error).toContain('重新加载');

    // Reload recovers the reviewed state from the server.
    mocked.getDraft.mockResolvedValue(
      draftResponse({ revision: 3, payload: { test_cases: [{ title: 'someone else', item_id: 'i-9' }] } }),
    );
    await act(async () => {
      await hook.result.current.reloadAfterConflict();
    });
    expect(hook.result.current.revision).toBe(3);
    expect(hook.result.current.items[0].title).toBe('someone else');
  });

  it('ignores duplicate adopt clicks while a request is in flight', async () => {
    const { hook } = await loadedHook();
    let resolveAdopt: (value: never) => void = () => undefined;
    mocked.adoptDraft.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveAdopt = resolve as (value: never) => void;
        }),
    );

    let first!: Promise<unknown>;
    act(() => {
      first = hook.result.current.adopt();
      void hook.result.current.adopt(); // second click during flight
    });
    resolveAdopt({ data: { adopted_case_ids: ['c-1'], replayed: false } } as never);
    await act(async () => {
      await first;
    });

    expect(mocked.adoptDraft).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(hook.result.current.adopting).toBe(false));
  });
});
