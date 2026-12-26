package api

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"strings"
	"testing"
	"time"
)

func TestConcurrentWIPAdmissionPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	db := h.Server.store
	board, err := db.CreateBoard(ctx, store.KanbanBoardInput{ProjectID: &h.ProjectID, Name: "Capacity", BoardType: "kanban"})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := db.DeleteBoard(context.Background(), board.ID); err != nil {
			t.Error(err)
		}
	})
	_, err = h.Pool.Exec(ctx, `UPDATE kanban_columns SET enforce_wip_hard=true,wip_limit=1,statuses='["in_progress","needs_validation"]',status_key='doing' WHERE board_id=$1 AND status_key='in_progress'`, board.ID)
	if err != nil {
		t.Fatal(err)
	}
	var other string
	err = h.Pool.QueryRow(ctx, `INSERT INTO work_items (id,title,type,status,priority,clarification_questions,project_id,reporter_id) SELECT gen_random_uuid(),'other',type,status,priority,'[]',project_id,reporter_id FROM work_items WHERE id=$1 RETURNING id::text`, h.ItemID).Scan(&other)
	if err != nil {
		t.Fatal(err)
	}
	start := make(chan struct{})
	results := make(chan error, 2)
	for _, id := range []string{h.ItemID, other} {
		go func() {
			<-start
			_, err := db.TransitionWorkItem(ctx, h.UserID, true, id, "in_progress", nil)
			results <- err
		}()
	}
	close(start)
	a, b := <-results, <-results
	if a == nil {
		a, b = b, a
	}
	if b != nil || a == nil || !strings.Contains(a.Error(), "WIP") {
		t.Fatalf("want one WIP rejection, got %v / %v", a, b)
	}
	var winner string
	if err := h.Pool.QueryRow(ctx, `SELECT id::text FROM work_items WHERE project_id=$1 AND status='in_progress'`, h.ProjectID).Scan(&winner); err != nil {
		t.Fatal(err)
	}
	if _, err := db.TransitionWorkItem(ctx, h.UserID, true, winner, "needs_validation", nil); err != nil {
		t.Fatalf("same column: %v", err)
	}
	metrics, err := db.GetKanbanSLEMetrics(ctx, board.ID)
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range metrics.Columns {
		if c.StatusKey == "doing" && c.ActiveCount == 1 {
			return
		}
	}
	t.Fatalf("grouped WIP count: %+v", metrics.Columns)
}
