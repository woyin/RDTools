package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http/httptest"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func TestGenericAutomationsPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	if _, err := h.Pool.Exec(context.Background(), `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	doAs := func(token, method, path string, body any) *httptest.ResponseRecorder {
		var buf bytes.Buffer
		if body != nil {
			_ = json.NewEncoder(&buf).Encode(body)
		}
		r := httptest.NewRequest(method, path, &buf)
		r.Header.Set("Authorization", "Bearer "+token)
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	do := func(method, path string, body any) *httptest.ResponseRecorder {
		return doAs(h.Token, method, path, body)
	}

	// Invalid RQL must fail with 422
	bad := do("POST", "/api/v1/automations-v2/projects/"+h.ProjectID+"/rules", map[string]any{
		"name":          "坏语法规则",
		"trigger_event": "work_item.updated",
		"rql_condition": "status === 'done'",
		"is_active":     true,
	})
	if bad.Code != 422 {
		t.Fatalf("expected 422 for bad RQL, got %d %s", bad.Code, bad.Body.String())
	}

	// Valid RQL rule + dry-run
	created := do("POST", "/api/v1/automations-v2/projects/"+h.ProjectID+"/rules", map[string]any{
		"name":          "高优缺陷自动通知",
		"trigger_event": "work_item.created",
		"rql_condition": "priority = high",
		"actions":       []map[string]any{{"type": "notify_im", "params": map[string]any{"channel": "feishu"}}},
		"is_active":     true,
	})
	if created.Code != 201 {
		t.Fatalf("create rule: %d %s", created.Code, created.Body.String())
	}
	var rule struct {
		ID string `json:"id"`
	}
	_ = json.Unmarshal(created.Body.Bytes(), &rule)

	// Seed a second project with a matching item to prove dry-run is project-scoped.
	ctx := context.Background()
	var otherProject, otherItem string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"Other "+harnessSuffix(t), "OT"+harnessSuffix(t)[:5], h.UserID).Scan(&otherProject); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
		(id, title, description, type, status, priority, clarification_questions, project_id, reporter_id)
		VALUES (gen_random_uuid(), $1, 'x', 'bug', 'needs_triage', 'high', '[]'::json, $2::uuid, $3::uuid)
		RETURNING id::text`, "Other high item", otherProject, h.UserID).Scan(&otherItem); err != nil {
		t.Fatal(err)
	}
	// A viewer in the rule's real project cannot edit, dry-run or delete it.
	var actor string
	suffix := harnessSuffix(t)
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role)
		VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "ga-"+suffix, suffix+"@example.test").Scan(&actor); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'viewer')`, h.ProjectID, actor); err != nil {
		t.Fatal(err)
	}
	actorToken, err := security.IssueToken(h.Server.cfg.JWTSecret, actor, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cleanup := context.Background()
		for _, query := range []string{
			`DELETE FROM work_items WHERE project_id=$1::uuid`,
			`DELETE FROM projects WHERE id=$1::uuid`,
		} {
			if _, err := h.Pool.Exec(cleanup, query, otherProject); err != nil {
				t.Error(err)
			}
		}
		if _, err := h.Pool.Exec(cleanup, `DELETE FROM project_members WHERE project_id=$1::uuid AND user_id=$2::uuid`, h.ProjectID, actor); err != nil {
			t.Error(err)
		}
		if _, err := h.Pool.Exec(cleanup, `DELETE FROM users WHERE id=$1::uuid`, actor); err != nil {
			t.Error(err)
		}
	})
	_ = otherItem

	dry := do("POST", "/api/v1/automations-v2/rules/"+rule.ID+"/dry-run", nil)
	if dry.Code != 200 {
		t.Fatalf("dry-run: %d %s", dry.Code, dry.Body.String())
	}
	var execution struct {
		MatchedItems    int `json:"matched_items"`
		ActionsExecuted int `json:"actions_executed"`
	}
	if err := json.Unmarshal(dry.Body.Bytes(), &execution); err != nil {
		t.Fatal(err)
	}
	if execution.MatchedItems != 1 || execution.ActionsExecuted != 0 {
		t.Fatalf("dry-run should match only this project with 0 actions, got %+v", execution)
	}

	// Empty condition must still be project-scoped and execute no actions.
	emptyCreated := do("POST", "/api/v1/automations-v2/projects/"+h.ProjectID+"/rules", map[string]any{
		"name":          "空条件规则",
		"trigger_event": "work_item.updated",
		"rql_condition": "",
		"actions":       []map[string]any{{"type": "notify_im", "params": map[string]any{"channel": "feishu"}}},
		"is_active":     true,
	})
	if emptyCreated.Code != 201 {
		t.Fatalf("create empty rule: %d %s", emptyCreated.Code, emptyCreated.Body.String())
	}
	var emptyRule struct {
		ID string `json:"id"`
	}
	_ = json.Unmarshal(emptyCreated.Body.Bytes(), &emptyRule)
	emptyDry := do("POST", "/api/v1/automations-v2/rules/"+emptyRule.ID+"/dry-run", nil)
	if emptyDry.Code != 200 {
		t.Fatalf("empty dry-run: %d %s", emptyDry.Code, emptyDry.Body.String())
	}
	execution = struct {
		MatchedItems    int `json:"matched_items"`
		ActionsExecuted int `json:"actions_executed"`
	}{}
	if err := json.Unmarshal(emptyDry.Body.Bytes(), &execution); err != nil {
		t.Fatal(err)
	}
	if execution.MatchedItems != 1 || execution.ActionsExecuted != 0 {
		t.Fatalf("empty dry-run should match only this project with 0 actions, got %+v", execution)
	}

	// Viewer of the rule's project must be denied both dry-run and delete.
	if denied := doAs(actorToken, "POST", "/api/v1/automations-v2/rules/"+rule.ID+"/dry-run", nil); denied.Code != 403 {
		t.Fatalf("viewer dry-run should be 403, got %d %s", denied.Code, denied.Body.String())
	}
	if denied := doAs(actorToken, "DELETE", "/api/v1/automations-v2/rules/"+rule.ID, nil); denied.Code != 403 {
		t.Fatalf("viewer delete should be 403, got %d %s", denied.Code, denied.Body.String())
	}
	if deleted := do("DELETE", "/api/v1/automations-v2/rules/"+rule.ID, nil); deleted.Code != 204 {
		t.Fatalf("owner delete should be 204, got %d %s", deleted.Code, deleted.Body.String())
	}
}
