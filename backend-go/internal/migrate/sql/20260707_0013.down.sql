-- Historical revision 20260707_0013; source: 20260707_0013_workflow_team_viz.py
DROP INDEX ix_workflow_transitions_team_id;

ALTER TABLE workflow_transitions DROP CONSTRAINT uq_workflow_transition;

ALTER TABLE workflow_transitions ADD CONSTRAINT uq_workflow_transition UNIQUE (project_id, entity_type, from_status, to_status);

ALTER TABLE workflow_transitions DROP COLUMN is_terminal;

ALTER TABLE workflow_transitions DROP COLUMN node_position_y;

ALTER TABLE workflow_transitions DROP COLUMN node_position_x;

ALTER TABLE workflow_transitions DROP COLUMN node_color;

ALTER TABLE workflow_transitions DROP COLUMN team_id;
