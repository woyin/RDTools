package store

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
)

// CreateTestRunResult inserts one result for an existing test run in one
// transaction. The run row is locked first. When createBug is true and the
// status is failed, the defect work item for the run and case is created or
// reused before the result is written.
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

// testRunFailureDefectTx returns the defect work item ID for a failed result.
// It reuses an open defect with the same source key, or creates one inside the
// caller's transaction and links it to the source work item. The caller must
// hold the run row lock.
func (s *Store) testRunFailureDefectTx(ctx context.Context, tx pgx.Tx, userID string, isAdmin bool, run TestingDocument, data map[string]any) (string, error) {
	caseID := testRunDefectCaseID(data)
	source := testRunDefectSourceKey(run["id"].(string), caseID)
	existing, err := testRunDefectExisting(ctx, tx, source)
	if err != nil || existing != "" {
		return existing, err
	}
	title, err := testRunDefectTitle(ctx, tx, run, caseID)
	if err != nil {
		return "", err
	}
	sourceID := testRunDefectSourceID(data, run)
	project := run["project_id"].(string)
	parent, err := testRunDefectEpicParent(ctx, tx, project, sourceID)
	if err != nil {
		return "", err
	}
	description, risk := testRunDefectDetails(data)
	bug, err := s.CreateWorkItemTx(ctx, tx, userID, isAdmin, WorkItemCreate{Title: title, Description: &description, Type: "bug", Status: "needs_triage", Priority: "high", ProjectID: &project, ParentID: parent, Risk: risk, SourceSummary: &source})
	if err != nil {
		return "", err
	}
	if sourceID != "" {
		if err = testRunDefectLink(ctx, tx, project, sourceID, bug.ID); err != nil {
			return "", err
		}
	}
	return bug.ID, nil
}

// testRunDefectCaseID returns the test case ID of the result payload. A result
// without a case ID belongs to the general case.
func testRunDefectCaseID(data map[string]any) string {
	if value, ok := data["test_case_id"].(string); ok {
		return value
	}
	return "general"
}

// testRunDefectSourceKey builds the source_summary key that marks a defect as
// the failure of one run and case.
func testRunDefectSourceKey(runID, caseID string) string {
	return "test_run:" + runID + ":case:" + caseID
}

// testRunDefectExisting returns the open defect ID recorded for source. It
// returns an empty ID when no open defect exists.
func testRunDefectExisting(ctx context.Context, tx pgx.Tx, source string) (string, error) {
	var existing string
	err := tx.QueryRow(ctx, `SELECT id::text FROM work_items WHERE source_summary=$1 AND status<>'closed' LIMIT 1`, source).Scan(&existing)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	return existing, nil
}

// testRunDefectTitle builds the defect title from the run name and, for a
// specific case, the case title.
func testRunDefectTitle(ctx context.Context, tx pgx.Tx, run TestingDocument, caseID string) (string, error) {
	title := "测试失败：" + run["name"].(string)
	if caseID == "general" {
		return title, nil
	}
	doc, err := testingDocument(tx.QueryRow(ctx, `SELECT to_jsonb(t) FROM test_cases t WHERE id=$1::uuid`, caseID), "测试用例不存在")
	if err != nil {
		return "", err
	}
	return title + " · " + doc["title"].(string), nil
}

// testRunDefectSourceID returns the work item ID that the defect relates to.
// The result payload wins over the run work item.
func testRunDefectSourceID(data map[string]any, run TestingDocument) string {
	sourceID, _ := data["work_item_id"].(string)
	if sourceID == "" {
		sourceID, _ = run["work_item_id"].(string)
	}
	return sourceID
}

// testRunDefectEpicParent walks from sourceID to its epic ancestor inside the
// project and returns that epic ID. It returns nil when the walk leaves the
// project or reaches no epic.
func testRunDefectEpicParent(ctx context.Context, tx pgx.Tx, project, sourceID string) (*string, error) {
	cursor := sourceID
	seen := map[string]bool{}
	for cursor != "" && !seen[cursor] {
		seen[cursor] = true
		item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid`, cursor))
		if err != nil {
			return nil, err
		}
		if item.ProjectID == nil || *item.ProjectID != project {
			return nil, nil
		}
		if item.Type == "epic" {
			return &item.ID, nil
		}
		cursor = ""
		if item.ParentID != nil {
			cursor = *item.ParentID
		}
	}
	return nil, nil
}

// testRunDefectDetails returns the defect description and risk note from the
// result payload. The actual result wins over the failure analysis.
func testRunDefectDetails(data map[string]any) (string, *string) {
	description := "测试执行失败"
	analysis, hasAnalysis := data["failure_analysis"].(string)
	if value, ok := data["actual_result"].(string); ok && value != "" {
		description = value
	} else if hasAnalysis && analysis != "" {
		description = analysis
	}
	var risk *string
	if hasAnalysis {
		value := analysis
		risk = &value
	}
	return description, risk
}

// testRunDefectLink records a relates_to link from the defect to its source
// work item. The link is skipped when the source item is outside the project.
// The caller reaches this helper only for a non-empty source ID, which the
// ancestry walk always visits, so no extra visited check is needed.
func testRunDefectLink(ctx context.Context, tx pgx.Tx, project, sourceID, bugID string) error {
	item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid`, sourceID))
	if err != nil {
		return err
	}
	if item.ProjectID == nil || *item.ProjectID != project {
		return nil
	}
	_, err = tx.Exec(ctx, `INSERT INTO work_item_links(id,source_id,target_id,link_type,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'relates_to',now(),now())`, bugID, sourceID)
	return err
}
