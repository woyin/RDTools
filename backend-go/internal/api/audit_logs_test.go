package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestAuditLogs(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	ctx := context.Background()
	t.Cleanup(func() {
		_, err := h.Pool.Exec(context.Background(), `DELETE FROM audit_logs WHERE user_id=$1::uuid`, h.UserID)
		if err != nil {
			t.Error(err)
		}
	})
	do := func(target string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(http.MethodGet, target, nil)
		r.Header.Set("Authorization", "Bearer "+h.Token)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	if w := do("/api/v1/audit-logs/"); w.Code != http.StatusForbidden {
		t.Fatalf("non-admin: %d %s", w.Code, w.Body.String())
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	var id string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO audit_logs (id,user_id,action,entity_type,entity_id,actor_type,created_at) VALUES (gen_random_uuid(),$1::uuid,'full_go.test','work_item',$2,'service','2026-01-02') RETURNING id::text`, h.UserID, h.ItemID).Scan(&id); err != nil {
		t.Fatal(err)
	}
	list := do("/api/v1/audit-logs/?action=full_go.test&user_id=" + h.UserID + "&date_from=2026-01-01&date_to=2026-01-03")
	if list.Code != 200 {
		t.Fatalf("list: %d %s", list.Code, list.Body.String())
	}
	var rows []auditLogResponse
	if err := json.Unmarshal(list.Body.Bytes(), &rows); err != nil {
		t.Fatal(err)
	}
	if len(rows) != 1 || rows[0].ID != id || rows[0].Changes != nil || rows[0].ActorType != "service" || rows[0].CreatedAt != "2026-01-02T00:00:00" {
		t.Fatalf("rows: %+v", rows)
	}
	detail := do("/api/v1/audit-logs/" + id)
	if detail.Code != 200 {
		t.Fatalf("detail: %d %s", detail.Code, detail.Body.String())
	}
	var row auditLogResponse
	if err := json.Unmarshal(detail.Body.Bytes(), &row); err != nil {
		t.Fatal(err)
	}
	if row.ID != id || row.ActorType != "service" {
		t.Fatalf("detail row %+v", row)
	}
	if w := do("/api/v1/audit-logs/11111111-1111-4111-8111-111111111111"); w.Code != 404 {
		t.Fatalf("missing: %d", w.Code)
	}
	for _, query := range []string{"limit=501", "offset=-1", "user_id=", "date_from=invalid"} {
		if w := do("/api/v1/audit-logs/?" + query); w.Code != 422 {
			t.Fatalf("%s: %d", query, w.Code)
		}
	}
}
