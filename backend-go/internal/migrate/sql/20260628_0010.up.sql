-- Historical revision 20260628_0010; source: 20260628_0010_business_analysis_fields.py
ALTER TABLE requirements ADD COLUMN business_value TEXT;

ALTER TABLE requirements ADD COLUMN value_outcome VARCHAR(255);

ALTER TABLE requirements ADD COLUMN value_metric VARCHAR(255);

ALTER TABLE requirements ADD COLUMN stakeholder VARCHAR(255);

CREATE INDEX ix_requirements_value_outcome ON requirements (value_outcome);
