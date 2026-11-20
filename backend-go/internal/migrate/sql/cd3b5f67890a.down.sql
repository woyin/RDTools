-- Historical revision cd3b5f67890a; source: cd3b5f67890a_add_dev_metrics.py
DROP INDEX ix_dev_events_created_at;

DROP INDEX ix_dev_events_event_type;

DROP INDEX ix_dev_events_project_id;

DROP TABLE dev_events;

DROP INDEX ix_metrics_daily_metric_name;

DROP INDEX ix_metrics_daily_project_id;

DROP INDEX ix_metrics_daily_date;

DROP TABLE metrics_daily;

DROP INDEX ix_work_item_metrics_metric_type;

DROP INDEX ix_work_item_metrics_project_id;

DROP INDEX ix_work_item_metrics_work_item_id;

DROP TABLE work_item_metrics;
