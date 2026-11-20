package api

import (
	"context"
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"testing"
)

func TestCreateWorkItemCallerTransactionPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	ctx := context.Background()
	var before int
	if err := h.Pool.QueryRow(ctx, `SELECT next_work_item_number FROM projects WHERE id=$1::uuid`, h.ProjectID).Scan(&before); err != nil {
		t.Fatal(err)
	}
	tx, err := h.Pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(ctx)
	item, err := h.Server.store.CreateWorkItemTx(ctx, tx, h.UserID, false, store.WorkItemCreate{Title: "caller rollback", Type: "task", Status: "needs_triage", Priority: "medium", ProjectID: &h.ProjectID, Clarifications: json.RawMessage(`[]`)})
	if err != nil {
		t.Fatal(err)
	}
	if item.ID == "" {
		t.Fatal("created item missing identity")
	}
	if err := tx.Rollback(ctx); err != nil {
		t.Fatal(err)
	}
	var items, audits, after int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM work_items WHERE id=$1::uuid`, item.ID).Scan(&items); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE entity_id=$1`, item.ID).Scan(&audits); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT next_work_item_number FROM projects WHERE id=$1::uuid`, h.ProjectID).Scan(&after); err != nil {
		t.Fatal(err)
	}
	if items != 0 || audits != 0 || after != before {
		t.Fatalf("outer rollback: items=%d audits=%d counter=%d want=%d", items, audits, after, before)
	}
}
