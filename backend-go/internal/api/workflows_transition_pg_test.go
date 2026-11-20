package api

import (
	"context"
	"errors"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestEnsureWorkflowTransitionTxPG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	tx, err := h.Pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(ctx)
	actor := principal(store.User{ID: h.UserID, Role: "member"})
	from := "planned"
	check := func(to string, want int) {
		t.Helper()
		err := store.EnsureWorkflowTransitionTx(ctx, tx, actor, &h.ProjectID, "test_run", &from, to)
		if want == 0 && err == nil {
			return
		}
		var status store.RuleError
		if want == 0 || !errors.As(err, &status) || status.Status != want {
			t.Fatalf("%s: want %d, got %v", to, want, err)
		}
	}
	check("completed", 0)
	if _, err = tx.Exec(ctx, `INSERT INTO workflow_transitions (id,project_id,entity_type,name,from_status,to_status,role_required,sort_order,is_active,created_at,updated_at,is_terminal) VALUES (gen_random_uuid(),$1,'test_run','start','planned','in_progress','tester',0,true,now(),now(),false)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	check("completed", 409)
	check("in_progress", 403)
	if _, err = tx.Exec(ctx, `UPDATE workflow_transitions SET role_required='owner' WHERE project_id=$1`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	check("in_progress", 0)
	if _, err = tx.Exec(ctx, `UPDATE workflow_transitions SET role_required='any' WHERE project_id=$1`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	check("in_progress", 0)
	if err = tx.Rollback(ctx); err != nil {
		t.Fatal(err)
	}
	if got := h.count(t, "workflow_transitions", "project_id=$1", h.ProjectID); got != 0 {
		t.Fatal(got)
	}
}
