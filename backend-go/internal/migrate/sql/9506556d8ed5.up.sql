-- Historical revision 9506556d8ed5; source: 9506556d8ed5_execution_jobs_and_attempts.py
CREATE TABLE execution_jobs (
    project_id UUID NOT NULL, 
    action VARCHAR(50) NOT NULL, 
    idempotency_key VARCHAR(100), 
    payload JSON NOT NULL, 
    status VARCHAR(20) NOT NULL, 
    available_at TIMESTAMP WITH TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    lease_owner VARCHAR(120), 
    lease_token UUID, 
    lease_expires_at TIMESTAMP WITH TIME ZONE, 
    cancel_requested BOOLEAN NOT NULL, 
    error_code VARCHAR(50), 
    error_detail TEXT, 
    attempt_count INTEGER NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    CONSTRAINT uq_execution_job_intent UNIQUE (action, idempotency_key)
);

CREATE INDEX ix_execution_jobs_project_id ON execution_jobs (project_id);

CREATE INDEX ix_execution_jobs_status ON execution_jobs (status);

CREATE INDEX ix_execution_jobs_status_available ON execution_jobs (status, available_at);

CREATE TABLE execution_attempts (
    job_id UUID NOT NULL, 
    attempt INTEGER NOT NULL, 
    lease_token UUID NOT NULL, 
    lease_owner VARCHAR(120), 
    status VARCHAR(20) NOT NULL, 
    error_code VARCHAR(50), 
    error_detail TEXT, 
    started_at TIMESTAMP WITH TIME ZONE, 
    finished_at TIMESTAMP WITH TIME ZONE, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(job_id) REFERENCES execution_jobs (id) ON DELETE CASCADE, 
    CONSTRAINT uq_execution_attempt UNIQUE (job_id, attempt)
);

CREATE INDEX ix_execution_attempts_job_id ON execution_attempts (job_id);

CREATE INDEX ix_execution_attempts_status ON execution_attempts (status);
