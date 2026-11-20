-- Historical revision 8d99f01b3a4d; source: 8d99f01b3a4d_add_delivery_webhook_events.py
CREATE TABLE delivery_webhook_events (
    id UUID NOT NULL, 
    integration_id UUID NOT NULL, 
    provider VARCHAR(50) NOT NULL, 
    delivery_id VARCHAR(255) NOT NULL, 
    event_type VARCHAR(100) NOT NULL, 
    payload_hash VARCHAR(64) NOT NULL, 
    status VARCHAR(50) DEFAULT 'processed' NOT NULL, 
    error_detail TEXT, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(integration_id) REFERENCES integrations (id) ON DELETE CASCADE, 
    CONSTRAINT uq_delivery_webhook_events_id UNIQUE (integration_id, delivery_id)
);

CREATE INDEX ix_delivery_webhook_events_integration_id ON delivery_webhook_events (integration_id);

CREATE INDEX ix_delivery_webhook_events_delivery_id ON delivery_webhook_events (delivery_id);
