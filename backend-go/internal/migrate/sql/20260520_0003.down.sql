-- Historical revision 20260520_0003; source: 20260520_0003_sp1_work_item_upgrade.py
ALTER TABLE notifications DROP COLUMN related_entity_id;

ALTER TABLE notifications DROP COLUMN related_entity_type;

ALTER TABLE notifications DROP COLUMN mention_context;

DROP TABLE audit_logs;

DROP TABLE notification_preferences;

DROP TABLE attachments;

DROP TABLE webhook_delivery_logs;

DROP TABLE outbound_webhooks;

DROP TABLE integration_events;

DROP TABLE integrations;

DROP TABLE dashboard_widgets;

DROP TABLE dashboards;

DROP TABLE sprint_snapshots;

DROP TABLE risk_alerts;

DROP TABLE ai_schedule_suggestions;

DROP TABLE time_logs;

DROP TABLE saved_filters;

DROP TABLE custom_field_values;

DROP TABLE custom_fields;

ALTER TABLE work_items DROP COLUMN completion_percentage;

ALTER TABLE work_items DROP COLUMN remaining_estimate;

ALTER TABLE work_items DROP COLUMN original_estimate;

ALTER TABLE work_items DROP COLUMN start_date;
