-- Historical revision 20260928_0007; source: 20260928_0007_delivery_check_attempts.py
DROP INDEX ix_delivery_check_pr_updated;

DROP INDEX ix_delivery_check_revision_identity;

DROP INDEX ix_delivery_check_attempts_publication_intent_id;

DROP TABLE delivery_check_attempts;

ALTER TABLE issues DROP CONSTRAINT uq_issues_source_key;

DROP INDEX ix_issues_related_work_item_id;

ALTER TABLE issues DROP CONSTRAINT fk_issues_related_work_item_id_work_items;

ALTER TABLE issues DROP COLUMN source_key;

ALTER TABLE issues DROP COLUMN related_work_item_id;

ALTER TABLE delivery_publication_intents DROP COLUMN provider_head_observed_at;

ALTER TABLE delivery_publication_intents DROP COLUMN provider_head_sha;
