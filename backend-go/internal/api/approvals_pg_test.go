package api

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestApprovalsLifecyclePG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body struct{ Messages []struct{ Content string } }
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil || len(body.Messages) == 0 || !strings.Contains(body.Messages[0].Content, "Review release") {
			t.Error("approval not supplied to review")
		}
		writeJSON(w, 200, map[string]any{"choices": []any{map[string]any{"message": map[string]any{"content": "审批意见"}, "finish_reason": "stop"}}})
	}))
	defer upstream.Close()
	h.Server.cfg.AI = openAISettings("approval-test", "test-model", upstream.URL)
	mux := http.NewServeMux()
	h.Server.RegisterApprovalsRoutes(mux)
	h.Handler = mux
	t.Cleanup(func() {
		for _, query := range []string{
			`DELETE FROM automation_runs WHERE rule_id IN(SELECT id FROM automation_rules WHERE project_id=$1::uuid)`,
			`DELETE FROM automation_rules WHERE project_id=$1::uuid`,
			`DELETE FROM execution_jobs WHERE project_id=$1::uuid`,
			`DELETE FROM agent_runs WHERE project_id=$1::uuid`,
			`DELETE FROM notifications WHERE project_id=$1::uuid`,
			`DELETE FROM approval_requests WHERE project_id=$1::uuid`,
		} {
			if _, err := h.Pool.Exec(ctx, query, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	const base = "/api/v1/approvals"
	result := wikiObject(t, h, "POST", base+"/", map[string]any{"project_id": h.ProjectID, "title": "Review release"}, 201)
	if result["entity_type"] != "custom" || result["status"] != "pending" {
		t.Fatal(result)
	}
	id := result["id"].(string)
	path := base + "/" + id
	result = wikiObject(t, h, "PUT", path, map[string]any{"description": "Version 1"}, 200)
	if result["description"] != "Version 1" {
		t.Fatal(result)
	}
	result = wikiObject(t, h, "POST", path+"/ai-review", map[string]any{}, 200)
	if result["review"] != "审批意见" {
		t.Fatal(result)
	}
	result = wikiObject(t, h, "GET", path, nil, 200)
	if result["ai_review"] != "审批意见" {
		t.Fatal(result)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO automation_rules (id,project_id,name,trigger,action,is_active) VALUES (gen_random_uuid(),$1::uuid,'Decision notification','approval_decided','notify_owner',true)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE approval_requests SET payload_json='{"tool":"open_pr","blocking":true}' WHERE id=$1::uuid`, id); err != nil {
		t.Fatal(err)
	}
	wikiObject(t, h, "POST", path+"/decision", map[string]any{"status": "approved"}, 409)
	result = wikiObject(t, h, "POST", path+"/decision", map[string]any{"status": "approved", "risk_override_reason": "Accepted"}, 200)
	if result["status"] != "approved" || result["decision_notes"] != "风险例外原因：Accepted" || result["approver_id"] != h.UserID {
		t.Fatal(result)
	}
	result = wikiObject(t, h, "POST", path+"/decision", map[string]any{"status": "rejected"}, 200)
	if result["status"] != "approved" || h.count(t, "notifications", "project_id=$1", h.ProjectID) != 1 {
		t.Fatal(result)
	}
	list := customFieldsRequest(h, h.Token, "GET", base+"/?project_id="+h.ProjectID+"&status=approved", nil)
	if list.Code != 200 || !strings.Contains(list.Body.String(), id) {
		t.Fatal(list.Code, list.Body.String())
	}
	wikiObject(t, h, "DELETE", path, nil, 204)
	wikiObject(t, h, "GET", path, nil, 404)

	result = wikiObject(t, h, "POST", base+"/", map[string]any{"project_id": h.ProjectID, "title": "Managed case"}, 201)
	id = result["id"].(string)
	path = base + "/" + id
	var run string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO agent_runs(id,project_id,user_id,goal,status,approval_request_id,input_version) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'Task','awaiting_approval',$3::uuid,'version-1') RETURNING id::text`, h.ProjectID, h.UserID, id).Scan(&run); err != nil {
		t.Fatal(err)
	}
	manifest, err := json.Marshal(map[string]any{
		"version": 1, "policy_version": "agent-tool-approval/v1", "run_id": run, "project_id": h.ProjectID, "work_item_id": nil, "input_version": "version-1", "context_bundle_id": nil, "context_bundle_hash": nil,
		"action": map[string]any{"tool": "create_work_item", "arguments": map[string]any{"project_id": h.ProjectID, "title": "Approved item"}}, "target": map[string]any{"project_id": h.ProjectID, "repository_id": nil, "branch": nil, "default_branch": nil, "remote_publish": false},
		"artifact": nil, "tree_digest": nil, "review_id": nil, "review_snapshot_id": nil, "approved_by": nil, "approved_at": nil,
	})
	if err != nil {
		t.Fatal(err)
	}
	hash := sha256.Sum256(manifest)
	if _, err = h.Pool.Exec(ctx, `UPDATE approval_requests SET entity_id=$2::uuid,payload_json=json_build_object('tool','create_work_item','arguments',json_build_object('project_id',$5::text,'title','Approved item'))::text,approval_manifest_json=$3,approval_manifest_hash=$4 WHERE id=$1::uuid`, id, run, string(manifest), hex.EncodeToString(hash[:]), h.ProjectID); err != nil {
		t.Fatal(err)
	}
	wikiObject(t, h, "PUT", path, map[string]any{"status": "approved"}, 409)
	result = wikiObject(t, h, "POST", path+"/decision", map[string]any{"status": "approved"}, 200)
	if result["approval_manifest"].(map[string]any)["approved_by"] != h.UserID || h.count(t, "execution_jobs", "agent_run_id=$1 AND idempotency_key=$2", run, "approval_resume:"+id) != 1 {
		t.Fatal(result)
	}
	var jobPayload []byte
	if err = h.Pool.QueryRow(ctx, `SELECT payload FROM execution_jobs WHERE agent_run_id=$1::uuid AND idempotency_key=$2`, run, "approval_resume:"+id).Scan(&jobPayload); err != nil {
		t.Fatal(err)
	}
	tx, err := h.Pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(ctx)
	binding, err := store.ValidateApprovalResumeTx(ctx, tx, h.ProjectID, jobPayload, time.Hour, time.Now())
	if err != nil || binding.Tool != "create_work_item" || binding.Initiator.UserID != h.UserID || binding.Arguments["title"] != "Approved item" {
		t.Fatal(binding, err)
	}
	if _, err = tx.Exec(ctx, `UPDATE approval_requests SET description='changed' WHERE id=$1::uuid`, id); err != nil {
		t.Fatal(err)
	}
	if _, err = store.ValidateApprovalResumeTx(ctx, tx, h.ProjectID, jobPayload, time.Hour, time.Now()); err == nil {
		t.Fatal("changed approval input was accepted")
	}
}
