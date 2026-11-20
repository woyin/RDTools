-- Historical revision 20260707_0013; source: 20260707_0013_workflow_team_viz.py
ALTER TABLE workflow_transitions DROP CONSTRAINT uq_workflow_transition;

ALTER TABLE workflow_transitions ADD COLUMN team_id UUID;

ALTER TABLE workflow_transitions ADD COLUMN node_color VARCHAR(20);

ALTER TABLE workflow_transitions ADD COLUMN node_position_x INTEGER;

ALTER TABLE workflow_transitions ADD COLUMN node_position_y INTEGER;

ALTER TABLE workflow_transitions ADD COLUMN is_terminal BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE workflow_transitions ADD CONSTRAINT uq_workflow_transition UNIQUE (project_id, team_id, entity_type, from_status, to_status);

CREATE INDEX ix_workflow_transitions_team_id ON workflow_transitions (team_id);
