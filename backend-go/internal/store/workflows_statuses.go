package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
)

const workflowStatusColumns = `id,project_id,key,name,category,position,is_system,is_active`

func workflowStatusMissing() error { return RuleError{Status: 404, Detail: "事项状态不存在"} }

// ListWorkflowStatuses lists the project's status rows merged with the built-in
// statuses the project has not overridden, ordered by position then key. It
// only reads.
func (s *Store) ListWorkflowStatuses(ctx context.Context, project string) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `WITH stored AS (SELECT `+workflowStatusColumns+` FROM workflow_statuses WHERE project_id=$1::uuid),
 all_statuses AS (SELECT * FROM stored UNION ALL SELECT NULL,$1::uuid,v.key,v.name,v.category,v.position,true,true FROM (VALUES
 ('needs_triage','待整理','todo',10),('needs_review','待评审','todo',20),('ready_for_planning','待排期','todo',30),('in_progress','进行中','in_progress',40),('needs_validation','待验证','in_progress',50),('done','已完成','done',60),('closed','已关闭','done',70)
 ) v(key,name,category,position) WHERE NOT EXISTS(SELECT 1 FROM stored WHERE key=v.key)) SELECT row_to_json(s) FROM all_statuses s ORDER BY position,key`, project)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

// WorkflowStatusProject returns the owning project id of one status row. A
// missing row yields a 404 RuleError. It only reads.
func (s *Store) WorkflowStatusProject(ctx context.Context, id string) (string, error) {
	var project string
	err := s.pool.QueryRow(ctx, `SELECT project_id::text FROM workflow_statuses WHERE id=$1::uuid`, id).Scan(&project)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", workflowStatusMissing()
	}
	return project, err
}

// CreateWorkflowStatus inserts a custom status for the project. A reserved
// built-in key or a key the project already stores returns a 409 RuleError.
// The insert is one statement with ON CONFLICT DO NOTHING and takes no lock.
func (s *Store) CreateWorkflowStatus(ctx context.Context, project, key, name, category string, position int) (json.RawMessage, error) {
	if _, ok := builtInStatusCategories[key]; ok {
		return nil, RuleError{Status: 409, Detail: "不能创建系统保留状态 key"}
	}
	return processRow(s.pool.QueryRow(ctx, `WITH s AS (INSERT INTO workflow_statuses(id,project_id,key,name,category,position,is_system,is_active) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5,false,true) ON CONFLICT(project_id,key) DO NOTHING RETURNING `+workflowStatusColumns+`) SELECT row_to_json(s) FROM s`, project, key, name, category, position), func() error { return RuleError{Status: 409, Detail: "该项目已存在此状态 key"} })
}

// WorkflowStatusInUse reports how many items still use a status, so the API can
// refuse to disable that status.
type WorkflowStatusInUse struct{ Count int }

// Error implements the error interface with the user-facing refusal text.
func (e WorkflowStatusInUse) Error() string { return "状态仍被事项使用，请先批量流转" }

// UpdateWorkflowStatus patches one status in a transaction. It locks the row
// with SELECT ... FOR UPDATE. An is_active change on a system status returns a
// 409 RuleError, and disabling a status that items still use returns
// WorkflowStatusInUse. updated_at only moves when a column changes.
func (s *Store) UpdateWorkflowStatus(ctx context.Context, id string, data map[string]any) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var project, key string
	var system, active bool
	err = tx.QueryRow(ctx, `SELECT project_id::text,key,is_system,is_active FROM workflow_statuses WHERE id=$1::uuid FOR UPDATE`, id).Scan(&project, &key, &system, &active)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, workflowStatusMissing()
	}
	if err != nil {
		return nil, err
	}
	if enable, present := data["is_active"]; present {
		if system {
			return nil, RuleError{Status: 409, Detail: "系统状态不能启停"}
		}
		if enable == false && active {
			var count int
			if err = tx.QueryRow(ctx, `SELECT count(*) FROM work_items WHERE project_id=$1::uuid AND status=$2`, project, key).Scan(&count); err != nil {
				return nil, err
			}
			if count > 0 {
				return nil, WorkflowStatusInUse{Count: count}
			}
		}
	}
	result, err := processRow(tx.QueryRow(ctx, `WITH u AS (UPDATE workflow_statuses s SET (name,position,is_active,updated_at)=(SELECT v.name,v.position,v.is_active,CASE WHEN v IS DISTINCT FROM s THEN now() ELSE s.updated_at END FROM jsonb_populate_record(s,$2::jsonb) v) WHERE id=$1::uuid RETURNING `+workflowStatusColumns+`) SELECT row_to_json(u) FROM u`, id, data), workflowStatusMissing)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}
