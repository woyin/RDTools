-- Historical DDL: 20260928_0019_saved_filter_rql.py
ALTER TABLE saved_filters ADD COLUMN favorite BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE saved_filters ADD COLUMN rql TEXT;

