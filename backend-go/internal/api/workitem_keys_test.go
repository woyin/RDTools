package api

import (
	"context"
	"encoding/json"
	"net/http/httptest"
	"testing"
)

func TestWorkItemKeysPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	ctx := context.Background()
	handler := h.Server.Handler()
	t.Cleanup(func() {
		_, err := h.Pool.Exec(context.Background(), `DELETE FROM work_item_key_aliases WHERE work_item_id IN(SELECT id FROM work_items WHERE project_id=$1::uuid)`, h.ProjectID)
		if err != nil {
			t.Error(err)
		}
	})
	var projectKey string
	if err := h.Pool.QueryRow(ctx, `SELECT key FROM projects WHERE id=$1::uuid`, h.ProjectID).Scan(&projectKey); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET number=1 WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_key_aliases(id,key,work_item_id) VALUES(gen_random_uuid(),'LEGACY-9',$1::uuid)`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	do := func(key, token string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", "/api/v1/work-items/by-key/"+key, nil)
		r.Header.Set("Authorization", "Bearer "+token)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	for _, key := range []string{projectKey + "-1", "LEGACY-9"} {
		response := do(key, h.Token)
		if response.Code != 200 {
			t.Fatalf("%s: %d %s", key, response.Code, response.Body.String())
		}
		var body map[string]any
		if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil {
			t.Fatal(err)
		}
		if body["id"] != h.ItemID {
			t.Fatalf("key resolved wrong item: %s", response.Body.String())
		}
	}
	if missing := do("task-book", h.Token); missing.Code != 404 {
		t.Fatalf("by-key precedence: %d %s", missing.Code, missing.Body.String())
	}
	other := newAIHarness(t, openAISettings("", "", ""))
	if denied := do("LEGACY-9", other.Token); denied.Code != 403 {
		t.Fatalf("alias visibility: %d %s", denied.Code, denied.Body.String())
	}
}
