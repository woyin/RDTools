-- Historical revision 20260928_0003; source: 20260928_0003_delivery_webhook_inbox.py
ALTER TABLE delivery_webhook_events ADD COLUMN payload TEXT;

ALTER TABLE delivery_webhook_events ADD COLUMN attempt_count INTEGER DEFAULT '0' NOT NULL;

ALTER TABLE delivery_webhook_events ADD COLUMN available_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL;

ALTER TABLE delivery_webhook_events ADD COLUMN lease_owner VARCHAR(120);

ALTER TABLE delivery_webhook_events ADD COLUMN lease_token UUID;

ALTER TABLE delivery_webhook_events ADD COLUMN lease_expires_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE delivery_webhook_events ADD COLUMN processed_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE delivery_webhook_events ADD COLUMN payload_expires_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE delivery_webhook_events ALTER COLUMN status SET DEFAULT 'received';

ALTER TABLE delivery_webhook_events ADD CONSTRAINT ck_delivery_webhook_events_status CHECK (status in ('received', 'processing', 'processed', 'retryable', 'dead_letter'));

CREATE INDEX ix_delivery_webhook_events_status_available ON delivery_webhook_events (status, available_at);

CREATE INDEX ix_delivery_webhook_events_status_lease ON delivery_webhook_events (status, lease_expires_at);

CREATE INDEX ix_delivery_webhook_events_payload_expires ON delivery_webhook_events (payload_expires_at);
