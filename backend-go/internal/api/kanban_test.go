package api

import (
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestColumnWIPCountsEveryStatusOfTheColumn(t *testing.T) {
	column := store.KanbanColumn{
		StatusKey: "needs_triage",
		Statuses:  []string{"needs_review", "needs_triage", "ready_for_planning"},
	}
	items := []store.WorkItem{
		{ID: "1", Status: "needs_triage"},
		{ID: "2", Status: "needs_review"},
		{ID: "3", Status: "in_progress"},
		{ID: "4", Status: "ready_for_planning"},
	}
	if got := columnWIP(column, items); got != 3 {
		t.Fatalf("multi-status column must count every status, got %d", got)
	}
	single := store.KanbanColumn{StatusKey: "in_progress"}
	if got := columnWIP(single, items); got != 1 {
		t.Fatalf("a column without a status list counts its status key, got %d", got)
	}
}

func TestColumnResponseFlagsWIPOverrun(t *testing.T) {
	limit := 1
	column := store.KanbanColumn{StatusKey: "in_progress", WIPLimit: &limit}
	over := toColumnResponse(column, 2)
	if !over.WIPExceeded || over.CurrentWIP != 2 {
		t.Fatalf("a column past its limit must flag the overrun: %+v", over)
	}
	within := toColumnResponse(column, 1)
	if within.WIPExceeded {
		t.Fatalf("a column at its limit is not over it: %+v", within)
	}
	unlimited := toColumnResponse(store.KanbanColumn{StatusKey: "done"}, 99)
	if unlimited.WIPExceeded {
		t.Fatalf("a column without a limit is never over it: %+v", unlimited)
	}
	if len(over.Statuses) != 1 || over.Statuses[0] != "in_progress" {
		t.Fatalf("the response must expose the counted statuses: %+v", over.Statuses)
	}
}

func TestDefaultColumnStateListMatchesPythonJSON(t *testing.T) {
	if got := store.EncodingStatusList([]string{"closed", "done"}); got != `["closed", "done"]` {
		t.Fatalf("status lists keep json.dumps spacing, got %s", got)
	}
}
