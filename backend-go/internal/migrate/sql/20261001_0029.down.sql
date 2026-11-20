-- Historical DDL: 20261001_0029_project_ai_controls.py
ALTER TABLE ai_usage_records DROP CONSTRAINT fk_ai_usage_budget_reservation;

DROP INDEX ix_ai_usage_records_budget_reservation_id;

DROP INDEX ix_ai_usage_records_feature_id;

ALTER TABLE ai_usage_records DROP COLUMN budget_reservation_id;

ALTER TABLE ai_usage_records DROP COLUMN feature_id;

DROP INDEX ix_ai_budget_reservations_expires_at;

DROP INDEX ix_ai_budget_reservations_status;

DROP INDEX ix_ai_budget_reservations_period_start;

DROP INDEX ix_ai_budget_reservations_feature_id;

DROP INDEX ix_ai_budget_reservations_project_id;

DROP TABLE ai_budget_reservations;

ALTER TABLE projects DROP COLUMN ai_settings;

