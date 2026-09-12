/** Types for the test-case draft review feature (D07). */

export interface DraftReviewItem {
  /** Stable server-assigned entry id; new unsaved entries have none yet. */
  item_id: string | null;
  title: string;
  steps: string;
  expected_result: string;
  selected: boolean;
}

export type DraftConflictState = 'none' | 'conflict' | 'decided';

export interface DraftDecisionResult {
  draftId: string;
  adoptedCaseIds: string[];
  replayed: boolean;
}
