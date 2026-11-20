package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http/httptest"
	"testing"
)

func TestInteractionsPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	t.Cleanup(func() {
		for _, table := range []string{"watches", "votes"} {
			if _, err := h.Pool.Exec(context.Background(), `DELETE FROM `+table+` WHERE entity_id=$1::uuid`, h.ItemID); err != nil {
				t.Error(err)
			}
		}
	})
	do := func(method, target string, body any, token string) *httptest.ResponseRecorder {
		data, err := json.Marshal(body)
		if err != nil {
			t.Fatal(err)
		}
		r := httptest.NewRequest(method, target, bytes.NewReader(data))
		r.Header.Set("Authorization", "Bearer "+token)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	query := "?entity_type=work_item&entity_id=" + h.ItemID
	for _, resource := range []string{"watches", "votes"} {
		base := "/api/v1/" + resource
		body := map[string]any{"entity_type": "work_item", "entity_id": h.ItemID}
		created := do("POST", base, body, h.Token)
		if created.Code != 201 {
			t.Fatalf("%s create: %d %s", resource, created.Code, created.Body.String())
		}
		var row interactionResponse
		if err := json.Unmarshal(created.Body.Bytes(), &row); err != nil {
			t.Fatal(err)
		}
		if row.UserName == nil || row.UserID != h.UserID {
			t.Fatalf("identity: %+v", row)
		}
		if duplicate := do("POST", base+"/", body, h.Token); duplicate.Code != 409 {
			t.Fatalf("%s duplicate: %d %s", resource, duplicate.Code, duplicate.Body.String())
		}
		if list := do("GET", base+"/work_item/"+h.ItemID, nil, h.Token); list.Code != 200 {
			t.Fatalf("%s list: %d %s", resource, list.Code, list.Body.String())
		}
		summary := "/summary"
		if resource == "watches" {
			summary = "/check"
		}
		if check := do("GET", base+summary+query, nil, h.Token); check.Code != 200 {
			t.Fatalf("%s summary: %d %s", resource, check.Code, check.Body.String())
		}
		other := newAIHarness(t, openAISettings("", "", ""))
		if denied := do("GET", base+summary+query, nil, other.Token); denied.Code != 403 {
			t.Fatalf("%s outsider: %d %s", resource, denied.Code, denied.Body.String())
		}
		if deleted := do("DELETE", base+"/work_item/"+h.ItemID, nil, h.Token); deleted.Code != 204 {
			t.Fatalf("%s delete: %d %s", resource, deleted.Code, deleted.Body.String())
		}
		if missing := do("DELETE", base+"/work_item/"+h.ItemID, nil, h.Token); missing.Code != 404 {
			t.Fatalf("%s missing: %d", resource, missing.Code)
		}
	}
	if mine := do("GET", "/api/v1/watches/my", nil, h.Token); mine.Code != 200 {
		t.Fatalf("my watches: %d %s", mine.Code, mine.Body.String())
	}
}
