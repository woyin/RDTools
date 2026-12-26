package api

import (
	"context"
	"encoding/json"
	"net/http"
	"testing"
)

// TestAuditCoveragePG proves the audit trail for permission matrix changes:
// both the upsert and the flip write a "permission.update" row that the audit
// API can filter by action, and the row carries the actor, the entity id and
// the change payload.
func TestAuditCoveragePG(t *testing.T) {
	h := newWaveDHarness(t, nil)
	ctx := context.Background()
	// Remove the matrix rows this test creates before the harness cleanup drops
	// the project they reference.
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM role_permissions WHERE project_id=$1::uuid`, h.ProjectID); err != nil {
			t.Error(err)
		}
	})
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	headers := waveDBearer(h.Token)

	w := waveDDo(h, "POST", "/api/v1/permissions/", map[string]any{
		"project_id": h.ProjectID, "role": "viewer", "resource": "ai_finops", "action": "view", "allowed": true,
	}, headers)
	if w.Code != http.StatusOK {
		t.Fatalf("upsert permission: %d %s", w.Code, w.Body.String())
	}
	permissionID := waveDJSON(t, w)["id"].(string)
	w = waveDDo(h, "PUT", "/api/v1/permissions/"+permissionID, map[string]any{"allowed": false}, headers)
	if w.Code != http.StatusOK {
		t.Fatalf("update permission: %d %s", w.Code, w.Body.String())
	}

	list := waveDDo(h, "GET", "/api/v1/audit-logs/?action=permission.update&limit=50", nil, headers)
	if list.Code != http.StatusOK {
		t.Fatalf("audit list: %d %s", list.Code, list.Body.String())
	}
	var rows []auditLogResponse
	if err := json.Unmarshal(list.Body.Bytes(), &rows); err != nil {
		t.Fatal(err)
	}
	if len(rows) != 2 {
		t.Fatalf("permission.update rows: %d %s", len(rows), list.Body.String())
	}
	operations := map[string]bool{}
	for _, row := range rows {
		if row.UserID == nil || *row.UserID != h.UserID {
			t.Fatalf("audit actor: %v", row.UserID)
		}
		if row.EntityID == nil || *row.EntityID != permissionID {
			t.Fatalf("audit entity: %v", row.EntityID)
		}
		if row.Changes == nil {
			t.Fatal("audit changes must be recorded")
		}
		var changes map[string]any
		if err := json.Unmarshal([]byte(*row.Changes), &changes); err != nil {
			t.Fatalf("changes payload %q: %v", *row.Changes, err)
		}
		if changes["resource"] != "ai_finops" || changes["action"] != "view" || changes["role"] != "viewer" {
			t.Fatalf("changes payload: %v", changes)
		}
		operations[changes["operation"].(string)] = true
	}
	if !operations["upsert"] || !operations["update"] {
		t.Fatalf("operations: %v", operations)
	}

	// The single-row read returns the same audit row.
	detail := waveDDo(h, "GET", "/api/v1/audit-logs/"+rows[0].ID, nil, headers)
	if detail.Code != http.StatusOK {
		t.Fatalf("audit detail: %d %s", detail.Code, detail.Body.String())
	}
	if got := waveDJSON(t, detail)["id"]; got != rows[0].ID {
		t.Fatalf("detail id: %v", got)
	}

	// A denied permission write writes no audit row.
	_, memberToken := waveDUser(t, h, "audit-member-"+harnessSuffix(t), "member")
	if w := waveDDo(h, "POST", "/api/v1/permissions/", map[string]any{
		"project_id": h.ProjectID, "role": "viewer", "resource": "ai_finops", "action": "view", "allowed": true,
	}, waveDBearer(memberToken)); w.Code != http.StatusForbidden {
		t.Fatalf("member upsert: %d %s", w.Code, w.Body.String())
	}
	var total int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE action='permission.update'`).Scan(&total); err != nil {
		t.Fatal(err)
	}
	if total != 2 {
		t.Fatalf("audit rows after denied write: %d", total)
	}
}
