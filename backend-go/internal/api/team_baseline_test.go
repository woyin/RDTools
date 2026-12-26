package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func TestE14TeamBaselinePG(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()
	mux := h.Server.Handler()
	h.Handler = mux
	base := "/api/v1/ai-governance/projects/" + h.ProjectID + "/team-baseline"
	get := func(token, query string) *httptest.ResponseRecorder {
		return projectCRUDRequest(h, token, "GET", base+query, nil)
	}
	now := time.Now().UTC()
	today := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, time.UTC)
	suffix := strings.ToUpper(harnessSuffix(t)[:6])
	seedTeam := func(name string) string {
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO teams (id, name, key, status)
			VALUES (gen_random_uuid(), $1, $2, 'active') RETURNING id::text`, name, "T"+suffix+name).Scan(&id); err != nil {
			t.Fatalf("seed team: %v", err)
		}
		return id
	}
	teamA := seedTeam("A")
	teamB := seedTeam("B")
	seedItem := func(teamID string, points any) string {
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
			(id, title, type, status, priority, clarification_questions, project_id, reporter_id, team_id, story_points)
			VALUES (gen_random_uuid(), 'E14 item', 'story', 'in_progress', 'medium', '[]'::json, $1::uuid, $2::uuid, $3::uuid, $4)
			RETURNING id::text`, h.ProjectID, h.UserID, teamID, points).Scan(&id); err != nil {
			t.Fatalf("seed item: %v", err)
		}
		return id
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET team_id=$1::uuid, story_points=2 WHERE id=$2::uuid`, teamA, h.ItemID); err != nil {
		t.Fatalf("assign harness item: %v", err)
	}
	smallA := seedItem(teamA, 2)
	unestimatedA := seedItem(teamA, nil)
	smallB := seedItem(teamB, 2)
	_ = smallA
	_ = unestimatedA
	_ = smallB
	var otherProjectID, otherItemID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), 'E14 other', $1, 'active', $2::uuid) RETURNING id::text`, "E14O"+suffix, h.UserID).Scan(&otherProjectID); err != nil {
		t.Fatalf("seed other project: %v", err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
		(id, title, type, status, priority, clarification_questions, project_id, reporter_id, team_id, story_points)
		VALUES (gen_random_uuid(), 'E14 other item', 'story', 'in_progress', 'medium', '[]'::json, $1::uuid, $2::uuid, $3::uuid, 2)
		RETURNING id::text`, otherProjectID, h.UserID, teamA).Scan(&otherItemID); err != nil {
		t.Fatalf("seed other item: %v", err)
	}
	prNumber := 100
	seedPR := func(projectID, itemID string, ai bool, opened time.Time, merged *time.Time, lines, rework int) {
		prNumber++
		state := "open"
		if merged != nil {
			state = "merged"
		}
		if _, err := h.Pool.Exec(ctx, `INSERT INTO pr_review_metrics
			(id, project_id, work_item_id, repository_name, pr_number, state, opened_at, merged_at,
			 lines_changed, rework_lines_14d, ai_assisted)
			VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'e14-repo', $3, $4, $5, $6, $7, $8, $9)`,
			projectID, itemID, prNumber, state, opened, merged, lines, rework, ai); err != nil {
			t.Fatalf("seed PR %d: %v", prNumber, err)
		}
	}
	pilot := today.AddDate(0, 0, -50)
	// Baseline team A small: 2 mature merged PRs (4h and 6h, 50% AI, 5% rework).
	m1 := pilot.AddDate(0, 0, -20).Add(4 * time.Hour)
	seedPR(h.ProjectID, h.ItemID, true, pilot.AddDate(0, 0, -20), &m1, 100, 10)
	m2 := pilot.AddDate(0, 0, -18).Add(6 * time.Hour)
	seedPR(h.ProjectID, h.ItemID, false, pilot.AddDate(0, 0, -18), &m2, 100, 0)
	// Pilot team A small: 2 mature merged PRs (5h and 7h, 50% AI, 10% rework).
	m3 := pilot.AddDate(0, 0, 2).Add(5 * time.Hour)
	seedPR(h.ProjectID, h.ItemID, true, pilot.AddDate(0, 0, 2), &m3, 100, 20)
	m4 := pilot.AddDate(0, 0, 3).Add(7 * time.Hour)
	seedPR(h.ProjectID, h.ItemID, false, pilot.AddDate(0, 0, 3), &m4, 100, 0)
	// Pilot team A unestimated: one small-sample PR.
	m5 := pilot.AddDate(0, 0, 4).Add(3 * time.Hour)
	seedPR(h.ProjectID, unestimatedA, true, pilot.AddDate(0, 0, 4), &m5, 50, 0)
	// Team B small baseline and pilot to verify separate team buckets.
	m6 := pilot.AddDate(0, 0, -16).Add(2 * time.Hour)
	seedPR(h.ProjectID, smallB, false, pilot.AddDate(0, 0, -16), &m6, 40, 0)
	m7 := pilot.AddDate(0, 0, 6).Add(2 * time.Hour)
	seedPR(h.ProjectID, smallB, false, pilot.AddDate(0, 0, 6), &m7, 40, 0)
	// Cross-project PR must never appear in this project's report.
	mOther := pilot.AddDate(0, 0, 2).Add(time.Hour)
	seedPR(otherProjectID, otherItemID, true, pilot.AddDate(0, 0, 2), &mOther, 999, 999)
	t.Cleanup(func() {
		cleanup := context.Background()
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM pr_review_metrics WHERE project_id=$1::uuid`, otherProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM work_items WHERE project_id=$1::uuid`, otherProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM projects WHERE id=$1::uuid`, otherProjectID)
	})

	w := get(h.Token, "?pilot_date="+pilot.Format(time.DateOnly)+"&days=30")
	projectCRUDExpect(t, w, http.StatusOK)
	root := projectCRUDObjectResult(t, w)
	if root["evidence_type"] != "observational" || root["causal_claim_allowed"] != false {
		t.Fatalf("causal boundary missing: %v", root)
	}
	if root["window_complete"] != true {
		t.Fatalf("expected complete windows: %v", root)
	}
	windows := root["windows"].(map[string]any)
	if windows["baseline"].(map[string]any)["complete"] != true || windows["pilot"].(map[string]any)["complete"] != true {
		t.Fatalf("window metadata wrong: %v", windows)
	}
	teams := root["teams"].([]any)
	if len(teams) != 2 {
		t.Fatalf("expected 2 teams, got %d: %v", len(teams), teams)
	}
	findTeam := func(key string) map[string]any {
		for _, raw := range teams {
			team := raw.(map[string]any)
			if team["team_id"] == key {
				return team
			}
		}
		t.Fatalf("team %s missing", key)
		return nil
	}
	findStratum := func(team map[string]any, complexity string) map[string]any {
		for _, raw := range team["strata"].([]any) {
			stratum := raw.(map[string]any)
			if stratum["complexity"] == complexity {
				return stratum
			}
		}
		t.Fatalf("stratum %s missing in %v", complexity, team)
		return nil
	}
	num := func(label string, got any, want float64) {
		t.Helper()
		value, ok := got.(float64)
		if !ok || value < want-0.005 || value > want+0.005 {
			t.Fatalf("%s = %v, want %v", label, got, want)
		}
	}
	isNil := func(label string, got any) {
		t.Helper()
		if got != nil {
			t.Fatalf("%s = %v, want null", label, got)
		}
	}
	teamAMap := findTeam(teamA)
	smallStratum := findStratum(teamAMap, "small")
	baseline := smallStratum["baseline"].(map[string]any)
	pilotSet := smallStratum["pilot"].(map[string]any)
	num("baseline pr_sample_size", baseline["pr_sample_size"], 2)
	num("baseline cycle median", baseline["cycle_time_hours"].(map[string]any)["median"], 5)
	num("baseline cycle p90", baseline["cycle_time_hours"].(map[string]any)["p90"], 6)
	num("baseline rework rate", baseline["rework_rate_pct"], 5)
	num("baseline quality", baseline["quality_clean_pr_rate_pct"], 50)
	num("baseline ai adoption", baseline["ai_adoption_rate_pct"], 50)
	num("pilot pr_sample_size", pilotSet["pr_sample_size"], 2)
	num("pilot cycle median", pilotSet["cycle_time_hours"].(map[string]any)["median"], 6)
	num("pilot cycle p90", pilotSet["cycle_time_hours"].(map[string]any)["p90"], 7)
	num("pilot rework rate", pilotSet["rework_rate_pct"], 10)
	num("pilot quality", pilotSet["quality_clean_pr_rate_pct"], 50)
	num("pilot ai adoption", pilotSet["ai_adoption_rate_pct"], 50)
	comparison := smallStratum["comparison"].(map[string]any)
	num("cycle delta", comparison["cycle_time_median_hours_delta"], 1)
	num("rework delta", comparison["rework_rate_pct_delta"], 5)
	num("quality delta", comparison["quality_clean_pr_rate_pct_delta"], 0)
	num("ai delta", comparison["ai_adoption_rate_pct_delta"], 0)
	num("sample delta", comparison["pr_sample_size_delta"], 0)
	if comparison["interpretation"] != "observational_association_not_causation" {
		t.Fatalf("interpretation missing: %v", comparison)
	}
	unestimated := findStratum(teamAMap, "unestimated")
	if unestimated["estimated"] != false {
		t.Fatalf("unestimated stratum not flagged: %v", unestimated)
	}
	unBase := unestimated["baseline"].(map[string]any)
	unPilot := unestimated["pilot"].(map[string]any)
	isNil("unestimated baseline cycle", unBase["cycle_time_hours"])
	isNil("unestimated baseline rework", unBase["rework_rate_pct"])
	isNil("unestimated baseline ai adoption", unBase["ai_adoption_rate_pct"])
	num("unestimated pilot pr_sample_size", unPilot["pr_sample_size"], 1)
	num("unestimated pilot rework rate", unPilot["rework_rate_pct"], 0)
	if !strings.Contains(strings.Join(toStrings(root["warnings"]), " "), "small_sample") {
		t.Fatalf("small sample warning missing: %v", root["warnings"])
	}
	teamBMap := findTeam(teamB)
	teamBSmall := findStratum(teamBMap, "small")
	if teamBSmall["pilot"].(map[string]any)["pr_sample_size"] != float64(1) {
		t.Fatalf("team B not separated: %v", teamBSmall)
	}

	// Incomplete pilot window plus immature 14-day rework sample.
	recentPilot := today.AddDate(0, 0, -10)
	immatureOpen := today.AddDate(0, 0, -5)
	immatureMerged := now.Add(-24 * time.Hour)
	seedPR(h.ProjectID, h.ItemID, true, immatureOpen, &immatureMerged, 100, 99)
	w = get(h.Token, "?pilot_date="+recentPilot.Format(time.DateOnly)+"&days=30")
	projectCRUDExpect(t, w, http.StatusOK)
	root = projectCRUDObjectResult(t, w)
	if root["window_complete"] != false || !strings.Contains(strings.Join(toStrings(root["incomplete_windows"]), ","), "pilot") {
		t.Fatalf("incomplete window not disclosed: %v", root)
	}
	teams = root["teams"].([]any)
	teamAMap = findTeam(teamA)
	smallStratum = findStratum(teamAMap, "small")
	pilotSet = smallStratum["pilot"].(map[string]any)
	num("immature pr_sample_size", pilotSet["pr_sample_size"], 1)
	num("immature sample count", pilotSet["immature_rework_sample_size"], 1)
	num("immature mature count", pilotSet["rework_mature_sample_size"], 0)
	isNil("immature rework rate", pilotSet["rework_rate_pct"])
	isNil("immature quality", pilotSet["quality_clean_pr_rate_pct"])
	if pilotSet["cycle_time_hours"] == nil {
		t.Fatalf("immature PR cycle time should still be present: %v", pilotSet)
	}

	// Parameter, auth and cross-project checks.
	for _, query := range []string{
		"", "?days=30", "?pilot_date=2026-02-30&days=30", "?pilot_date=2026-01-01&days=0",
		"?pilot_date=2026-01-01&days=366", "?pilot_date=2026-01-01&days=abc",
		"?pilot_date=2026-01-01&days=30&causal=true",
	} {
		w = get(h.Token, query)
		projectCRUDExpect(t, w, http.StatusUnprocessableEntity)
	}
	unauth := httptest.NewRequest("GET", base+"?pilot_date=2026-01-01&days=30", nil)
	uw := httptest.NewRecorder()
	h.Handler.ServeHTTP(uw, unauth)
	if uw.Code != http.StatusUnauthorized {
		t.Fatalf("unauthenticated status %d, want 401", uw.Code)
	}
	var outsiderID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"e14-out-"+suffix, "e14-out-"+suffix+"@example.test").Scan(&outsiderID); err != nil {
		t.Fatalf("seed outsider: %v", err)
	}
	token, err := security.IssueToken("ai-draft-test-secret", outsiderID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	w = get(token, "?pilot_date=2026-01-01&days=30")
	if w.Code != http.StatusForbidden {
		t.Fatalf("non-member status %d, want 403: %s", w.Code, w.Body.String())
	}
	var decoded map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &decoded); err != nil {
		t.Fatal(err)
	}
}

func toStrings(value any) []string {
	raw, _ := value.([]any)
	out := make([]string, 0, len(raw))
	for _, item := range raw {
		if text, ok := item.(string); ok {
			out = append(out, text)
		}
	}
	return out
}
