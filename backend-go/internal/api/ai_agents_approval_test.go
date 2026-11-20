package api

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/http"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/execution"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestAgentRoutesApprovalResumePG(t *testing.T) {
	ctx := context.Background()
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterApprovalsRoutes(mux)
	h.Handler = mux
	t.Cleanup(func() {
		for _, table := range []string{"run_events", "agent_run_steps", "execution_jobs", "agent_runs", "approval_requests"} {
			if _, err := h.Pool.Exec(ctx, "DELETE FROM "+table); err != nil {
				t.Error(err)
			}
		}
	})
	options := execution.DefaultOptions("approval-test")
	options.Handlers = make(map[execution.HandlerKey]execution.JobHandler)
	execution.RegisterAgentJobHandlers(options.Handlers, h.Server.store, execution.AgentJobOptions{Config: h.Server.cfg})
	for key, handler := range options.Handlers {
		options.Handlers[key] = diagnosticAgentHandler{handler, t}
	}
	worker := execution.Worker{Pool: h.Pool, Store: h.Server.store, Options: options}
	for _, tc := range []struct {
		label, title, tool, errorCode string
		tampered                      bool
	}{
		{"approved", "Approved item", "create_work_item", "", false},
		{"tampered", "Tampered item", "create_work_item", "input_mismatch", true},
		{"local_open_pr", "Local PR", "open_pr", "remote_publish_not_authorized", false},
		{"tampered_open_pr", "Tampered PR", "open_pr", "input_mismatch", true},
	} {
		t.Run(tc.label, func(t *testing.T) {
			approval := wikiObject(t, h, "POST", "/api/v1/approvals/", map[string]any{"project_id": h.ProjectID, "title": tc.title}, 201)
			id := approval["id"].(string)
			var run string
			if err := h.Pool.QueryRow(ctx, `INSERT INTO agent_runs(id,project_id,user_id,goal,status,approval_request_id,input_version) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'Task','awaiting_approval',$3::uuid,'version-1') RETURNING id::text`, h.ProjectID, h.UserID, id).Scan(&run); err != nil {
				t.Fatal(err)
			}
			action := map[string]any{"tool": tc.tool, "arguments": map[string]any{"project_id": h.ProjectID, "title": tc.title}}
			manifest, err := json.Marshal(map[string]any{
				"version": 1, "policy_version": "agent-tool-approval/v1", "run_id": run, "project_id": h.ProjectID, "work_item_id": nil, "input_version": "version-1", "context_bundle_id": nil, "context_bundle_hash": nil,
				"action": action, "target": map[string]any{"project_id": h.ProjectID, "repository_id": nil, "branch": nil, "default_branch": nil, "remote_publish": false},
				"artifact": nil, "tree_digest": nil, "review_id": nil, "review_snapshot_id": nil, "approved_by": nil, "approved_at": nil,
			})
			if err != nil {
				t.Fatal(err)
			}
			hash := sha256.Sum256(manifest)
			if _, err = h.Pool.Exec(ctx, `UPDATE approval_requests SET entity_id=$2::uuid,payload_json=$3::json::text,approval_manifest_json=$4,approval_manifest_hash=$5 WHERE id=$1::uuid`, id, run, action, string(manifest), hex.EncodeToString(hash[:])); err != nil {
				t.Fatal(err)
			}
			wikiObject(t, h, "POST", "/api/v1/approvals/"+id+"/decision", map[string]any{"status": "approved", "risk_override_reason": "Exercise the publication boundary after approval"}, 200)
			if tc.tampered {
				if _, err = h.Pool.Exec(ctx, `UPDATE approval_requests SET description='changed' WHERE id=$1::uuid`, id); err != nil {
					t.Fatal(err)
				}
			}
			if tc.tool == "open_pr" {
				execution.RegisterAgentJobHandlers(worker.Options.Handlers, h.Server.store, execution.AgentJobOptions{
					Config: h.Server.cfg,
					PublishClient: func(context.Context, string) (*http.Client, error) {
						t.Error("rejected open_pr reached the external HTTP boundary")
						return nil, fmt.Errorf("external calls prohibited")
					},
					Resume: func(context.Context, pgx.Tx, store.ApprovalResumeBinding) (string, error) {
						t.Error("rejected open_pr reached the effect callback")
						return "", nil
					},
				})
			}
			if count, err := worker.PollOnce(ctx); err != nil || count != 1 {
				t.Fatalf("count=%d err=%v", count, err)
			}
			var status, job, code string
			var items, receipts int
			err = h.Pool.QueryRow(ctx, `SELECT r.status,j.status,coalesce(j.error_code,''),(SELECT count(*) FROM work_items WHERE project_id=r.project_id AND title=$2),(SELECT count(*) FROM agent_run_steps WHERE run_id=r.id AND job_id=j.id AND effect_receipt IS NOT NULL) FROM agent_runs r JOIN execution_jobs j ON j.agent_run_id=r.id WHERE r.id=$1::uuid`, run, tc.title).Scan(&status, &job, &code, &items, &receipts)
			if err != nil {
				t.Fatal(err)
			}
			if tc.errorCode != "" {
				if status != "awaiting_approval" || job != "failed" || code != tc.errorCode || items != 0 || receipts != 0 {
					t.Fatalf("status=%s job=%s code=%s items=%d receipts=%d", status, job, code, items, receipts)
				}
			} else if status != "completed" || job != "succeeded" || items != 1 || receipts != 1 {
				t.Fatalf("status=%s job=%s items=%d receipts=%d", status, job, items, receipts)
			}
		})
	}
}
