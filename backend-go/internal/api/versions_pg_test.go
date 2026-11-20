package api

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
)

func testingIsolatedHarness(t *testing.T) *aiHarness {
	t.Helper()
	base := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if base == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL required")
	}
	ctx := context.Background()
	conn, err := pgx.Connect(ctx, base)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { conn.Close(ctx) })
	schema := fmt.Sprintf("delivery_%d", time.Now().UnixNano())
	identifier := pgx.Identifier{schema}.Sanitize()
	if _, err = conn.Exec(ctx, "CREATE SCHEMA "+identifier); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := conn.Exec(ctx, "DROP SCHEMA "+identifier+" CASCADE"); err != nil {
			t.Error(err)
		}
	})
	if _, err = migrate.Run(ctx, conn, schema, "up", "head"); err != nil {
		t.Fatal(err)
	}
	u, err := url.Parse(base)
	if err != nil {
		t.Fatal(err)
	}
	query := u.Query()
	query.Set("search_path", schema)
	u.RawQuery = query.Encode()
	t.Setenv("RDTOOLS_TEST_DATABASE_URL", u.String())
	return newAIHarness(t, openAISettings("", "", ""))
}

func TestVersionsLifecyclePG(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()
	var err error
	mux := http.NewServeMux()
	h.Server.RegisterVersionRoutes(mux)
	h.Handler = mux
	request := func(method, path string, body any) map[string]any {
		w := customFieldsRequest(h, h.Token, method, path, body)
		expected := 200
		if method == "POST" {
			expected = 201
		}
		if method == "DELETE" {
			expected = 204
		}
		if path[len(path)-7:] == "release" {
			expected = 200
		}
		customFieldsStatus(t, w, expected)
		out := map[string]any{}
		if expected != 204 {
			if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
				t.Fatal(err)
			}
		}
		return out
	}
	v := request("POST", "/api/v1/versions/projects/"+h.ProjectID, map[string]any{"name": "v1", "release_date": "2026-01-02"})
	id := v["id"].(string)
	t.Cleanup(func() {
		h.Pool.Exec(ctx, `DELETE FROM work_item_versions`)
		h.Pool.Exec(ctx, `DELETE FROM project_versions`)
	})
	link := request("POST", "/api/v1/versions/work-items/"+h.ItemID, map[string]any{"version_id": id, "version_type": "fix"})
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", "/api/v1/versions/work-items/"+h.ItemID, map[string]any{"version_id": id, "version_type": "fix"}), 409)
	if _, err = h.Pool.Exec(ctx, `UPDATE work_items SET status='needs_validation' WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	v = request("POST", "/api/v1/versions/"+id+"/release", map[string]any{"auto_close_work_items": true})
	if v["status"] != "released" || v["fix_count"] != float64(1) {
		t.Fatal(v)
	}
	var status string
	if err = h.Pool.QueryRow(ctx, `SELECT status FROM work_items WHERE id=$1::uuid`, h.ItemID).Scan(&status); err != nil || status != "closed" {
		t.Fatalf("status=%s err=%v", status, err)
	}
	for _, path := range []string{"/projects/" + h.ProjectID, "/projects/" + h.ProjectID + "/report", "/work-items/" + h.ItemID} {
		w := customFieldsRequest(h, h.Token, "GET", "/api/v1/versions"+path, nil)
		customFieldsStatus(t, w, 200)
		var list []map[string]any
		if err = json.Unmarshal(w.Body.Bytes(), &list); err != nil || len(list) != 1 {
			t.Fatal(w.Body.String(), err)
		}
	}
	request("PUT", "/api/v1/versions/"+id, map[string]any{"name": "v2", "status": "archived"})
	request("GET", "/api/v1/versions/"+id, nil)
	request("DELETE", "/api/v1/versions/work-items/"+h.ItemID+"/"+link["id"].(string), nil)
	request("DELETE", "/api/v1/versions/"+id, nil)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "GET", "/api/v1/versions/"+id, nil), 404)
	customFieldsStatus(t, customFieldsRequest(h, "", "GET", "/api/v1/versions/projects/"+h.ProjectID, nil), 401)
}
