package api

import (
	"context"
	"encoding/json"
	"math"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func TestStageE06PG(t *testing.T) {
	h := testingIsolatedHarness(t)
	h.Handler = h.Server.Handler()
	ctx := context.Background()

	// Cross-project fixture and empty-project fixture.
	var otherProjectID, emptyProjectID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"E06 other", "E06O"+strings.ToUpper(harnessSuffix(t)[:4]), h.UserID).Scan(&otherProjectID); err != nil {
		t.Fatalf("seed other project: %v", err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"E06 empty", "E06E"+strings.ToUpper(harnessSuffix(t)[:4]), h.UserID).Scan(&emptyProjectID); err != nil {
		t.Fatalf("seed empty project: %v", err)
	}
	t.Cleanup(func() {
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM projects WHERE id IN ($1::uuid, $2::uuid)`, otherProjectID, emptyProjectID)
	})

	// Classify the harness work item as AI-assisted and done with a 6h cycle.
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items
		SET status='done', created_at=now()-interval '12 hours', updated_at=now()-interval '6 hours'
		WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatalf("update harness work item: %v", err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_spec_gates (work_item_id, project_id, ai_involvement)
		VALUES ($1::uuid, $2::uuid, 'assisted')
		ON CONFLICT (work_item_id) DO UPDATE SET ai_involvement='assisted'`, h.ItemID, h.ProjectID); err != nil {
		t.Fatalf("seed spec gate: %v", err)
	}
	var nonAIItemID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
		(id, title, type, status, priority, clarification_questions, project_id, reporter_id, created_at, updated_at)
		VALUES (gen_random_uuid(), 'E06 non-ai item', 'story', 'done', 'high', '[]'::json, $1::uuid, $2::uuid,
			now()-interval '10 hours', now()-interval '4 hours') RETURNING id::text`,
		h.ProjectID, h.UserID).Scan(&nonAIItemID); err != nil {
		t.Fatalf("seed non-ai work item: %v", err)
	}

	insertPR := func(projectID, workItemID string, number int, ai bool, opened time.Time, merged *time.Time, lines, rework int) {
		t.Helper()
		state := "open"
		if merged != nil {
			state = "merged"
		}
		var wi any
		if workItemID != "" {
			wi = workItemID
		}
		if _, err := h.Pool.Exec(ctx, `INSERT INTO pr_review_metrics
			(id, project_id, work_item_id, repository_name, pr_number, state, opened_at, merged_at,
			 lines_changed, rework_lines_14d, ai_assisted)
			VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'e06-repo', $3, $4, $5, $6, $7, $8, $9)`,
			projectID, wi, number, state, opened, merged, lines, rework, ai); err != nil {
			t.Fatalf("seed PR metric %d: %v", number, err)
		}
	}
	now := time.Now().UTC()
	m8 := now.Add(-2 * time.Hour)
	m3 := now.Add(-1 * time.Hour)
	m6 := now.Add(-1 * time.Hour)
	insertPR(h.ProjectID, h.ItemID, 1, true, now.Add(-10*time.Hour), &m8, 100, 10)
	insertPR(h.ProjectID, h.ItemID, 2, true, now.Add(-4*time.Hour), &m3, 50, 0)
	insertPR(h.ProjectID, nonAIItemID, 3, false, now.Add(-7*time.Hour), &m6, 200, 60)
	insertPR(h.ProjectID, nonAIItemID, 4, false, now.Add(-5*time.Hour), nil, 0, 0)
	insertPR(otherProjectID, "", 1, true, now.Add(-10*time.Hour), &m8, 1000, 500)

	// Two attributed AI cost records and one unattributed record.
	for _, record := range []struct {
		cost   float64
		itemID any
	}{
		{1.25, h.ItemID},
		{0.75, h.ItemID},
		{0.50, nil},
	} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO ai_usage_records
			(id, call_id, project_id, task_type, provider, model, total_tokens, cost_usd, work_item_id)
			VALUES (gen_random_uuid(), gen_random_uuid()::text, $1::uuid, 'draft', 'test', 'test-model', 100, $2, $3::uuid)`,
			h.ProjectID, record.cost, record.itemID); err != nil {
			t.Fatalf("seed ai usage: %v", err)
		}
	}

	get := func(projectID, query string) *httptest.ResponseRecorder {
		return projectCRUDRequest(h, h.Token, "GET",
			"/api/v1/ai-governance/projects/"+projectID+"/coding-impact"+query, nil)
	}
	w := get(h.ProjectID, "?days=30")
	projectCRUDExpect(t, w, 200)
	root := projectCRUDObjectResult(t, w)
	if root["evidence_type"] != "observational" || root["causal_claim_allowed"] != false {
		t.Fatalf("causal boundary missing: %v", root)
	}
	cohorts := root["cohorts"].(map[string]any)
	ai := cohorts["ai_assisted"].(map[string]any)
	non := cohorts["non_ai"].(map[string]any)

	assertNum := func(label string, got any, want float64) {
		t.Helper()
		value, ok := got.(float64)
		if !ok || math.Abs(value-want) > 0.005 {
			t.Fatalf("%s = %v, want %v", label, got, want)
		}
	}
	assertNil := func(label string, got any) {
		t.Helper()
		if got != nil {
			t.Fatalf("%s = %v, want null", label, got)
		}
	}

	assertNum("ai pr_sample_size", ai["pr_sample_size"], 2)
	assertNum("ai merged_pr_sample_size", ai["merged_pr_sample_size"], 2)
	aiCycle := ai["cycle_time_hours"].(map[string]any)
	assertNum("ai cycle sample", aiCycle["sample_size"], 2)
	assertNum("ai cycle median", aiCycle["median"], 5.5)
	assertNum("ai cycle p90", aiCycle["p90"], 7.5)
	assertNum("ai rework_rate_pct", ai["rework_rate_pct"], 6.67)
	assertNum("ai rework_numerator", ai["rework_numerator"], 10)
	assertNum("ai rework_denominator", ai["rework_denominator"], 150)
	assertNum("ai quality_clean_pr_rate_pct", ai["quality_clean_pr_rate_pct"], 50)
	assertNum("ai quality_clean_pr_count", ai["quality_clean_pr_count"], 1)
	assertNum("ai quality_denominator", ai["quality_denominator"], 2)
	assertNum("ai work_item_sample_size", ai["work_item_sample_size"], 1)
	assertNum("ai work_item_done_sample_size", ai["work_item_done_sample_size"], 1)
	aiWICycle := ai["work_item_cycle_time_hours"].(map[string]any)
	assertNum("ai work item cycle median", aiWICycle["median"], 6)
	assertNum("ai ai_cost_usd", ai["ai_cost_usd"], 2)
	assertNum("ai ai_cost_sample_count", ai["ai_cost_sample_count"], 2)
	assertNum("ai ai_cost_missing_count", ai["ai_cost_missing_count"], 0)

	assertNum("non_ai pr_sample_size", non["pr_sample_size"], 2)
	assertNum("non_ai merged_pr_sample_size", non["merged_pr_sample_size"], 1)
	nonCycle := non["cycle_time_hours"].(map[string]any)
	assertNum("non_ai cycle median", nonCycle["median"], 6)
	assertNum("non_ai rework_rate_pct", non["rework_rate_pct"], 30)
	assertNum("non_ai quality_clean_pr_rate_pct", non["quality_clean_pr_rate_pct"], 0)
	assertNum("non_ai work_item_done_sample_size", non["work_item_done_sample_size"], 1)
	nonWICycle := non["work_item_cycle_time_hours"].(map[string]any)
	assertNum("non_ai work item cycle median", nonWICycle["median"], 6)
	assertNil("non_ai ai_cost_usd missing data", non["ai_cost_usd"])
	assertNum("non_ai ai_cost_sample_count", non["ai_cost_sample_count"], 0)

	comparison := root["comparison"].(map[string]any)
	assertNum("cycle delta", comparison["cycle_time_median_hours_delta"], -0.5)
	assertNum("rework delta", comparison["rework_rate_pct_delta"], -23.33)
	assertNum("quality delta", comparison["quality_clean_pr_rate_pct_delta"], 50)
	assertNum("work item cycle delta", comparison["work_item_cycle_median_hours_delta"], 0)
	assertNil("cost delta missing side", comparison["ai_cost_usd_delta"])
	assertNum("unattributed cost", root["unattributed_ai_cost_usd"], 0.5)

	// Empty project: every denominator is zero, so every metric is null.
	w = get(emptyProjectID, "?days=30")
	projectCRUDExpect(t, w, 200)
	empty := projectCRUDObjectResult(t, w)
	emptyAI := empty["cohorts"].(map[string]any)["ai_assisted"].(map[string]any)
	assertNum("empty pr_sample_size", emptyAI["pr_sample_size"], 0)
	assertNil("empty cycle_time_hours", emptyAI["cycle_time_hours"])
	assertNil("empty rework_rate_pct", emptyAI["rework_rate_pct"])
	assertNil("empty quality_clean_pr_rate_pct", emptyAI["quality_clean_pr_rate_pct"])
	assertNil("empty work_item_cycle_time_hours", emptyAI["work_item_cycle_time_hours"])
	assertNil("empty ai_cost_usd", emptyAI["ai_cost_usd"])
	emptyCmp := empty["comparison"].(map[string]any)
	assertNil("empty cycle delta", emptyCmp["cycle_time_median_hours_delta"])
	assertNil("empty cost delta", emptyCmp["ai_cost_usd_delta"])

	// Query validation and authentication.
	projectCRUDExpect(t, get(h.ProjectID, "?days=0"), 422)
	projectCRUDExpect(t, get(h.ProjectID, "?days=366"), 422)
	unauth := httptest.NewRequest("GET", "/api/v1/ai-governance/projects/"+h.ProjectID+"/coding-impact", nil)
	uw := httptest.NewRecorder()
	h.Handler.ServeHTTP(uw, unauth)
	if uw.Code != 401 {
		t.Fatalf("unauthenticated status %d, want 401", uw.Code)
	}
	var outsiderID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"e06-out-"+harnessSuffix(t), "e06-out-"+harnessSuffix(t)+"@example.test").Scan(&outsiderID); err != nil {
		t.Fatalf("seed outsider: %v", err)
	}
	t.Cleanup(func() {
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM users WHERE id=$1::uuid`, outsiderID)
	})
	token, err := security.IssueToken("ai-draft-test-secret", outsiderID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	w = projectCRUDRequest(h, token, "GET", "/api/v1/ai-governance/projects/"+h.ProjectID+"/coding-impact", nil)
	if w.Code != http.StatusForbidden {
		t.Fatalf("non-member status %d, want 403: %s", w.Code, w.Body.String())
	}

	// Sanity: response remains valid JSON after all assertions.
	var decoded map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &decoded); err != nil {
		t.Fatal(err)
	}
}
