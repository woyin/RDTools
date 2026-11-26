package store

import (
	"context"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// UpdateTestingLifecycle keeps workflow checks, automation effects and the
// status write inside one caller-visible atomic operation.
func (s *Store) UpdateTestingLifecycle(ctx context.Context, p authz.Principal, entity, id string, data map[string]any) (TestingDocument, error) {
	table, missing := "releases", "发布不存在"
	if entity == "test_run" {
		table, missing = "test_runs", "测试运行不存在"
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	before, err := testingDocument(tx.QueryRow(ctx, `SELECT to_jsonb(t) FROM `+table+` t WHERE id=$1::uuid FOR UPDATE`, id), missing)
	if err != nil {
		return nil, err
	}
	project := before["project_id"].(string)
	if next, present := data["status"].(string); present {
		from := before["status"].(string)
		if err := EnsureWorkflowTransitionTx(ctx, tx, p, &project, entity, &from, next); err != nil {
			return nil, err
		}
		if _, err := s.TriggerAutomationsTx(ctx, tx, project, "status_changed", fmt.Sprintf("%s:%s:%s->%s", entity, id, from, next), &p.UserID); err != nil {
			return nil, err
		}
		if entity == "release" && next == "ready" {
			if _, err := s.TriggerAutomationsTx(ctx, tx, project, "release_ready", "release:"+id+":ready", &p.UserID); err != nil {
				return nil, err
			}
		}
	}
	result, err := testingWriteOn(ctx, tx, table, id, missing, data)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}

// UpdateTestResultLifecycle writes one test run result in one transaction. A
// failed or blocked status triggers the test_failed automations in the same
// transaction.
func (s *Store) UpdateTestResultLifecycle(ctx context.Context, userID, id string, data map[string]any) (TestingDocument, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	before, err := testingDocument(tx.QueryRow(ctx, `SELECT to_jsonb(t) FROM test_run_results t WHERE id=$1::uuid FOR UPDATE`, id), "测试执行结果不存在")
	if err != nil {
		return nil, err
	}
	result, err := testingWriteOn(ctx, tx, "test_run_results", id, "测试执行结果不存在", data)
	if err != nil {
		return nil, err
	}
	if status, ok := data["status"].(string); ok && (status == "failed" || status == "blocked") {
		var project string
		if err := tx.QueryRow(ctx, `SELECT project_id::text FROM test_runs WHERE id=$1::uuid`, before["run_id"]).Scan(&project); err != nil {
			return nil, err
		}
		if _, err := s.TriggerAutomationsTx(ctx, tx, project, "test_failed", fmt.Sprintf("test_run_result:%s:%s", id, status), &userID); err != nil {
			return nil, err
		}
	}
	return result, tx.Commit(ctx)
}
