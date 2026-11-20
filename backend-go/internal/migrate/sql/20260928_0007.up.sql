-- Historical revision 20260928_0007; source: 20260928_0007_delivery_check_attempts.py
ALTER TABLE delivery_publication_intents ADD COLUMN provider_head_sha VARCHAR(64);

ALTER TABLE delivery_publication_intents ADD COLUMN provider_head_observed_at TIMESTAMP WITHOUT TIME ZONE;

ALTER TABLE issues ADD COLUMN related_work_item_id UUID;

ALTER TABLE issues ADD COLUMN source_key VARCHAR(255);

ALTER TABLE issues ADD CONSTRAINT fk_issues_related_work_item_id_work_items FOREIGN KEY(related_work_item_id) REFERENCES work_items (id) ON DELETE SET NULL;

CREATE INDEX ix_issues_related_work_item_id ON issues (related_work_item_id);

ALTER TABLE issues ADD CONSTRAINT uq_issues_source_key UNIQUE (source_key);

CREATE TABLE delivery_check_attempts (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    integration_id UUID NOT NULL, 
    repository_id UUID NOT NULL, 
    publication_intent_id UUID, 
    pull_request_number INTEGER NOT NULL, 
    head_sha VARCHAR(64) NOT NULL, 
    check_name VARCHAR(255) NOT NULL, 
    provider_run_id VARCHAR(255) NOT NULL, 
    attempt_number BIGINT NOT NULL, 
    delivery_id VARCHAR(255) NOT NULL, 
    check_status VARCHAR(30) NOT NULL, 
    conclusion VARCHAR(50), 
    details_url VARCHAR(1000), 
    provider_created_at TIMESTAMP WITHOUT TIME ZONE, 
    provider_updated_at TIMESTAMP WITHOUT TIME ZONE, 
    completed_at TIMESTAMP WITHOUT TIME ZONE, 
    raw_summary TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(integration_id) REFERENCES integrations (id) ON DELETE CASCADE, 
    FOREIGN KEY(repository_id) REFERENCES repositories (id) ON DELETE CASCADE, 
    FOREIGN KEY(publication_intent_id) REFERENCES delivery_publication_intents (id) ON DELETE SET NULL, 
    CONSTRAINT uq_delivery_check_provider_attempt UNIQUE (integration_id, repository_id, pull_request_number, head_sha, check_name, provider_run_id, attempt_number)
);

CREATE INDEX ix_delivery_check_attempts_publication_intent_id ON delivery_check_attempts (publication_intent_id);

CREATE INDEX ix_delivery_check_revision_identity ON delivery_check_attempts (repository_id, pull_request_number, head_sha, check_name, attempt_number);

CREATE INDEX ix_delivery_check_pr_updated ON delivery_check_attempts (repository_id, pull_request_number, provider_updated_at);
