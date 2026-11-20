package store

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
)

func (s *Store) CreateTestRunResult(ctx context.Context, userID string, isAdmin bool, runID string, data map[string]any, createBug bool) (TestingDocument, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	run, err := testingDocument(tx.QueryRow(ctx, `SELECT to_jsonb(t) FROM test_runs t WHERE id=$1::uuid FOR UPDATE`, runID), "测试执行不存在")
	if err != nil {
		return nil, err
	}
	data["run_id"] = runID
	if data["work_item_id"] == nil {
		data["work_item_id"] = run["work_item_id"]
	}
	if createBug && data["status"] == "failed" {
		bugID, e := s.testRunFailureDefectTx(ctx, tx, userID, isAdmin, run, data)
		if e != nil {
			return nil, e
		}
		data["bug_work_item_id"] = bugID
	}
	result, err := testingWriteOn(ctx, tx, "test_run_results", "", "测试执行结果不存在", data)
	if err != nil {
		return nil, err
	}
	if status, ok := data["status"].(string); ok && (status == "failed" || status == "blocked") {
		if _, err := s.TriggerAutomationsTx(ctx, tx, run["project_id"].(string), "test_failed", "test_run_result:"+result["id"].(string)+":"+status, &userID); err != nil {
			return nil, err
		}
	}
	if err = tx.Commit(ctx); err != nil {
		return nil, err
	}
	return result, nil
}

func (s *Store) testRunFailureDefectTx(ctx context.Context, tx pgx.Tx, userID string, isAdmin bool, run TestingDocument, data map[string]any) (string, error) {
	caseID := "general"
	if value, ok := data["test_case_id"].(string); ok {
		caseID = value
	}
	source := "test_run:" + run["id"].(string) + ":case:" + caseID
	var existing string
	err := tx.QueryRow(ctx, `SELECT id::text FROM work_items WHERE source_summary=$1 AND status<>'closed' LIMIT 1`, source).Scan(&existing)
	if err == nil {
		return existing, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return "", err
	}
	title := "测试失败：" + run["name"].(string)
	if caseID != "general" {
		doc, e := testingDocument(tx.QueryRow(ctx, `SELECT to_jsonb(t) FROM test_cases t WHERE id=$1::uuid`, caseID), "测试用例不存在")
		if e != nil {
			return "", e
		}
		title += " · " + doc["title"].(string)
	}
	project := run["project_id"].(string)
	var parent *string
	sourceID, _ := data["work_item_id"].(string)
	if sourceID == "" {
		sourceID, _ = run["work_item_id"].(string)
	}
	cursor := sourceID
	seen := map[string]bool{}
	for cursor != "" && !seen[cursor] {
		seen[cursor] = true
		item, e := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid`, cursor))
		if e != nil {
			return "", e
		}
		if item.ProjectID == nil || *item.ProjectID != project {
			break
		}
		if item.Type == "epic" {
			parent = &item.ID
			break
		}
		cursor = ""
		if item.ParentID != nil {
			cursor = *item.ParentID
		}
	}
	description := "测试执行失败"
	if value, ok := data["actual_result"].(string); ok && value != "" {
		description = value
	} else if value, ok := data["failure_analysis"].(string); ok && value != "" {
		description = value
	}
	var risk *string
	if value, ok := data["failure_analysis"].(string); ok {
		risk = &value
	}
	bug, err := s.CreateWorkItemTx(ctx, tx, userID, isAdmin, WorkItemCreate{Title: title, Description: &description, Type: "bug", Status: "needs_triage", Priority: "high", ProjectID: &project, ParentID: parent, Risk: risk, SourceSummary: &source})
	if err != nil {
		return "", err
	}
	if sourceID != "" && seen[sourceID] {
		item, e := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid`, sourceID))
		if e != nil {
			return "", e
		}
		if item.ProjectID != nil && *item.ProjectID == project {
			if _, err = tx.Exec(ctx, `INSERT INTO work_item_links(id,source_id,target_id,link_type,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'relates_to',now(),now())`, bug.ID, sourceID); err != nil {
				return "", err
			}
		}
	}
	return bug.ID, nil
}
