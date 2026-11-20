-- Historical revision 20260619_0009; source: 20260619_0009_performance_indexes.py
CREATE INDEX ix_work_items_project_status ON work_items (project_id, status);

CREATE INDEX ix_work_items_project_type ON work_items (project_id, type);

CREATE INDEX ix_work_items_owner ON work_items (owner_id);

CREATE INDEX ix_work_items_reporter ON work_items (reporter_id);

CREATE INDEX ix_work_items_due_date ON work_items (due_date);

CREATE INDEX ix_work_items_updated_at ON work_items (updated_at);

CREATE INDEX ix_requirements_project_status ON requirements (project_id, status);

CREATE INDEX ix_sprints_project_status ON sprints (project_id, status);

CREATE INDEX ix_test_cases_requirement ON test_cases (requirement_id);

CREATE INDEX ix_time_logs_work_item_date ON time_logs (work_item_id, logged_date);

CREATE INDEX ix_time_logs_user_date ON time_logs (user_id, logged_date);

CREATE INDEX ix_notifications_recipient_status ON notifications (recipient_id, status);

CREATE INDEX ix_comments_entity_created ON comments (entity_type, entity_id, created_at);
