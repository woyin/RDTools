-- Historical revision 20260704_0011; source: 20260704_0011_code_agent.py
ALTER TABLE repositories ADD COLUMN local_path VARCHAR(1000);

CREATE TABLE coding_agent_runs (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    repository_id UUID, 
    project_id UUID, 
    user_id UUID NOT NULL, 
    agent_name VARCHAR(100) NOT NULL, 
    prompt TEXT NOT NULL, 
    workspace_path VARCHAR(1000) NOT NULL, 
    base_revision VARCHAR(64), 
    status VARCHAR(50) DEFAULT 'pending' NOT NULL, 
    summary TEXT, 
    diff TEXT, 
    changed_files TEXT, 
    error TEXT, 
    timeout_seconds INTEGER, 
    started_at TIMESTAMP WITHOUT TIME ZONE, 
    finished_at TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_coding_agent_runs_status ON coding_agent_runs (status);

CREATE INDEX ix_coding_agent_runs_user_id ON coding_agent_runs (user_id);

CREATE INDEX ix_coding_agent_runs_repository_id ON coding_agent_runs (repository_id);

CREATE TABLE coding_agent_run_events (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    run_id UUID NOT NULL, 
    seq INTEGER NOT NULL, 
    kind VARCHAR(50) NOT NULL, 
    payload TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(run_id) REFERENCES coding_agent_runs (id) ON DELETE CASCADE
);

CREATE INDEX ix_coding_agent_run_events_run_id ON coding_agent_run_events (run_id);
