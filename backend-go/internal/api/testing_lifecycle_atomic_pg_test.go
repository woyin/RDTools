package api

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"testing"
)

func TestTestingLifecycleAutomationAtomicPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()
	release, err := h.Server.store.SaveRelease(ctx, "", map[string]any{"project_id": h.ProjectID, "name": "atomic", "version": "1", "status": "planning"})
	if err != nil {
		t.Fatal(err)
	}
	id := release["id"].(string)
	if _, err := h.Pool.Exec(ctx, `INSERT INTO automation_rules(id,project_id,name,trigger,action,is_active,created_by_id) VALUES(gen_random_uuid(),$1::uuid,'ready notification','release_ready','notify_owner',true,$2::uuid)`, h.ProjectID, h.UserID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `ALTER TABLE releases ADD CONSTRAINT atomic_release_name CHECK(name <> 'reject-write')`); err != nil {
		t.Fatal(err)
	}
	p := authz.Principal{UserID: h.UserID}
	if _, err := h.Server.store.UpdateTestingLifecycle(ctx, p, "release", id, map[string]any{"status": "ready", "name": "reject-write"}); err == nil {
		t.Fatal("expected write failure")
	}
	var status string
	var notifications, runs int
	if err := h.Pool.QueryRow(ctx, `SELECT status FROM releases WHERE id=$1::uuid`, id).Scan(&status); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT (SELECT count(*) FROM notifications WHERE project_id=$1::uuid),(SELECT count(*) FROM automation_runs r JOIN automation_rules a ON a.id=r.rule_id WHERE a.project_id=$1::uuid)`, h.ProjectID).Scan(&notifications, &runs); err != nil {
		t.Fatal(err)
	}
	if status != "planning" || notifications != 0 || runs != 0 {
		t.Fatalf("atomic rollback: status=%s notifications=%d runs=%d", status, notifications, runs)
	}
	if _, err := h.Server.store.UpdateTestingLifecycle(ctx, p, "release", id, map[string]any{"status": "ready"}); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT (SELECT count(*) FROM notifications WHERE project_id=$1::uuid),(SELECT count(*) FROM automation_runs r JOIN automation_rules a ON a.id=r.rule_id WHERE a.project_id=$1::uuid)`, h.ProjectID).Scan(&notifications, &runs); err != nil {
		t.Fatal(err)
	}
	if notifications != 1 || runs != 1 {
		t.Fatalf("automation missing: notifications=%d runs=%d", notifications, runs)
	}
	t.Cleanup(func() {
		for _, query := range []string{`DELETE FROM automation_runs WHERE rule_id IN(SELECT id FROM automation_rules WHERE project_id=$1::uuid)`, `DELETE FROM automation_rules WHERE project_id=$1::uuid`, `DELETE FROM releases WHERE project_id=$1::uuid`} {
			h.Pool.Exec(context.Background(), query, h.ProjectID)
		}
	})
}
