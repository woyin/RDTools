-- Historical revision a07d15bd8a78; source: a07d15bd8a78_run_events.py
CREATE TABLE run_events (
    run_id UUID NOT NULL, 
    attempt INTEGER NOT NULL, 
    seq INTEGER NOT NULL, 
    type VARCHAR(50) NOT NULL, 
    payload JSON NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_run_event_seq UNIQUE (run_id, seq)
);

CREATE INDEX ix_run_events_run_id ON run_events (run_id);
