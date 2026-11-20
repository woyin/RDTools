package mcp

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func postgresServer(t *testing.T) *Server {
	t.Helper()
	raw := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if raw == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL required")
	}
	u, err := url.Parse(raw)
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	params := u.Query()
	params.Set("search_path", "pg_catalog")
	u.RawQuery = params.Encode()
	conn, err := pgx.Connect(ctx, u.String())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = conn.Close(ctx) })
	schema := "mcp_test_" + randomID()
	quoted := pgx.Identifier{schema}.Sanitize()
	if _, err := conn.Exec(ctx, "CREATE SCHEMA "+quoted); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := conn.Exec(ctx, "DROP SCHEMA "+quoted+" CASCADE"); err != nil {
			t.Error(err)
		}
	})
	if _, err := migrate.Run(ctx, conn, schema, "up", "head"); err != nil {
		t.Fatal(err)
	}
	params.Set("search_path", quoted+",pg_catalog")
	u.RawQuery = params.Encode()
	db, err := store.Open(ctx, u.String())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(db.Close)
	return New(db, Options{RequireAuth: true, AllowJWT: true, AllowAPIKey: true, JWTSecret: "mcp-test-secret"})
}

func TestFoundationToolsPG(t *testing.T) {
	s := postgresServer(t)
	ctx := t.Context()
	const owner = "00000000-0000-4000-8000-000000000001"
	const other = "00000000-0000-4000-8000-000000000002"
	const key = APIKeyPrefix + "mcp-test-token"
	sql := func(query string, args ...any) {
		t.Helper()
		if _, err := s.db.Exec(ctx, query, args...); err != nil {
			t.Fatal(err)
		}
	}
	sql(`INSERT INTO users(id,username,email,is_active,role,mfa_enabled,must_change_password) VALUES ($1,'owner','a@example.test',true,'admin',false,false),($2,'other','b@example.test',true,'member',false,false)`, owner, other)
	token, err := security.IssueToken(s.options.JWTSecret, owner, 0, 10)
	if err != nil {
		t.Fatal(err)
	}
	identity, err := s.Authenticate(ctx, token)
	if err != nil {
		t.Fatal(err)
	}
	call := func(identity Identity, name string, args Arguments) string {
		t.Helper()
		text, err := s.call(ctx, identity, name, args)
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		return text
	}
	idOf := func(text string) string {
		t.Helper()
		_, data, ok := strings.Cut(text, "\n")
		if !ok {
			t.Fatal(text)
		}
		var row struct {
			ID string `json:"id"`
		}
		if err := json.Unmarshal([]byte(data), &row); err != nil || row.ID == "" {
			t.Fatalf("%s: %v", text, err)
		}
		return row.ID
	}
	expect := func(text, want string) {
		t.Helper()
		if !strings.Contains(text, want) {
			t.Fatalf("wanted %q in %s", want, text)
		}
	}
	reject := func(identity Identity, name string, args Arguments, want string) {
		t.Helper()
		if _, err := s.call(ctx, identity, name, args); err == nil || !strings.Contains(err.Error(), want) {
			t.Fatalf("%s denial %v", name, err)
		}
	}
	p1 := idOf(call(identity, "create_project", Arguments{"name": "Alpha", "key": "A"}))
	p2 := idOf(call(identity, "create_project", Arguments{"name": "Beta", "key": "B"}))
	sql(`INSERT INTO api_keys(id,name,key_hash,key_prefix,user_id,is_active,scope_projects) VALUES (gen_random_uuid(),'scope',$1,'test',$2,true,$3)`, HashAPIKey(key), owner, `["`+p1+`"]`)
	scoped, err := s.Authenticate(ctx, key)
	if err != nil {
		t.Fatal(err)
	}
	mux := http.NewServeMux()
	s.RegisterMCPRoutes(mux)
	post := func(body, token, sessionID string) *httptest.ResponseRecorder {
		t.Helper()
		req := httptest.NewRequest(http.MethodPost, "/mcp/mcp", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+token)
		req.Header.Set("Mcp-Session-Id", sessionID)
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, req)
		return w
	}
	init := post(`{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26"}}`, key, "")
	sid := init.Header().Get("Mcp-Session-Id")
	if init.Code != 200 || sid == "" {
		t.Fatalf("HTTP initialize: %d %s", init.Code, init.Body)
	}
	const listProjects = `{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"list_projects","arguments":{"page_size":1}}}`
	response := post(listProjects, key, sid)
	if response.Code != 200 {
		t.Fatalf("HTTP tools/call: %d %s", response.Code, response.Body)
	}
	var decoded struct {
		Result struct{ Content []struct{ Text string } }
	}
	if err := json.Unmarshal(response.Body.Bytes(), &decoded); err != nil || len(decoded.Result.Content) != 1 {
		t.Fatalf("HTTP result: %s %v", response.Body, err)
	}
	expect(decoded.Result.Content[0].Text, `"total":1`)
	if w := post(listProjects, token, sid); w.Code != 404 {
		t.Fatalf("session crossed credentials: %d %s", w.Code, w.Body)
	}
	var used bool
	if err := s.db.QueryRow(ctx, `SELECT last_used_at IS NOT NULL FROM api_keys WHERE key_hash=$1`, HashAPIKey(key)).Scan(&used); err != nil || !used {
		t.Fatalf("key usage: %v, %v", used, err)
	}
	reject(Identity{}, "get_project", Arguments{"project_id": p1}, "未认证")
	reject(scoped, "get_project", Arguments{"project_id": p2}, "scope")
	outsider := Identity{Principal: store.Principal(other, false)}
	reject(outsider, "get_project", Arguments{"project_id": p1}, "")
	expect(call(scoped, "list_projects", Arguments{"page_size": float64(1)}), `"total":1`)
	sql(`INSERT INTO automation_rules(id,project_id,name,trigger,action,action_config,is_active,created_by_id) VALUES(gen_random_uuid(),$1,'test','work_item_created','generate_ai_draft','{"kind":"requirement_refinement"}',true,$2)`, p1, owner)
	a := idOf(call(identity, "create_work_item", Arguments{"project_id": p1, "title": "Alpha work"}))
	var watches, events, queued int
	if err := s.db.QueryRow(ctx, `SELECT (SELECT COUNT(*) FROM watches WHERE entity_id=$1),(SELECT COUNT(*) FROM activity_logs WHERE entity_id=$1 AND action='work_item.create' AND project_sequence=1),(SELECT COUNT(*) FROM automation_runs WHERE source_ref='work_item:'||$1::text)`, a).Scan(&watches, &events, &queued); err != nil || watches != 1 || events != 1 || queued != 1 {
		t.Fatalf("creation effects: watches=%d events=%d queued=%d err=%v", watches, events, queued, err)
	}
	b := idOf(call(identity, "create_work_item", Arguments{"project_id": p2, "title": "Beta work"}))
	expect(call(scoped, "list_work_items", Arguments{"page_size": float64(1)}), `"total":1`)
	reject(scoped, "get_work_item", Arguments{"item_id": b}, "scope")
	reject(scoped, "get_work_item", Arguments{"item_id": a, "project_id": p2}, "不一致")
	expect(call(scoped, "get_work_item", Arguments{"item_id": a}), "Alpha work")
	call(scoped, "update_work_item", Arguments{"item_id": a, "title": "Edited work", "expected_revision": float64(1)})
	reject(scoped, "update_work_item", Arguments{"item_id": a, "title": "Stale", "expected_revision": float64(1)}, "revision_conflict")
	reject(scoped, "bulk_transition_work_items", Arguments{"item_ids": []any{a, b}, "new_status": "needs_review"}, "scope")
	rollback := call(identity, "bulk_transition_work_items", Arguments{"item_ids": []any{a, b}, "new_status": "needs_review", "expected_revisions": map[string]any{b: float64(25)}})
	expect(rollback, `"updated":[]`)
	expect(call(identity, "get_work_item", Arguments{"item_id": a}), `"status": "needs_triage"`)
	expect(call(identity, "bulk_transition_work_items", Arguments{"item_ids": []any{a, b}, "new_status": "needs_review"}), `"errors":[]`)
	var auditCount int
	if err := s.db.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE entity_id=$1 AND changes::jsonb->>'entrypoint'='mcp'`, a).Scan(&auditCount); err != nil || auditCount != 2 {
		t.Fatalf("MCP audits=%d, err=%v", auditCount, err)
	}
	var bulkAudit int
	if err := s.db.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE action='work_item.bulk_status_change' AND changes::jsonb->>'entrypoint'='mcp' AND (changes::jsonb->>'item_count')::int=2 AND changes::jsonb->'item_ids' ? $1`, a).Scan(&bulkAudit); err != nil || bulkAudit != 1 {
		t.Fatalf("bulk audits=%d %v", bulkAudit, err)
	}
	sprint := idOf(call(scoped, "create_sprint", Arguments{"project_id": p1, "name": "May", "start_date": "2026-05-01"}))
	expect(call(scoped, "get_sprint", Arguments{"sprint_id": sprint}), "May")
	call(scoped, "update_sprint", Arguments{"sprint_id": sprint, "goal": "ship"})
	call(scoped, "start_sprint", Arguments{"sprint_id": sprint})
	reject(scoped, "start_sprint", Arguments{"sprint_id": sprint}, "planning")
	call(scoped, "close_sprint", Arguments{"sprint_id": sprint})
	expect(call(scoped, "list_sprints", nil), `"total":1`)
	reject(scoped, "list_comments", Arguments{"entity_type": "project", "entity_id": p1}, "未知的实体类型")
	reject(scoped, "list_comments", Arguments{"entity_type": "work_item", "entity_id": b}, "scope")
	comment := idOf(call(scoped, "create_comment", Arguments{"entity_type": "work_item", "entity_id": a, "content": "note"}))
	call(scoped, "update_comment", Arguments{"comment_id": comment, "content": "revised note"})
	expect(call(scoped, "list_comments", Arguments{"entity_type": "work_item", "entity_id": a}), "revised note")
	call(scoped, "delete_comment", Arguments{"comment_id": comment})
	call(scoped, "upload_attachment", Arguments{"entity_type": "work_item", "entity_id": a, "filename": "a.txt", "content_base64": "YWJj"})
	expect(call(scoped, "list_attachments", Arguments{"entity_type": "work_item", "entity_id": a}), `"total":1`)
	call(scoped, "create_time_log", Arguments{"work_item_id": a, "hours": float64(2), "logged_date": "2026-05-01"})
	expect(call(scoped, "list_time_logs", Arguments{"work_item_id": a}), `"total":1`)
	filter := idOf(call(scoped, "create_saved_filter", Arguments{"name": "mine", "project_id": p1, "conditions": []any{map[string]any{"field": "status", "operator": "eq", "value": "needs_review"}}}))
	call(identity, "create_saved_filter", Arguments{"name": "out-of-scope", "project_id": p2})
	expect(call(scoped, "list_saved_filters", nil), `"total":1`)
	expect(call(scoped, "get_saved_filter", Arguments{"filter_id": filter}), `"mine"`)
	reject(outsider, "delete_saved_filter", Arguments{"filter_id": filter}, "未找到")
	call(scoped, "delete_saved_filter", Arguments{"filter_id": filter})
	team := idOf(call(identity, "create_team", Arguments{"name": "team", "key": "T"}))
	call(identity, "add_team_member", Arguments{"team_id": team, "user_id": other})
	call(identity, "remove_team_member", Arguments{"team_id": team, "user_id": other})
	expect(call(identity, "list_teams", nil), `"total":1`)
	expect(call(identity, "get_team", Arguments{"team_id": team}), "team")
	call(identity, "update_team", Arguments{"team_id": team, "name": "Team updated"})
	call(identity, "add_team_member", Arguments{"team_id": team, "user_id": other})
	call(identity, "delete_team", Arguments{"team_id": team})
	var membershipCount int
	if err := s.db.QueryRow(ctx, `SELECT count(*) FROM team_members WHERE team_id=$1`, team).Scan(&membershipCount); err != nil || membershipCount != 0 {
		t.Fatalf("membership after delete=%d %v", membershipCount, err)
	}
	portfolio := idOf(call(identity, "create_portfolio", Arguments{"name": "portfolio", "key": "PF"}))
	expect(call(identity, "get_portfolio", Arguments{"portfolio_id": portfolio}), "portfolio")
	expect(call(identity, "list_portfolios", nil), `"total":1`)
	call(identity, "update_portfolio", Arguments{"portfolio_id": portfolio, "name": "Portfolio updated"})
	call(identity, "delete_portfolio", Arguments{"portfolio_id": portfolio})
	call(scoped, "update_project", Arguments{"project_id": p1, "description": "updated"})
	p3 := idOf(call(identity, "create_project", Arguments{"name": "Temporary", "key": "TMP"}))
	call(identity, "delete_project", Arguments{"project_id": p3})
	call(scoped, "delete_sprint", Arguments{"sprint_id": sprint})
	temporary := idOf(call(scoped, "create_work_item", Arguments{"project_id": p1, "title": "Temporary work"}))
	sql(`INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1,$2,'member')`, p1, other)
	call(scoped, "assign_work_item", Arguments{"item_id": temporary, "owner_id": other})
	call(scoped, "update_work_item", Arguments{"item_id": temporary, "description": "@[Other](user:" + other + ")"})
	call(scoped, "transition_work_item", Arguments{"item_id": temporary, "new_status": "needs_review"})
	var notifications int
	if err := s.db.QueryRow(ctx, `SELECT count(*) FROM notifications WHERE recipient_id=$1 AND related_entity_id=$2 AND mention_context IN ('work_item.assigned','work_item.status_changed','mention.added')`, other, temporary).Scan(&notifications); err != nil || notifications != 3 {
		t.Fatalf("update notifications=%d %v", notifications, err)
	}
	call(scoped, "transition_work_item", Arguments{"item_id": temporary, "new_status": "needs_review"})
	expect(call(scoped, "bulk_update_work_items", Arguments{"item_ids": []any{temporary}, "priority": "high"}), `"errors":[]`)
	expect(call(scoped, "bulk_transition_work_items", Arguments{"item_ids": []any{temporary, temporary}, "new_status": "in_progress"}), "重复出现")
	call(scoped, "delete_work_item", Arguments{"item_id": temporary})
	var space, page string
	if err := s.db.QueryRow(ctx, `INSERT INTO wiki_spaces(id,project_id,name) VALUES(gen_random_uuid(),$1,'space') RETURNING id::text`, p2).Scan(&space); err != nil {
		t.Fatal(err)
	}
	if err := s.db.QueryRow(ctx, `INSERT INTO wiki_pages(id,space_id,title,author_id,sort_order,is_archived) VALUES(gen_random_uuid(),$1,'wiki',$2,0,false) RETURNING id::text`, space, owner).Scan(&page); err != nil {
		t.Fatal(err)
	}
	expect(call(identity, "get_wiki_page", Arguments{"page_id": page}), "wiki")
	expect(call(identity, "list_wiki_pages", Arguments{"space_id": space}), `"total":1`)
	reject(scoped, "get_wiki_page", Arguments{"page_id": page}, "scope")
	expect(call(scoped, "list_issues", nil), "JR-M06")
	expect(call(scoped, "list_requirements", nil), "JR-M08")
	sql(`UPDATE api_keys SET scope_projects='[null]' WHERE key_hash=$1`, HashAPIKey(key))
	if _, err := s.Authenticate(ctx, key); err == nil {
		t.Fatal("accepted malformed stored scope")
	}
	sql(`UPDATE users SET auth_epoch=1 WHERE id=$1`, owner)
	if _, err := s.Authenticate(ctx, token); err == nil {
		t.Fatal("accepted obsolete token")
	}
}
