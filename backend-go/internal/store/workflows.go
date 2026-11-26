package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
)

func workflowTransitionMissing() error {
	return RuleError{Status: 404, Detail: "工作流流转不存在"}
}

// WorkflowTeamProject returns the project id linked to a team, or nil when the
// team belongs to no project. It only reads.
func (s *Store) WorkflowTeamProject(ctx context.Context, team string) (*string, error) {
	var project *string
	err := s.pool.QueryRow(ctx, `SELECT (SELECT project_id::text FROM project_teams WHERE team_id=$1::uuid LIMIT 1)`, team).Scan(&project)
	return project, err
}

// WorkflowTransition returns one workflow_transitions row as JSON. A missing
// row yields a 404 RuleError. It only reads.
func (s *Store) WorkflowTransition(ctx context.Context, id string) (json.RawMessage, error) {
	return processRow(s.pool.QueryRow(ctx, `SELECT row_to_json(t) FROM workflow_transitions t WHERE id=$1::uuid`, id), workflowTransitionMissing)
}

// ListWorkflowTransitions lists the rules that match the optional project, team
// and entity type filters, ordered by entity type, sort order and creation
// time. A nil filter matches every row. It only reads.
func (s *Store) ListWorkflowTransitions(ctx context.Context, project, team, entity *string) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT row_to_json(t) FROM workflow_transitions t WHERE ($1::uuid IS NULL OR project_id=$1) AND ($2::uuid IS NULL OR team_id=$2) AND ($3::text IS NULL OR entity_type=$3) ORDER BY entity_type,sort_order,created_at,id`, project, team, entity)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

// InsertWorkflowTransitions inserts the rules of one request in a single
// transaction and returns them as JSON in request order. When validate is true
// and a row targets entity_type "work_item", both status endpoints must be
// active in the given project. Any rejected row rolls back the whole batch.
// The insert takes no row lock.
func (s *Store) InsertWorkflowTransitions(ctx context.Context, project *string, entries []map[string]any, validate bool) ([]json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	result := make([]json.RawMessage, 0, len(entries))
	for _, data := range entries {
		if validate && data["entity_type"] == "work_item" {
			for _, key := range []string{"from_status", "to_status"} {
				if err := s.ensureStatusActive(ctx, tx, project, data[key].(string)); err != nil {
					return nil, err
				}
			}
		}
		var row json.RawMessage
		err = tx.QueryRow(ctx, `WITH t AS (INSERT INTO workflow_transitions(id, project_id,team_id,entity_type,name,from_status,to_status,role_required,guard_description,automation_hint,sort_order,is_active,node_color,node_position_x,node_position_y,is_terminal,created_at,updated_at)
  SELECT gen_random_uuid(),project_id,team_id,entity_type,name,from_status,to_status,role_required,guard_description,automation_hint,coalesce(sort_order,0),coalesce(is_active,true),node_color,node_position_x,node_position_y,coalesce(is_terminal,false),now(),now()
  FROM jsonb_populate_record(NULL::workflow_transitions,$1::jsonb) RETURNING *) SELECT row_to_json(t) FROM t`, data).Scan(&row)
		if err != nil {
			return nil, err
		}
		result = append(result, row)
	}
	return result, tx.Commit(ctx)
}

// UpdateWorkflowTransition patches one rule in a transaction. It locks the row
// with SELECT ... FOR UPDATE, validates the resulting from/to statuses when the
// rule targets work_item rows, and keeps updated_at unchanged when the patch
// changes no column. A missing row yields a 404 RuleError.
func (s *Store) UpdateWorkflowTransition(ctx context.Context, id string, project *string, data map[string]any) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var entity, from, to string
	err = tx.QueryRow(ctx, `SELECT entity_type,from_status,to_status FROM workflow_transitions WHERE id=$1::uuid FOR UPDATE`, id).Scan(&entity, &from, &to)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, workflowTransitionMissing()
	}
	if err != nil {
		return nil, err
	}
	fromNew, fromSet := data["from_status"]
	toNew, toSet := data["to_status"]
	if entity == "work_item" && (fromSet || toSet) {
		if fromSet {
			from, _ = fromNew.(string)
		}
		if toSet {
			to, _ = toNew.(string)
		}
		for _, key := range []string{from, to} {
			if err := s.ensureStatusActive(ctx, tx, project, key); err != nil {
				return nil, err
			}
		}
	}
	result, err := processRow(tx.QueryRow(ctx, `WITH u AS (UPDATE workflow_transitions t SET (name,from_status,to_status,role_required,guard_description,automation_hint,sort_order,is_active,node_color,node_position_x,node_position_y,is_terminal,updated_at)=
 (SELECT v.name,v.from_status,v.to_status,v.role_required,v.guard_description,v.automation_hint,v.sort_order,v.is_active,v.node_color,v.node_position_x,v.node_position_y,v.is_terminal,CASE WHEN v IS DISTINCT FROM t THEN now() ELSE t.updated_at END FROM jsonb_populate_record(t,$2::jsonb) v) WHERE id=$1::uuid RETURNING *) SELECT row_to_json(u) FROM u`, id, data), workflowTransitionMissing)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}

// DeleteWorkflowTransition deletes one rule. A missing row yields a 404
// RuleError. It runs as one statement without an explicit transaction.
func (s *Store) DeleteWorkflowTransition(ctx context.Context, id string) error {
	tag, err := s.pool.Exec(ctx, `DELETE FROM workflow_transitions WHERE id=$1::uuid`, id)
	if err == nil && tag.RowsAffected() == 0 {
		return workflowTransitionMissing()
	}
	return err
}
