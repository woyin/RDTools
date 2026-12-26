package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http/httptest"
	"testing"
)

func TestAIPlatformHybridSearchPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	if _, err := h.Pool.Exec(context.Background(), `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	do := func(method, path string, body any) *httptest.ResponseRecorder {
		var buf bytes.Buffer
		if body != nil {
			_ = json.NewEncoder(&buf).Encode(body)
		}
		r := httptest.NewRequest(method, path, &buf)
		r.Header.Set("Authorization", "Bearer "+h.Token)
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}

	if w := do("GET", "/api/v1/ai-platform/model-routes", nil); w.Code != 200 {
		t.Fatalf("model-routes: %d %s", w.Code, w.Body.String())
	}

	if w := do("POST", "/api/v1/ai-platform/projects/"+h.ProjectID+"/embeddings", map[string]any{
		"entity_type":     "work_item",
		"entity_id":       "wi-1",
		"title":           "航班动态同步延迟缺陷",
		"content_snippet": "旅客提醒消息在高峰期延迟超过30秒",
		"embedding_model": "text-embedding-3-small",
		"vector":          []float64{1, 0, 0},
	}); w.Code != 200 {
		t.Fatalf("upsert embedding 1: %d %s", w.Code, w.Body.String())
	}
	if w := do("POST", "/api/v1/ai-platform/projects/"+h.ProjectID+"/embeddings", map[string]any{
		"entity_type":     "work_item",
		"entity_id":       "wi-2",
		"title":           "夜间批处理账单对账",
		"content_snippet": "财务清分核对",
		"embedding_model": "text-embedding-3-small",
		"vector":          []float64{0, 1, 0},
	}); w.Code != 200 {
		t.Fatalf("upsert embedding 2: %d %s", w.Code, w.Body.String())
	}

	w := do("POST", "/api/v1/ai-platform/projects/"+h.ProjectID+"/hybrid-search", map[string]any{
		"query":        "航班延迟",
		"query_vector": []float64{0.99, 0.01, 0},
		"limit":        5,
	})
	if w.Code != 200 {
		t.Fatalf("hybrid-search: %d %s", w.Code, w.Body.String())
	}
	var resp struct {
		Mode string `json:"mode"`
		Hits []struct {
			EntityID string `json:"entity_id"`
		} `json:"hits"`
	}
	_ = json.Unmarshal(w.Body.Bytes(), &resp)
	if resp.Mode != "hybrid" || len(resp.Hits) == 0 || resp.Hits[0].EntityID != "wi-1" {
		t.Fatalf("unexpected hybrid search result: %+v", resp)
	}
}
