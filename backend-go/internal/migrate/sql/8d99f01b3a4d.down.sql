-- Historical revision 8d99f01b3a4d; source: 8d99f01b3a4d_add_delivery_webhook_events.py
DROP INDEX ix_delivery_webhook_events_delivery_id;

DROP INDEX ix_delivery_webhook_events_integration_id;

DROP TABLE delivery_webhook_events;
