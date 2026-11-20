package api

import (
	"context"
	"crypto/sha256"
	"fmt"
	"net/http"
	"os"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"strings"
	"testing"
	"time"
)

func TestDeliveryArtifactsPG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(ctx, `DELETE FROM delivery_artifacts WHERE project_id=$1`, h.ProjectID); err != nil {
			t.Error(err)
		}
	})
	actor := authz.Principal{UserID: h.UserID}
	operation := "artifact-1"
	in := store.DeliveryArtifactInput{Project: h.ProjectID, Kind: "patch", Content: []byte("test content"), Attempt: 1, Operation: &operation, WorkItem: &h.ItemID}
	root := t.TempDir()
	first, err := h.Server.store.StoreDeliveryArtifact(ctx, actor, root, in)
	if err != nil {
		t.Fatal(err)
	}
	same, err := h.Server.store.StoreDeliveryArtifact(ctx, actor, root, in)
	if err != nil || same.ID != first.ID {
		t.Fatalf("replay: %s %v", same.ID, err)
	}
	_, content, err := h.Server.store.ReadDeliveryArtifact(ctx, actor, first.ID)
	if err != nil || string(content) != "test content" {
		t.Fatalf("read: %q %v", content, err)
	}
	if err := os.WriteFile(first.Path, []byte("bad content!"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, _, err := h.Server.store.ReadDeliveryArtifact(ctx, actor, first.ID); err == nil {
		t.Fatal("read accepted corrupt content")
	}
}

func TestDeliveryPublicationsPG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterDeliveryRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(ctx, `DELETE FROM work_items WHERE project_id=$1 AND source_key LIKE 'ci:%'`, h.ProjectID); err != nil {
			t.Error(err)
		}
		if _, err := h.Pool.Exec(ctx, `DELETE FROM integration_events WHERE integration_id IN(SELECT id FROM integrations WHERE project_id=$1)`, h.ProjectID); err != nil {
			t.Error(err)
		}
		for _, table := range []string{"delivery_publication_intents", "delivery_artifacts", "coding_agent_runs", "agent_runs", "approval_requests", "repositories", "integrations"} {
			if _, err := h.Pool.Exec(ctx, `DELETE FROM `+table+` WHERE project_id=$1`, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	seed := func(q string, args ...any) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, q, args...).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	repo := seed(`INSERT INTO repositories(id,project_id,name,url,default_branch) VALUES(gen_random_uuid(),$1,'demo','https://github.com/demo/repo.git','main') RETURNING id`, h.ProjectID)
	approval := seed(`INSERT INTO approval_requests(id,project_id,requester_id,approver_id,title,entity_type,status,decided_at) VALUES(gen_random_uuid(),$1,$2,$2,'Publish','custom','approved','2026-06-01 00:00:00') RETURNING id`, h.ProjectID, h.UserID)
	run := seed(`INSERT INTO agent_runs(id,project_id,user_id,goal,status,approval_request_id,input_version) VALUES(gen_random_uuid(),$1,$2,'Publish','completed',$3,'v1') RETURNING id`, h.ProjectID, h.UserID, approval)
	coding := seed(`INSERT INTO coding_agent_runs(id,project_id,user_id,repository_id,parent_run_id,agent_name,prompt,workspace_path,status,input_version) VALUES(gen_random_uuid(),$1,$2,$3,$4,'agent','build','/workspace','completed','v1') RETURNING id`, h.ProjectID, h.UserID, repo, run)
	artifact := seed(`INSERT INTO delivery_artifacts(id,project_id,created_by,repository_id,run_id,attempt,kind,head_revision,target_tree,sha256,size_bytes,storage_path,input_version,trust_source) VALUES(gen_random_uuid(),$1,$2,$3,$4,1,'patch','abcd','1234','sha',1,'data','v1','trusted_runner') RETURNING id`, h.ProjectID, h.UserID, repo, coding)
	if _, err := h.Pool.Exec(ctx, `UPDATE delivery_artifacts SET work_item_id=$2 WHERE id=$1`, artifact, h.ItemID); err != nil {
		t.Fatal(err)
	}
	action := map[string]any{"tool": "open_pr", "arguments": map[string]any{"project_id": h.ProjectID, "coding_agent_run_id": coding}}
	manifest := map[string]any{"policy_version": "agent-tool-approval/v1", "approved_by": h.UserID, "approved_at": "2026-06-01T00:00:00", "action": action, "target": map[string]any{"remote_publish": true, "project_id": h.ProjectID, "repository_id": repo, "branch": "main", "default_branch": "main"}, "artifact": map[string]any{"id": artifact, "kind": "patch", "attempt": 1, "sha256": "sha", "input_version": "v1", "target_tree": "1234", "run_id": coding, "trust_source": "trusted_runner", "repository_id": repo}, "tree_digest": "workspace", "run_id": run, "project_id": h.ProjectID, "input_version": "v1"}
	raw := integrationCanonicalJSON(manifest)
	if _, err := h.Pool.Exec(ctx, `UPDATE approval_requests SET entity_id=$2,payload_json=$3,approval_manifest_json=$4,approval_manifest_hash=$5 WHERE id=$1`, approval, run, string(integrationCanonicalJSON(action)), string(raw), fmt.Sprintf("%x", sha256.Sum256(raw))); err != nil {
		t.Fatal(err)
	}
	base := "/api/v1/delivery/publications/"
	body := map[string]any{"operation_id": "op1", "project_id": h.ProjectID, "repository_id": repo, "approval_id": approval, "artifact_id": artifact, "target_branch": "main"}
	publication := wikiObject(t, h, "POST", base, body, 201)
	id := publication["id"].(string)
	if replay := wikiObject(t, h, "POST", base, body, 201); replay["id"] != id {
		t.Fatal(replay)
	}
	body["target_branch"] = "trunk"
	wikiObject(t, h, "POST", base, body, 409)
	wikiObject(t, h, "GET", base+id, nil, 200)
	list := customFieldsRequest(h, h.Token, "GET", base+"?project_id="+h.ProjectID+"&status=pending", nil)
	if list.Code != 200 || !strings.Contains(list.Body.String(), id) {
		t.Fatal(list.Body.String())
	}
	wikiObject(t, h, "POST", base+id+"/checks/reconcile", nil, 409)
	integration := seed(`INSERT INTO integrations(id,project_id,integration_type,name,config,enabled,webhook_token) VALUES(gen_random_uuid(),$1,'github','CI','{"repo_url":"demo/repo","required_checks":["build"]}',true,gen_random_uuid()::text) RETURNING id`, h.ProjectID)
	claim, err := h.Server.store.ClaimDeliveryPublication(ctx, id, "publisher", 300)
	if err != nil || claim == nil {
		t.Fatalf("claim: %v %v", claim, err)
	}
	if second, err := h.Server.store.ClaimDeliveryPublication(ctx, id, "second", 300); err != nil || second != nil {
		t.Fatalf("second claim: %v %v", second, err)
	}
	pr, link := "7", "https://github.com/demo/repo/pull/7"
	outcome := store.DeliveryPublicationOutcome{Status: "succeeded", ProviderPRID: &pr, ProviderPRURL: &link}
	if _, err := h.Server.store.RecordDeliveryPublicationOutcome(ctx, id, claim.LeaseToken, outcome); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Server.store.RecordDeliveryPublicationOutcome(ctx, id, claim.LeaseToken, outcome); err == nil {
		t.Fatal("recorded the same claim twice")
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO delivery_check_attempts(id,integration_id,repository_id,pull_request_number,head_sha,check_name,provider_run_id,attempt_number,delivery_id,check_status,conclusion) VALUES(gen_random_uuid(),$1,$2,7,'abcd','build','4',1,'event','completed','success')`, integration, repo); err != nil {
		t.Fatal(err)
	}
	if result := wikiObject(t, h, "GET", base+id+"/checks", nil, 200); result["state"] != "verified" {
		t.Fatal(result)
	}
	deliver := func(id, event, body string) {
		t.Helper()
		if _, err := h.Pool.Exec(ctx, `INSERT INTO delivery_webhook_events(id,integration_id,provider,delivery_id,event_type,payload_hash,payload,status) VALUES(gen_random_uuid(),$1,'github',$2,$3,'hash',$4,'received')`, integration, id, event, body); err != nil {
			t.Fatal(err)
		}
		if ran, err := h.Server.ProcessOneIntegrationDelivery(ctx, "delivery-test"); !ran || err != nil {
			t.Fatalf("worker: %v %v", ran, err)
		}
		var state string
		var detail *string
		if err := h.Pool.QueryRow(ctx, `SELECT status,error_detail FROM delivery_webhook_events WHERE integration_id=$1 AND delivery_id=$2`, integration, id).Scan(&state, &detail); err != nil || state != "processed" {
			t.Fatalf("delivery %s: %s %v %v", id, state, detail, err)
		}
	}
	for i, conclusion := range []string{"failure", "success"} {
		stamp := time.Date(2026, 6, 2+i, 0, 0, 0, 0, time.UTC).Format(time.RFC3339)
		deliver(conclusion, "check_run", fmt.Sprintf(`{"repository":{"full_name":"demo/repo"},"check_run":{"id":5,"status":"completed","conclusion":%q,"head_sha":"abcd","name":"build","pull_requests":[{"number":7}],"created_at":"2026-06-02T00:00:00Z","updated_at":%q}}`, conclusion, stamp))
		var bugState string
		want := []string{"needs_triage", "done"}[i]
		if err := h.Pool.QueryRow(ctx, `SELECT status FROM work_items WHERE project_id=$1 AND source_key LIKE 'ci:%'`, h.ProjectID).Scan(&bugState); err != nil || bugState != want {
			t.Fatalf("bug: %s %v", bugState, err)
		}
	}
	deliver("new-head", "pull_request", `{"repository":{"full_name":"demo/repo"},"action":"synchronize","pull_request":{"number":7,"head":{"sha":"beef"},"updated_at":"2026-06-04T00:00:00Z"}}`)
	if result := wikiObject(t, h, "GET", base+id+"/checks", nil, 200); result["state"] != "stale" {
		t.Fatal(result)
	}

}
