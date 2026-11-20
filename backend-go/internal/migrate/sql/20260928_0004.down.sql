-- Historical revision 20260928_0004; source: 20260928_0004_delivery_artifact_receipts.py
ALTER TABLE delivery_artifacts DROP CONSTRAINT uq_delivery_artifact_operation;

DROP INDEX ix_delivery_artifacts_repository_id;

DROP INDEX ix_delivery_artifacts_work_item_id;

DROP INDEX ix_delivery_artifacts_attempt_id;

ALTER TABLE delivery_artifacts DROP CONSTRAINT fk_delivery_artifacts_repository_id_repositories;

ALTER TABLE delivery_artifacts DROP CONSTRAINT fk_delivery_artifacts_work_item_id_work_items;

ALTER TABLE delivery_artifacts DROP CONSTRAINT fk_delivery_artifacts_attempt_id_execution_attempts;

ALTER TABLE delivery_artifacts DROP COLUMN request_hash;

ALTER TABLE delivery_artifacts DROP COLUMN operation_id;

ALTER TABLE delivery_artifacts DROP COLUMN trust_source;

ALTER TABLE delivery_artifacts DROP COLUMN input_version;

ALTER TABLE delivery_artifacts DROP COLUMN repository_id;

ALTER TABLE delivery_artifacts DROP COLUMN work_item_id;

ALTER TABLE delivery_artifacts DROP COLUMN attempt_id;
