package api

import (
	"context"
	"encoding/json"
	"net/http"
	"testing"
)

func TestRankActivityAndBoardOrderPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	h.Handler = h.Server.Handler()
	ctx := context.Background()
	var projectKey, secondID string
	if err := h.Pool.QueryRow(ctx, `SELECT key FROM projects WHERE id=$1`, h.ProjectID).Scan(&projectKey); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET rank='0' WHERE id=$1`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items (id, title, type, status, priority, project_id, rank, clarification_questions)
		VALUES (gen_random_uuid(), 'Second card', 'feature', 'needs_triage', 'high', $1, '1', '[]') RETURNING id::text`, h.ProjectID).Scan(&secondID); err != nil {
		t.Fatal(err)
	}

	response := customFieldsRequest(h, h.Token, http.MethodPost, "/api/v1/work-items/"+secondID+"/rank", map[string]string{"before_id": h.ItemID})
	customFieldsStatus(t, response, http.StatusOK)

	t.Run("board reload", func(t *testing.T) {
		response := customFieldsRequest(h, h.Token, http.MethodGet, "/api/v1/work-items/board?project="+projectKey, nil)
		customFieldsStatus(t, response, http.StatusOK)
		var board projectBoardResponse
		if err := json.Unmarshal(response.Body.Bytes(), &board); err != nil {
			t.Fatal(err)
		}
		if len(board.Items) != 2 || board.Items[0].ID != secondID || board.Items[1].ID != h.ItemID {
			t.Fatalf("board did not persist card order: %s", response.Body)
		}
	})

	t.Run("activity history", func(t *testing.T) {
		response := customFieldsRequest(h, h.Token, http.MethodGet, "/api/v1/activities/?project_id="+h.ProjectID+"&entity_type=work_item&entity_id="+secondID, nil)
		customFieldsStatus(t, response, http.StatusOK)
		var events []struct{ Action string }
		if err := json.Unmarshal(response.Body.Bytes(), &events); err != nil {
			t.Fatal(err)
		}
		if len(events) != 1 || events[0].Action != "work_item.rank" {
			t.Fatalf("expected one rank activity: %s", response.Body)
		}
	})
}
