-- Historical revision 20260928_0003; source: 20260928_0003_delivery_webhook_inbox.py
DROP INDEX ix_delivery_webhook_events_payload_expires;

DROP INDEX ix_delivery_webhook_events_status_lease;

DROP INDEX ix_delivery_webhook_events_status_available;

ALTER TABLE delivery_webhook_events DROP CONSTRAINT ck_delivery_webhook_events_status;

ALTER TABLE delivery_webhook_events ALTER COLUMN status SET DEFAULT 'processed';

ALTER TABLE delivery_webhook_events DROP COLUMN payload_expires_at;

ALTER TABLE delivery_webhook_events DROP COLUMN processed_at;

ALTER TABLE delivery_webhook_events DROP COLUMN lease_expires_at;

ALTER TABLE delivery_webhook_events DROP COLUMN lease_token;

ALTER TABLE delivery_webhook_events DROP COLUMN lease_owner;

ALTER TABLE delivery_webhook_events DROP COLUMN available_at;

ALTER TABLE delivery_webhook_events DROP COLUMN attempt_count;

ALTER TABLE delivery_webhook_events DROP COLUMN payload;
