/** Types for the executable task-brief editor (R06). */

export interface AcceptanceEntry {
  /** Stable per-entry identity; new entries get one on first save. */
  id: string | null;
  text: string;
}

export interface ClarificationEntry {
  id: string;
  question: string;
  answer: string | null;
  required: boolean;
}

export interface BriefFields {
  execution_constraints: string;
  target_repository_id: string | null;
  acceptance_items: AcceptanceEntry[];
  clarification_questions: ClarificationEntry[];
}

export type BriefSaveState = 'idle' | 'saving' | 'saved' | 'conflict' | 'error';
