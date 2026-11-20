-- Historical DDL: 20261001_0029_project_ai_controls.py
ALTER TABLE projects ADD COLUMN ai_settings JSON DEFAULT '{}' NOT NULL;

ALTER TABLE ai_usage_records ADD COLUMN feature_id VARCHAR(100);

ALTER TABLE ai_usage_records ADD COLUMN budget_reservation_id UUID;

CREATE INDEX ix_ai_usage_records_feature_id ON ai_usage_records (feature_id);

CREATE INDEX ix_ai_usage_records_budget_reservation_id ON ai_usage_records (budget_reservation_id);

CREATE TABLE ai_budget_reservations (
    id UUID NOT NULL, 
    project_id UUID NOT NULL, 
    feature_id VARCHAR(100) NOT NULL, 
    period_start DATE NOT NULL, 
    reserved_tokens INTEGER NOT NULL, 
    reserved_cost_usd NUMERIC(12, 6), 
    status VARCHAR(20) NOT NULL, 
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    settled_tokens INTEGER, 
    settled_cost_usd NUMERIC(12, 6), 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE
);

CREATE INDEX ix_ai_budget_reservations_project_id ON ai_budget_reservations (project_id);

CREATE INDEX ix_ai_budget_reservations_feature_id ON ai_budget_reservations (feature_id);

CREATE INDEX ix_ai_budget_reservations_period_start ON ai_budget_reservations (period_start);

CREATE INDEX ix_ai_budget_reservations_status ON ai_budget_reservations (status);

CREATE INDEX ix_ai_budget_reservations_expires_at ON ai_budget_reservations (expires_at);

ALTER TABLE ai_usage_records ADD CONSTRAINT fk_ai_usage_budget_reservation FOREIGN KEY(budget_reservation_id) REFERENCES ai_budget_reservations (id) ON DELETE SET NULL;

