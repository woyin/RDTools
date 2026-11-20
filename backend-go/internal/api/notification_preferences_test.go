package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestNotificationPreferences(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	t.Cleanup(func() {
		_, err := h.Pool.Exec(context.Background(), `DELETE FROM notification_preferences WHERE user_id=$1::uuid`, h.UserID)
		if err != nil {
			t.Error(err)
		}
	})
	do := func(method, target string, body any) *httptest.ResponseRecorder {
		data, err := json.Marshal(body)
		if err != nil {
			t.Fatal(err)
		}
		r := httptest.NewRequest(method, target, bytes.NewReader(data))
		r.Header.Set("Authorization", "Bearer "+h.Token)
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	events := do("GET", "/api/v1/notification-preferences/events", nil)
	if events.Code != 200 {
		t.Fatalf("events: %d %s", events.Code, events.Body.String())
	}
	var names []string
	if err := json.Unmarshal(events.Body.Bytes(), &names); err != nil {
		t.Fatal(err)
	}
	if len(names) != 15 {
		t.Fatalf("event count %d", len(names))
	}
	created := do("POST", "/api/v1/notification-preferences/", map[string]any{"user_id": h.UserID, "event_type": "work_item.created", "project_id": h.ProjectID})
	if created.Code != 201 {
		t.Fatalf("create: %d %s", created.Code, created.Body.String())
	}
	var p preferenceResponse
	if err := json.Unmarshal(created.Body.Bytes(), &p); err != nil {
		t.Fatal(err)
	}
	if !p.Enabled || p.Channels != nil || p.ProjectID == nil || *p.ProjectID != h.ProjectID {
		t.Fatalf("defaults: %+v", p)
	}
	other := newAIHarness(t, openAISettings("", "", ""))
	for _, method := range []string{"PUT", "DELETE"} {
		request := httptest.NewRequest(method, "/api/v1/notification-preferences/"+p.ID, strings.NewReader(`{"enabled":false}`))
		request.Header.Set("Authorization", "Bearer "+other.Token)
		request.Header.Set("Content-Type", "application/json")
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, request)
		if response.Code != 403 {
			t.Fatalf("other user %s: %d %s", method, response.Code, response.Body.String())
		}
	}
	unchanged := do("PUT", "/api/v1/notification-preferences/"+p.ID, map[string]any{})
	var noChange preferenceResponse
	if err := json.Unmarshal(unchanged.Body.Bytes(), &noChange); err != nil {
		t.Fatal(err)
	}
	if unchanged.Code != 200 || noChange.UpdatedAt != p.UpdatedAt {
		t.Fatalf("empty update changed timestamp: %s", unchanged.Body.String())
	}
	list := do("GET", "/api/v1/notification-preferences/", nil)
	var rows []preferenceResponse
	if err := json.Unmarshal(list.Body.Bytes(), &rows); err != nil {
		t.Fatal(err)
	}
	if list.Code != 200 || len(rows) != 1 || rows[0].ID != p.ID {
		t.Fatalf("list: %d %s", list.Code, list.Body.String())
	}
	updated := do("PUT", "/api/v1/notification-preferences/"+p.ID, map[string]any{"enabled": "off", "channels": "email"})
	if updated.Code != 200 {
		t.Fatalf("update: %d %s", updated.Code, updated.Body.String())
	}
	if err := json.Unmarshal(updated.Body.Bytes(), &p); err != nil {
		t.Fatal(err)
	}
	if p.Enabled || p.Channels == nil || *p.Channels != "email" {
		t.Fatalf("updated: %+v", p)
	}
	cleared := do("PUT", "/api/v1/notification-preferences/"+p.ID, map[string]any{"channels": nil})
	if cleared.Code != 200 {
		t.Fatalf("clear: %d %s", cleared.Code, cleared.Body.String())
	}
	if err := json.Unmarshal(cleared.Body.Bytes(), &p); err != nil {
		t.Fatal(err)
	}
	if p.Channels != nil || p.Enabled {
		t.Fatalf("patch must preserve enabled: %+v", p)
	}
	rejected := do("POST", "/api/v1/notification-preferences/", map[string]any{"user_id": "11111111-1111-4111-8111-111111111111", "event_type": "custom"})
	if rejected.Code != 403 {
		t.Fatalf("other user: %d %s", rejected.Code, rejected.Body.String())
	}
	deleted := do("DELETE", "/api/v1/notification-preferences/"+p.ID, nil)
	if deleted.Code != 204 || deleted.Body.Len() != 0 {
		t.Fatalf("delete: %d %s", deleted.Code, deleted.Body.String())
	}
	missing := do("DELETE", "/api/v1/notification-preferences/"+p.ID, nil)
	if missing.Code != 404 {
		t.Fatalf("missing: %d", missing.Code)
	}
}
