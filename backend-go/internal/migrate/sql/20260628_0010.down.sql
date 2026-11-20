-- Historical revision 20260628_0010; source: 20260628_0010_business_analysis_fields.py
DROP INDEX ix_requirements_value_outcome;

ALTER TABLE requirements DROP COLUMN stakeholder;

ALTER TABLE requirements DROP COLUMN value_metric;

ALTER TABLE requirements DROP COLUMN value_outcome;

ALTER TABLE requirements DROP COLUMN business_value;
