package store

import (
	"context"
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// CreateTestRunSummary stores a pending AI draft with the run summary and the
// failed result count, and returns the draft ID.
func (s *Store) CreateTestRunSummary(ctx context.Context, run TestingDocument, user, summary, model string) (string, error) {
	results, err := s.ListTestRunResults(ctx, run["id"].(string))
	if err != nil {
		return "", err
	}
	failed := 0
	for _, result := range results {
		if result["status"] == "failed" || result["status"] == "blocked" {
			failed++
		}
	}
	payload, err := json.Marshal(map[string]any{"summary": summary, "test_run_id": run["id"], "total_results": len(results), "failed_count": failed})
	if err != nil {
		return "", err
	}
	var id string
	err = s.pool.QueryRow(ctx, `INSERT INTO ai_drafts(id,project_id,kind,created_by,payload_schema_version,payload,revision,source_ref,generation_mode,generation_model,prompt_version,status,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'test_summary',$2::uuid,1,$3::json,1,$4,'chat_summary',$5,'unknown','pending',now(),now()) RETURNING id::text`, run["project_id"], user, string(payload), "test_run:"+run["id"].(string), model).Scan(&id)
	return id, err
}

// AdoptTestRunSummary writes the summary to the run in one transaction. When
// draftID is set the draft is locked first and must be a pending test_summary
// draft of this run at the given revision.
func (s *Store) AdoptTestRunSummary(ctx context.Context, p authz.Principal, runID, summary string, draftID *string, revision int) (TestingDocument, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	run, err := testingDocument(tx.QueryRow(ctx, `SELECT to_jsonb(t) FROM test_runs t WHERE id=$1::uuid FOR UPDATE`, runID), "测试执行不存在")
	if err != nil {
		return nil, err
	}
	if draftID != nil {
		draft, e := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid FOR UPDATE`, *draftID))
		if e != nil {
			return nil, e
		}
		if draft.ProjectID != run["project_id"] || draft.Kind != "test_summary" || draft.SourceRef == nil || *draft.SourceRef != "test_run:"+runID {
			return nil, ruleError(422, "草稿不属于此测试执行")
		}
		if draft.Status != "pending" {
			return nil, ruleError(409, "草稿已被处理")
		}
		if draft.Revision != revision {
			return nil, ruleError(409, "草稿版本冲突")
		}
		if _, err = tx.Exec(ctx, `UPDATE ai_drafts SET status='accepted',decision_note='采纳测试运行总结',revision=revision+1,updated_at=now() WHERE id=$1::uuid`, draft.ID); err != nil {
			return nil, err
		}
		if _, err = tx.Exec(ctx, `INSERT INTO ai_draft_adoptions(id,draft_id,decision,decided_by,created_case_ids,feedback,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,true,$2::uuid,$3::json,'采纳测试运行总结',now(),now())`, draft.ID, p.UserID, `[{"kind":"test_run","id":"`+runID+`"}]`); err != nil {
			return nil, err
		}
		input := DecisionInput{Decision: "accept", Note: nil}
		draft.CreatedBy = p.UserID
		if err = writeDraftDecisionLedger(ctx, tx, draft, input); err != nil {
			return nil, err
		}
		if err = writeDraftDecisionAudit(ctx, tx, p, draft, input); err != nil {
			return nil, err
		}
	}
	doc, err := testingWriteOn(ctx, tx, "test_runs", runID, "测试执行不存在", map[string]any{"summary": summary})
	if err != nil {
		return nil, err
	}
	if err = tx.Commit(ctx); err != nil {
		return nil, err
	}
	return doc, nil
}
