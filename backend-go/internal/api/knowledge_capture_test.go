package api

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

// TestE16KnowledgeCapturePreviewPublish verifies rule-based preview, human
// confirmation, source revision checks, redaction, dedupe, concurrency and
// project isolation for knowledge capture.
func TestE16KnowledgeCapturePreviewPublish(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()
	mux := h.Server.Handler()
	h.Handler = mux

	suffix := harnessSuffix(t)
	var otherProject, outsider, otherItem string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"e16-out-"+suffix, "e16-out-"+suffix+"@example.test").Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"E16 Other "+suffix, "E16"+strings.ToUpper(suffix[:4]), h.UserID).Scan(&otherProject); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
		(id, title, description, type, status, priority, clarification_questions, project_id, reporter_id)
		VALUES (gen_random_uuid(), $1, 'CROSS_PROJECT_LEAK_E16', 'feature', 'needs_triage', 'high', '[]'::json, $2::uuid, $3::uuid)
		RETURNING id::text`, "E16 跨项目事项", otherProject, h.UserID).Scan(&otherItem); err != nil {
		t.Fatal(err)
	}

	var defectID, integrationID string
	const (
		itemSecret   = "E16SECRETVALUE"
		defectSecret = "defectSecretE16"
	)
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET description=$2, resolution='增加并发测试并修复边界', risk='并发重复发布'
		WHERE id=$1::uuid`, h.ItemID, "登录失败描述 password="+itemSecret); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
		(id, title, description, type, status, priority, clarification_questions, project_id, reporter_id)
		VALUES (gen_random_uuid(), 'E16 关联缺陷 登录失败', $1, 'bug', 'closed', 'high', '[]'::json, $2::uuid, $3::uuid)
		RETURNING id::text`, "缺陷说明 token="+defectSecret, h.ProjectID, h.UserID).Scan(&defectID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_links (id, source_id, target_id, link_type)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'relates_to')`, h.ItemID, defectID); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO integrations(id, project_id, integration_type, name, enabled, webhook_token)
		VALUES (gen_random_uuid(), $1::uuid, 'github', 'E16 GitHub', true, $2) RETURNING id::text`,
		h.ProjectID, "e16-"+suffix).Scan(&integrationID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO git_work_item_links
		(id, integration_id, project_id, work_item_id, link_type, external_id, title, url, branch, author, metadata)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3::uuid, 'pull_request', '42', 'E16 修复登录 PR', 'https://git.example.test/pr/42', 'fix/e16', 'dev', '{}'::json)`,
		integrationID, h.ProjectID, h.ItemID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO pr_review_metrics
		(id, project_id, work_item_id, repository_name, pr_number, pr_url, ai_assisted, state, lines_changed, rework_lines_14d)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'demo/repo', 42, 'https://git.example.test/pr/42', true, 'merged', 120, 12)`,
		h.ProjectID, h.ItemID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO review_records
		(id, project_id, snapshot_ref, prompt_version, model_name, review_status, findings)
		VALUES (gen_random_uuid(), $1::uuid, $2, 'v1', 'local', 'completed', '[{"title":"E16 评审发现 边界条件缺失","severity":"high"}]'::json)`,
		h.ProjectID, "work-item:"+h.ItemID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO comments (id, entity_type, entity_id, author_id, content)
		VALUES (gen_random_uuid(), 'work_item', $1::uuid, $2::uuid, 'E16 评审评论 需要补充并发测试')`,
		h.ItemID, h.UserID); err != nil {
		t.Fatal(err)
	}
	var draftID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO ai_drafts
		(id, project_id, kind, created_by, payload_schema_version, payload, revision, prompt_version, status)
		VALUES (gen_random_uuid(), $1::uuid, 'project_report', $2::uuid, 1, '{}'::json, 1, 'project-report.v1', 'pending')
		RETURNING id::text`, h.ProjectID, h.UserID).Scan(&draftID); err != nil {
		t.Fatal(err)
	}
	narrative, _ := json.Marshal(map[string]any{
		"summary":    "E16 复盘结论 并发发布必须加锁",
		"highlights": []any{map[string]any{"text": "E16 复盘要点", "work_item_ids": []string{h.ItemID}}},
		"risks":      []any{}, "next_steps": []any{},
	})
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_reports
		(id, project_id, draft_id, report_type, date_from, date_to, as_of, metrics, narrative, created_by, published_by, published_at)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'retrospective', current_date-7, current_date, current_date, '{}'::json, $3::json, $4::uuid, $4::uuid, now())`,
		h.ProjectID, draftID, string(narrative), h.UserID); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cleanup := context.Background()
		for _, statement := range []string{
			`DELETE FROM shared_contexts WHERE project_id IN ($1::uuid,$2::uuid)`,
			`DELETE FROM comments WHERE entity_id IN (SELECT id FROM work_items WHERE project_id IN ($1::uuid,$2::uuid))`,
			`DELETE FROM review_records WHERE project_id IN ($1::uuid,$2::uuid)`,
			`DELETE FROM pr_review_metrics WHERE project_id IN ($1::uuid,$2::uuid)`,
			`DELETE FROM git_work_item_links WHERE project_id IN ($1::uuid,$2::uuid)`,
			`DELETE FROM work_item_links WHERE source_id IN (SELECT id FROM work_items WHERE project_id IN ($1::uuid,$2::uuid)) OR target_id IN (SELECT id FROM work_items WHERE project_id IN ($1::uuid,$2::uuid))`,
			`DELETE FROM project_reports WHERE project_id IN ($1::uuid,$2::uuid)`,
			`DELETE FROM ai_drafts WHERE project_id IN ($1::uuid,$2::uuid)`,
			`DELETE FROM integrations WHERE project_id IN ($1::uuid,$2::uuid)`,
		} {
			if _, err := h.Pool.Exec(cleanup, statement, h.ProjectID, otherProject); err != nil {
				t.Errorf("cleanup %q: %v", statement, err)
			}
		}
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM work_items WHERE project_id=$1::uuid`, otherProject)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM projects WHERE id=$1::uuid`, otherProject)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM users WHERE id=$1::uuid`, outsider)
	})

	var revision int
	if err := h.Pool.QueryRow(ctx, `SELECT revision FROM work_items WHERE id=$1::uuid`, h.ItemID).Scan(&revision); err != nil {
		t.Fatal(err)
	}
	previewPath := "/api/v1/ai-governance/projects/" + h.ProjectID + "/knowledge/preview"
	publishPath := "/api/v1/ai-governance/projects/" + h.ProjectID + "/knowledge/publish"
	do := func(token, path string, body any) *httptest.ResponseRecorder {
		return customFieldsRequest(h, token, http.MethodPost, path, body)
	}

	w := do(h.Token, previewPath, map[string]any{"work_item_id": h.ItemID})
	customFieldsStatus(t, w, http.StatusOK)
	bodyText := w.Body.String()
	for _, expected := range []string{"E16 关联缺陷 登录失败", "E16 修复登录 PR", "E16 评审发现 边界条件缺失", "E16 复盘结论 并发发布必须加锁", "[REDACTED]"} {
		if !strings.Contains(bodyText, expected) {
			t.Fatalf("preview missing %q: %s", expected, bodyText)
		}
	}
	for _, forbidden := range []string{itemSecret, defectSecret, "CROSS_PROJECT_LEAK_E16", "E16 跨项目事项"} {
		if strings.Contains(bodyText, forbidden) {
			t.Fatalf("preview leaked %q: %s", forbidden, bodyText)
		}
	}
	var preview map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &preview); err != nil {
		t.Fatal(err)
	}
	if int(preview["source_revision"].(float64)) != revision || preview["persisted"] != false {
		t.Fatalf("unexpected preview identity: %v", preview)
	}
	drafts, _ := preview["drafts"].([]any)
	if len(drafts) == 0 {
		t.Fatalf("expected editable draft: %v", preview)
	}
	first := drafts[0].(map[string]any)
	missing, _ := first["missing"].([]any)
	if len(missing) == 0 || first["editable"] != true {
		t.Fatalf("expected missing notes and editable draft: %v", first)
	}
	if got := h.count(t, "shared_contexts", "project_id=$1::uuid", h.ProjectID); got != 0 {
		t.Fatalf("preview persisted %d rows", got)
	}

	outsiderToken, err := security.IssueToken("ai-draft-test-secret", outsider, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	customFieldsStatus(t, do(outsiderToken, previewPath, map[string]any{"work_item_id": h.ItemID}), http.StatusForbidden)

	title := "E16 知识条目 " + suffix
	draft := map[string]any{"title": title, "category": "engineering_practice", "content": "E16 编辑后的知识内容 [REDACTED] 并发测试"}
	publish := func(confirm bool, sourceRevision int, itemID string, drafts []any) *httptest.ResponseRecorder {
		return do(h.Token, publishPath, map[string]any{
			"work_item_id": itemID, "confirm": confirm, "source_revision": sourceRevision, "drafts": drafts,
		})
	}
	customFieldsStatus(t, publish(false, revision, h.ItemID, []any{draft}), http.StatusUnprocessableEntity)
	customFieldsStatus(t, publish(true, revision+5, h.ItemID, []any{draft}), http.StatusConflict)
	customFieldsStatus(t, publish(true, revision, otherItem, []any{draft}), http.StatusUnprocessableEntity)
	if got := h.count(t, "shared_contexts", "project_id=$1::uuid", h.ProjectID); got != 0 {
		t.Fatalf("rejected publishes wrote %d rows", got)
	}

	w = publish(true, revision, h.ItemID, []any{draft})
	customFieldsStatus(t, w, http.StatusCreated)
	var created map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &created); err != nil {
		t.Fatal(err)
	}
	if created["count"].(float64) != 1 {
		t.Fatalf("unexpected publish result: %v", created)
	}
	if got := h.count(t, "shared_contexts", "project_id=$1::uuid AND title=$2", h.ProjectID, title); got != 1 {
		t.Fatalf("expected one shared context, got %d", got)
	}
	customFieldsStatus(t, publish(true, revision, h.ItemID, []any{draft}), http.StatusConflict)
	if got := h.count(t, "shared_contexts", "project_id=$1::uuid AND title=$2", h.ProjectID, title); got != 1 {
		t.Fatalf("duplicate publish created extra rows: %d", got)
	}

	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET revision=revision+1 WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	staleDraft := map[string]any{"title": "E16 过期条目 " + suffix, "category": "domain_rule", "content": "过期内容"}
	customFieldsStatus(t, publish(true, revision, h.ItemID, []any{staleDraft}), http.StatusConflict)
	if got := h.count(t, "shared_contexts", "project_id=$1::uuid AND title=$2", h.ProjectID, "E16 过期条目 "+suffix); got != 0 {
		t.Fatalf("stale publish wrote %d rows", got)
	}

	revision++
	concurrentTitle := "E16 并发唯一条目 " + suffix
	concurrentDraft := []any{map[string]any{"title": concurrentTitle, "category": "domain_rule", "content": "并发发布只允许一次 " + suffix}}
	var wg sync.WaitGroup
	codes := make([]int, 2)
	for i := 0; i < 2; i++ {
		wg.Add(1)
		go func(index int) {
			defer wg.Done()
			codes[index] = publish(true, revision, h.ItemID, concurrentDraft).Code
		}(i)
	}
	wg.Wait()
	createdCount, conflictCount := 0, 0
	for _, code := range codes {
		if code == http.StatusCreated {
			createdCount++
		} else if code == http.StatusConflict {
			conflictCount++
		}
	}
	if createdCount != 1 || conflictCount != 1 {
		t.Fatalf("concurrent publish codes=%v", codes)
	}
	if got := h.count(t, "shared_contexts", "project_id=$1::uuid AND title=$2", h.ProjectID, concurrentTitle); got != 1 {
		t.Fatalf("concurrent publish wrote %d rows", got)
	}
	_ = fmt.Sprintf("%v", time.Now())
}
