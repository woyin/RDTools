-- Historical revision bc1a2e4f5678; source: bc1a2e4f5678_add_agent_runs.py
DROP TABLE IF EXISTS agent_run_steps;

DROP TABLE IF EXISTS agent_runs;

CREATE TABLE agent_runs (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID, 
    user_id UUID NOT NULL, 
    goal TEXT NOT NULL, 
    context TEXT, 
    status VARCHAR(50) DEFAULT 'running' NOT NULL, 
    answer TEXT, 
    approval_request_id UUID, 
    started_at TIMESTAMP WITHOUT TIME ZONE, 
    finished_at TIMESTAMP WITHOUT TIME ZONE, 
    step_count INTEGER DEFAULT '0' NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_agent_runs_project_id ON agent_runs (project_id);

CREATE INDEX ix_agent_runs_user_id ON agent_runs (user_id);

CREATE INDEX ix_agent_runs_status ON agent_runs (status);

CREATE TABLE agent_run_steps (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    run_id UUID NOT NULL, 
    index INTEGER NOT NULL, 
    thought TEXT, 
    tool VARCHAR(100), 
    arguments_json TEXT, 
    observation TEXT, 
    error TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(run_id) REFERENCES agent_runs (id) ON DELETE CASCADE
);

CREATE INDEX ix_agent_run_steps_run_id ON agent_run_steps (run_id);
