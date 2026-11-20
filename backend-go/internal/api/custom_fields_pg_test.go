package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func customFieldsHarness(t *testing.T) *aiHarness {
	t.Helper()
	if os.Getenv("RDTOOLS_TEST_DATABASE_URL") == "" {
		t.Skip("set RDTOOLS_TEST_DATABASE_URL for custom field PostgreSQL tests")
	}
	h := newAIHarness(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterCustomFieldRoutes(mux)
	h.Handler = mux
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM custom_fields WHERE project_id=$1::uuid`, h.ProjectID); err != nil {
			t.Error(err)
		}
	})
	return h
}
func customFieldsRequest(h *aiHarness, token, method, path string, body any) *httptest.ResponseRecorder {
	var payload []byte
	if body != nil {
		var err error
		payload, err = json.Marshal(body)
		if err != nil {
			panic(err)
		}
	}
	r := httptest.NewRequest(method, path, strings.NewReader(string(payload)))
	r.Header.Set("Authorization", "Bearer "+token)
	w := httptest.NewRecorder()
	h.Handler.ServeHTTP(w, r)
	return w
}
func customFieldsStatus(t *testing.T, w *httptest.ResponseRecorder, status int) {
	t.Helper()
	if w.Code != status {
		t.Fatalf("status=%d want %d: %s", w.Code, status, w.Body.String())
	}
}
func customFieldsCreate(t *testing.T, h *aiHarness, key string, extra map[string]any) customFieldResponse {
	t.Helper()
	body := map[string]any{"project_id": h.ProjectID, "name": key, "field_key": key}
	for k, v := range extra {
		body[k] = v
	}
	w := customFieldsRequest(h, h.Token, "POST", "/api/v1/custom-fields/", body)
	customFieldsStatus(t, w, 201)
	var f customFieldResponse
	if err := json.Unmarshal(w.Body.Bytes(), &f); err != nil {
		t.Fatal(err)
	}
	return f
}
func customFieldsValues(t *testing.T, w *httptest.ResponseRecorder) []customFieldValueResponse {
	t.Helper()
	var values []customFieldValueResponse
	if err := json.Unmarshal(w.Body.Bytes(), &values); err != nil {
		t.Fatal(err)
	}
	return values
}
func TestCustomFieldsCRUDPG(t *testing.T) {
	h := customFieldsHarness(t)
	field := customFieldsCreate(t, h, "points", map[string]any{"field_type": "select", "options": `{"choices":["甲","乙"]}`, "required": true, "default_value": "甲", "description": "描述", "sort_order": 4})
	if field.FieldType != "select" || !field.Required || len(field.Options) != 1 {
		t.Fatalf("field=%+v", field)
	}
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", "/api/v1/custom-fields/", map[string]any{"project_id": h.ProjectID, "name": "dup", "field_key": "points"}), 409)
	first := customFieldsCreate(t, h, "first", map[string]any{"sort_order": -1, "options": map[string]any{}})
	if first.Options != nil {
		t.Fatalf("insert empty options=%v", first.Options)
	}
	w := customFieldsRequest(h, h.Token, "GET", "/api/v1/custom-fields/?project_id="+h.ProjectID, nil)
	customFieldsStatus(t, w, 200)
	var fields []customFieldResponse
	if err := json.Unmarshal(w.Body.Bytes(), &fields); err != nil {
		t.Fatal(err)
	}
	if len(fields) != 2 || fields[0].ID != first.ID {
		t.Fatal(w.Body.String())
	}
	w = customFieldsRequest(h, h.Token, "PUT", "/api/v1/custom-fields/"+field.ID, map[string]any{"name": "更名", "field_type": "number", "options": map[string]any{}, "required": false, "default_value": nil, "description": nil, "sort_order": 0, "field_key": "ignored", "project_id": customFieldTestUUID})
	customFieldsStatus(t, w, 200)
	var updated customFieldResponse
	if err := json.Unmarshal(w.Body.Bytes(), &updated); err != nil {
		t.Fatal(err)
	}
	if updated.Name != "更名" || updated.FieldType != "number" || updated.Options == nil || updated.Required || updated.DefaultValue != nil || updated.Description != nil || updated.FieldKey != "points" || updated.ProjectID != h.ProjectID {
		t.Fatalf("updated=%+v", updated)
	}
	// Schema allows null; NOT NULL failures must roll back, not clear the name.
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "PUT", "/api/v1/custom-fields/"+field.ID, map[string]any{"name": nil}), 500)
	if _, err := h.Pool.Exec(context.Background(), `UPDATE custom_fields SET options='{broken' WHERE id=$1::uuid`, field.ID); err != nil {
		t.Fatal(err)
	}
	w = customFieldsRequest(h, h.Token, "GET", "/api/v1/custom-fields/?project_id="+h.ProjectID, nil)
	customFieldsStatus(t, w, 200)
	if err := json.Unmarshal(w.Body.Bytes(), &fields); err != nil {
		t.Fatal(err)
	}
	for _, f := range fields {
		if f.ID == field.ID && (f.Options != nil || f.Name != "更名") {
			t.Fatalf("malformed options or rollback=%+v", f)
		}
	}
	target := "/api/v1/custom-fields/work-items/" + h.ItemID + "/values"
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", target, []any{map[string]any{"field_id": field.ID, "value_number": 5}}), 201)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "DELETE", "/api/v1/custom-fields/"+field.ID, nil), 204)
	var count int
	if err := h.Pool.QueryRow(context.Background(), `SELECT count(*) FROM custom_field_values WHERE field_id=$1::uuid`, field.ID).Scan(&count); err != nil || count != 0 {
		t.Fatalf("cascade count=%d err=%v", count, err)
	}
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "PUT", "/api/v1/custom-fields/"+field.ID, map[string]any{}), 404)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "DELETE", "/api/v1/custom-fields/"+field.ID, nil), 404)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "GET", "/api/v1/custom-fields/", nil), 422)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "GET", "/api/v1/custom-fields/?project_id=bad", nil), 422)
}
func TestCustomFieldValuesPG(t *testing.T) {
	h := customFieldsHarness(t)
	other := customFieldsHarness(t)
	field := customFieldsCreate(t, h, "mixed", nil)
	fresh := customFieldsCreate(t, h, "fresh", nil)
	foreign := customFieldsCreate(t, other, "mixed", nil)
	target := "/api/v1/custom-fields/work-items/" + h.ItemID + "/values"
	w := customFieldsRequest(h, h.Token, "POST", target, []any{})
	customFieldsStatus(t, w, 201)
	if strings.TrimSpace(w.Body.String()) != "[]" {
		t.Fatal(w.Body.String())
	}
	w = customFieldsRequest(h, h.Token, "POST", target, []any{map[string]any{"field_id": field.ID, "value_text": "v1", "value_number": "2.5", "value_date": "2026-01-02T00:00:00Z", "value_json": map[string]any{}}})
	customFieldsStatus(t, w, 201)
	values := customFieldsValues(t, w)
	if len(values) != 1 || values[0].ValueJSON != nil || values[0].ValueNumber == nil || *values[0].ValueNumber != 2.5 || values[0].ValueDate == nil || *values[0].ValueDate != "2026-01-02" {
		t.Fatal(w.Body.String())
	}
	valueID := values[0].ID
	w = customFieldsRequest(h, h.Token, "POST", target, []any{map[string]any{"field_id": field.ID, "value_text": "", "value_number": 0, "value_json": map[string]any{}}})
	customFieldsStatus(t, w, 201)
	values = customFieldsValues(t, w)
	if values[0].ID != valueID || values[0].ValueJSON == nil || *values[0].ValueNumber != 0 || *values[0].ValueText != "" {
		t.Fatal(w.Body.String())
	}
	w = customFieldsRequest(h, h.Token, "POST", target, []any{map[string]any{"field_id": field.ID, "value_text": nil, "value_number": nil, "value_date": nil, "value_json": nil}})
	customFieldsStatus(t, w, 201)
	values = customFieldsValues(t, w)
	if values[0].ValueJSON == nil || values[0].ValueDate == nil || *values[0].ValueNumber != 0 {
		t.Fatal(w.Body.String())
	}
	w = customFieldsRequest(h, h.Token, "POST", target, []any{map[string]any{"field_id": field.ID, "value_text": "first"}, map[string]any{"field_id": field.ID, "value_text": "final"}})
	customFieldsStatus(t, w, 201)
	values = customFieldsValues(t, w)
	if len(values) != 2 || values[0].ID != values[1].ID || *values[0].ValueText != "final" || *values[1].ValueText != "final" {
		t.Fatal(w.Body.String())
	}
	// A later invalid field cannot leave an earlier update committed.
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", target, []any{map[string]any{"field_id": field.ID, "value_text": "must rollback"}, map[string]any{"field_id": foreign.ID, "value_text": "cross project"}}), 422)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", target, []any{map[string]any{"field_id": field.ID, "value_text": "must rollback"}, map[string]any{"field_id": customFieldTestUUID}}), 404)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", target, []any{map[string]any{"field_id": fresh.ID, "value_text": "new1"}, map[string]any{"field_id": fresh.ID, "value_text": "new2"}}), 500)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", target, []any{map[string]any{"field_id": field.ID, "value_number": "Infinity"}}), 500)
	w = customFieldsRequest(h, h.Token, "GET", target, nil)
	customFieldsStatus(t, w, 200)
	values = customFieldsValues(t, w)
	if len(values) != 1 || *values[0].ValueText != "final" {
		t.Fatal(w.Body.String())
	}
	if _, err := h.Pool.Exec(context.Background(), `UPDATE custom_field_values SET value_json='{broken' WHERE id=$1::uuid`, valueID); err != nil {
		t.Fatal(err)
	}
	w = customFieldsRequest(h, h.Token, "GET", target, nil)
	customFieldsStatus(t, w, 200)
	if customFieldsValues(t, w)[0].ValueJSON != nil {
		t.Fatal(w.Body.String())
	}
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "GET", "/api/v1/custom-fields/work-items/"+customFieldTestUUID+"/values", nil), 404)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", "/api/v1/custom-fields/work-items/"+customFieldTestUUID+"/values", []any{}), 404)
}
func TestCustomFieldPermissionsPG(t *testing.T) {
	h := customFieldsHarness(t)
	ctx := context.Background()
	field := customFieldsCreate(t, h, "permission", nil)
	var actor string
	suffix := harnessSuffix(t)
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "cf-"+suffix, suffix+"@example.test").Scan(&actor); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		for _, sql := range []string{`DELETE FROM role_permissions WHERE project_id=$1::uuid`, `DELETE FROM project_members WHERE project_id=$1::uuid AND user_id=$2::uuid`} {
			var err error
			if strings.Contains(sql, "$2") {
				_, err = h.Pool.Exec(context.Background(), sql, h.ProjectID, actor)
			} else {
				_, err = h.Pool.Exec(context.Background(), sql, h.ProjectID)
			}
			if err != nil {
				t.Error(err)
			}
		}
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM users WHERE id=$1::uuid`, actor); err != nil {
			t.Error(err)
		}
	})
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'viewer')`, h.ProjectID, actor); err != nil {
		t.Fatal(err)
	}
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, actor, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	target := "/api/v1/custom-fields/work-items/" + h.ItemID + "/values"
	definition := map[string]any{"project_id": h.ProjectID, "name": "actor field", "field_key": "actor_field"}
	value := []any{map[string]any{"field_id": field.ID, "value_text": "member value"}}
	customFieldsStatus(t, customFieldsRequest(h, token, "GET", "/api/v1/custom-fields/?project_id="+h.ProjectID, nil), 200)
	customFieldsStatus(t, customFieldsRequest(h, token, "GET", target, nil), 200)
	customFieldsStatus(t, customFieldsRequest(h, token, "POST", "/api/v1/custom-fields/", definition), 403)
	customFieldsStatus(t, customFieldsRequest(h, token, "PUT", "/api/v1/custom-fields/"+field.ID, map[string]any{"name": "denied"}), 403)
	customFieldsStatus(t, customFieldsRequest(h, token, "DELETE", "/api/v1/custom-fields/"+field.ID, nil), 403)
	customFieldsStatus(t, customFieldsRequest(h, token, "POST", target, value), 403)
	if _, err := h.Pool.Exec(ctx, `UPDATE project_members SET role='member' WHERE project_id=$1::uuid AND user_id=$2::uuid`, h.ProjectID, actor); err != nil {
		t.Fatal(err)
	}
	customFieldsStatus(t, customFieldsRequest(h, token, "POST", target, value), 201)
	customFieldsStatus(t, customFieldsRequest(h, token, "POST", "/api/v1/custom-fields/", definition), 403)
	if _, err := h.Pool.Exec(ctx, `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed) VALUES(gen_random_uuid(),$1::uuid,'member','projects','administer',true),(gen_random_uuid(),$1::uuid,'member','work_items','edit',false)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	customFieldsStatus(t, customFieldsRequest(h, token, "POST", "/api/v1/custom-fields/", definition), 201)
	customFieldsStatus(t, customFieldsRequest(h, token, "POST", target, value), 403)
	if _, err := h.Pool.Exec(ctx, `DELETE FROM project_members WHERE project_id=$1::uuid AND user_id=$2::uuid`, h.ProjectID, actor); err != nil {
		t.Fatal(err)
	}
	customFieldsStatus(t, customFieldsRequest(h, token, "GET", target, nil), 403)
	customFieldsStatus(t, customFieldsRequest(h, token, "GET", "/api/v1/custom-fields/?project_id="+h.ProjectID, nil), 403)
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1::uuid`, actor); err != nil {
		t.Fatal(err)
	}
	customFieldsStatus(t, customFieldsRequest(h, token, "GET", target, nil), 200)
	customFieldsStatus(t, customFieldsRequest(h, token, "POST", target, value), 201)
	customFieldsStatus(t, customFieldsRequest(h, token, "DELETE", "/api/v1/custom-fields/"+field.ID, nil), 204)
}

func TestCustomFieldProjectlessPG(t *testing.T) {
	h := customFieldsHarness(t)
	other := customFieldsHarness(t)
	field := customFieldsCreate(t, h, "projectless", nil)
	if _, err := h.Pool.Exec(context.Background(), `UPDATE work_items SET project_id=NULL WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	// Restore the project before the shared harness performs its project cleanup.
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `UPDATE work_items SET project_id=$2::uuid WHERE id=$1::uuid`, h.ItemID, h.ProjectID); err != nil {
			t.Error(err)
		}
	})
	target := "/api/v1/custom-fields/work-items/" + h.ItemID + "/values"
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "GET", target, nil), 200)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", target, []any{map[string]any{"field_id": field.ID, "value_text": "no project"}}), 422)
	customFieldsStatus(t, customFieldsRequest(h, other.Token, "GET", target, nil), 403)
	customFieldsStatus(t, customFieldsRequest(h, other.Token, "POST", target, []any{}), 403)
}
