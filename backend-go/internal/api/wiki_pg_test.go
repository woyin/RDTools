package api

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
	"net/http"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"
)

// wikiHarness migrates an empty unique schema. No public rows are changed.
func wikiHarness(t *testing.T) *aiHarness {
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
	schema := fmt.Sprintf("wiki_worker_%d", time.Now().UnixNano())
	q := pgx.Identifier{schema}.Sanitize()
	if _, err = conn.Exec(ctx, `CREATE SCHEMA `+q); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, e := conn.Exec(ctx, `DROP SCHEMA `+q+` CASCADE`); e != nil {
			t.Error(e)
		}
		conn.Close(ctx)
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
	h := newAIHarness(t, openAISettings("", "", ""))
	t.Cleanup(func() {
		for _, table := range []string{"attachments", "wiki_comments", "wiki_page_versions", "wiki_pages", "wiki_spaces", "why_steps", "corrective_actions", "analysis_participants", "five_whys_analyses", "gantt_dependency_mappings", "gantt_task_mappings", "gantt_dependencies", "gantt_tasks"} {
			if _, err := h.Pool.Exec(ctx, "DELETE FROM "+table); err != nil {
				t.Error(err)
			}
		}
	})
	mux := http.NewServeMux()
	h.Server.RegisterWikiRoutes(mux)
	h.Server.RegisterAttachmentRoutesWithStorage(mux, t.TempDir(), attachmentMaxSize)
	h.Server.RegisterFiveWhysRoutes(mux)
	h.Server.RegisterGanttRoutes(mux)
	h.Handler = mux
	return h
}
func wikiObject(t *testing.T, h *aiHarness, method, path string, body any, status int) map[string]any {
	t.Helper()
	w := customFieldsRequest(h, h.Token, method, path, body)
	if w.Code != status {
		t.Fatalf("%s %s: status=%d want=%d body=%s", method, path, w.Code, status, w.Body.String())
	}
	if status == 204 {
		return nil
	}
	var obj map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &obj); err != nil {
		t.Fatal(err)
	}
	return obj
}
func TestWikiLifecyclePG(t *testing.T) {
	h := wikiHarness(t)
	base := "/api/v1/wiki"
	space := wikiObject(t, h, "POST", base+"/spaces", map[string]any{"project_id": h.ProjectID, "name": "知识库"}, 201)
	sid := space["id"].(string)
	page := wikiObject(t, h, "POST", base+"/pages", map[string]any{"space_id": sid, "title": "根页", "content": "第一版"}, 201)
	id := page["id"].(string)
	path := base + "/pages/" + id
	wikiObject(t, h, "PUT", path, map[string]any{"content": "第二版", "edit_summary": "更新"}, 200)
	wikiObject(t, h, "PUT", path, map[string]any{"content": "第二版"}, 200)
	versions := customFieldsRequest(h, h.Token, "GET", path+"/versions", nil)
	if versions.Code != 200 {
		t.Fatal(versions.Body.String())
	}
	var v []map[string]any
	if err := json.Unmarshal(versions.Body.Bytes(), &v); err != nil {
		t.Fatal(err)
	}
	if len(v) != 2 || v[0]["version_number"] != float64(2) {
		t.Fatal(versions.Body.String())
	}
	wikiObject(t, h, "GET", path+"/versions/"+v[0]["id"].(string), nil, 200)
	comment := wikiObject(t, h, "POST", path+"/comments", map[string]any{"content": "评论"}, 201)
	wikiObject(t, h, "DELETE", base+"/comments/"+comment["id"].(string), nil, 204)
	child := wikiObject(t, h, "POST", base+"/pages", map[string]any{"space_id": sid, "parent_id": id, "title": "子页"}, 201)
	tree := customFieldsRequest(h, h.Token, "GET", base+"/pages/tree?space_id="+sid, nil)
	if tree.Code != 200 || !strings.Contains(tree.Body.String(), child["id"].(string)) {
		t.Fatal(tree.Body.String())
	}
	search := customFieldsRequest(h, h.Token, "GET", base+"/search?project_id="+h.ProjectID+"&q=第二", nil)
	if search.Code != 200 || !strings.Contains(search.Body.String(), id) {
		t.Fatal(search.Body.String())
	}
	wikiObject(t, h, "DELETE", path, nil, 204)
	pages := customFieldsRequest(h, h.Token, "GET", base+"/pages?space_id="+sid, nil)
	if pages.Code != 200 || strings.Contains(pages.Body.String(), "根页") {
		t.Fatal(pages.Body.String())
	}
	wikiObject(t, h, "GET", path, nil, 200)
	wikiObject(t, h, "DELETE", base+"/spaces/"+sid, nil, 204)
}
func TestFiveWhysLifecyclePG(t *testing.T) {
	h := wikiHarness(t)
	base := "/api/v1/five-whys"
	a := wikiObject(t, h, "POST", base+"/analyses", map[string]any{"project_id": h.ProjectID, "title": "故障分析", "problem_statement": "请求超时", "why_steps": []any{map[string]any{"level": 1, "question": "为什么", "answer": "连接池耗尽"}}}, 201)
	path := base + "/analyses/" + a["id"].(string)
	if len(a["participants"].([]any)) != 1 || len(a["why_chain"].([]any)) != 1 {
		t.Fatal(a)
	}
	step := wikiObject(t, h, "POST", path+"/whys", map[string]any{"level": 2, "question": "为什么耗尽", "answer": "连接未释放"}, 201)
	wikiObject(t, h, "PUT", path+"/whys/"+step["id"].(string), map[string]any{"is_root_cause": true}, 200)
	action := wikiObject(t, h, "POST", path+"/actions", map[string]any{"title": "修复释放逻辑"}, 201)
	wikiObject(t, h, "PUT", path+"/actions/"+action["id"].(string), map[string]any{"status": "done"}, 200)
	summary := wikiObject(t, h, "GET", base+"/projects/"+h.ProjectID+"/summary", nil, 200)
	if summary["total_analyses"] != float64(1) || summary["avg_whys_per_analysis"] != float64(2) || summary["open_actions"] != float64(0) {
		t.Fatal(summary)
	}
	suggestion := wikiObject(t, h, "POST", path+"/ai-suggest", nil, 200)
	if suggestion["level"] != float64(3) {
		t.Fatal(suggestion)
	}
	participant := wikiObject(t, h, "POST", path+"/participants", map[string]any{"user_id": h.UserID}, 201)
	wikiObject(t, h, "DELETE", path+"/participants/"+participant["id"].(string), nil, 204)
	wikiObject(t, h, "DELETE", path+"/whys/"+step["id"].(string), nil, 204)
	wikiObject(t, h, "DELETE", path+"/actions/"+action["id"].(string), nil, 204)
	wikiObject(t, h, "DELETE", path, nil, 204)
}
