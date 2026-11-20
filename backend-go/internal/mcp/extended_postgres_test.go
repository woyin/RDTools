package mcp

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestExtendedToolsPG(t *testing.T) {
	s := postgresServer(t)
	s.options.ArtifactRoot = t.TempDir()
	provider := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewEncoder(w).Encode(map[string]any{"choices": []any{map[string]any{"finish_reason": "stop", "message": map[string]string{"content": `{"summary":"local provider"}`}}}})
	}))
	defer provider.Close()
	s.options.AI = config.AISettings{DefaultProvider: "openai", Providers: map[string]config.AIProviderSettings{"openai": {APIBase: provider.URL, APIKey: "test-key", Model: "test-model"}}}
	ctx := t.Context()
	adminID, otherID := randomID(), randomID()
	sql := func(q string, args ...any) {
		t.Helper()
		if _, err := s.db.Exec(ctx, q, args...); err != nil {
			t.Fatal(err)
		}
	}
	sql(`INSERT INTO users(id,username,email,is_active,role,mfa_enabled,must_change_password) VALUES ($1,'admin','admin@example.test',true,'admin',false,false),($2,'other','other@example.test',true,'member',false,false)`, adminID, otherID)
	admin := Identity{Principal: store.Principal(adminID, true)}
	other := Identity{Principal: store.Principal(otherID, false)}
	call := func(i Identity, name string, args Arguments) string {
		t.Helper()
		out, err := s.call(ctx, i, name, args)
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		return out
	}
	reject := func(i Identity, name string, args Arguments, want string) {
		t.Helper()
		if _, err := s.call(ctx, i, name, args); err == nil || !strings.Contains(err.Error(), want) {
			t.Fatalf("%s: expected %q, got %v", name, want, err)
		}
	}
	decode := func(text string) map[string]any {
		t.Helper()
		if !strings.HasPrefix(text, "{") {
			_, text, _ = strings.Cut(text, "\n")
		}
		var out map[string]any
		if err := json.Unmarshal([]byte(text), &out); err != nil {
			t.Fatalf("decode %q: %v", text, err)
		}
		return out
	}
	check := func(text, want string) {
		t.Helper()
		if !strings.Contains(text, want) {
			t.Fatalf("expected %q in %s", want, text)
		}
	}
	p1 := decode(call(admin, "create_project", Arguments{"name": "Alpha", "key": "A"}))["id"].(string)
	p2 := decode(call(admin, "create_project", Arguments{"name": "Beta", "key": "B"}))["id"].(string)
	scoped := admin
	scoped.Projects = []string{p1}
	check(call(admin, "ai_analyze_requirement", Arguments{"text": "sample"}), "local provider")
	readOnly := scoped
	readOnly.Entities = []string{"tools:read"}
	reject(readOnly, "create_release", Arguments{"project_id": p1}, "scope")
	reject(other, "list_audit_logs", nil, "管理员")
	reject(scoped, "list_audit_logs", nil, "管理员")
	check(call(admin, "list_audit_logs", Arguments{"date_from": "2020-01-01"}), `"items"`)
	field := decode(call(scoped, "create_custom_field", Arguments{"project_id": p1, "field_key": "cost", "name": "Cost", "options": map[string]any{"unit": "USD"}}))["id"]
	check(call(scoped, "get_custom_field", Arguments{"field_id": field}), "USD")
	check(call(scoped, "update_custom_field", Arguments{"field_id": field, "sort_order": float64(2)}), "sort_order")
	reject(scoped, "create_custom_field", Arguments{"project_id": "invalid", "field_key": "bad", "name": "Bad"}, "project_id")
	dashboard := decode(call(scoped, "create_dashboard", Arguments{"project_id": p1, "name": "Private"}))["id"]
	check(call(scoped, "get_dashboard", Arguments{"dashboard_id": dashboard}), "Private")
	check(call(scoped, "update_dashboard", Arguments{"dashboard_id": dashboard, "name": "Updated"}), "Updated")
	check(call(scoped, "list_dashboards", nil), `"total":1`)
	integration := decode(call(scoped, "create_integration", Arguments{"project_id": p1, "integration_type": "github", "name": "GitHub", "config": map[string]any{"token": "private-test-token"}}))["id"]
	check(call(scoped, "get_integration", Arguments{"integration_id": integration}), "***")
	if text := call(scoped, "list_integrations", nil); strings.Contains(text, "private-test-token") || strings.Contains(text, "webhook_token") {
		t.Fatal("integration secrets leaked")
	}
	call(scoped, "delete_integration", Arguments{"integration_id": integration})
	prefID, webhookID := randomID(), randomID()
	sql(`INSERT INTO notification_preferences(id,user_id,event_type,project_id,enabled) VALUES($1,$2,'test',$3,true)`, prefID, otherID, p1)
	reject(scoped, "update_notification_preferences", Arguments{"preference_id": prefID, "enabled": false}, "自己的")
	reject(scoped, "list_notifications", Arguments{"user_id": otherID}, "自己的")
	check(call(scoped, "list_notifications", nil), `"total":0`)
	ownPrefID := randomID()
	sql("INSERT INTO notification_preferences(id,user_id,event_type,project_id,enabled) VALUES($1,$2,'test',$3,true)", ownPrefID, adminID, p1)
	call(scoped, "update_notification_preferences", Arguments{"preference_id": ownPrefID, "enabled": false})
	var enabled bool
	if err := s.db.QueryRow(ctx, "SELECT enabled FROM notification_preferences WHERE id=$1", ownPrefID).Scan(&enabled); err != nil || enabled {
		t.Fatalf("preference enabled=%v: %v", enabled, err)
	}
	sql(`INSERT INTO outbound_webhooks(id,project_id,name,url,secret,enabled) VALUES($1,$2,'test','https://example.invalid','secret-value',true)`, webhookID, p2)
	reject(scoped, "trigger_webhook", Arguments{"webhook_id": webhookID}, "scope")
	check(call(admin, "list_webhooks", nil), `"secret_configured":true`)
	check(call(admin, "trigger_webhook", Arguments{"webhook_id": webhookID, "payload": map[string]any{"event": "test"}}), "manual_trigger")
	release := decode(call(scoped, "create_release", Arguments{"project_id": p1, "name": "V1", "version": "1.0", "target_date": "2026-05-05"}))["id"]
	check(call(scoped, "start_release", Arguments{"release_id": release}), "in_progress")
	reject(scoped, "start_release", Arguments{"release_id": release}, "planning")
	check(call(scoped, "generate_release_notes", Arguments{"release_id": release}), "local provider")
	check(call(scoped, "get_release", Arguments{"release_id": release}), "local provider")
	hidden := decode(call(admin, "create_test_case", Arguments{"project_id": p2, "title": "Hidden"}))["id"]
	owned := decode(call(scoped, "create_test_case", Arguments{"project_id": p1, "title": "Owned"}))["id"]
	check(call(scoped, "list_test_cases", nil), `"total":1`)
	reject(scoped, "get_test_case", Arguments{"test_case_id": hidden}, "scope")
	reject(other, "get_test_case", Arguments{"test_case_id": owned}, "")
	check(call(other, "list_test_cases", nil), `"total":0`)
	check(call(scoped, "update_test_case", Arguments{"test_case_id": owned, "status": "ready"}), "ready")
	call(scoped, "delete_test_case", Arguments{"test_case_id": owned})
	run := decode(call(scoped, "create_test_run", Arguments{"project_id": p1, "name": "Run"}))["id"]
	check(call(scoped, "get_test_run", Arguments{"test_run_id": run}), "planned")
	check(call(scoped, "update_test_run", Arguments{"test_run_id": run, "status": "completed"}), "completed")
	call(scoped, "delete_test_run", Arguments{"test_run_id": run})
	reject(scoped, "export_defect_report", Arguments{"project_id": p2}, "scope")
	check(call(scoped, "export_defect_report", Arguments{"project_id": p1, "date_from": "2020-01-01"}), `"total_defects":0`)
	sprint := decode(call(scoped, "create_sprint", Arguments{"name": "Sprint", "project_id": p1}))["id"]
	reject(scoped, "export_sprint_report", Arguments{"sprint_id": sprint}, "快照")
	sql(`INSERT INTO sprint_snapshots(id,sprint_id,snapshot_date) VALUES(gen_random_uuid(),$1,'2026-04-01')`, sprint)
	check(call(scoped, "export_sprint_report", Arguments{"sprint_id": sprint}), `"total_snapshots":1`)
	sql("INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status) VALUES (gen_random_uuid(),$1,'schedule','high','In scope','','{}','open'),(gen_random_uuid(),$2,'schedule','high','Out of scope','','{}','open')", p1, p2)
	check(call(scoped, "list_risks", nil), `"total":1`)
	check(call(scoped, "list_risks", Arguments{"project_id": p2}), `"total":0`)
	sql("INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1,$2,'member')", p1, otherID)
	sql("INSERT INTO role_permissions(id,project_id,role,resource,action,allowed) VALUES(gen_random_uuid(),$1,'member','issues','view',false) ON CONFLICT(project_id,role,resource,action) DO UPDATE SET allowed=false", p1)
	check(call(other, "list_risks", nil), `"total":0`)
	item := decode(call(scoped, "create_work_item", Arguments{"project_id": p1, "title": "Deliver"}))["id"]
	base := decode(call(scoped, "get_executable_task_brief", Arguments{"work_item_id": item}))["task_brief"].(map[string]any)
	rule := randomID()
	replace := Arguments{"work_item_id": item, "expected_work_item_revision": base["work_item_revision"], "expected_rule_set_hash": base["rule_set_hash"], "operation_id": "replace-1", "specs": []any{map[string]any{"rule_id": rule, "then_clause": "Review results"}}}
	replaced := call(scoped, "replace_executable_task_specs", replace)
	if replay := call(scoped, "replace_executable_task_specs", replace); !reflect.DeepEqual(decode(replay), decode(replaced)) {
		t.Fatalf("result and replay differ: %s vs %s", replaced, replay)
	}
	result := decode(replaced)["spec_set"].(map[string]any)
	replace["operation_id"] = "replace-2"
	reject(scoped, "replace_executable_task_specs", replace, "revision_conflict")
	check(call(scoped, "confirm_manual_executable_spec", Arguments{"work_item_id": item, "rule_id": rule, "expected_work_item_revision": result["work_item_revision"], "expected_rule_set_hash": result["rule_set_hash"], "operation_id": "manual-1", "passed": true}), `"status":"passed"`)
	evidence := Arguments{"work_item_id": item, "diff_content": "sample diff", "commit_hash": strings.Repeat("a", 40), "operation_id": "emit-1"}
	text := call(scoped, "emit_delivery_evidence", evidence)
	check(text, "self_reported")
	if again := call(scoped, "emit_delivery_evidence", evidence); again != text {
		t.Fatal("artifact replay returned a different result")
	}
}
