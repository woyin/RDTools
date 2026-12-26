package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http/httptest"
	"testing"
)

func TestWave2GovernancePG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	if _, err := h.Pool.Exec(context.Background(), `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	key := "W2P" + harnessSuffix(t)
	var portfolioID string
	t.Cleanup(func() {
		if portfolioID != "" {
			_, _ = h.Pool.Exec(context.Background(), `DELETE FROM portfolios WHERE id=$1::uuid`, portfolioID)
		}
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM im_callback_events WHERE idempotency_key LIKE $1`, "w2-test-"+key+"%")
	})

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

	// 1. G4 Capacity summary
	w := do("GET", "/api/v1/ai-governance/projects/"+h.ProjectID+"/capacity-summary", nil)
	if w.Code != 200 {
		t.Fatalf("capacity-summary: %d %s", w.Code, w.Body.String())
	}

	// 2. G6 Portfolio AI Policy
	pw := do("POST", "/api/v1/portfolios/", map[string]any{"name": "AI治理项目群", "key": key})
	if pw.Code != 201 {
		t.Fatalf("create portfolio: %d %s", pw.Code, pw.Body.String())
	}
	var pObj struct{ ID string `json:"id"` }
	_ = json.Unmarshal(pw.Body.Bytes(), &pObj)
	portfolioID = pObj.ID

	w = do("PUT", "/api/v1/ai-governance/portfolios/"+portfolioID+"/policy", map[string]any{
		"approved_tools": []map[string]any{
			{"name": "Cursor", "provider": "Anysphere", "scope": "非涉密业务代码", "approved": true},
		},
		"data_boundary_rules":      "严禁提交旅客PII与生产密钥",
		"license_compliance_owner": "安全合规部",
		"default_dod_clauses":      []string{"independent_code_review", "independent_seen_red_test", "contract_verified"},
		"review_cadence_days":      30,
	})
	if w.Code != 200 {
		t.Fatalf("upsert portfolio policy: %d %s", w.Code, w.Body.String())
	}

	// 3. E4 IM Interactive Card Callback idempotency
	cbBody := map[string]any{
		"idempotency_key":   "w2-test-" + key + "-1",
		"action_type":       "approve_draft",
		"entity_type":       "ai_draft",
		"entity_id":         "draft-1",
		"actor_external_id": "feishu-u1",
	}
	w1 := do("POST", "/api/v1/im-callbacks/feishu", cbBody)
	if w1.Code != 201 {
		t.Fatalf("im callback first: %d %s", w1.Code, w1.Body.String())
	}
	w2 := do("POST", "/api/v1/im-callbacks/feishu", cbBody)
	if w2.Code != 200 {
		t.Fatalf("im callback duplicate should return 200: %d %s", w2.Code, w2.Body.String())
	}
}
