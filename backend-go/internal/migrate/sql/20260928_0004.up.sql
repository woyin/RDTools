-- Historical revision 20260928_0004; source: 20260928_0004_delivery_artifact_receipts.py
ALTER TABLE delivery_artifacts ADD COLUMN attempt_id UUID;

ALTER TABLE delivery_artifacts ADD COLUMN work_item_id UUID;

ALTER TABLE delivery_artifacts ADD COLUMN repository_id UUID;

ALTER TABLE delivery_artifacts ADD COLUMN input_version VARCHAR(64);

ALTER TABLE delivery_artifacts ADD COLUMN trust_source VARCHAR(30) DEFAULT 'self_reported' NOT NULL;

ALTER TABLE delivery_artifacts ADD COLUMN operation_id VARCHAR(100);

ALTER TABLE delivery_artifacts ADD COLUMN request_hash VARCHAR(64);

ALTER TABLE delivery_artifacts ADD CONSTRAINT fk_delivery_artifacts_attempt_id_execution_attempts FOREIGN KEY(attempt_id) REFERENCES execution_attempts (id) ON DELETE SET NULL;

ALTER TABLE delivery_artifacts ADD CONSTRAINT fk_delivery_artifacts_work_item_id_work_items FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE SET NULL;

ALTER TABLE delivery_artifacts ADD CONSTRAINT fk_delivery_artifacts_repository_id_repositories FOREIGN KEY(repository_id) REFERENCES repositories (id) ON DELETE SET NULL;

CREATE INDEX ix_delivery_artifacts_attempt_id ON delivery_artifacts (attempt_id);

CREATE INDEX ix_delivery_artifacts_work_item_id ON delivery_artifacts (work_item_id);

CREATE INDEX ix_delivery_artifacts_repository_id ON delivery_artifacts (repository_id);

ALTER TABLE delivery_artifacts ADD CONSTRAINT uq_delivery_artifact_operation UNIQUE (created_by, operation_id);
