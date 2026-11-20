-- Historical revision ad6d0209c56b; source: ad6d0209c56b_ai_draft_decision_receipts.py
DROP INDEX ix_ai_draft_adoptions_draft_id;

DROP TABLE ai_draft_adoptions;

ALTER TABLE work_items DROP COLUMN clarification_questions;
