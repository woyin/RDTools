-- Historical DDL: 20260928_0014_requirement_merge.py
DROP INDEX ix_work_items_value_outcome;

ALTER TABLE work_items DROP COLUMN stakeholder;

ALTER TABLE work_items DROP COLUMN value_metric;

ALTER TABLE work_items DROP COLUMN value_outcome;

ALTER TABLE work_items DROP COLUMN business_value;

DROP INDEX ix_work_items_requirement_kind;

ALTER TABLE work_items DROP COLUMN requirement_kind;

DROP INDEX ix_legacy_id_map_work_item_id;

DROP INDEX ix_legacy_id_map_entity_type;

DROP TABLE legacy_id_map;

