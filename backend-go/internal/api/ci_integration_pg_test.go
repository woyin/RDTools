package api

import (
	"context"
	"testing"
)

func TestCIIntegrationWorkerPG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	var integration string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO integrations(id,project_id,integration_type,name,enabled,webhook_token) VALUES(gen_random_uuid(),$1,'github','CI',true,gen_random_uuid()::text) RETURNING id`, h.ProjectID).Scan(&integration); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		for _, query := range []string{`DELETE FROM integration_events WHERE integration_id IN (SELECT id FROM integrations WHERE project_id=$1)`, `DELETE FROM integrations WHERE project_id=$1`, `DELETE FROM repositories WHERE project_id=$1`} {
			if _, err := h.Pool.Exec(ctx, query, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	if _, err := h.Pool.Exec(ctx, `INSERT INTO repositories(id,project_id,name,url,default_branch) VALUES(gen_random_uuid(),$1,'CI repo','https://github.com/demo/check.git','main')`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct{ id, event, body string }{
		{"check", "check_run", `{"repository":{"full_name":"demo/check"},"check_run":{"id":13,"status":"completed","conclusion":"success","head_sha":"ABCDEF","name":"build","pull_requests":[{"number":4}],"updated_at":"2026-06-01T12:00:00Z"}}`},
		{"push", "push", `{"after":"abcdef","ref":"refs/heads/main","commits":[{"id":"abcdef","message":"fix RD-22","author":{"name":"RDTools"}}]}`},
	} {
		if test.id == "push" {
			if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET source_summary='RD-22' WHERE id=$1`, h.ItemID); err != nil {
				t.Fatal(err)
			}
		}
		if _, err := h.Pool.Exec(ctx, `INSERT INTO delivery_webhook_events(id,integration_id,provider,delivery_id,event_type,payload_hash,payload,status) VALUES(gen_random_uuid(),$1,'github',$2,$3,'hash',$4,'received')`, integration, test.id, test.event, test.body); err != nil {
			t.Fatal(err)
		}
		if ran, err := h.Server.ProcessOneIntegrationDelivery(ctx, "ci-test"); err != nil || !ran {
			t.Fatalf("worker: %v %v", ran, err)
		}
		var status string
		var detail *string
		if err := h.Pool.QueryRow(ctx, `SELECT status,error_detail FROM delivery_webhook_events WHERE integration_id=$1 AND delivery_id=$2`, integration, test.id).Scan(&status, &detail); err != nil || status != "processed" {
			t.Fatalf("%s: %s %v %v", test.id, status, detail, err)
		}
	}
	var checks, links int
	if err := h.Pool.QueryRow(ctx, `SELECT (SELECT count(*) FROM delivery_check_attempts WHERE integration_id=$1 AND head_sha='abcdef' AND conclusion='success'),(SELECT count(*) FROM git_work_item_links WHERE integration_id=$1 AND work_item_id=$2)`, integration, h.ItemID).Scan(&checks, &links); err != nil || checks != 1 || links != 2 {
		t.Fatalf("checks=%d links=%d err=%v", checks, links, err)
	}
}
