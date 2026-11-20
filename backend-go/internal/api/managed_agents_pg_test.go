package api

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"strings"
	"testing"
)

func TestManagedAgentsPG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	h.Handler = h.Server.Handler()
	suffix := harnessSuffix(t)
	body := map[string]any{"username": "agent_" + suffix, "agent_name": "managed_" + suffix, "project_ids": []string{h.ProjectID}, "tool_scopes": []string{"work_items", "testing"}}
	response := customFieldsRequest(h, h.Token, "POST", "/api/v1/admin/users/agents", body)
	if response.Code != 201 {
		t.Fatalf("create: %d %s", response.Code, response.Body.String())
	}
	var issued struct{ ID, APIKey string }
	var data map[string]any
	if err := json.Unmarshal(response.Body.Bytes(), &data); err != nil {
		t.Fatal(err)
	}
	issued.ID = data["id"].(string)
	issued.APIKey = data["api_key"].(string)
	t.Cleanup(func() {
		for _, query := range []string{`DELETE FROM audit_logs WHERE entity_id=$1`, `DELETE FROM api_keys WHERE user_id=$1::uuid`, `DELETE FROM project_members WHERE user_id=$1::uuid`, `DELETE FROM users WHERE id=$1::uuid`} {
			if _, err := h.Pool.Exec(context.Background(), query, issued.ID); err != nil {
				t.Error(err)
			}
		}
	})
	if !strings.HasPrefix(issued.APIKey, "rdtools_sk_") {
		t.Fatal("invalid key format")
	}
	var hash, scopes, projects string
	if err := h.Pool.QueryRow(ctx, `SELECT key_hash,scope_entities,scope_projects FROM api_keys WHERE user_id=$1::uuid`, issued.ID).Scan(&hash, &scopes, &projects); err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256([]byte(issued.APIKey))
	if hash != hex.EncodeToString(digest[:]) || !strings.Contains(projects, h.ProjectID) || !strings.Contains(scopes, "testing") {
		t.Fatal("scoped hash was not persisted")
	}
	var changes string
	if err := h.Pool.QueryRow(ctx, `SELECT changes FROM audit_logs WHERE entity_id=$1 AND action='admin.agent.create'`, issued.ID).Scan(&changes); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(changes, issued.APIKey) {
		t.Fatal("raw key leaked into audit")
	}
	if duplicate := customFieldsRequest(h, h.Token, "POST", "/api/v1/admin/users/agents", body); duplicate.Code != 409 {
		t.Fatalf("duplicate: %d %s", duplicate.Code, duplicate.Body.String())
	}
	response = customFieldsRequest(h, h.Token, "POST", "/api/v1/admin/users/agents/"+issued.ID+"/deactivate", nil)
	if response.Code != 200 || strings.Contains(response.Body.String(), "api_key") {
		t.Fatalf("deactivate: %d %s", response.Code, response.Body.String())
	}
	var active bool
	if err := h.Pool.QueryRow(ctx, `SELECT u.is_active OR k.is_active FROM users u JOIN api_keys k ON k.user_id=u.id WHERE u.id=$1::uuid`, issued.ID).Scan(&active); err != nil || active {
		t.Fatalf("identity or key remains active: %v %v", active, err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='member' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	if denied := customFieldsRequest(h, h.Token, "POST", "/api/v1/admin/users/agents", body); denied.Code != 403 {
		t.Fatalf("nonadmin: %d", denied.Code)
	}
}
