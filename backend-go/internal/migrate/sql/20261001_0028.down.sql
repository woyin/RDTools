-- Historical DDL: 20261001_0028_sprint_snapshot_item_history.py
ALTER TABLE sprint_snapshots DROP COLUMN snapshot_items;

ALTER TABLE sprint_snapshots ALTER COLUMN remaining_hours TYPE INTEGER;

ALTER TABLE sprint_snapshots ALTER COLUMN completed_points TYPE INTEGER;

ALTER TABLE sprint_snapshots ALTER COLUMN total_points TYPE INTEGER;

