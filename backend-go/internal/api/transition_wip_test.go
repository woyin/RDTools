package api

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// TestTransitionWIPPG proves that a full kanban status column with hard WIP
// enforcement rejects another work item entering that status with HTTP 409,
// and that disabling enforcement allows the same transition.
func TestTransitionWIPPG(t *testing.T) {
	h := wikiHarness(t)
	h.Handler = h.Server.Handler()
	t.Cleanup(func() {
		ctx := context.Background()
		for _, query := range []string{
			`DELETE FROM kanban_card_moves WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id=$1::uuid)`,
			`DELETE FROM kanban_columns WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id=$1::uuid)`,
			`DELETE FROM kanban_swimlanes WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id=$1::uuid)`,
			`DELETE FROM kanban_boards WHERE project_id=$1::uuid`,
		} {
			if _, err := h.Pool.Exec(ctx, query, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})

	// A second work item in the same project, initially not in the limited column.
	w := customFieldsRequest(h, h.Token, "POST", "/api/v1/work-items/", map[string]any{
		"project_id": h.ProjectID,
		"title":      "WIP 第二事项",
		"type":       "story",
		"priority":   "high",
	})
	if w.Code != http.StatusCreated {
		t.Fatalf("create second work item: status=%d body=%s", w.Code, w.Body.String())
	}
	var second struct {
		ID string `json:"id"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &second); err != nil || second.ID == "" {
		t.Fatalf("decode second work item: %v body=%s", err, w.Body.String())
	}

	// Board with a single in_progress column limited to one active item.
	w = customFieldsRequest(h, h.Token, "POST", "/api/v1/kanban/boards", map[string]any{
		"project_id": h.ProjectID,
		"name":       "WIP 看板",
		"columns": []any{
			map[string]any{"name": "进行中", "status_key": "in_progress", "wip_limit": 1},
		},
	})
	if w.Code != http.StatusCreated {
		t.Fatalf("create board: status=%d body=%s", w.Code, w.Body.String())
	}
	var board struct {
		ID string `json:"id"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &board); err != nil || board.ID == "" {
		t.Fatalf("decode board: %v body=%s", err, w.Body.String())
	}
	w = customFieldsRequest(h, h.Token, "GET", "/api/v1/kanban/boards/"+board.ID, nil)
	if w.Code != http.StatusOK {
		t.Fatalf("get board: status=%d body=%s", w.Code, w.Body.String())
	}
	var detail struct {
		Columns []struct {
			ID        string `json:"id"`
			StatusKey string `json:"status_key"`
		} `json:"columns"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &detail); err != nil || len(detail.Columns) != 1 || detail.Columns[0].StatusKey != "in_progress" {
		t.Fatalf("decode board columns: %v body=%s", err, w.Body.String())
	}
	columnID := detail.Columns[0].ID

	other := newAIHarness(t, openAISettings("", "", ""))
	for _, attempt := range []struct {
		method, path string
		body         any
	}{
		{"GET", "boards/" + board.ID + "/sle", nil},
		{"PUT", "boards/" + board.ID + "/sle", map[string]any{"sle_days": 3, "sle_percentile": 85}},
		{"PATCH", "columns/" + columnID + "/wip", map[string]any{"wip_limit": 1, "enforce_wip_hard": true}},
	} {
		resp := customFieldsRequest(h, other.Token, attempt.method, "/api/v1/ai-governance/kanban/"+attempt.path, attempt.body)
		if resp.Code != http.StatusForbidden {
			t.Errorf("non-member %s %s: %d", attempt.method, attempt.path, resp.Code)
		}
	}

	// Fill the column with the harness item.
	w = customFieldsRequest(h, h.Token, "PATCH", "/api/v1/work-items/"+h.ItemID+"/status", map[string]any{
		"status": "in_progress",
	})
	if w.Code != http.StatusOK {
		t.Fatalf("fill column: status=%d body=%s", w.Code, w.Body.String())
	}

	// Enable hard WIP enforcement on the full column.
	w = customFieldsRequest(h, h.Token, "PATCH", "/api/v1/ai-governance/kanban/columns/"+columnID+"/wip", map[string]any{
		"wip_limit":        1,
		"enforce_wip_hard": true,
	})
	if w.Code != http.StatusOK {
		t.Fatalf("enable hard WIP: status=%d body=%s", w.Code, w.Body.String())
	}

	// The second item must be blocked from entering the full column.
	w = customFieldsRequest(h, h.Token, "PATCH", "/api/v1/work-items/"+second.ID+"/status", map[string]any{
		"status": "in_progress",
	})
	if w.Code != http.StatusConflict {
		t.Fatalf("hard WIP full transition: status=%d want=%d body=%s", w.Code, http.StatusConflict, w.Body.String())
	}

	w = customFieldsRequest(h, h.Token, "POST", "/api/v1/work-items/", map[string]any{"title": "full column", "type": "task", "project_id": h.ProjectID, "status": "in_progress"})
	if w.Code != http.StatusConflict {
		t.Fatalf("direct create into full column: %d", w.Code)
	}

	// Transferring an already active item must reserve the destination slot too.
	db := h.Server.store
	ctx := context.Background()
	if _, err := db.TransitionWorkItem(ctx, other.UserID, true, other.ItemID, "in_progress", nil); err != nil {
		t.Fatal(err)
	}
	_, err := db.UpdateWorkItem(ctx, h.UserID, true, other.ItemID, store.WorkItemUpdate{Fields: map[string]any{"project_id": h.ProjectID}})
	var rejection *store.AdmissionError
	if !errors.As(err, &rejection) {
		t.Fatalf("transfer into full column: %v", err)
	}
	item, err := db.WorkItemByID(ctx, other.ItemID)
	if err != nil || item.ProjectID == nil || *item.ProjectID != other.ProjectID {
		t.Fatalf("project transfer did not roll back: %+v %v", item, err)
	}

	// Disabling hard WIP allows the same transition.
	w = customFieldsRequest(h, h.Token, "PATCH", "/api/v1/ai-governance/kanban/columns/"+columnID+"/wip", map[string]any{
		"wip_limit":        1,
		"enforce_wip_hard": false,
	})
	if w.Code != http.StatusOK {
		t.Fatalf("disable hard WIP: status=%d body=%s", w.Code, w.Body.String())
	}
	w = customFieldsRequest(h, h.Token, "PATCH", "/api/v1/work-items/"+second.ID+"/status", map[string]any{
		"status": "in_progress",
	})
	if w.Code != http.StatusOK {
		t.Fatalf("transition after disabling hard WIP: status=%d want=%d body=%s", w.Code, http.StatusOK, w.Body.String())
	}
}
