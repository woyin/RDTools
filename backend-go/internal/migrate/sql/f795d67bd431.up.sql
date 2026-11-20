-- Historical revision f795d67bd431; source: f795d67bd431_sprint_item_reviewer.py
ALTER TABLE sprint_items ADD COLUMN reviewer_id UUID;

CREATE INDEX ix_sprint_items_reviewer_id ON sprint_items (reviewer_id);

ALTER TABLE sprint_items ADD CONSTRAINT fk_sprint_items_reviewer_id FOREIGN KEY(reviewer_id) REFERENCES users (id);
