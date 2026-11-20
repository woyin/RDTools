package api

import (
	"context"
	"encoding/json"
	"testing"
)

func TestExecutorCapacitiesPG(t *testing.T) {
	h := wikiHarness(t)
	h.Handler = h.Server.Handler()
	path := "/api/v1/sprints/projects/" + h.ProjectID + "/capacities"
	request := func(body map[string]any, status int) map[string]any {
		t.Helper()
		response := customFieldsRequest(h, h.Token, "PUT", path, body)
		if response.Code != status {
			t.Fatalf("capacity: %d want=%d %s", response.Code, status, response.Body.String())
		}
		var data map[string]any
		if err := json.Unmarshal(response.Body.Bytes(), &data); err != nil {
			t.Fatal(err)
		}
		return data
	}
	request(map[string]any{"user_id": h.UserID, "expected_revision": 1}, 409)
	created := request(map[string]any{"user_id": h.UserID, "available_hours_per_day": 6, "capacity_share": 0.5, "unavailable_dates": []string{"2026-11-23", "2026-11-21"}}, 200)
	if created["revision"] != float64(1) || created["capacity_kind"] != "human" || created["unavailable_dates"].([]any)[0] != "2026-11-21" {
		t.Fatalf("human record: %#v", created)
	}
	request(map[string]any{"user_id": h.UserID, "expected_revision": 2}, 409)
	request(map[string]any{"user_id": h.UserID, "token_budget": 5}, 422)
	request(map[string]any{"user_id": h.UserID, "unavailable_dates": []string{"2026-11-21", "2026-11-21"}}, 422)
	updated := request(map[string]any{"user_id": h.UserID, "expected_revision": 1, "max_review_slots": 3}, 200)
	if updated["revision"] != float64(2) || updated["available_hours_per_day"] != nil || updated["capacity_share"] != nil {
		t.Fatalf("replace metrics: %#v", updated)
	}
	if _, err := h.Pool.Exec(context.Background(), `UPDATE users SET user_kind='agent' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	request(map[string]any{"user_id": h.UserID, "available_hours_per_day": 1}, 422)
	agent := request(map[string]any{"user_id": h.UserID, "capacity_kind": "human", "max_concurrency": 2, "token_budget": 100, "expected_revision": 2}, 200)
	if agent["capacity_kind"] != "agent" || agent["revision"] != float64(3) {
		t.Fatalf("agent kind: %#v", agent)
	}
	response := customFieldsRequest(h, h.Token, "GET", path, nil)
	if response.Code != 200 {
		t.Fatal(response.Body.String())
	}
	var listed []map[string]any
	if err := json.Unmarshal(response.Body.Bytes(), &listed); err != nil || len(listed) != 1 {
		t.Fatalf("list: %s %v", response.Body.String(), err)
	}
}
