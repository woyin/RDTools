package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http/httptest"
	"testing"
)

func TestPortfoliosPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	key := "PG" + harnessSuffix(t)
	t.Cleanup(func() {
		_, err := h.Pool.Exec(context.Background(), `DELETE FROM portfolios WHERE key=$1`, key)
		if err != nil {
			t.Error(err)
		}
	})
	do := func(method, path string, body any) *httptest.ResponseRecorder {
		data, err := json.Marshal(body)
		if err != nil {
			t.Fatal(err)
		}
		r := httptest.NewRequest(method, path, bytes.NewReader(data))
		r.Header.Set("Authorization", "Bearer "+h.Token)
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	body := map[string]any{"name": "产品线", "key": key}
	if w := do("POST", "/api/v1/portfolios/", body); w.Code != 403 {
		t.Fatalf("member create: %d %s", w.Code, w.Body.String())
	}
	if _, err := h.Pool.Exec(context.Background(), `UPDATE users SET role='manager' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	created := do("POST", "/api/v1/portfolios/", body)
	if created.Code != 201 {
		t.Fatalf("create: %d %s", created.Code, created.Body.String())
	}
	var p portfolioResponse
	if err := json.Unmarshal(created.Body.Bytes(), &p); err != nil {
		t.Fatal(err)
	}
	if p.Status != "active" || p.Description != nil {
		t.Fatalf("defaults: %+v", p)
	}
	if w := do("POST", "/api/v1/portfolios/", body); w.Code != 409 {
		t.Fatalf("duplicate: %d %s", w.Code, w.Body.String())
	}
	if w := do("GET", "/api/v1/portfolios/"+p.ID, nil); w.Code != 200 {
		t.Fatalf("get: %d %s", w.Code, w.Body.String())
	}
	unchanged := do("PUT", "/api/v1/portfolios/"+p.ID, body)
	var current portfolioResponse
	if err := json.Unmarshal(unchanged.Body.Bytes(), &current); err != nil {
		t.Fatal(err)
	}
	if unchanged.Code != 200 || current.UpdatedAt != p.UpdatedAt {
		t.Fatalf("no-op changed time: %s", unchanged.Body.String())
	}
	updated := do("PUT", "/api/v1/portfolios/"+p.ID, map[string]any{"status": "archived", "description": "客户说明"})
	if updated.Code != 200 {
		t.Fatalf("update: %d %s", updated.Code, updated.Body.String())
	}
	if err := json.Unmarshal(updated.Body.Bytes(), &current); err != nil {
		t.Fatal(err)
	}
	if current.Status != "archived" || current.Description == nil || *current.Description != "客户说明" {
		t.Fatalf("updated: %+v", current)
	}
	if w := do("PUT", "/api/v1/portfolios/"+p.ID, map[string]any{"description": nil}); w.Code != 200 {
		t.Fatalf("clear: %d %s", w.Code, w.Body.String())
	}
	if _, err := h.Pool.Exec(context.Background(), `UPDATE users SET role='member' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	if w := do("GET", "/api/v1/portfolios/", nil); w.Code != 200 {
		t.Fatalf("member list: %d", w.Code)
	}
	if w := do("PUT", "/api/v1/portfolios/"+p.ID, map[string]any{"name": "forbidden"}); w.Code != 403 {
		t.Fatalf("member update: %d", w.Code)
	}
	if w := do("GET", "/api/v1/portfolios/11111111-1111-4111-8111-111111111111", nil); w.Code != 404 {
		t.Fatalf("missing: %d", w.Code)
	}
}
