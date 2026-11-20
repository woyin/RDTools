-- Historical revision 07515559aad5; source: 07515559aad5_work_item_executable_brief.py
ALTER TABLE work_items ADD COLUMN execution_constraints TEXT;

ALTER TABLE work_items ADD COLUMN target_repository_id UUID;

ALTER TABLE work_items ADD COLUMN acceptance_items JSON;

CREATE INDEX ix_work_items_target_repository_id ON work_items (target_repository_id);

ALTER TABLE work_items ADD CONSTRAINT fk_work_items_target_repository_id FOREIGN KEY(target_repository_id) REFERENCES repositories (id) ON DELETE SET NULL;
