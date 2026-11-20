-- Historical revision 20260902_0023; source: 20260902_0023_actor_foundation.py
DROP INDEX ix_ai_decision_events_decided_at;

DROP INDEX ix_ai_decision_events_user_id;

DROP INDEX ix_ai_decision_events_subject_id;

DROP INDEX ix_ai_decision_events_subject_type;

DROP TABLE ai_decision_events;

ALTER TABLE audit_logs DROP COLUMN actor_type;

ALTER TABLE kanban_card_moves DROP COLUMN actor_type;

ALTER TABLE coding_agent_runs DROP CONSTRAINT fk_coding_agent_runs_work_item_id;

DROP INDEX ix_coding_agent_runs_work_item_id;

ALTER TABLE coding_agent_runs DROP COLUMN work_item_id;

ALTER TABLE users DROP CONSTRAINT uq_users_agent_name;

DROP INDEX ix_users_user_kind;

ALTER TABLE users DROP COLUMN agent_name;

ALTER TABLE users DROP COLUMN user_kind;
