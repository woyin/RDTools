-- Historical DDL: 20260928_0021_email_outbox.py
CREATE TABLE email_outbox (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    notification_id UUID, 
    recipient VARCHAR(320) NOT NULL, 
    subject VARCHAR(500) NOT NULL, 
    body_html TEXT NOT NULL, 
    body_text TEXT NOT NULL, 
    status VARCHAR(20) DEFAULT 'pending' NOT NULL, 
    attempts INTEGER DEFAULT '0' NOT NULL, 
    last_error TEXT, 
    next_attempt_at TIMESTAMP WITH TIME ZONE, 
    sent_at TIMESTAMP WITH TIME ZONE, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_email_outbox_status CHECK (status in ('pending', 'sent', 'failed')), 
    FOREIGN KEY(notification_id) REFERENCES notifications (id) ON DELETE SET NULL
);

CREATE INDEX ix_email_outbox_due ON email_outbox (status, next_attempt_at);

