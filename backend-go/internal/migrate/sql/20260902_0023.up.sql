-- Historical revision 20260902_0023; source: 20260902_0023_actor_foundation.py
ALTER TABLE users ADD COLUMN user_kind VARCHAR(20) DEFAULT 'human' NOT NULL;

ALTER TABLE users ADD COLUMN agent_name VARCHAR(100);

CREATE INDEX ix_users_user_kind ON users (user_kind);

ALTER TABLE users ADD CONSTRAINT uq_users_agent_name UNIQUE (agent_name);

ALTER TABLE coding_agent_runs ADD COLUMN work_item_id UUID;

CREATE INDEX ix_coding_agent_runs_work_item_id ON coding_agent_runs (work_item_id);

ALTER TABLE coding_agent_runs ADD CONSTRAINT fk_coding_agent_runs_work_item_id FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE SET NULL;

ALTER TABLE kanban_card_moves ADD COLUMN actor_type VARCHAR(20) DEFAULT 'human' NOT NULL;

ALTER TABLE audit_logs ADD COLUMN actor_type VARCHAR(20) DEFAULT 'human' NOT NULL;

CREATE TABLE ai_decision_events (
    id UUID NOT NULL, 
    subject_type VARCHAR(50) NOT NULL, 
    subject_id UUID NOT NULL, 
    decision VARCHAR(20) NOT NULL, 
    user_id UUID, 
    note TEXT, 
    decided_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_ai_decision_events_subject_type ON ai_decision_events (subject_type);

CREATE INDEX ix_ai_decision_events_subject_id ON ai_decision_events (subject_id);

CREATE INDEX ix_ai_decision_events_user_id ON ai_decision_events (user_id);

CREATE INDEX ix_ai_decision_events_decided_at ON ai_decision_events (decided_at);
