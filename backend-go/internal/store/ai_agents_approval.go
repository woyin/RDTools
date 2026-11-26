package store

import (
	"context"
	"encoding/json"

	"github.com/jackc/pgx/v5"
)

// CreateAgentApprovalTx binds the pending approval to the current run inputs.
func CreateAgentApprovalTx(ctx context.Context, tx pgx.Tx, id, tool string, args map[string]any) (string, error) {
	var run approvalManagedRun
	run.ID = id
	err := tx.QueryRow(ctx, `SELECT project_id::text,work_item_id::text,repository_id::text,context_bundle_id::text,workspace_path,user_id::text,status,input_version FROM agent_runs WHERE id=$1::uuid FOR UPDATE`, id).Scan(&run.Project, &run.WorkItem, &run.Repository, &run.Bundle, &run.Workspace, &run.User, &run.Status, &run.InputVersion)
	if err != nil {
		return "", err
	}
	raw, err := json.Marshal(map[string]any{"tool": tool, "arguments": args})
	if err != nil {
		return "", err
	}
	payload := string(raw)
	manifest, err := buildManagedApprovalManifest(ctx, tx, &run, &payload)
	if err != nil {
		return "", err
	}
	text, hash, err := approvalManifestHash(manifest)
	if err != nil {
		return "", err
	}
	var approval string
	err = tx.QueryRow(ctx, `INSERT INTO approval_requests(id,project_id,entity_type,entity_id,title,status,requester_id,payload_json,approval_manifest_json,approval_manifest_hash) VALUES(gen_random_uuid(),$1::uuid,'custom',$2::uuid,$3,'pending',$4::uuid,$5,$6,$7) RETURNING id::text`, run.Project, id, tool, run.User, payload, text, hash).Scan(&approval)
	if err != nil {
		return "", err
	}
	_, err = tx.Exec(ctx, `UPDATE agent_runs SET status='awaiting_approval',approval_request_id=$2::uuid WHERE id=$1::uuid`, id, approval)
	return approval, err
}

// CreateAgentTestCaseTx creates a test case using the caller's transaction and the supplied project and principal.
func CreateAgentTestCaseTx(ctx context.Context, tx pgx.Tx, data map[string]any) (TestingDocument, error) {
	return testingWriteOn(ctx, tx, "test_cases", "", "测试用例不存在", data)
}
