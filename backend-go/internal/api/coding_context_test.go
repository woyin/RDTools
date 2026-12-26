package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func TestStageE04PG(t *testing.T) {
	h := testingIsolatedHarness(t)
	handler := h.Server.Handler()
	ctx := context.Background()
	suffix := harnessSuffix(t)

	var outsider string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"e04-out-"+suffix, "e04-out-"+suffix+"@example.test").Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	var otherProject string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"E04 Other "+suffix, "E4O"+strings.ToUpper(suffix[:4]), h.UserID).Scan(&otherProject); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cleanup := context.Background()
		for _, statement := range []string{
			`DELETE FROM wiki_page_versions WHERE page_id IN (SELECT p.id FROM wiki_pages p JOIN wiki_spaces s ON s.id=p.space_id WHERE s.project_id IN ($1::uuid,$2::uuid))`,
			`DELETE FROM wiki_comments WHERE page_id IN (SELECT p.id FROM wiki_pages p JOIN wiki_spaces s ON s.id=p.space_id WHERE s.project_id IN ($1::uuid,$2::uuid))`,
			`DELETE FROM wiki_pages WHERE space_id IN (SELECT id FROM wiki_spaces WHERE project_id IN ($1::uuid,$2::uuid))`,
			`DELETE FROM wiki_spaces WHERE project_id IN ($1::uuid,$2::uuid)`,
			`DELETE FROM work_item_links WHERE source_id IN (SELECT id FROM work_items WHERE project_id IN ($1::uuid,$2::uuid)) OR target_id IN (SELECT id FROM work_items WHERE project_id IN ($1::uuid,$2::uuid))`,
			`DELETE FROM shared_contexts WHERE project_id IN ($1::uuid,$2::uuid)`,
		} {
			if _, err := h.Pool.Exec(cleanup, statement, h.ProjectID, otherProject); err != nil {
				t.Errorf("cleanup %q: %v", statement, err)
			}
		}
		if _, err := h.Pool.Exec(cleanup, `DELETE FROM shared_contexts WHERE title=$1`, "E04 全局共享上下文 "+suffix); err != nil {
			t.Errorf("cleanup global shared context: %v", err)
		}
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM work_items WHERE project_id=$1::uuid`, otherProject)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM projects WHERE id=$1::uuid`, otherProject)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM users WHERE id=$1::uuid`, outsider)
	})

	const (
		secretValue = "E04Sup3rSecretValue"
		awsKey      = "AKIAIOSFODNN7EXAMPLE"
		tailMarker  = "TAIL_MARKER_E04"
	)
	longWikiContent := "Wiki 内容 password=" + secretValue + " " + strings.Repeat("长内容说明", 40) + tailMarker

	// Seed a spec gate whose context link points at a wiki page in this project.
	var wikiSpace, wikiPage string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO wiki_spaces (id, project_id, name)
		VALUES (gen_random_uuid(), $1::uuid, 'E04 Space') RETURNING id::text`, h.ProjectID).Scan(&wikiSpace); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO wiki_pages (id, space_id, title, content, author_id, sort_order, is_archived)
		VALUES (gen_random_uuid(), $1::uuid, 'E04 关联设计', $2, $3::uuid, 0, false) RETURNING id::text`,
		wikiSpace, longWikiContent, h.UserID).Scan(&wikiPage); err != nil {
		t.Fatal(err)
	}
	otherLink := "https://wiki.example.test/pages/" + wikiPage
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_spec_gates
		(work_item_id, project_id, problem_statement, acceptance_criteria, non_goals, success_metrics, context_links, ai_involvement, ai_tool_used)
		VALUES ($1::uuid, $2::uuid, '实现上下文组装 token=`+secretValue+`', '返回规格、验收、Wiki、共享上下文和缺陷', '不新增数据表', '只读接口返回可追溯来源', $3::jsonb, 'assisted', 'pi')`,
		h.ItemID, h.ProjectID, `["`+otherLink+`"]`); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET description=$2, acceptance_criteria=$3 WHERE id=$1::uuid`,
		h.ItemID, "描述含 "+awsKey, "验收 password="+secretValue); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_acceptance_evidence
		(id, project_id, work_item_id, kind, test_name, test_status, note, fingerprint, work_item_revision, created_by)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'test_result', 'TestStageE04PG', 'passed', $3, $4, 1, $5::uuid)`,
		h.ProjectID, h.ItemID, "测试通过 password="+secretValue, "e04-"+suffix, h.UserID); err != nil {
		t.Fatal(err)
	}

	// Cross-project wiki page deliberately reuses the work item title.
	var otherSpace, otherPage string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO wiki_spaces (id, project_id, name)
		VALUES (gen_random_uuid(), $1::uuid, 'E04 Other Space') RETURNING id::text`, otherProject).Scan(&otherSpace); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO wiki_pages (id, space_id, title, content, author_id, sort_order, is_archived)
		VALUES (gen_random_uuid(), $1::uuid, $2, 'cross project wiki leak', $3::uuid, 0, false) RETURNING id::text`,
		otherSpace, h.ItemTitle, h.UserID).Scan(&otherPage); err != nil {
		t.Fatal(err)
	}
	_ = otherPage

	// Shared contexts: own architecture decision, foreign project, global.
	if _, err := h.Pool.Exec(ctx, `INSERT INTO shared_contexts (id, project_id, title, category, content)
		VALUES (gen_random_uuid(), $1::uuid, 'E04 架构决策', 'architecture', $2)`,
		h.ProjectID, "架构约定 api_key="+secretValue+" 使用 PostgreSQL"); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO shared_contexts (id, project_id, title, category, content)
		VALUES (gen_random_uuid(), $1::uuid, 'E04 跨项目共享上下文', 'constraint', 'cross project shared leak')`,
		otherProject); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO shared_contexts (id, title, category, content)
		VALUES (gen_random_uuid(), $1, 'constraint', 'global shared context')`,
		"E04 全局共享上下文 "+suffix); err != nil {
		t.Fatal(err)
	}

	// Linked defects: same-project bug included; cross-project bug excluded.
	var ownBug, otherBug string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
		(id, title, description, type, status, priority, clarification_questions, project_id, reporter_id)
		VALUES (gen_random_uuid(), 'E04 缺陷 登录失败', 'bug desc', 'bug', 'open', 'high', '[]'::json, $1::uuid, $2::uuid) RETURNING id::text`,
		h.ProjectID, h.UserID).Scan(&ownBug); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
		(id, title, description, type, status, priority, clarification_questions, project_id, reporter_id)
		VALUES (gen_random_uuid(), 'E04 跨项目缺陷', 'other bug desc', 'bug', 'open', 'high', '[]'::json, $1::uuid, $2::uuid) RETURNING id::text`,
		otherProject, h.UserID).Scan(&otherBug); err != nil {
		t.Fatal(err)
	}
	for _, pair := range []struct{ source, target string }{
		{h.ItemID, ownBug},
		{h.ItemID, otherBug},
	} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_links (id, source_id, target_id, link_type)
			VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'relates_to')`, pair.source, pair.target); err != nil {
			t.Fatal(err)
		}
	}

	outsiderToken, err := security.IssueToken("ai-draft-test-secret", outsider, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	get := func(token, query string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", "/api/v1/ai-governance/work-items/"+h.ItemID+"/coding-context"+query, nil)
		r.Header.Set("Authorization", "Bearer "+token)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}

	if w := get(outsiderToken, ""); w.Code != http.StatusForbidden && w.Code != http.StatusNotFound {
		t.Fatalf("outsider should not read coding context, got %d %s", w.Code, w.Body.String())
	}
	w := get(h.Token, "?limit=10&max_chars=100")
	if w.Code != http.StatusOK {
		t.Fatalf("coding-context: %d %s", w.Code, w.Body.String())
	}
	bodyText := w.Body.String()
	for _, forbidden := range []string{secretValue, awsKey, tailMarker, "cross project wiki leak", "cross project shared leak", "E04 跨项目共享上下文", "E04 跨项目缺陷"} {
		if strings.Contains(bodyText, forbidden) {
			t.Fatalf("coding-context leaked %q: %s", forbidden, bodyText)
		}
	}
	if !strings.Contains(bodyText, "[REDACTED]") || !strings.Contains(bodyText, "[REDACTED_AWS_KEY]") {
		t.Fatalf("expected redaction markers: %s", bodyText)
	}
	var body map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	if body["work_item_id"] != h.ItemID || body["project_id"] != h.ProjectID {
		t.Fatalf("unexpected identity: %v", body)
	}
	if body["truncated"] != true || body["redacted"] != true {
		t.Fatalf("expected truncated/redacted flags, got truncated=%v redacted=%v", body["truncated"], body["redacted"])
	}
	spec, _ := body["spec"].(map[string]any)
	if spec == nil || spec["source"] != "work_item_spec_gate" || !strings.Contains(spec["problem_statement"].(string), "[REDACTED]") {
		t.Fatalf("spec section missing or unsanitized: %v", spec)
	}
	acceptance, _ := body["acceptance"].(map[string]any)
	if acceptance == nil || acceptance["source"] != "work_item_acceptance_evidence" {
		t.Fatalf("acceptance section missing: %v", acceptance)
	}
	evidence, _ := acceptance["evidence"].([]any)
	if len(evidence) != 1 {
		t.Fatalf("expected one acceptance evidence, got %v", acceptance["evidence"])
	}
	wiki, _ := body["wiki"].(map[string]any)
	wikiItems, _ := wiki["items"].([]any)
	if len(wikiItems) != 1 {
		t.Fatalf("expected one project wiki page, got %v", wiki)
	}
	page := wikiItems[0].(map[string]any)
	if page["id"] != wikiPage || page["source"] != "wiki_page" || page["truncated"] != true {
		t.Fatalf("unexpected wiki page: %v", page)
	}
	if !strings.Contains(page["url"].(string), wikiPage) {
		t.Fatalf("wiki page should carry its source link: %v", page)
	}
	shared, _ := body["shared_contexts"].([]any)
	if len(shared) < 2 {
		t.Fatalf("expected own + global shared contexts, got %v", shared)
	}
	foundOwnShared := false
	for _, raw := range shared {
		item := raw.(map[string]any)
		if item["title"] == "E04 架构决策" {
			foundOwnShared = true
			if item["category"] != "architecture" || item["scope"] != "project" || item["source"] != "shared_context" {
				t.Fatalf("unexpected own shared context: %v", item)
			}
		}
	}
	if !foundOwnShared {
		t.Fatalf("own architecture shared context missing: %v", shared)
	}
	decisions, _ := body["decisions"].([]any)
	if len(decisions) < 1 {
		t.Fatalf("expected architecture decision, got %v", decisions)
	}
	defects, _ := body["defects"].([]any)
	if len(defects) != 1 || defects[0].(map[string]any)["id"] != ownBug {
		t.Fatalf("expected only own-project defect, got %v", defects)
	}
	sources, _ := body["sources"].([]any)
	if len(sources) < 5 {
		t.Fatalf("expected source provenance for each section, got %v", sources)
	}
	limits, _ := body["limits"].(map[string]any)
	if limits["max_items"] != float64(10) || limits["max_chars"] != float64(100) {
		t.Fatalf("limits not applied: %v", limits)
	}
}
