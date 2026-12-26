package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
)

func processMissing() error      { return RuleError{Status: 404, Detail: "研发流程不存在"} }
func processStageMissing() error { return RuleError{Status: 404, Detail: "流程阶段不存在"} }

// ListProcesses lists development processes as JSON, newest first, optionally
// for one project. It is read-only.
func (s *Store) ListProcesses(ctx context.Context, project *string) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT row_to_json(p) FROM development_processes p WHERE ($1::uuid IS NULL OR project_id=$1) ORDER BY created_at DESC`, project)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

func processRow(row pgx.Row, missing func() error) (json.RawMessage, error) {
	var body json.RawMessage
	err := row.Scan(&body)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, missing()
	}
	return body, err
}

func processDetail(ctx context.Context, q Querier, id string) (json.RawMessage, error) {
	return processRow(q.QueryRow(ctx, `SELECT to_jsonb(p)||jsonb_build_object('stages',coalesce((SELECT jsonb_agg(s ORDER BY s.sort_order,s.created_at,s.id) FROM process_stages s WHERE s.process_id=p.id),'[]')) FROM development_processes p WHERE p.id=$1::uuid`, id), processMissing)
}

// ProcessDetail returns one process with its stages. It is read-only and
// returns a not-found rule error for an unknown id.
func (s *Store) ProcessDetail(ctx context.Context, id string) (json.RawMessage, error) {
	return processDetail(ctx, s.pool, id)
}

// CreateProcess inserts a process and its stages in one transaction, so either
// both exist or neither does.
func (s *Store) CreateProcess(ctx context.Context, data map[string]any, stages []map[string]any) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var id string
	err = tx.QueryRow(ctx, `INSERT INTO development_processes (id,project_id,name,methodology,status,description,policy) SELECT gen_random_uuid(),project_id,name,methodology,status,description,policy FROM jsonb_populate_record(NULL::development_processes,$1::jsonb) RETURNING id::text`, data).Scan(&id)
	if err != nil {
		return nil, err
	}
	for _, stage := range stages {
		if _, err = insertProcessStage(ctx, tx, id, stage); err != nil {
			return nil, err
		}
	}
	result, err := processDetail(ctx, tx, id)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}

// UpdateProcess patches a process in a single statement. updated_at moves only
// when a value changes. It returns a not-found rule error for an unknown id.
func (s *Store) UpdateProcess(ctx context.Context, id string, data map[string]any) (json.RawMessage, error) {
	return processRow(s.pool.QueryRow(ctx, `WITH u AS (UPDATE development_processes p SET (name,methodology,status,description,policy,updated_at) = (SELECT v.name,v.methodology,v.status,v.description,v.policy,CASE WHEN v IS DISTINCT FROM p THEN now() ELSE p.updated_at END FROM jsonb_populate_record(p,$2::jsonb) v) WHERE p.id=$1::uuid RETURNING *) SELECT row_to_json(u) FROM u`, id, data), processMissing)
}

// DeleteProcess deletes a process and its stages in one transaction. It locks
// the process row (FOR UPDATE) first and returns a not-found rule error when it
// is missing.
func (s *Store) DeleteProcess(ctx context.Context, id string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	var locked string
	err = tx.QueryRow(ctx, `SELECT id::text FROM development_processes WHERE id=$1::uuid FOR UPDATE`, id).Scan(&locked)
	if errors.Is(err, pgx.ErrNoRows) {
		return processMissing()
	}
	if err != nil {
		return err
	}
	if _, err = tx.Exec(ctx, `DELETE FROM process_stages WHERE process_id=$1::uuid`, id); err != nil {
		return err
	}
	if _, err = tx.Exec(ctx, `DELETE FROM development_processes WHERE id=$1::uuid`, id); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func insertProcessStage(ctx context.Context, q Querier, process string, data map[string]any) (json.RawMessage, error) {
	return processRow(q.QueryRow(ctx, `WITH u AS (INSERT INTO process_stages (id,process_id,name,stage_type,description,entry_criteria,exit_criteria,wip_limit,sort_order,gate_role) SELECT gen_random_uuid(),p.id,v.name,v.stage_type,v.description,v.entry_criteria,v.exit_criteria,v.wip_limit,v.sort_order,v.gate_role FROM development_processes p CROSS JOIN jsonb_populate_record(NULL::process_stages,$2::jsonb) v WHERE p.id=$1::uuid RETURNING *) SELECT row_to_json(u) FROM u`, process, data), processMissing)
}

// CreateProcessStage inserts a stage under a process in a single statement. An
// unknown process returns a not-found rule error.
func (s *Store) CreateProcessStage(ctx context.Context, process string, data map[string]any) (json.RawMessage, error) {
	return insertProcessStage(ctx, s.pool, process, data)
}

// UpdateProcessStage patches a stage of the given process in a single
// statement. updated_at moves only when a value changes.
func (s *Store) UpdateProcessStage(ctx context.Context, process, id string, data map[string]any) (json.RawMessage, error) {
	return processRow(s.pool.QueryRow(ctx, `WITH u AS (UPDATE process_stages s SET (name,stage_type,description,entry_criteria,exit_criteria,wip_limit,sort_order,gate_role,updated_at) = (SELECT v.name,v.stage_type,v.description,v.entry_criteria,v.exit_criteria,v.wip_limit,v.sort_order,v.gate_role,CASE WHEN v IS DISTINCT FROM s THEN now() ELSE s.updated_at END FROM jsonb_populate_record(s,$3::jsonb) v) WHERE s.process_id=$1::uuid AND s.id=$2::uuid RETURNING *) SELECT row_to_json(u) FROM u`, process, id, data), processStageMissing)
}

// DeleteProcessStage deletes one stage of a process. It returns a not-found
// rule error when no stage matched.
func (s *Store) DeleteProcessStage(ctx context.Context, process, id string) error {
	tag, err := s.pool.Exec(ctx, `DELETE FROM process_stages WHERE process_id=$1::uuid AND id=$2::uuid`, process, id)
	if err == nil && tag.RowsAffected() == 0 {
		return processStageMissing()
	}
	return err
}
