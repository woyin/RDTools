-- Historical DDL: 20261001_0028_sprint_snapshot_item_history.py
ALTER TABLE sprint_snapshots ALTER COLUMN total_points TYPE FLOAT;

ALTER TABLE sprint_snapshots ALTER COLUMN completed_points TYPE FLOAT;

ALTER TABLE sprint_snapshots ALTER COLUMN remaining_hours TYPE FLOAT;

ALTER TABLE sprint_snapshots ADD COLUMN snapshot_items JSON;

