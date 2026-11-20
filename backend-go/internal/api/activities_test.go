package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// TestListActivities proves the W1 activities port: analytics.view gate, newest
// first with an entity filter, and the actor name falling back to the username.
func TestListActivities(t *testing.T) {
	settings := openAISettings("", "", "")
	harness := newAIHarness(t, settings)
	harness.Handler = harness.Server.Handler()
	ctx := context.Background()
	t.Cleanup(func() {
		_, err := harness.Pool.Exec(context.Background(), `DELETE FROM activity_logs WHERE project_id=$1::uuid`, harness.ProjectID)
		if err != nil {
			t.Errorf("cleanup activities: %v", err)
		}
	})
	do := func(method, target string) *httptest.ResponseRecorder {
		request := httptest.NewRequest(method, target, nil)
		request.Header.Set("Authorization", "Bearer "+harness.Token)
		response := httptest.NewRecorder()
		harness.Handler.ServeHTTP(response, request)
		return response
	}

	itemEntity := harness.ItemID
	for _, row := range []struct {
		action string
		title  string
		stamp  string
	}{
		{"work_item.created", "较早的动作", "2026-01-01 00:00:00"},
		{"work_item.updated", "较新的动作", "2026-01-02 00:00:00"},
	} {
		if _, err := harness.Pool.Exec(ctx, `INSERT INTO activity_logs
			(id, project_id, project_sequence, user_id, action, entity_type, entity_id,
			 entity_title, details, created_at, updated_at)
			VALUES (gen_random_uuid(), $1::uuid, NULL, $2::uuid,
			 $3, 'work_item', $4::uuid, $5, NULL, $6::timestamptz, $6::timestamptz)`,
			harness.ProjectID, harness.UserID, row.action, itemEntity, row.title, row.stamp); err != nil {
			t.Fatalf("seed activity: %v", err)
		}
	}

	response := do(http.MethodGet,
		"/api/v1/activities/?project_id="+harness.ProjectID+"&limit=10")
	if response.Code != http.StatusOK {
		t.Fatalf("activities: %d %s", response.Code, response.Body.String())
	}
	var rows []struct {
		Action      string  `json:"action"`
		EntityType  string  `json:"entity_type"`
		EntityID    string  `json:"entity_id"`
		EntityTitle string  `json:"entity_title"`
		UserName    *string `json:"user_name"`
		CreatedAt   string  `json:"created_at"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &rows); err != nil {
		t.Fatalf("decode activities: %v", err)
	}
	if len(rows) != 2 {
		t.Fatalf("row count = %d, want 2 (%s)", len(rows), response.Body.String())
	}
	if rows[0].Action != "work_item.updated" || rows[1].Action != "work_item.created" {
		t.Fatalf("activities must be newest first, got %q then %q", rows[0].Action, rows[1].Action)
	}
	if rows[0].EntityType != "work_item" || rows[0].EntityID != harness.ItemID {
		t.Fatalf("unexpected entity identity: %+v", rows[0])
	}
	if rows[0].UserName == nil || *rows[0].UserName == "" {
		t.Fatalf("user_name must fall back to the username, got %+v", rows[0].UserName)
	}

	filtered := do(http.MethodGet,
		"/api/v1/activities/?project_id="+harness.ProjectID+"&entity_type=work_item&entity_id="+harness.ItemID)
	if filtered.Code != http.StatusOK {
		t.Fatalf("filtered: %d %s", filtered.Code, filtered.Body.String())
	}
	var filteredRows []struct {
		Action string `json:"action"`
	}
	if err := json.Unmarshal(filtered.Body.Bytes(), &filteredRows); err != nil {
		t.Fatalf("decode filtered: %v", err)
	}
	if len(filteredRows) != 2 {
		t.Fatalf("entity filter lost rows: %d", len(filteredRows))
	}

	otherEntity := do(http.MethodGet,
		"/api/v1/activities/?project_id="+harness.ProjectID+"&entity_id=11111111-1111-4111-8111-111111111111")
	if otherEntity.Code != http.StatusOK {
		t.Fatalf("other entity: %d %s", otherEntity.Code, otherEntity.Body.String())
	}
	if body := strings.TrimSpace(otherEntity.Body.String()); body != "[]" {
		t.Fatalf("an unrelated entity must return an empty list, got %s", body)
	}

	other := newAIHarness(t, openAISettings("", "", ""))
	request := httptest.NewRequest(http.MethodGet, "/api/v1/activities/?project_id="+harness.ProjectID, nil)
	request.Header.Set("Authorization", "Bearer "+other.Token)
	denied := httptest.NewRecorder()
	harness.Handler.ServeHTTP(denied, request)
	if denied.Code != http.StatusForbidden {
		t.Fatalf("non-member: %d %s", denied.Code, denied.Body.String())
	}
	for _, target := range []string{
		"/api/v1/activities/?project_id=" + harness.ProjectID + "&limit=0",
		"/api/v1/activities/?project_id=" + harness.ProjectID + "&limit=101",
		"/api/v1/activities/?project_id=" + harness.ProjectID + "&offset=-1",
	} {
		if bad := do(http.MethodGet, target); bad.Code != http.StatusUnprocessableEntity {
			t.Fatalf("%s = %d, want 422", target, bad.Code)
		}
	}
}
