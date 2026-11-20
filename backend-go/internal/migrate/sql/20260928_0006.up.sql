-- Historical revision 20260928_0006; source: 20260928_0006_delivery_publication_intents.py
CREATE TABLE delivery_publication_intents (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID NOT NULL, 
    repository_id UUID NOT NULL, 
    artifact_id UUID NOT NULL, 
    approval_id UUID NOT NULL, 
    created_by UUID NOT NULL, 
    operation_id VARCHAR(100) NOT NULL, 
    request_hash VARCHAR(64) NOT NULL, 
    external_marker VARCHAR(100) NOT NULL, 
    provider VARCHAR(255) NOT NULL, 
    target_branch VARCHAR(255) NOT NULL, 
    publication_branch VARCHAR(255) NOT NULL, 
    head_revision VARCHAR(64), 
    target_tree VARCHAR(64) NOT NULL, 
    artifact_sha256 VARCHAR(64) NOT NULL, 
    workspace_tree_digest VARCHAR(64) NOT NULL, 
    status VARCHAR(20) DEFAULT 'pending' NOT NULL, 
    attempt_count INTEGER DEFAULT '0' NOT NULL, 
    lease_token UUID, 
    claimed_by VARCHAR(100), 
    lease_expires_at TIMESTAMP WITHOUT TIME ZONE, 
    last_attempt_at TIMESTAMP WITHOUT TIME ZONE, 
    provider_pr_id VARCHAR(100), 
    provider_pr_url VARCHAR(1000), 
    error_code VARCHAR(100), 
    CONSTRAINT pk_delivery_publication_intents PRIMARY KEY (id), 
    CONSTRAINT fk_publication_approval_id_approval_requests FOREIGN KEY(approval_id) REFERENCES approval_requests (id), 
    CONSTRAINT fk_publication_artifact_id_delivery_artifacts FOREIGN KEY(artifact_id) REFERENCES delivery_artifacts (id), 
    CONSTRAINT fk_publication_created_by_users FOREIGN KEY(created_by) REFERENCES users (id), 
    CONSTRAINT fk_publication_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id), 
    CONSTRAINT fk_publication_repository_id_repositories FOREIGN KEY(repository_id) REFERENCES repositories (id), 
    CONSTRAINT uq_publication_created_operation UNIQUE (created_by, operation_id), 
    CONSTRAINT uq_publication_external_marker UNIQUE (external_marker)
);

CREATE INDEX ix_delivery_publication_intents_project_id ON delivery_publication_intents (project_id);

CREATE INDEX ix_delivery_publication_intents_repository_id ON delivery_publication_intents (repository_id);

CREATE INDEX ix_delivery_publication_intents_artifact_id ON delivery_publication_intents (artifact_id);

CREATE INDEX ix_delivery_publication_intents_approval_id ON delivery_publication_intents (approval_id);

CREATE INDEX ix_delivery_publication_intents_status ON delivery_publication_intents (status);

CREATE INDEX ix_publication_project_created ON delivery_publication_intents (project_id, created_at);

CREATE INDEX ix_publication_status_lease ON delivery_publication_intents (status, lease_expires_at);
