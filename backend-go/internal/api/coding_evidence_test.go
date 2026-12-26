package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func TestStageE05PG(t *testing.T) {
	h := testingIsolatedHarness(t)
	handler := h.Server.Handler()
	ctx := context.Background()
	suffix := harnessSuffix(t)
	const commitSHA = "abcdef1234567890abcdef1234567890abcdef12"

	var outsider, otherItem string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"e05-out-"+suffix, "e05-out-"+suffix+"@example.test").Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	var otherProject string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"E05 Other "+suffix, "E5O"+suffix[:4], h.UserID).Scan(&otherProject); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cleanup := context.Background()
		for _, statement := range []struct {
			sql  string
			args []any
		}{
			{`DELETE FROM delivery_check_attempts WHERE integration_id IN (SELECT id FROM integrations WHERE project_id=$1::uuid)`, []any{h.ProjectID}},
			{`DELETE FROM integration_events WHERE integration_id IN (SELECT id FROM integrations WHERE project_id=$1::uuid)`, []any{h.ProjectID}},
			{`DELETE FROM repositories WHERE project_id=$1::uuid`, []any{h.ProjectID}},
			{`DELETE FROM integrations WHERE project_id=$1::uuid`, []any{h.ProjectID}},
			{`DELETE FROM git_work_item_links WHERE project_id=$1::uuid OR work_item_id=$2::uuid`, []any{h.ProjectID, h.ItemID}},
			{`DELETE FROM test_run_results WHERE run_id IN (SELECT id FROM test_runs WHERE project_id=$1::uuid)`, []any{h.ProjectID}},
			{`DELETE FROM test_runs WHERE project_id=$1::uuid`, []any{h.ProjectID}},
			{`DELETE FROM work_items WHERE id=$1::uuid`, []any{otherItem}},
			{`DELETE FROM work_item_dod_checks WHERE project_id=$1::uuid`, []any{h.ProjectID}},
			{`DELETE FROM work_item_acceptance_evidence WHERE project_id=$1::uuid`, []any{h.ProjectID}},
			{`DELETE FROM pr_review_metrics WHERE project_id=$1::uuid`, []any{h.ProjectID}},
			{`DELETE FROM git_work_item_links WHERE project_id=$1::uuid`, []any{otherProject}},
			{`DELETE FROM projects WHERE id=$1::uuid`, []any{otherProject}},
			{`DELETE FROM users WHERE id=$1::uuid`, []any{outsider}},
		} {
			if _, err := h.Pool.Exec(cleanup, statement.sql, statement.args...); err != nil {
				t.Errorf("cleanup %q: %v", statement.sql, err)
			}
		}
	})

	var integration, repo string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO integrations(id, project_id, integration_type, name, enabled, webhook_token)
		VALUES (gen_random_uuid(), $1::uuid, 'github', 'e05 github', true, gen_random_uuid()::text) RETURNING id::text`,
		h.ProjectID).Scan(&integration); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO repositories(id, project_id, name, url, default_branch)
		VALUES (gen_random_uuid(), $1::uuid, 'rdtools', 'https://github.com/acme/rdtools', 'main') RETURNING id::text`,
		h.ProjectID).Scan(&repo); err != nil {
		t.Fatal(err)
	}
	links := []struct{ project, linkType, external, title, branch string }{
		{h.ProjectID, "branch", "feature/e05", "Feature E05", "feature/e05"},
		{h.ProjectID, "commit", commitSHA, "real commit", "feature/e05"},
		{h.ProjectID, "pull_request", "42", "PR 42", "feature/e05"},
		{otherProject, "branch", "rogue-branch", "cross project branch", "rogue-branch"},
	}
	for _, link := range links {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO git_work_item_links(id, integration_id, project_id, work_item_id, link_type, external_id, title, url, branch, author, metadata)
			VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3::uuid, $4, $5, $6, 'https://example.test/link', $7, 'alice', '{}'::json)`,
			integration, link.project, h.ItemID, link.linkType, link.external, link.title, link.branch); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO delivery_check_attempts(id, integration_id, repository_id, pull_request_number, head_sha,
		check_name, provider_run_id, attempt_number, delivery_id, check_status, conclusion, details_url, completed_at)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 42, $3, 'ci/test', 'run-1', 1, 'delivery-1', 'completed', 'success', 'https://ci.example.test/1', now())`,
		integration, repo, commitSHA); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO integration_events(id, integration_id, event_type, external_id, payload, processed)
		VALUES (gen_random_uuid(), $1::uuid, 'build_completed', 'run-2', $2, true)`,
		integration, `{"commit":"`+commitSHA+`","status":"success","branch":"feature/e05","build_url":"https://ci.example.test/2"}`); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id, project_id, number, title, reporter_id, type, status, priority, clarification_questions)
		VALUES (gen_random_uuid(), $1::uuid, 9901, 'E05 other item', $2::uuid, 'task', 'needs_triage', 'high', '[]'::json) RETURNING id::text`,
		h.ProjectID, h.UserID).Scan(&otherItem); err != nil {
		t.Fatal(err)
	}
	var runID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO test_runs(id, project_id, work_item_id, name, status, summary, started_at, completed_at)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'E05 tests', 'completed', 'ok', now(), now()) RETURNING id::text`,
		h.ProjectID, h.ItemID).Scan(&runID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO test_run_results(id, run_id, work_item_id, status, actual_result, executed_at)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'passed', 'all good', now())`, runID, h.ItemID); err != nil {
		t.Fatal(err)
	}
	// Regression: a result inside this item's run but assigned to another work
	// item must not be reported as evidence for the current item.
	if _, err := h.Pool.Exec(ctx, `INSERT INTO test_run_results(id, run_id, work_item_id, status, actual_result, executed_at)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'failed', 'other item result', now())`, runID, otherItem); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_acceptance_evidence(id, project_id, work_item_id, kind, test_name, test_status, fingerprint, work_item_revision, created_by)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'test_result', 'TestStageE05PG', 'passed', $3, 1, $4::uuid)`,
		h.ProjectID, h.ItemID, "e05-"+suffix, h.UserID); err != nil {
		t.Fatal(err)
	}
	for _, check := range []struct{ clause, status string }{
		{"independent_code_review", "passed"},
		{"independent_seen_red_test", "pending"},
	} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_dod_checks(id, project_id, work_item_id, clause_key, status, author_id, verifier_id, seen_red_ref)
			VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3, $4, $5::uuid, $6::uuid, '')`,
			h.ProjectID, h.ItemID, check.clause, check.status, h.UserID, outsider); err != nil {
			t.Fatal(err)
		}
	}

	do := func(token string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", "/api/v1/ai-governance/work-items/"+h.ItemID+"/coding-evidence", nil)
		r.Header.Set("Authorization", "Bearer "+token)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	w := do(h.Token)
	if w.Code != http.StatusOK {
		t.Fatalf("coding-evidence: %d %s", w.Code, w.Body.String())
	}
	var body map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	count := func(key string) int {
		items, _ := body[key].([]any)
		return len(items)
	}
	if count("branches") != 1 || count("commits") != 1 || count("pull_requests") != 1 {
		t.Fatalf("unexpected links: branches=%d commits=%d prs=%d body=%s", count("branches"), count("commits"), count("pull_requests"), w.Body.String())
	}
	for _, raw := range body["branches"].([]any) {
		branch := raw.(map[string]any)
		if branch["external_id"] == "rogue-branch" {
			t.Fatal("cross-project branch leaked into evidence")
		}
	}
	if count("ci_checks") < 2 {
		t.Fatalf("expected real CI evidence, got %s", w.Body.String())
	}
	if count("test_runs") != 1 || count("test_results") != 1 || count("acceptance_evidence") != 1 || count("dod_checks") != 2 {
		t.Fatalf("unexpected evidence counts: %s", w.Body.String())
	}
	missing, _ := body["missing"].([]any)
	hasMissing := map[string]bool{}
	for _, value := range missing {
		hasMissing[value.(string)] = true
	}
	for _, expected := range []string{"dod:contract_verified", "dod:independent_seen_red_test"} {
		if !hasMissing[expected] {
			t.Fatalf("expected missing %q, got %v", expected, missing)
		}
	}
	for _, absent := range []string{"branch", "commit", "pull_request", "ci", "test", "dod:independent_code_review"} {
		if hasMissing[absent] {
			t.Fatalf("unexpected missing %q in %v", absent, missing)
		}
	}

	outsiderToken, err := security.IssueToken("ai-draft-test-secret", outsider, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	if denied := do(outsiderToken); denied.Code != http.StatusForbidden && denied.Code != http.StatusNotFound {
		t.Fatalf("non-member should not see evidence, got %d %s", denied.Code, denied.Body.String())
	}
}
